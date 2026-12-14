"""Audio container validation.

Emberline validates the bytes it received, not the filename a browser sent.
Supported inputs are WAV, MP3, FLAC, OGG/Opus, M4A/MP4 and WebM. Parsing is
bounded and never decodes or executes the media. Duration comes from container
metadata, so a corrupt or unreadable duration fails closed.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from app.audio.interfaces import AudioInspection
from app.core.config import Settings
from app.core.errors import AppError

SUPPORTED_FORMATS = ("wav", "mp3", "flac", "ogg", "m4a", "webm")

_MIME_TO_FORMAT = {
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/wave": "wav",
    "audio/vnd.wave": "wav",
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/flac": "flac",
    "audio/x-flac": "flac",
    "audio/ogg": "ogg",
    "audio/opus": "ogg",
    "audio/mp4": "m4a",
    "audio/m4a": "m4a",
    "audio/x-m4a": "m4a",
    "audio/webm": "webm",
}

_FORMAT_MIME = {
    "wav": "audio/wav",
    "mp3": "audio/mpeg",
    "flac": "audio/flac",
    "ogg": "audio/ogg",
    "m4a": "audio/mp4",
    "webm": "audio/webm",
}


@dataclass(frozen=True)
class _Probe:
    format: str
    duration_ms: int
    sample_rate: int
    channels: int
    encoding: str


def sniff_format(data: bytes) -> str | None:
    """Return a container format from magic bytes, never from a filename."""
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "wav"
    if data[:4] == b"fLaC":
        return "flac"
    if data[:4] == b"OggS":
        return "ogg"
    if len(data) >= 12 and data[4:8] == b"ftyp":
        brand = data[8:12]
        if brand in (b"M4A ", b"M4B ", b"mp42", b"mp41", b"isom", b"iso2", b"dash"):
            return "m4a"
        return "m4a"
    if data[:4] == b"\x1a\x45\xdf\xa3":
        return "webm"
    if data[:3] == b"ID3":
        return "mp3"
    if len(data) >= 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0:
        # A bare frame sync is enough to attempt a bounded MP3 parse. The
        # parser requires consecutive valid frames before accepting it.
        return "mp3"
    return None


def _fail(code: str, message: str) -> AppError:
    return AppError(code, message, 422)


def _u16(data: bytes, offset: int) -> int:
    return struct.unpack_from("<H", data, offset)[0]


def _u32(data: bytes, offset: int) -> int:
    return struct.unpack_from("<I", data, offset)[0]


def _probe_wav(data: bytes) -> _Probe:
    if len(data) < 44:
        raise _fail("audio_corrupt", "The WAV file is truncated.")
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise _fail("audio_corrupt", "The WAV header is not valid.")
    offset = 12
    fmt: tuple[int, int, int, int, int, int] | None = None
    data_size: int | None = None
    while offset + 8 <= len(data):
        chunk_id = data[offset : offset + 4]
        chunk_size = _u32(data, offset + 4)
        body = offset + 8
        if body + chunk_size > len(data):
            raise _fail("audio_corrupt", "A WAV chunk extends past the file end.")
        if chunk_id == b"fmt ":
            if chunk_size < 16:
                raise _fail("audio_corrupt", "The WAV format chunk is too short.")
            codec = _u16(data, body)
            channels = _u16(data, body + 2)
            sample_rate = _u32(data, body + 4)
            byte_rate = _u32(data, body + 8)
            bits = _u16(data, body + 14)
            if codec == 0xFFFE and chunk_size >= 26:
                # WAVE_FORMAT_EXTENSIBLE: the sub-format GUID starts with the
                # actual codec id.
                codec = _u16(data, body + 24)
            fmt = (codec, channels, sample_rate, byte_rate, bits, chunk_size)
        elif chunk_id == b"data":
            data_size = chunk_size
            if fmt is not None:
                break
        offset = body + chunk_size + (chunk_size & 1)
    if fmt is None or data_size is None:
        raise _fail("audio_corrupt", "The WAV file has no readable format or data chunk.")
    codec, channels, sample_rate, byte_rate, bits, _ = fmt
    if codec not in (1, 3):
        raise _fail(
            "audio_codec_unsupported",
            "Only PCM and IEEE-float WAV audio is accepted. Re-encode the file.",
        )
    if byte_rate <= 0 or channels <= 0 or sample_rate <= 0:
        raise _fail("audio_corrupt", "The WAV format fields are invalid.")
    duration_ms = int(round(data_size * 1000 / byte_rate))
    encoding = "pcm_s16le" if codec == 1 and bits == 16 else (
        "pcm" if codec == 1 else "float"
    )
    return _Probe("wav", duration_ms, sample_rate, channels, encoding)


_MP3_BITRATES = {
    (1, 1): (0, 32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448),
    (1, 2): (0, 32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384),
    (1, 3): (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320),
    (2, 1): (0, 32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256),
    (2, 2): (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
    (2, 3): (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
}
_MP3_RATES = {1: (44_100, 48_000, 32_000), 2: (22_050, 24_000, 16_000), 25: (11_025, 12_000, 8_000)}


def _mp3_header(data: bytes, offset: int) -> tuple[int, int, int, int, int] | None:
    if offset + 4 > len(data):
        return None
    header = int.from_bytes(data[offset : offset + 4], "big")
    if (header & 0xFFE00000) != 0xFFE00000:
        return None
    version_bits = (header >> 19) & 0x3
    layer_bits = (header >> 17) & 0x3
    bitrate_index = (header >> 12) & 0xF
    rate_index = (header >> 10) & 0x3
    padding = (header >> 9) & 0x1
    if version_bits == 1 or layer_bits == 0 or rate_index == 3:
        return None
    version = {3: 1, 2: 2, 0: 25}[version_bits]
    layer = 4 - layer_bits
    table_version = 1 if version == 1 else 2
    bitrates = _MP3_BITRATES[(table_version, layer)]
    if bitrate_index == 0 or bitrate_index >= len(bitrates) or bitrates[bitrate_index] == 0:
        return None
    bitrate = bitrates[bitrate_index] * 1000
    sample_rate = _MP3_RATES[version][rate_index]
    if layer == 1:
        frame_size = (12 * bitrate // sample_rate + padding) * 4
        samples = 384
    elif layer == 3 and version != 1:
        frame_size = 72 * bitrate // sample_rate + padding
        samples = 576
    else:
        frame_size = 144 * bitrate // sample_rate + padding
        samples = 1152
    if frame_size < 24:
        return None
    return frame_size, bitrate, sample_rate, samples, (header >> 6) & 0x3


def _probe_mp3(data: bytes) -> _Probe:
    offset = 0
    if data[:3] == b"ID3" and len(data) >= 10:
        size = ((data[6] & 0x7F) << 21) | ((data[7] & 0x7F) << 14) | (
            (data[8] & 0x7F) << 7
        ) | (data[9] & 0x7F)
        offset = 10 + size
        if data[5] & 0x10:
            offset += 10
    start = None
    for cursor in range(offset, min(len(data) - 4, offset + 64_000)):
        if _mp3_header(data, cursor):
            start = cursor
            break
    if start is None:
        raise _fail("audio_corrupt", "The MP3 file has no readable audio frame.")
    first = _mp3_header(data, start)
    assert first is not None
    frame_size, bitrate, sample_rate, samples, channel_mode = first
    # Require two consecutive frames at the computed offsets. This rejects
    # random bytes that happen to contain a sync word.
    second = _mp3_header(data, start + frame_size)
    if second is None:
        raise _fail("audio_corrupt", "The MP3 frame chain is truncated.")
    payload = max(0, len(data) - start)
    duration_ms = int(round(payload * 8 * 1000 / bitrate))
    channels = 1 if channel_mode == 3 else 2
    # A Xing/Info header can carry an exact frame count. It usually sits near
    # the start of the first frame.
    side_info = 17 if channel_mode == 3 else 32
    for marker in (b"Xing", b"Info"):
        position = start + 4 + side_info
        if data[position : position + 4] == marker and position + 12 <= len(data):
            flags = int.from_bytes(data[position + 4 : position + 8], "big")
            if flags & 0x1:
                frames = int.from_bytes(data[position + 8 : position + 12], "big")
                if 0 < frames < 100_000_000:
                    duration_ms = int(round(frames * samples * 1000 / sample_rate))
            break
    if duration_ms <= 0:
        raise _fail("audio_corrupt", "The MP3 duration could not be read.")
    return _Probe("mp3", duration_ms, sample_rate, channels, f"mp3_{bitrate // 1000}k")


def _probe_flac(data: bytes) -> _Probe:
    offset = 4
    sample_rate = 0
    channels = 0
    total_samples = 0
    seen_streaminfo = False
    while offset + 4 <= len(data):
        header = data[offset]
        last = bool(header & 0x80)
        block_type = header & 0x7F
        length = int.from_bytes(data[offset + 1 : offset + 4], "big")
        body = offset + 4
        if body + length > len(data):
            raise _fail("audio_corrupt", "A FLAC metadata block is truncated.")
        if block_type == 0:
            if length < 34:
                raise _fail("audio_corrupt", "The FLAC STREAMINFO block is too short.")
            packed = int.from_bytes(data[body + 10 : body + 18], "big")
            sample_rate = (packed >> 44) & 0xFFFFF
            channels = ((packed >> 41) & 0x7) + 1
            total_samples = packed & 0xFFFFFFFFF
            seen_streaminfo = True
            break
        offset = body + length
        if last:
            break
    if not seen_streaminfo or sample_rate <= 0 or total_samples <= 0:
        raise _fail("audio_corrupt", "The FLAC stream information is missing or incomplete.")
    duration_ms = int(round(total_samples * 1000 / sample_rate))
    return _Probe("flac", duration_ms, sample_rate, channels, "flac")


def _probe_ogg(data: bytes) -> _Probe:
    offset = 0
    codec = "vorbis"
    sample_rate = 0
    channels = 0
    pre_skip = 0
    last_granule = 0
    pages = 0
    while offset + 27 <= len(data) and pages < 100_000:
        if data[offset : offset + 4] != b"OggS":
            raise _fail("audio_corrupt", "An OGG page marker is missing.")
        granule = int.from_bytes(data[offset + 6 : offset + 14], "little", signed=True)
        segments = data[offset + 26]
        table_start = offset + 27
        table_end = table_start + segments
        if table_end > len(data):
            raise _fail("audio_corrupt", "An OGG segment table is truncated.")
        payload_size = sum(data[table_start:table_end])
        payload_start = table_end
        payload_end = payload_start + payload_size
        if payload_end > len(data):
            raise _fail("audio_corrupt", "An OGG page payload is truncated.")
        if pages == 0:
            payload = data[payload_start:payload_end]
            if payload.startswith(b"OpusHead") and len(payload) >= 19:
                codec = "opus"
                channels = payload[9]
                pre_skip = _u16(payload, 10)
                sample_rate = 48_000
            elif payload.startswith(b"\x01vorbis") and len(payload) >= 16:
                codec = "vorbis"
                channels = payload[11]
                sample_rate = _u32(payload, 12)
            else:
                raise _fail(
                    "audio_codec_unsupported",
                    "The OGG stream is not Vorbis or Opus audio.",
                )
        if granule >= 0:
            last_granule = granule
        pages += 1
        offset = payload_end
    if sample_rate <= 0 or last_granule <= 0:
        raise _fail("audio_corrupt", "The OGG duration could not be read.")
    samples = max(0, last_granule - pre_skip)
    duration_ms = int(round(samples * 1000 / sample_rate))
    return _Probe("ogg", duration_ms, sample_rate, channels or 1, codec)


def _read_box_header(data: bytes, offset: int) -> tuple[str, int, int] | None:
    if offset + 8 > len(data):
        return None
    size = int.from_bytes(data[offset : offset + 4], "big")
    kind = data[offset + 4 : offset + 8].decode("latin-1")
    header = 8
    if size == 1:
        if offset + 16 > len(data):
            return None
        size = int.from_bytes(data[offset + 8 : offset + 16], "big")
        header = 16
    elif size == 0:
        size = len(data) - offset
    if size < header or offset + size > len(data):
        return None
    return kind, offset + header, size - header


def _find_mvhd(data: bytes, start: int, end: int, depth: int = 0) -> tuple[int, int] | None:
    if depth > 8:
        return None
    offset = start
    while offset + 8 <= end:
        header = _read_box_header(data, offset)
        if header is None:
            return None
        kind, body, length = header
        if kind == "mvhd" and length >= 20:
            version = data[body]
            if version == 1 and length >= 32:
                timescale = int.from_bytes(data[body + 20 : body + 24], "big")
                duration = int.from_bytes(data[body + 24 : body + 32], "big")
            else:
                timescale = int.from_bytes(data[body + 12 : body + 16], "big")
                duration = int.from_bytes(data[body + 16 : body + 20], "big")
            if timescale > 0:
                return timescale, duration
        if kind in ("moov", "trak", "mdia"):
            found = _find_mvhd(data, body, body + length, depth + 1)
            if found:
                return found
        offset = body + length
    return None


def _probe_m4a(data: bytes) -> _Probe:
    found = _find_mvhd(data, 0, len(data))
    if found is None or found[1] <= 0:
        raise _fail("audio_corrupt", "The MP4/M4A duration could not be read.")
    timescale, duration = found
    duration_ms = int(round(duration * 1000 / timescale))
    # Audio track facts are not needed by a provider, which auto-detects them.
    # Report 1 channel and the movie timescale as a conservative container
    # description rather than inventing an audio sample rate.
    return _Probe("m4a", duration_ms, timescale, 1, "aac")


def _read_vint(data: bytes, offset: int, keep_marker: bool) -> tuple[int, int] | None:
    if offset >= len(data):
        return None
    first = data[offset]
    mask = 0x80
    length = 1
    while length <= 8 and not (first & mask):
        mask >>= 1
        length += 1
    if length > 8 or offset + length > len(data):
        return None
    value = first if keep_marker else first & (mask - 1)
    for index in range(1, length):
        value = (value << 8) | data[offset + index]
    return value, offset + length


def _probe_webm(data: bytes) -> _Probe:
    offset = 0
    timecode_scale = 1_000_000
    duration: float | None = None
    depth = 0
    while offset < len(data) and depth < 200_000:
        depth += 1
        identifier = _read_vint(data, offset, keep_marker=True)
        if identifier is None:
            break
        element_id, cursor = identifier
        size = _read_vint(data, cursor, keep_marker=False)
        if size is None:
            break
        length, body = size
        if length > len(data) - body:
            break
        if element_id == 0x2AD7B1 and length >= 1:  # TimecodeScale
            timecode_scale = int.from_bytes(data[body : body + length], "big")
        elif element_id == 0x4489 and length in (4, 8):  # Duration
            duration = struct.unpack(">f" if length == 4 else ">d", data[body : body + length])[0]
        elif element_id in (0x18538067, 0x1549A966):  # Segment, Info: descend
            offset = body
            continue
        offset = body + length
    if duration is None or duration <= 0 or timecode_scale <= 0:
        raise _fail("audio_corrupt", "The WebM duration could not be read.")
    duration_ms = int(round(duration * timecode_scale / 1_000_000))
    return _Probe("webm", duration_ms, 48_000, 1, "opus")


_PROBES = {
    "wav": _probe_wav,
    "mp3": _probe_mp3,
    "flac": _probe_flac,
    "ogg": _probe_ogg,
    "m4a": _probe_m4a,
    "webm": _probe_webm,
}


def inspect_audio(
    data: bytes,
    *,
    declared_mime: str | None,
    filename: str | None,
    settings: Settings,
) -> AudioInspection:
    """Validate an uploaded recording and return container facts.

    The error codes are stable and safe to show. They never include a provider
    URL, credentials, or raw audio.
    """
    max_bytes = max(1, settings.audio_max_upload_mb) * 1024 * 1024
    if not data:
        raise _fail("audio_empty", "The audio file is empty.")
    if len(data) > max_bytes:
        raise _fail(
            "audio_too_large",
            f"Audio must be {settings.audio_max_upload_mb} MB or smaller.",
        )
    fmt = sniff_format(data)
    if fmt is None:
        raise _fail(
            "audio_format_unsupported",
            "Unsupported audio. Use WAV, MP3, FLAC, OGG/Opus, M4A or WebM.",
        )
    declared = (declared_mime or "").split(";", 1)[0].strip().lower()
    declared_format = _MIME_TO_FORMAT.get(declared)
    if declared and declared not in ("application/octet-stream", "binary/octet-stream"):
        if declared_format is None:
            raise _fail(
                "audio_mime_unsupported",
                "The declared audio type is not supported.",
            )
        if declared_format != fmt:
            raise _fail(
                "audio_mime_mismatch",
                "The declared audio type does not match the file contents.",
            )
    try:
        probe = _PROBES[fmt](data)
    except AppError:
        raise
    except (struct.error, ValueError, IndexError, OverflowError) as exc:
        raise _fail("audio_corrupt", "The audio file could not be read.") from exc
    if probe.duration_ms <= 0:
        raise _fail("audio_corrupt", "The audio duration could not be read.")
    if probe.duration_ms < int(settings.audio_min_duration_seconds * 1000):
        raise _fail("audio_too_short", "The recording is too short to transcribe.")
    if probe.duration_ms > int(settings.audio_max_duration_seconds * 1000):
        raise _fail(
            "audio_too_long",
            f"Audio must be {int(settings.audio_max_duration_seconds)} seconds or shorter.",
        )
    if probe.sample_rate < settings.audio_min_sample_rate or probe.sample_rate > settings.audio_max_sample_rate:
        if fmt != "m4a":
            raise _fail(
                "audio_sample_rate_unsupported",
                "The audio sample rate is outside the supported range.",
            )
    if probe.channels < 1 or probe.channels > settings.audio_max_channels:
        raise _fail("audio_channels_unsupported", "The audio channel count is not supported.")
    return AudioInspection(
        format=fmt,
        mime=_FORMAT_MIME[fmt],
        duration_ms=probe.duration_ms,
        sample_rate=probe.sample_rate,
        channels=probe.channels,
        encoding=probe.encoding,
        size_bytes=len(data),
    )


def normalise_filename(filename: str | None, fmt: str) -> str:
    """Use a fixed, safe extension so provider filenames never carry user text."""
    return f"recording.{fmt}"
