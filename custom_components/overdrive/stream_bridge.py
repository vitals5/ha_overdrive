"""Local HTTP MPEG-TS loopback bridge for OverDrive's /ws H.264 stream."""

from __future__ import annotations

import asyncio
import contextlib
import io
import logging
import secrets
import time

import aiohttp
from aiohttp import web

from .api import OverdriveApiClient, OverdriveError
from .const import VIEW_MODE_MOSAIC
from .mpegts import MpegTsMuxer, split_annexb_nals

_LOGGER = logging.getLogger(__name__)

_SUBSCRIBER_QUEUE_SIZE = 64
_MAX_WS_RECONNECT_ATTEMPTS = 5
_WS_MAX_MSG_SIZE = 16 * 1024 * 1024


def _decode_annexb_to_jpeg(annexb: bytes) -> bytes | None:
    """Decode an Annex-B H.264 IDR frame (with SPS/PPS) to JPEG bytes."""
    try:
        import av
    except ImportError:
        return None

    try:
        codec = av.CodecContext.create("h264", "r")
        packets = list(codec.parse(annexb)) + list(codec.parse(b""))
        for packet in packets:
            frames = codec.decode(packet)
            if frames:
                return _frame_to_jpeg(frames[0])
        for frame in codec.decode(None):
            return _frame_to_jpeg(frame)
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Cached keyframe JPEG decode failed: %s", err)
    return None


def _frame_to_jpeg(frame: object) -> bytes | None:
    """Encode a decoded PyAV VideoFrame to JPEG bytes."""
    try:
        buf = io.BytesIO()
        image = frame.to_image()  # type: ignore[attr-defined]
        image.save(buf, format="JPEG", quality=85)
        return buf.getvalue()
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("PIL JPEG encode failed: %s", err)
        return None


class OverdriveStreamBridge:
    """Bridges OverDrive's /ws H.264 stream to local HTTP MPEG-TS URLs."""

    def __init__(
        self,
        client: OverdriveApiClient,
        session: aiohttp.ClientSession,
        idle_timeout: float = 5.0,
        verify_ssl: bool = True,
    ) -> None:
        """Initialize the stream bridge."""
        self._client = client
        self._session = session
        self._idle_timeout = max(0.1, float(idle_timeout))
        self._verify_ssl = verify_ssl

        self._secret = secrets.token_urlsafe(24)
        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None
        self._port: int | None = None

        self._subscribers: set[asyncio.Queue[tuple[float, bytes] | None]] = set()
        self._upstream_task: asyncio.Task[None] | None = None
        self._active_ws: aiohttp.ClientWebSocketResponse | None = None
        self._idle_timer: asyncio.TimerHandle | None = None
        self._view_lock = asyncio.Lock()

        self._active_view_mode: int | None = None
        self._cached_sps: bytes | None = None
        self._cached_pps: bytes | None = None
        self._cached_sps_pps: bytes | None = None
        self._live_keyframe: tuple[int, float, bytes] | None = None
        self._latest_keyframe_by_view: dict[int, tuple[float, bytes]] = {}
        self._jpeg_cache: dict[int, tuple[float, bytes]] = {}
        self._stopped = False

    @property
    def port(self) -> int | None:
        """Return the bound loopback HTTP port, or None if not started."""
        return self._port

    @property
    def secret(self) -> str:
        """Return the per-session random URL secret."""
        return self._secret

    @property
    def active_view_mode(self) -> int | None:
        """Return the currently active OverDrive view mode."""
        return self._active_view_mode

    @property
    def subscriber_count(self) -> int:
        """Return the number of active downstream MPEG-TS HTTP clients."""
        return len(self._subscribers)

    @property
    def upstream_connected(self) -> bool:
        """Return True if the upstream WebSocket connection is open."""
        return self._active_ws is not None and not self._active_ws.closed

    def set_observed_view_mode(self, view_mode: int | None) -> None:
        """Record view mode observed from polling when no local stream dictates it."""
        if view_mode is not None and not self._subscribers:
            self._active_view_mode = view_mode

    def get_stream_url(self, view_mode: int | None = None) -> str:
        """Build a local loopback MPEG-TS URL for Home Assistant's stream component."""
        if self._port is None:
            raise RuntimeError("OverdriveStreamBridge has not been started")
        if view_mode is None:
            return f"http://127.0.0.1:{self._port}/stream/{self._secret}/live.ts"
        return f"http://127.0.0.1:{self._port}/stream/{self._secret}/view/{view_mode}.ts"

    async def async_start(self) -> None:
        """Start the loopback HTTP server on 127.0.0.1 with an ephemeral port."""
        if self._runner is not None:
            return

        self._stopped = False
        app = web.Application()
        app.router.add_get("/stream/{secret}/live.ts", self._handle_live)
        app.router.add_get("/stream/{secret}/view/{view_mode}.ts", self._handle_view)

        runner = web.AppRunner(app, access_log=None, handler_cancellation=True)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()

        addresses = runner.addresses
        if addresses:
            self._port = int(addresses[0][1])
        else:
            sockets = site._server.sockets if site._server else []  # noqa: SLF001
            if not sockets:
                await runner.cleanup()
                raise RuntimeError("Failed to determine bound loopback port")
            self._port = int(sockets[0].getsockname()[1])

        self._runner = runner
        self._site = site
        _LOGGER.debug("OverDrive stream bridge listening on 127.0.0.1:%s", self._port)

    async def async_stop(self) -> None:
        """Stop the HTTP server, upstream WebSocket, and any active subscribers."""
        self._stopped = True
        self._cancel_idle_timer()

        await self._stop_upstream()

        for queue in list(self._subscribers):
            self._push_sentinel(queue)
        self._subscribers.clear()

        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
            self._site = None
        self._port = None

    def _cancel_idle_timer(self) -> None:
        """Cancel any scheduled upstream idle shutdown."""
        if self._idle_timer is not None:
            self._idle_timer.cancel()
            self._idle_timer = None

    def _schedule_idle_shutdown(self) -> None:
        """Schedule upstream WebSocket shutdown if no subscribers return."""
        self._cancel_idle_timer()
        if self._stopped:
            return
        loop = asyncio.get_running_loop()
        self._idle_timer = loop.call_later(
            self._idle_timeout,
            self._on_idle_timeout,
        )

    def _on_idle_timeout(self) -> None:
        """Idle timer callback that tears down the upstream WebSocket."""
        self._idle_timer = None
        if not self._subscribers:
            asyncio.create_task(self._stop_upstream())

    async def _stop_upstream(self) -> None:
        """Close the active upstream WebSocket and wait for its reader task."""
        if self._active_ws is not None and not self._active_ws.closed:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._active_ws.close(), timeout=0.5)
        self._active_ws = None

        task = self._upstream_task
        self._upstream_task = None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

        self._active_view_mode = None
        self._cached_sps = None
        self._cached_pps = None
        self._cached_sps_pps = None
        self._live_keyframe = None

    def _ensure_upstream(self) -> None:
        """Start the shared upstream WebSocket reader if not already running."""
        if self._stopped:
            return
        if self._upstream_task is None or self._upstream_task.done():
            self._upstream_task = asyncio.create_task(self._upstream_loop())

    async def async_switch_view(self, view_mode: int, *, force: bool = False) -> None:
        """Switch OverDrive's active stream view mode in a serialized manner."""
        async with self._view_lock:
            upstream_running = self._upstream_task is not None and not self._upstream_task.done()
            if not force and self._active_view_mode == view_mode and upstream_running:
                return
            await self._client.async_set_view_mode(view_mode, wait_ready=True)
            if self._active_view_mode != view_mode:
                self._live_keyframe = None
            self._active_view_mode = view_mode

    def _inspect_and_cache_chunk(self, data: bytes, now: float) -> None:
        """Extract SPS/PPS and IDR keyframes from an incoming WebSocket chunk."""
        nals = split_annexb_nals(data)
        if not nals:
            return

        has_idr = False
        other_nals: list[bytes] = []
        for nal in nals:
            nal_type = nal[0] & 0x1F
            if nal_type == 7:
                self._cached_sps = nal
            elif nal_type == 8:
                self._cached_pps = nal
            elif nal_type == 9:
                continue
            elif nal_type == 5:
                has_idr = True
                other_nals.append(nal)
            else:
                other_nals.append(nal)

        if self._cached_sps is not None and self._cached_pps is not None:
            self._cached_sps_pps = (
                b"\x00\x00\x00\x01"
                + self._cached_sps
                + b"\x00\x00\x00\x01"
                + self._cached_pps
            )
            if has_idr:
                kf = bytearray(self._cached_sps_pps)
                for nal in other_nals:
                    kf.extend(b"\x00\x00\x00\x01")
                    kf.extend(nal)
                kf_bytes = bytes(kf)
                view = (
                    self._active_view_mode
                    if self._active_view_mode is not None
                    else VIEW_MODE_MOSAIC
                )
                self._live_keyframe = (view, now, kf_bytes)
                self._latest_keyframe_by_view[view] = (now, kf_bytes)

    def _broadcast_chunk(self, now: float, data: bytes) -> None:
        """Enqueue an incoming H.264 chunk to every active subscriber queue."""
        item: tuple[float, bytes] = (now, data)
        for queue in list(self._subscribers):
            if queue.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            with contextlib.suppress(asyncio.QueueFull):
                queue.put_nowait(item)

    @staticmethod
    def _push_sentinel(queue: asyncio.Queue[tuple[float, bytes] | None]) -> None:
        """Push a None shutdown sentinel onto a subscriber queue without blocking."""
        if queue.full():
            with contextlib.suppress(asyncio.QueueEmpty):
                queue.get_nowait()
        with contextlib.suppress(asyncio.QueueFull):
            queue.put_nowait(None)

    async def _upstream_loop(self) -> None:
        """Maintain the shared /ws connection while subscribers are connected."""
        ssl_opt: bool = self._verify_ssl
        attempt = 0

        try:
            while not self._stopped and self._subscribers:
                try:
                    ws_url, headers = await self._client.async_get_ws_connect_params()
                    ws_kwargs: dict[str, object] = {
                        "headers": headers,
                        "heartbeat": 20.0,
                        "autoping": True,
                        "ssl": ssl_opt,
                        "max_msg_size": _WS_MAX_MSG_SIZE,
                    }
                    ws_timeout_cls = getattr(aiohttp, "ClientWSTimeout", None)
                    if ws_timeout_cls is not None:
                        ws_kwargs["timeout"] = ws_timeout_cls(ws_close=0.5)
                    async with self._session.ws_connect(ws_url, **ws_kwargs) as ws:  # type: ignore[arg-type]
                        self._active_ws = ws
                        attempt = 0
                        restart_requested = False

                        async for msg in ws:
                            if self._stopped or not self._subscribers:
                                break
                            if msg.type == aiohttp.WSMsgType.BINARY and msg.data:
                                now = time.monotonic()
                                payload = bytes(msg.data)
                                self._inspect_and_cache_chunk(payload, now)
                                self._broadcast_chunk(now, payload)
                            elif msg.type in (
                                aiohttp.WSMsgType.CLOSE,
                                aiohttp.WSMsgType.CLOSED,
                                aiohttp.WSMsgType.ERROR,
                            ):
                                if ws.close_code in (1012, 1013):
                                    restart_requested = True
                                break

                        if ws.close_code in (1012, 1013):
                            restart_requested = True
                        self._active_ws = None

                        if not self._subscribers or self._stopped:
                            break

                        if restart_requested:
                            await asyncio.sleep(0.25)
                            continue
                except asyncio.CancelledError:
                    raise
                except aiohttp.WSServerHandshakeError as err:
                    self._active_ws = None
                    if err.status in (401, 403):
                        self._client.invalidate_token()
                    attempt += 1
                    _LOGGER.warning("OverDrive WS handshake failed (%s): %s", err.status, err)
                except (aiohttp.ClientError, OverdriveError, TimeoutError, OSError) as err:
                    self._active_ws = None
                    attempt += 1
                    _LOGGER.warning("OverDrive WS connection error: %s", err)

                if attempt > _MAX_WS_RECONNECT_ATTEMPTS:
                    _LOGGER.error(
                        "Stopping OverDrive WS upstream after %s consecutive failures",
                        _MAX_WS_RECONNECT_ATTEMPTS,
                    )
                    break

                if self._subscribers and not self._stopped:
                    await asyncio.sleep(min(2.0, 0.4 * attempt))
        finally:
            self._active_ws = None
            for queue in list(self._subscribers):
                self._push_sentinel(queue)

    async def _handle_live(self, request: web.Request) -> web.StreamResponse:
        """Handle GET /stream/{secret}/live.ts."""
        if request.match_info.get("secret") != self._secret:
            return web.Response(status=403, text="Forbidden")

        target_view = (
            self._active_view_mode if self._active_view_mode is not None else VIEW_MODE_MOSAIC
        )
        upstream_running = self._upstream_task is not None and not self._upstream_task.done()
        if not upstream_running:
            try:
                await self.async_switch_view(target_view)
            except OverdriveError as err:
                return web.Response(status=503, text=str(err))

        return await self._stream_to_subscriber(request)

    async def _handle_view(self, request: web.Request) -> web.StreamResponse:
        """Handle GET /stream/{secret}/view/{view_mode}.ts."""
        if request.match_info.get("secret") != self._secret:
            return web.Response(status=403, text="Forbidden")

        raw_mode = request.match_info.get("view_mode", "")
        try:
            view_mode = int(raw_mode)
        except ValueError:
            return web.Response(status=400, text="Invalid view mode")

        try:
            await self.async_switch_view(view_mode)
        except OverdriveError as err:
            return web.Response(status=503, text=str(err))

        return await self._stream_to_subscriber(request)

    async def _stream_to_subscriber(self, request: web.Request) -> web.StreamResponse:
        """Attach an HTTP client to the upstream H.264 stream and mux MPEG-TS."""
        self._cancel_idle_timer()
        queue: asyncio.Queue[tuple[float, bytes] | None] = asyncio.Queue(
            maxsize=_SUBSCRIBER_QUEUE_SIZE
        )
        self._subscribers.add(queue)
        self._ensure_upstream()

        response = web.StreamResponse(
            status=200,
            headers={
                "Content-Type": "video/mp2t",
                "Cache-Control": "no-cache, no-store",
                "Connection": "keep-alive",
            },
        )
        await response.prepare(request)

        muxer = MpegTsMuxer()
        try:
            if self._cached_sps_pps is not None:
                muxer.feed_chunk(self._cached_sps_pps)

            if (
                self._live_keyframe is not None
                and self._live_keyframe[0] == self._active_view_mode
            ):
                _, kf_ts, kf_bytes = self._live_keyframe
                ts_bytes = muxer.feed_chunk(kf_bytes, kf_ts)
                if ts_bytes:
                    await response.write(ts_bytes)

            while not self._stopped:
                if request.transport is None or request.transport.is_closing():
                    break
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=0.25)
                except TimeoutError:
                    continue
                if item is None:
                    break
                ts, payload = item
                ts_bytes = muxer.feed_chunk(payload, ts)
                if ts_bytes:
                    await response.write(ts_bytes)
        except asyncio.CancelledError:
            if self._stopped:
                raise
        except (ConnectionResetError, aiohttp.ClientConnectionResetError):
            pass
        finally:
            self._subscribers.discard(queue)
            if not self._subscribers and not self._stopped:
                self._schedule_idle_shutdown()
            with contextlib.suppress(Exception):
                await response.write_eof()

        return response

    async def async_get_cached_jpeg(
        self,
        view_mode: int,
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> bytes | None:
        """Decode the latest cached IDR keyframe for `view_mode` into JPEG bytes."""
        entry = self._latest_keyframe_by_view.get(view_mode)
        if entry is None:
            return None

        kf_ts, annexb = entry
        cached = self._jpeg_cache.get(view_mode)
        if cached is not None and cached[0] == kf_ts:
            return cached[1]

        running_loop = loop or asyncio.get_running_loop()
        jpeg_bytes = await running_loop.run_in_executor(None, _decode_annexb_to_jpeg, annexb)
        if jpeg_bytes:
            self._jpeg_cache[view_mode] = (kf_ts, jpeg_bytes)
        return jpeg_bytes
