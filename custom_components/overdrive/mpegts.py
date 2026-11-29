"""Pure-Python ISO/IEC 13818-1 MPEG-TS muxer for raw Annex-B H.264 streams."""

from __future__ import annotations

import struct
import time

TS_PACKET_SIZE = 188
PAT_PID = 0x0000
PMT_PID = 0x1000
VIDEO_PID = 0x0100
H264_STREAM_TYPE = 0x1B
AUD_NAL = b"\x00\x00\x00\x01\x09\xf0"


def _build_mpeg2_crc32_table() -> tuple[int, ...]:
    """Precompute lookup table for CRC-32/MPEG-2 (poly 0x04C11DB7)."""
    table: list[int] = []
    for byte in range(256):
        crc = byte << 24
        for _ in range(8):
            if crc & 0x80000000:
                crc = ((crc << 1) ^ 0x04C11DB7) & 0xFFFFFFFF
            else:
                crc = (crc << 1) & 0xFFFFFFFF
        table.append(crc)
    return tuple(table)


_MPEG2_CRC32_TABLE = _build_mpeg2_crc32_table()


def crc32_mpeg2(data: bytes) -> int:
    """Compute ISO/IEC 13818-1 CRC-32/MPEG-2 over `data`."""
    crc = 0xFFFFFFFF
    for byte in data:
        crc = ((crc << 8) ^ _MPEG2_CRC32_TABLE[((crc >> 24) ^ byte) & 0xFF]) & 0xFFFFFFFF
    return crc


def split_annexb_nals(data: bytes) -> list[bytes]:
    """Split an Annex-B byte stream into raw NAL units without start codes."""
    if not data:
        return []

    nals: list[bytes] = []
    pos = 0
    nal_start = -1
    length = len(data)

    while pos < length:
        idx = data.find(b"\x00\x00\x01", pos)
        if idx < 0:
            break
        boundary = idx - 1 if idx > max(nal_start, 0) and data[idx - 1] == 0 else idx
        if nal_start >= 0 and boundary > nal_start:
            nals.append(data[nal_start:boundary])
        nal_start = idx + 3
        pos = nal_start

    if nal_start >= 0:
        if nal_start < length:
            nals.append(data[nal_start:])
    else:
        nals.append(data)

    return nals


def _encode_pts(pts: int) -> bytes:
    """Encode a 33-bit PTS into 5 PES header bytes (PTS-only marker '0010')."""
    pts33 = pts & 0x1FFFFFFFF
    return bytes(
        (
            0x21 | (((pts33 >> 30) & 0x07) << 1),
            (pts33 >> 22) & 0xFF,
            0x01 | (((pts33 >> 15) & 0x7F) << 1),
            (pts33 >> 7) & 0xFF,
            0x01 | ((pts33 & 0x7F) << 1),
        )
    )


def _encode_pcr(pcr_base: int) -> bytes:
    """Encode a 33-bit 90 kHz PCR base (extension=0) into 6 adaptation-field bytes."""
    base = pcr_base & 0x1FFFFFFFF
    return bytes(
        (
            (base >> 25) & 0xFF,
            (base >> 17) & 0xFF,
            (base >> 9) & 0xFF,
            (base >> 1) & 0xFF,
            ((base & 0x01) << 7) | 0x7E,
            0x00,
        )
    )


def _pad_ts_packet(packet: bytearray) -> bytes:
    """Pad a PSI TS packet to 188 bytes with 0xFF stuffing."""
    missing = TS_PACKET_SIZE - len(packet)
    if missing > 0:
        packet.extend(b"\xff" * missing)
    return bytes(packet)


class MpegTsMuxer:
    """Stateful MPEG-TS muxer converting Annex-B H.264 chunks into 188-byte TS packets."""

    def __init__(self) -> None:
        """Initialize muxer state."""
        self.sps: bytes | None = None
        self.pps: bytes | None = None
        self.has_keyframe: bool = False
        self.pat_cc: int = 0
        self.pmt_cc: int = 0
        self.video_cc: int = 0
        self.start_ts: float | None = None
        self.last_pts: int | None = None
        self.latest_keyframe_annexb: bytes | None = None

    def reset(self) -> None:
        """Reset all stream state for a clean restart or view switch."""
        self.sps = None
        self.pps = None
        self.has_keyframe = False
        self.pat_cc = 0
        self.pmt_cc = 0
        self.video_cc = 0
        self.start_ts = None
        self.last_pts = None
        self.latest_keyframe_annexb = None

    def _build_pat_packet(self) -> bytes:
        """Build a 188-byte PAT packet mapping program 1 to PMT_PID."""
        section = bytearray(
            (
                0x00,  # table_id = PAT
                0xB0,
                0x0D,  # section_length = 13
                0x00,
                0x01,  # transport_stream_id = 1
                0xC1,  # version 0, current_next = 1
                0x00,  # section_number
                0x00,  # last_section_number
                0x00,
                0x01,  # program_number = 1
                0xE0 | ((PMT_PID >> 8) & 0x1F),
                PMT_PID & 0xFF,
            )
        )
        section.extend(struct.pack(">I", crc32_mpeg2(bytes(section))))

        packet = bytearray(
            (
                0x47,
                0x40 | ((PAT_PID >> 8) & 0x1F),
                PAT_PID & 0xFF,
                0x10 | (self.pat_cc & 0x0F),
                0x00,  # pointer_field
            )
        )
        self.pat_cc = (self.pat_cc + 1) & 0x0F
        packet.extend(section)
        return _pad_ts_packet(packet)

    def _build_pmt_packet(self) -> bytes:
        """Build a 188-byte PMT packet declaring the H.264 stream on VIDEO_PID."""
        section = bytearray(
            (
                0x02,  # table_id = PMT
                0xB0,
                0x12,  # section_length = 18
                0x00,
                0x01,  # program_number = 1
                0xC1,  # version 0, current_next = 1
                0x00,  # section_number
                0x00,  # last_section_number
                0xE0 | ((VIDEO_PID >> 8) & 0x1F),
                VIDEO_PID & 0xFF,  # PCR_PID
                0xF0,
                0x00,  # program_info_length = 0
                H264_STREAM_TYPE,
                0xE0 | ((VIDEO_PID >> 8) & 0x1F),
                VIDEO_PID & 0xFF,  # elementary_PID
                0xF0,
                0x00,  # ES_info_length = 0
            )
        )
        section.extend(struct.pack(">I", crc32_mpeg2(bytes(section))))

        packet = bytearray(
            (
                0x47,
                0x40 | ((PMT_PID >> 8) & 0x1F),
                PMT_PID & 0xFF,
                0x10 | (self.pmt_cc & 0x0F),
                0x00,  # pointer_field
            )
        )
        self.pmt_cc = (self.pmt_cc + 1) & 0x0F
        packet.extend(section)
        return _pad_ts_packet(packet)

    def _next_pts(self, timestamp: float | None) -> int:
        """Compute strictly monotonic 90 kHz PTS."""
        ts = time.monotonic() if timestamp is None else timestamp
        if self.start_ts is None:
            self.start_ts = ts
        pts = int((ts - self.start_ts) * 90000.0)
        if self.last_pts is not None and pts <= self.last_pts:
            pts = self.last_pts + 90
        elif pts < 0:
            pts = 0
        self.last_pts = pts
        return pts & 0x1FFFFFFFF

    def _packetize_pes(self, pes: bytes, pts: int, is_keyframe: bool) -> bytes:
        """Split a PES packet into 188-byte MPEG-TS packets with PCR on the first."""
        out = bytearray()
        total = len(pes)
        offset = 0
        pid_hi = (VIDEO_PID >> 8) & 0x1F
        pid_lo = VIDEO_PID & 0xFF

        # First TS packet: PUSI=1 + adaptation field containing PCR (and RAI on IDR).
        first_payload_cap = TS_PACKET_SIZE - 4 - 8  # 176 bytes max payload
        take = min(first_payload_cap, total)
        pad = first_payload_cap - take
        af_len = 7 + pad
        af_flags = 0x50 if is_keyframe else 0x10

        out.extend(
            (
                0x47,
                0x40 | pid_hi,
                pid_lo,
                0x30 | (self.video_cc & 0x0F),
                af_len,
                af_flags,
            )
        )
        self.video_cc = (self.video_cc + 1) & 0x0F
        out.extend(_encode_pcr(pts))
        if pad > 0:
            out.extend(b"\xff" * pad)
        out.extend(pes[:take])
        offset += take

        # Continuation packets
        while offset < total:
            remaining = total - offset
            if remaining >= 184:
                out.extend((0x47, pid_hi, pid_lo, 0x10 | (self.video_cc & 0x0F)))
                self.video_cc = (self.video_cc + 1) & 0x0F
                out.extend(pes[offset : offset + 184])
                offset += 184
            elif remaining == 183:
                # 1-byte adaptation field: adaptation_field_length = 0x00, no flags byte.
                out.extend((0x47, pid_hi, pid_lo, 0x30 | (self.video_cc & 0x0F), 0x00))
                self.video_cc = (self.video_cc + 1) & 0x0F
                out.extend(pes[offset:])
                offset = total
            else:
                # 2..183 bytes adaptation field: af_len = pad - 1, flags = 0x00, (pad - 2) * 0xFF
                pad_bytes = 184 - remaining
                out.extend(
                    (
                        0x47,
                        pid_hi,
                        pid_lo,
                        0x30 | (self.video_cc & 0x0F),
                        pad_bytes - 1,
                        0x00,
                    )
                )
                self.video_cc = (self.video_cc + 1) & 0x0F
                if pad_bytes > 2:
                    out.extend(b"\xff" * (pad_bytes - 2))
                out.extend(pes[offset:])
                offset = total

        return bytes(out)

    def feed_chunk(self, data: bytes, timestamp: float | None = None) -> bytes:
        """Process one WebSocket Annex-B H.264 chunk and return MPEG-TS packets."""
        nals = split_annexb_nals(data)
        if not nals:
            return b""

        has_idr = False
        has_non_idr = False
        other_nals: list[bytes] = []

        for nal in nals:
            nal_type = nal[0] & 0x1F
            if nal_type == 7:
                self.sps = nal
            elif nal_type == 8:
                self.pps = nal
            elif nal_type == 9:
                # We prepend a single clean AUD per Access Unit.
                continue
            elif nal_type == 5:
                has_idr = True
                other_nals.append(nal)
            elif nal_type in (1, 2, 3, 4):
                has_non_idr = True
                other_nals.append(nal)
            else:
                other_nals.append(nal)

        if not has_idr and not has_non_idr:
            # Config-only chunk (e.g. initial cached SPS/PPS frame).
            return b""

        if has_idr:
            if self.sps is None or self.pps is None:
                return b""
            self.has_keyframe = True
            keyframe_nals = bytearray()
            keyframe_nals.extend(b"\x00\x00\x00\x01")
            keyframe_nals.extend(self.sps)
            keyframe_nals.extend(b"\x00\x00\x00\x01")
            keyframe_nals.extend(self.pps)
            for nal in other_nals:
                keyframe_nals.extend(b"\x00\x00\x00\x01")
                keyframe_nals.extend(nal)
            self.latest_keyframe_annexb = bytes(keyframe_nals)

            access_unit = bytearray(AUD_NAL)
            access_unit.extend(keyframe_nals)
            is_keyframe = True
        else:
            if not self.has_keyframe or not other_nals:
                return b""
            access_unit = bytearray(AUD_NAL)
            for nal in other_nals:
                access_unit.extend(b"\x00\x00\x00\x01")
                access_unit.extend(nal)
            is_keyframe = False

        pts = self._next_pts(timestamp)
        pes_header = (
            b"\x00\x00\x01\xe0"
            b"\x00\x00"
            b"\x80\x80\x05"
            + _encode_pts(pts)
        )
        pes = pes_header + bytes(access_unit)

        out = bytearray()
        if is_keyframe:
            out.extend(self._build_pat_packet())
            out.extend(self._build_pmt_packet())
        out.extend(self._packetize_pes(pes, pts, is_keyframe))
        return bytes(out)
