"""Manim renderer: isolated subprocess, network guard, draft/final presets."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from bloggy.core.config import bloggy_home, ensure_home

QUALITY_PRESETS = {
    "draft": (854, 480, 15),
    "final": (1920, 1080, 30),
}

NETWORK_GUARD = '''import socket

_original_connect = socket.socket.connect


def _guarded_connect(self, address):
    if self.family in (socket.AF_INET, socket.AF_INET6):
        raise OSError("Network access is disabled while rendering")
    return _original_connect(self, address)


def _blocked(*args, **kwargs):
    raise OSError("Network access is disabled while rendering")


socket.socket.connect = _guarded_connect
socket.create_connection = _blocked
'''


class RenderError(RuntimeError):
    def __init__(self, message: str, *, log: str = "") -> None:
        super().__init__(message)
        self.log = log


class RenderCancelled(RenderError):
    pass


@dataclass
class RenderOutput:
    path: Path
    log: str = ""
    duration_s: float | None = None
    work_dir: Path | None = None


def render_env_dir() -> Path:
    return bloggy_home() / "render" / "env"


def render_work_dir() -> Path:
    return bloggy_home() / "render" / "work"


def _candidate_render_pythons() -> list[Path]:
    candidates: list[Path] = []
    override = os.environ.get("BLOGGY_RENDER_PYTHON")
    if override:
        candidates.append(Path(override).expanduser())
    try:
        from bloggy.core.config import load_config

        configured = load_config().render_python
        if configured:
            candidates.append(Path(configured).expanduser())
    except Exception:  # noqa: BLE001 - config is optional here
        pass
    candidates.extend(
        [
            render_env_dir() / "bin" / "python",
            render_env_dir() / "Scripts" / "python.exe",
            Path.home() / "tools" / "manim-venv" / "bin" / "python",
            Path.home() / "tools" / "manim-venv" / "Scripts" / "python.exe",
        ]
    )
    return candidates


def _can_import_manim(python: Path) -> bool:
    # Compare absolute paths, not resolved symlinks: uv venv pythons all point at
    # the same base interpreter, so resolve() would confuse separate environments.
    if python.absolute() == Path(sys.executable).absolute():
        try:
            import importlib.util

            return importlib.util.find_spec("manim") is not None
        except (ImportError, ValueError):
            return False
    try:
        result = subprocess.run(
            [str(python), "-c", "import manim"],
            capture_output=True,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def _path_exists(path: Path) -> bool:
    try:
        return path.exists()
    except OSError:
        return False


def _path_is_dir(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False


def render_env_python() -> Path | None:
    for candidate in _candidate_render_pythons():
        if _path_exists(candidate):
            return candidate
    return None


def resolve_render_python() -> Path | None:
    """The Python that runs Manim: configured/dedicated venv, an existing install, or this one."""
    for candidate in _candidate_render_pythons():
        if _path_exists(candidate) and _can_import_manim(candidate):
            return candidate
    if _can_import_manim(Path(sys.executable)):
        return Path(sys.executable)
    return None


def _latex_bin_dir() -> Path | None:
    tinytex = Path.home() / "tools" / "TinyTeX" / "bin" / "universal-darwin"
    return tinytex if _path_is_dir(tinytex) else None


def render_available() -> tuple[bool, str]:
    python = resolve_render_python()
    if python is None:
        return False, "missing (run `bloggy video-setup`)"
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        return False, "manim found, ffmpeg missing (brew install ffmpeg)"
    return True, f"ready ({python})"


def tex_available() -> bool:
    if shutil.which("pdflatex") or shutil.which("latex"):
        return True
    latex_dir = _latex_bin_dir()
    return bool(
        latex_dir
        and (_path_exists(latex_dir / "pdflatex") or _path_exists(latex_dir / "latex"))
    )


def ensure_render_env() -> Path:
    """Use an existing Manim environment when present, else create the isolated render venv."""
    existing = resolve_render_python()
    if existing is not None:
        return existing
    uv = shutil.which("uv")
    if uv is None:
        raise RenderError("`uv` is required to create the render environment.")
    ensure_home()
    env_dir = render_env_dir()
    env_dir.parent.mkdir(parents=True, exist_ok=True)
    if render_env_python() is None:
        result = subprocess.run(
            [uv, "venv", "--python", "3.13", str(env_dir)],
            capture_output=True,
            text=True,
            timeout=300,
        )
        if result.returncode != 0:
            raise RenderError(
                f"Could not create the render environment: {result.stderr.strip()[-500:]}"
            )
    python = render_env_python()
    if python is None:
        raise RenderError("Render environment was created but its Python was not found.")
    result = subprocess.run(
        [uv, "pip", "install", "--python", str(python), "manim>=0.19"],
        capture_output=True,
        text=True,
        timeout=1800,
    )
    if result.returncode != 0:
        raise RenderError(f"Could not install Manim: {result.stderr.strip()[-500:]}")
    return python


def quality_dimensions(quality: str, config_quality: str = "1080p30") -> tuple[int, int, int]:
    """Return (width, height, fps) for draft or final renders."""
    if quality == "draft":
        return QUALITY_PRESETS["draft"]
    digits = "".join(ch for ch in config_quality.split("p")[0] if ch.isdigit())
    height = int(digits) if digits else 1080
    fps = 30
    if "p" in config_quality and len(config_quality.split("p")) > 1:
        tail = "".join(ch for ch in config_quality.split("p")[1] if ch.isdigit())
        if tail:
            fps = int(tail)
    width = int(round(height * 16 / 9 / 2) * 2)
    return width, height, fps


def extract_thumbnail(video_path: Path, output_path: Path) -> bool:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        return False
    try:
        result = subprocess.run(
            [
                ffmpeg,
                "-y",
                "-ss",
                "1",
                "-i",
                str(video_path),
                "-frames:v",
                "1",
                str(output_path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0 and output_path.exists()


def probe_duration(video_path: Path) -> float | None:
    ffprobe = shutil.which("ffprobe")
    if ffprobe is None:
        return None
    try:
        result = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        return float(result.stdout.strip()) if result.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def build_synced_audio_track(
    clips: list[tuple[Path, float, float]],
    total_duration_s: float,
    output_path: Path,
) -> Path:
    """Assemble per-scene audio clips into one timeline-synced audio track using ffmpeg.

    Each tuple is ``(clip_path, start_s, slot_duration_s)``. Silence segments fill gaps
    (such as the title card) and scene tail pads so every clip lands at its exact video cue
    with zero cumulative drift and full voice volume.
    """
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise RenderError("ffmpeg is required to sync audio with video.")
    if not clips:
        raise RenderError("No audio clips provided to build synced audio track.")

    ordered = sorted(clips, key=lambda item: item[1])
    cmd = [ffmpeg, "-y"]
    filter_parts: list[str] = []
    concat_inputs: list[str] = []
    seg_idx = 0
    cursor = 0.0

    for input_idx, (clip_path, start_s, slot_duration_s) in enumerate(ordered):
        cmd.extend(["-i", str(clip_path)])
        gap = round(start_s - cursor, 3)
        if gap > 0.01:
            lbl = f"s{seg_idx}"
            filter_parts.append(
                f"anullsrc=r=44100:cl=stereo:d={gap:.3f},asetpts=PTS-STARTPTS[{lbl}]"
            )
            concat_inputs.append(f"[{lbl}]")
            seg_idx += 1
        slot = max(0.1, round(slot_duration_s, 3))
        lbl = f"s{seg_idx}"
        filter_parts.append(
            f"[{input_idx}:a]aresample=44100,"
            f"aformat=sample_rates=44100:channel_layouts=stereo,"
            f"apad,atrim=0:{slot:.3f},asetpts=PTS-STARTPTS[{lbl}]"
        )
        concat_inputs.append(f"[{lbl}]")
        seg_idx += 1
        cursor = start_s + slot

    tail = round(total_duration_s - cursor, 3)
    if tail > 0.01:
        lbl = f"s{seg_idx}"
        filter_parts.append(
            f"anullsrc=r=44100:cl=stereo:d={tail:.3f},asetpts=PTS-STARTPTS[{lbl}]"
        )
        concat_inputs.append(f"[{lbl}]")
        seg_idx += 1

    filter_parts.append(f"{''.join(concat_inputs)}concat=n={seg_idx}:v=0:a=1[aout]")
    cmd.extend(
        [
            "-filter_complex",
            ";".join(filter_parts),
            "-map",
            "[aout]",
            "-c:a",
            "libmp3lame",
            "-q:a",
            "2",
            str(output_path),
        ]
    )
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RenderError(f"Could not assemble synced audio track: {exc}") from exc
    if result.returncode != 0 or not output_path.exists():
        detail = (result.stderr or result.stdout or "").strip()[-500:]
        raise RenderError(f"ffmpeg failed building synced audio track: {detail}")
    return output_path


def mux_audio_into_video(video_path: Path, audio_path: Path, output_path: Path) -> Path:
    """Mux a synced audio track into a rendered MP4 without re-encoding video."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise RenderError("ffmpeg is required to attach audio to video.")
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(video_path),
        "-i",
        str(audio_path),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-shortest",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RenderError(f"Could not mux audio into video: {exc}") from exc
    if result.returncode != 0 or not output_path.exists():
        detail = (result.stderr or result.stdout or "").strip()[-500:]
        raise RenderError(f"ffmpeg failed muxing audio into video: {detail}")
    return output_path


class ManimRenderer:
    name = "manim"

    def render(
        self,
        *,
        source: str,
        quality: str,
        timeout: float,
        cancel: Callable[[], bool],
        on_progress: Callable[[int], None] | None = None,
        config_quality: str = "1080p30",
        still: bool = False,
    ) -> RenderOutput:
        """Render the scene to an MP4, or with ``still`` save only its last frame as a PNG."""
        python = resolve_render_python()
        if python is None:
            raise RenderError(
                "Manim is not installed. Run `bloggy video-setup` to create the render environment."
            )
        width, height, fps = quality_dimensions(quality, config_quality)
        render_work_dir().mkdir(parents=True, exist_ok=True)
        work_dir = Path(tempfile.mkdtemp(prefix=f"render-{quality}-", dir=render_work_dir()))
        guard_dir = work_dir / "guard"
        media_dir = work_dir / "media"
        tmp_dir = work_dir / "tmp"
        for directory in (guard_dir, media_dir, tmp_dir):
            directory.mkdir(parents=True, exist_ok=True)
        scene_path = work_dir / "scene.py"
        scene_path.write_text(source, encoding="utf-8")
        (guard_dir / "sitecustomize.py").write_text(NETWORK_GUARD, encoding="utf-8")

        path = os.environ.get("PATH", "")
        latex_dir = _latex_bin_dir()
        if latex_dir is not None and (latex_dir / "pdflatex").exists():
            path = f"{latex_dir}{os.pathsep}{path}"
        env = {
            "PATH": path,
            "HOME": str(work_dir),
            "TMPDIR": str(tmp_dir),
            "PYTHONPATH": str(guard_dir),
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "MPLCONFIGDIR": str(tmp_dir / "mpl"),
            "XDG_CACHE_HOME": str(tmp_dir / "cache"),
        }
        for name in ("FONTCONFIG_PATH", "TEXMFVAR", "SYSTEMROOT"):
            if name in os.environ:
                env[name] = os.environ[name]

        cmd = [
            str(python),
            "-m",
            "manim",
            "render",
            "--disable_caching",
            "--media_dir",
            str(media_dir),
            "--fps",
            str(fps),
            "-r",
            f"{width},{height}",
            "-o",
            "bloggy_explainer",
            *(["-s"] if still else []),
            str(scene_path),
        ]
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(work_dir),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
        except OSError as exc:
            raise RenderError(f"Could not start Manim: {exc}") from exc

        lines: list[str] = []

        def _read() -> None:
            assert proc.stdout is not None
            for line in proc.stdout:
                lines.append(line.rstrip("\n"))

        reader = threading.Thread(target=_read, daemon=True)
        reader.start()
        if on_progress:
            on_progress(5)
        started = time.monotonic()
        cancelled = False
        timed_out = False
        while proc.poll() is None:
            if cancel():
                cancelled = True
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                break
            if time.monotonic() - started > timeout:
                timed_out = True
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                break
            time.sleep(0.2)
        proc.wait()
        reader.join(timeout=2)
        log = "\n".join(lines)
        if cancelled:
            raise RenderCancelled("Render cancelled.", log=log)
        if timed_out:
            raise RenderError(f"Manim render timed out after {timeout:.0f}s.", log=log)
        if proc.returncode != 0:
            tail = log.strip().splitlines()[-1] if log.strip() else "no output"
            raise RenderError(f"Manim exited with code {proc.returncode}: {tail}", log=log)
        if still:
            pngs = sorted(media_dir.rglob("*.png"), key=lambda item: item.stat().st_mtime)
            if not pngs:
                raise RenderError("Manim finished but produced no image.", log=log)
            if on_progress:
                on_progress(100)
            return RenderOutput(path=pngs[-1], log=log, work_dir=work_dir)
        mp4s = sorted(media_dir.rglob("*.mp4"), key=lambda item: item.stat().st_mtime)
        if not mp4s:
            raise RenderError("Manim finished but produced no video file.", log=log)
        if on_progress:
            on_progress(100)
        return RenderOutput(path=mp4s[-1], log=log, work_dir=work_dir)
