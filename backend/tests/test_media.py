from pathlib import Path

import pytest
from app.core.errors import UnsupportedMediaError
from app.services.media import cut_audio, extract_audio, probe, sniff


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
