"""Render synthetic evaluation clips: espeak-ng speech + burned-in subtitles.

Each line is synthesised separately, then the audio is concatenated with short gaps and a
video is rendered with each line drawn as a subtitle while it is spoken, plus a static
watermark in the subtitle band (the tracker must ignore it).
"""

import json
import shutil
import subprocess
import wave
from dataclasses import asdict, dataclass
from pathlib import Path

GAP_MS = 400
SAMPLE_RATE = 16000
FONT_CANDIDATES = (
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
)


@dataclass(frozen=True)
class Cue:
    start_ms: int
    end_ms: int
    text: str


@dataclass(frozen=True)
class Clip:
    id: str
    path: Path
    cues: list[Cue]
    subtitles: bool

    @property
    def reference(self) -> str:
        return "".join(c.text for c in self.cues)


def _require(binary: str) -> str:
    path = shutil.which(binary)
    if not path:
        raise RuntimeError(f"{binary} is required to render evaluation clips")
    return path


def find_font() -> str:
    for f in FONT_CANDIDATES:
        if Path(f).exists():
            return f
    out = subprocess.run(  # noqa: S603
        [_require("fc-match"), "-f", "%{file}", ":lang=zh-cn"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    if not out:
        raise RuntimeError("No CJK font found; install fonts-noto-cjk")
    return out


def _speak(text: str, out: Path, voice: str, speed: int) -> int:
    subprocess.run(  # noqa: S603
        [_require("espeak-ng"), "-v", voice, "-s", str(speed), "-w", str(out), text],
        check=True,
        capture_output=True,
    )
    # Resample to 16 kHz mono so concatenation is a plain PCM append.
    resampled = out.with_suffix(".16k.wav")
    subprocess.run(  # noqa: S603
        [
            _require("ffmpeg"),
            "-v",
            "error",
            "-y",
            "-i",
            str(out),
            "-ar",
            str(SAMPLE_RATE),
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(resampled),
        ],
        check=True,
    )
    resampled.replace(out)
    with wave.open(str(out)) as w:
        return int(w.getnframes() * 1000 / w.getframerate())


def _concat(parts: list[Path], out: Path) -> None:
    silence = b"\x00\x00" * (SAMPLE_RATE * GAP_MS // 1000)
    with wave.open(str(out), "wb") as dst:
        dst.setnchannels(1)
        dst.setsampwidth(2)
        dst.setframerate(SAMPLE_RATE)
        dst.writeframes(silence)
        for p in parts:
            with wave.open(str(p)) as src:
                dst.writeframes(src.readframes(src.getnframes()))
            dst.writeframes(silence)


def _escape(path: Path) -> str:
    return str(path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def render_clip(
    clip_id: str,
    lines: list[str],
    out_dir: Path,
    *,
    subtitles: bool = True,
    voice: str = "cmn-latn-pinyin",
    speed: int = 140,
    background: str = "mandelbrot=s=540x960:r=10",
) -> Clip:
    work = out_dir / clip_id
    work.mkdir(parents=True, exist_ok=True)
    parts: list[Path] = []
    cues: list[Cue] = []
    t = GAP_MS
    for i, line in enumerate(lines):
        part = work / f"line{i}.wav"
        dur = _speak(line, part, voice, speed)
        parts.append(part)
        cues.append(Cue(t, t + dur, line))
        t += dur + GAP_MS
    audio = work / "audio.wav"
    _concat(parts, audio)
    total_s = t / 1000

    out = out_dir / f"{clip_id}.mp4"
    font = _escape(Path(find_font()))
    filters = [
        # Static watermark inside the subtitle band, as on re-uploaded short videos.
        f"drawtext=fontfile='{font}':text='@clipzh':fontsize=26:fontcolor=white@0.8:"
        "x=w-tw-24:y=h-60"
    ]
    if subtitles:
        for i, cue in enumerate(cues):
            txt = work / f"sub{i}.txt"
            txt.write_text(cue.text, encoding="utf-8")
            filters.append(
                f"drawtext=fontfile='{font}':textfile='{_escape(txt)}':"
                f"fontsize={min(46, 500 // max(1, len(cue.text)))}:"
                "fontcolor=white:borderw=3:bordercolor=black:x=(w-tw)/2:y=h*0.80:"
                f"enable='between(t,{cue.start_ms / 1000:.3f},{cue.end_ms / 1000:.3f})'"
            )
    subprocess.run(  # noqa: S603
        [
            _require("ffmpeg"),
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"{background},trim=duration={total_s:.3f}",
            "-i",
            str(audio),
            "-vf",
            ",".join(filters),
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(out),
        ],
        check=True,
    )
    return Clip(clip_id, out, cues, subtitles)


def render_all(spec: Path, out_dir: Path) -> list[Clip]:
    data = json.loads(spec.read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
    clips = [
        render_clip(c["id"], c["lines"], out_dir, subtitles=c.get("subtitles", True))
        for c in data["clips"]
    ]
    manifest = [
        {
            "id": c.id,
            "path": str(c.path),
            "subtitles": c.subtitles,
            "cues": [asdict(q) for q in c.cues],
        }
        for c in clips
    ]
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return clips
