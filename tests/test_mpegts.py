"""Tests for the pure-Python MPEG-TS muxer."""

from __future__ import annotations

import io

import av
import pytest

from custom_components.overdrive.mpegts import (
    PAT_PID,
    PMT_PID,
    TS_PACKET_SIZE,
    VIDEO_PID,
    MpegTsMuxer,
    crc32_mpeg2,
    split_annexb_nals,
)
from tests.conftest import generate_h264_annexb_chunks


def _extract_pts_from_ts(ts_bytes: bytes) -> list[int]:
    """Extract all 33-bit PTS values from video PES start packets."""
    pts_list: list[int] = []
    for offset in range(0, len(ts_bytes), TS_PACKET_SIZE):
        pkt = ts_bytes[offset : offset + TS_PACKET_SIZE]
        pid = ((pkt[1] & 0x1F) << 8) | pkt[2]
        pusi = (pkt[1] & 0x40) != 0
        if pid != VIDEO_PID or not pusi:
            continue
        afc = (pkt[3] >> 4) & 0x03
        pos = 4
        if afc in (2, 3):
            af_len = pkt[4]
            pos += 1 + af_len
        pes = pkt[pos:]
        assert pes[:4] == b"\x00\x00\x01\xe0"
        pts_bytes = pes[9:14]
        pts = (
            ((pts_bytes[0] >> 1) & 0x07) << 30
            | (pts_bytes[1] << 22)
            | (((pts_bytes[2] >> 1) & 0x7F) << 15)
            | (pts_bytes[3] << 7)
            | ((pts_bytes[4] >> 1) & 0x7F)
        )
        pts_list.append(pts)
    return pts_list


def test_crc32_mpeg2_standard_vector() -> None:
    """Verify CRC-32/MPEG-2 matches the canonical check value."""
    assert crc32_mpeg2(b"123456789") == 0x0376E6E7


def test_split_annexb_nals_handles_mixed_start_codes() -> None:
    """Split mixed 4-byte and 3-byte Annex-B start codes cleanly."""
    payload = (
        b"\x00\x00\x00\x01\x67\x42\x00\x1f"
        b"\x00\x00\x01\x68\xce\x3c\x80"
        b"\x00\x00\x00\x01\x65\x88\x84"
    )
    nals = split_annexb_nals(payload)
    assert nals == [
        b"\x67\x42\x00\x1f",
        b"\x68\xce\x3c\x80",
        b"\x65\x88\x84",
    ]
    assert split_annexb_nals(b"") == []
    assert split_annexb_nals(b"\x00\x00\x00\x01") == []
    assert split_annexb_nals(b"\x67\x42\x00\x1f") == [b"\x67\x42\x00\x1f"]


def test_drops_pframes_before_idr_and_config_only() -> None:
    """Ensure muxer buffers SPS/PPS and drops pre-IDR P-frames."""
    muxer = MpegTsMuxer()
    p_frame = b"\x00\x00\x00\x01\x41\x9a\x22"
    idr_frame = b"\x00\x00\x00\x01\x65\x88\x84\x21"
    sps_pps = b"\x00\x00\x00\x01\x67\x42\x00\x1f\x00\x00\x00\x01\x68\xce\x3c\x80"

    assert muxer.feed_chunk(p_frame, 1.0) == b""
    assert muxer.feed_chunk(idr_frame, 1.1) == b""  # Missing SPS/PPS
    assert muxer.feed_chunk(sps_pps, 1.2) == b""  # Config-only chunk
    assert muxer.feed_chunk(p_frame, 1.3) == b""  # Still waiting for IDR

    ts_idr = muxer.feed_chunk(idr_frame, 1.4)
    assert len(ts_idr) >= 3 * TS_PACKET_SIZE
    assert len(ts_idr) % TS_PACKET_SIZE == 0

    ts_p = muxer.feed_chunk(p_frame, 1.5)
    assert len(ts_p) >= TS_PACKET_SIZE
    assert len(ts_p) % TS_PACKET_SIZE == 0


@pytest.mark.parametrize("pes_length", [1, 175, 176, 177, 176 + 182, 176 + 183, 176 + 184, 543])
def test_ts_packet_alignment_and_stuffing_boundaries(pes_length: int) -> None:
    """Verify 188-byte packet alignment and adaptation-field stuffing boundaries."""
    muxer = MpegTsMuxer()
    pes = b"\x00\x00\x01\xe0" + bytes(i % 251 + 1 for i in range(pes_length - 4))
    ts = muxer._packetize_pes(pes, pts=9000, is_keyframe=True)  # noqa: SLF001

    assert len(ts) % TS_PACKET_SIZE == 0
    recovered = bytearray()
    for index, offset in enumerate(range(0, len(ts), TS_PACKET_SIZE)):
        pkt = ts[offset : offset + TS_PACKET_SIZE]
        assert pkt[0] == 0x47
        pid = ((pkt[1] & 0x1F) << 8) | pkt[2]
        assert pid == VIDEO_PID
        afc = (pkt[3] >> 4) & 0x03
        if index == 0:
            assert afc == 3
            af_len = pkt[4]
            assert pkt[5] & 0x50 == 0x50  # RAI + PCR_flag
            recovered.extend(pkt[5 + af_len :])
        elif afc == 3:
            af_len = pkt[4]
            recovered.extend(pkt[5 + af_len :])
        else:
            assert afc == 1
            recovered.extend(pkt[4:])

    assert bytes(recovered) == pes


def test_monotonic_pts_enforced() -> None:
    """Verify non-increasing input timestamps still yield strictly monotonic PTS."""
    muxer = MpegTsMuxer()
    sps_pps = b"\x00\x00\x00\x01\x67\x42\x00\x1f\x00\x00\x00\x01\x68\xce\x3c\x80"
    idr = b"\x00\x00\x00\x01\x65\x88\x84"
    p_frame = b"\x00\x00\x00\x01\x41\x9a\x22"

    muxer.feed_chunk(sps_pps, 10.0)
    ts = bytearray()
    ts.extend(muxer.feed_chunk(idr, 10.0))
    ts.extend(muxer.feed_chunk(p_frame, 10.0))  # identical timestamp
    ts.extend(muxer.feed_chunk(p_frame, 9.5))   # backwards timestamp
    ts.extend(muxer.feed_chunk(p_frame, 10.1))

    pts_values = _extract_pts_from_ts(bytes(ts))
    assert len(pts_values) == 4
    assert all(pts_values[i] > pts_values[i - 1] for i in range(1, len(pts_values)))


def test_pyav_encode_mux_decode_roundtrip() -> None:
    """Encode real H.264 frames, mux to MPEG-TS, and decode via PyAV."""
    sps_pps, frames = generate_h264_annexb_chunks(num_frames=8, width=128, height=96, fps=15)
    muxer = MpegTsMuxer()

    ts_buffer = bytearray()
    assert muxer.feed_chunk(sps_pps, 0.0) == b""
    for idx, frame_bytes in enumerate(frames):
        ts_buffer.extend(muxer.feed_chunk(frame_bytes, idx / 15.0))

    assert len(ts_buffer) > 0
    assert len(ts_buffer) % TS_PACKET_SIZE == 0

    pids = {
        ((ts_buffer[i + 1] & 0x1F) << 8) | ts_buffer[i + 2]
        for i in range(0, len(ts_buffer), TS_PACKET_SIZE)
    }
    assert {PAT_PID, PMT_PID, VIDEO_PID}.issubset(pids)

    decoded_frames = []
    with av.open(io.BytesIO(bytes(ts_buffer)), format="mpegts") as container:
        video_streams = [s for s in container.streams if s.type == "video"]
        assert len(video_streams) == 1
        for frame in container.decode(video=0):
            decoded_frames.append(frame)

    assert len(decoded_frames) == len(frames)
    assert all(f.width == 128 and f.height == 96 for f in decoded_frames)
    pts_list = [f.pts for f in decoded_frames if f.pts is not None]
    assert len(pts_list) == len(decoded_frames)
    assert all(pts_list[i] > pts_list[i - 1] for i in range(1, len(pts_list)))
