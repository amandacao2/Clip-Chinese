"""Media inspection and manipulation via ffprobe/ffmpeg."""

import asyncio
import json
import shutil
from dataclasses import dataclass
from pathlib import Path

import filetype

from app.core.errors import UnsupportedMediaError

# MIME types accepted after sniffing the file's magic bytes.
ALLOWED_MIME: dict[str, str] = {
    "video/mp4": "mp4",
    "video/quicktime": "mov",
    "video/webm": "webm",
    "video/x-matroska": "webm",  # webm is a matroska subset; ffprobe confirms below
    "audio/mpeg": "mp3",
    "audio/mp4": "m4a",
    "audio/x-m4a": "m4a",
    "audio/m4a": "m4a",
    "audio/x-wav": "wav",
    "audio/wav": "wav",
}
MP4_FAMILY = {"mp4", "mov", "m4a"}
ALLOWED_FORMATS = {"mov,mp4,m4a,3gp,3g2,mj2", "matroska,webm", "mp3", "wav"}


class MediaError(Exception):
    """Permanent media problem (corrupt, unsupported); not worth retrying."""


@dataclass(frozen=True)
class ProbeResult:
    format_name: str
    duration_s: float
    has_video: bool
    has_audio: bool


def sniff(path: Path) -> tuple[str, str]:
    """Return (mime, extension) from magic bytes; raise 415 when not allowed."""
    kind = filetype.guess(str(path))
    if kind is None or kind.mime not in ALLOWED_MIME:
        found = kind.mime if kind else "unknown"
        raise UnsupportedMediaError(
            f"Unsupported file content ({found}). Upload mp4, mov, webm, mp3, m4a or wav."
        )
    return kind.mime, ALLOWED_MIME[kind.mime]


def _bin(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise RuntimeError(f"{name} not found on PATH")
    return found


async def _run(*args: str, limit_s: float = 600) -> bytes:
    proc = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=limit_s)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise MediaError(f"{Path(args[0]).name} timed out") from None
    if proc.returncode != 0:
        tail = err.decode(errors="replace").strip().splitlines()[-3:]
        raise MediaError(f"{Path(args[0]).name} failed: {' | '.join(tail)}")
    return out


async def probe(path: Path) -> ProbeResult:
    out = await _run(
        _bin("ffprobe"),
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
        limit_s=60,
    )
    data = json.loads(out)
    streams = data.get("streams", [])
    fmt = data.get("format", {})
    has_video = any(
        s.get("codec_type") == "video" and s.get("disposition", {}).get("attached_pic", 0) == 0
        for s in streams
    )
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    try:
        duration = float(fmt.get("duration") or 0.0)
    except ValueError:
        duration = 0.0
    return ProbeResult(str(fmt.get("format_name", "")), duration, has_video, has_audio)


async def extract_audio(src: Path, wav_out: Path, m4a_out: Path) -> None:
    """16 kHz mono PCM for ASR plus a compact AAC copy for playback and snippets."""
    await _run(
        _bin("ffmpeg"),
        "-nostdin",
        "-y",
        "-v",
        "error",
        "-i",
        str(src),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(wav_out),
        "-vn",
        "-ac",
        "1",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-movflags",
        "+faststart",
        str(m4a_out),
    )


async def _keyframes(path: Path) -> list[float]:
    """Times (from the start of the file) at which the video can be cut without re-encoding."""
    out = await _run(
        _bin("ffprobe"),
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "format=start_time:packet=pts_time,flags",
        "-print_format",
        "json",
        str(path),
        limit_s=120,
    )
    data = json.loads(out)
    start = float(data.get("format", {}).get("start_time") or 0.0)
    return [
        float(p["pts_time"]) - start
        for p in data.get("packets", [])
        if "K" in p.get("flags", "") and "pts_time" in p
    ]


async def split_in_half(
    src: Path, out_dir: Path, mime: str, ext: str, info: ProbeResult
) -> list[Path]:
    """Split a file into two files that follow each other exactly.

    The streams are copied, which takes seconds and keeps the quality. Video can only be cut
    at a keyframe, so the one nearest to the middle is used. A video without one in its middle
    half is re-encoded instead.
    """
    cut = info.duration_s / 2
    maps = ["-map", "0:a:0"]
    codec = ["-c", "copy"]
    # The muxer has to accept the original codecs: Matroska takes more of them than WebM.
    fmt = "matroska" if mime == "video/x-matroska" else {"m4a": "ipod"}.get(ext, ext)
    if info.has_video:
        maps = ["-map", "0:v:0", *maps]
        middle = [
            t for t in await _keyframes(src) if 0.25 <= t / max(info.duration_s, 0.001) <= 0.75
        ]
        if middle:
            cut = min(middle, key=lambda t: abs(t - cut))
        else:
            ext = fmt = "mp4"
            codec = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "26"]
            codec += ["-pix_fmt", "yuv420p", "-vf", "scale='min(1280,iw)':-2"]
            codec += ["-force_key_frames", f"{cut:.3f}", "-c:a", "aac"]
    options = ["-segment_format_options", "movflags=+faststart"] if ext in MP4_FAMILY else []
    # Aim a little before the keyframe: aiming even 1 ms late would cut at the next one.
    await _run(
        _bin("ffmpeg"),
        "-nostdin",
        "-y",
        "-v",
        "error",
        "-i",
        str(src),
        *maps,
        *codec,
        "-f",
        "segment",
        "-segment_format",
        fmt,
        *options,
        "-segment_times",
        f"{max(cut - 0.05, 0.001):.3f}",
        "-reset_timestamps",
        "1",
        str(out_dir / f"part%d.{ext}"),
        limit_s=280,
    )
    parts = sorted(out_dir.glob(f"part*.{ext}"))
    if len(parts) != 2:
        raise MediaError(f"splitting made {len(parts)} parts instead of 2")
    return parts


async def cut_audio(src: Path, out: Path, start_s: float, end_s: float) -> None:
    """Cut [start, end] into a small mp3 (Anki-friendly) with short fades."""
    dur = max(end_s - start_s, 0.2)
    fade = min(0.05, dur / 4)
    await _run(
        _bin("ffmpeg"),
        "-nostdin",
        "-y",
        "-v",
        "error",
        "-ss",
        f"{max(start_s, 0):.3f}",
        "-t",
        f"{dur:.3f}",
        "-i",
        str(src),
        "-vn",
        "-ac",
        "1",
        "-af",
        f"afade=t=in:d={fade:.3f},afade=t=out:st={max(dur - fade, 0):.3f}:d={fade:.3f}",
        "-c:a",
        "libmp3lame",
        "-q:a",
        "4",
        str(out),
        limit_s=60,
    )


async def extract_frames(
    src: Path, out_dir: Path, fps: float, crop_bottom: float, max_width: int = 720
) -> list[Path]:
    """Sample frames at `fps`, keeping only the bottom `crop_bottom` fraction (subtitle band).

    Frames wider than `max_width` are scaled down: OCR time grows with the pixel count.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    vf = f"fps={fps},crop=iw:ih*{crop_bottom}:0:ih*{1 - crop_bottom},scale='min({max_width},iw)':-2"
    await _run(
        _bin("ffmpeg"),
        "-nostdin",
        "-y",
        "-v",
        "error",
        "-i",
        str(src),
        "-vf",
        vf,
        "-q:v",
        "3",
        str(out_dir / "f_%06d.jpg"),
    )
    return sorted(out_dir.glob("f_*.jpg"))
