from pathlib import Path

import pytest
from app.core.errors import UnsupportedMediaError
from app.services.media import cut_audio, extract_audio, probe, sniff, split_in_half

from tests.conftest import ffmpeg


@pytest.mark.parametrize(
    ("name", "ext"),
    [("tone.wav", "wav"), ("tone.mp3", "mp3"), ("tone.m4a", "m4a"), ("clip.mp4", "mp4")],
)
def test_sniff_accepts_by_content(media_dir: Path, tmp_path: Path, name: str, ext: str) -> None:
    # Rename to a misleading extension: detection must use content, not the name.
    p = tmp_path / "upload.txt"
    p.write_bytes((media_dir / name).read_bytes())
    assert sniff(p)[1] == ext


def test_sniff_rejects_text_renamed_as_mp4(media_dir: Path, tmp_path: Path) -> None:
    p = tmp_path / "fake.mp4"
    p.write_bytes((media_dir / "notes.txt").read_bytes())
    with pytest.raises(UnsupportedMediaError):
        sniff(p)


async def test_probe_video_and_audio(media_dir: Path) -> None:
    info = await probe(media_dir / "clip.mp4")
    assert info.has_video and info.has_audio
    assert 2.5 < info.duration_s < 3.5
    audio = await probe(media_dir / "tone.mp3")
    assert not audio.has_video


async def test_extract_and_cut(media_dir: Path, tmp_path: Path) -> None:
    wav, m4a = tmp_path / "a.wav", tmp_path / "a.m4a"
    await extract_audio(media_dir / "clip.mp4", wav, m4a)
    info = await probe(wav)
    assert info.has_audio and not info.has_video
    out = tmp_path / "snip.mp3"
    await cut_audio(m4a, out, 0.5, 1.5)
    snip = await probe(out)
    assert 0.8 < snip.duration_s < 1.3


VIDEO = ["-f", "lavfi", "-i", "testsrc=s=320x240:r=25:d=10"]
TONE = ["-f", "lavfi", "-i", "sine=frequency=440:duration=10"]
H264 = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"]
VP8 = ["-c:v", "libvpx", "-deadline", "realtime", "-c:a", "libopus"]


@pytest.mark.parametrize(
    ("name", "args", "first_s", "out_ext"),
    [
        # Cut at the keyframe nearest to the middle: every 1 s, then only at 0 s and 4 s.
        ("a.mp4", [*VIDEO, *TONE, *H264, "-g", "25"], 5, "mp4"),
        ("a.mov", [*VIDEO, *TONE, *H264, "-g", "100", "-keyint_min", "100"], 4, "mov"),
        ("a.webm", [*VIDEO, *TONE, *VP8, "-g", "25"], 5, "webm"),
        ("a.mkv", [*VIDEO, *TONE, *H264, "-g", "25"], 5, "webm"),
        # No keyframe near the middle: re-encoded and cut exactly in half.
        ("b.webm", [*VIDEO, *TONE, *VP8, "-g", "999"], 5, "mp4"),
        ("a.mp3", [*TONE, "-c:a", "libmp3lame"], 5, "mp3"),
        ("a.m4a", [*TONE, "-c:a", "aac"], 5, "m4a"),
        ("a.wav", TONE, 5, "wav"),
    ],
)
async def test_split_in_half(
    tmp_path: Path, name: str, args: list[str], first_s: float, out_ext: str
) -> None:
    src = tmp_path / name
    ffmpeg(*args, "-sc_threshold", "0", str(src))
    info = await probe(src)
    mime, ext = sniff(src)
    first, second = await split_in_half(src, tmp_path, mime, ext, info)
    a, b = await probe(first), await probe(second)
    assert first.suffix == second.suffix == f".{out_ext}"
    assert sniff(first)[1] == sniff(second)[1] == out_ext
    assert a.has_video == b.has_video == info.has_video
    assert a.has_audio and b.has_audio
    # Nothing is lost or repeated.
    assert a.duration_s == pytest.approx(first_s, abs=0.15)
    assert a.duration_s + b.duration_s == pytest.approx(info.duration_s, abs=0.15)
