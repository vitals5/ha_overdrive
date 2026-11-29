"""Shared pytest fixtures and H.264 test helpers for BYD OverDrive."""

from __future__ import annotations

import importlib.util
import sys
import types
from fractions import Fraction
from pathlib import Path

import av
from PIL import Image, ImageDraw

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# Allow importing pure-Python modules inside custom_components/overdrive
# without requiring the full Home Assistant package in lightweight test runs.
if importlib.util.find_spec("homeassistant") is None:
    cc_pkg = sys.modules.get("custom_components")
    if cc_pkg is None:
        cc_pkg = types.ModuleType("custom_components")
        cc_pkg.__path__ = [str(ROOT_DIR / "custom_components")]
        sys.modules["custom_components"] = cc_pkg

    od_pkg = sys.modules.get("custom_components.overdrive")
    if od_pkg is None:
        od_pkg = types.ModuleType("custom_components.overdrive")
        od_pkg.__path__ = [str(ROOT_DIR / "custom_components" / "overdrive")]
        od_pkg.__package__ = "custom_components.overdrive"
        sys.modules["custom_components.overdrive"] = od_pkg
    cc_pkg.overdrive = od_pkg  # type: ignore[attr-defined]

from custom_components.overdrive.mpegts import split_annexb_nals  # noqa: E402


def generate_h264_annexb_chunks(
    num_frames: int = 8,
    width: int = 128,
    height: int = 96,
    fps: int = 15,
) -> tuple[bytes, list[bytes]]:
    """Encode synthetic frames into `(sps_pps_chunk, video_frame_chunks)` using PyAV."""
    codec = av.CodecContext.create("libx264", "w")
    codec.width = width
    codec.height = height
    codec.pix_fmt = "yuv420p"
    codec.time_base = Fraction(1, fps)
    codec.framerate = Fraction(fps, 1)
    codec.options = {"preset": "ultrafast", "tune": "zerolatency", "g": str(max(2, num_frames))}

    packets: list[bytes] = []
    for idx in range(num_frames):
        img = Image.new("RGB", (width, height), color=((idx * 25) % 255, 80, 180))
        draw = ImageDraw.Draw(img)
        x0 = (idx * 8) % max(1, width - 20)
        draw.rectangle([x0, 10, x0 + 20, height - 10], fill=(255, 220, 40))
        frame = av.VideoFrame.from_image(img).reformat(format="yuv420p")
        frame.pts = idx
        for pkt in codec.encode(frame):
            packets.append(bytes(pkt))
    for pkt in codec.encode(None):
        packets.append(bytes(pkt))

    sps: bytes | None = None
    pps: bytes | None = None
    frame_chunks: list[bytes] = []

    for raw_pkt in packets:
        nals = split_annexb_nals(raw_pkt)
        non_param_nals: list[bytes] = []
        for nal in nals:
            nal_type = nal[0] & 0x1F
            if nal_type == 7:
                sps = nal
            elif nal_type == 8:
                pps = nal
            else:
                non_param_nals.append(nal)
        if non_param_nals:
            chunk = b"".join(b"\x00\x00\x00\x01" + nal for nal in non_param_nals)
            frame_chunks.append(chunk)

    assert sps is not None
    assert pps is not None
    sps_pps_chunk = b"\x00\x00\x00\x01" + sps + b"\x00\x00\x00\x01" + pps
    return sps_pps_chunk, frame_chunks
