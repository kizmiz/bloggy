"""Ephemeral daemon with fake agents for live CLI and E2E tests.

Usage: python tests/fake_daemon.py <port>
Requires BLOGGY_HOME to point at a temporary home.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

# A test daemon must never read, overwrite or delete the developer's real keychain entries.
os.environ["PYTHON_KEYRING_BACKEND"] = "keyring.backends.fail.Keyring"

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT / "tests", ROOT / "src"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import uvicorn  # noqa: E402
from fakes import (  # noqa: E402
    FakeSearch,
    fake_drafter_factory,
    fake_refiner_factory,
    fake_researcher_factory,
    fake_seo_factory,
)

from bloggy.agents.schemas import (  # noqa: E402
    EditProposalBatch,
    EditProposalItem,
    FragmentOperation,  # noqa: E402
    NarrationScript,
)
from bloggy.api.app import create_app  # noqa: E402
from bloggy.core.assets import LocalAssetStore  # noqa: E402
from bloggy.core.config import (  # noqa: E402
    Config,
    Defaults,
    Runtime,
    ensure_home,
    load_config,
    save_config,
    write_runtime,
)
from bloggy.providers.images import ImageResult  # noqa: E402
from bloggy.providers.tts import TTSResult, Voice, capabilities_for  # noqa: E402
from bloggy.services.audio import AudioService  # noqa: E402
from bloggy.services.figures import FigureService  # noqa: E402
from bloggy.services.performance import PerformanceService  # noqa: E402
from bloggy.services.research import ResearchService  # noqa: E402
from bloggy.services.telegram import TelegramService  # noqa: E402
from bloggy.services.video import VideoService  # noqa: E402
from bloggy.video.renderer import RenderCancelled, RenderOutput  # noqa: E402


def _once_refiner(operations):
    """A fake refiner that proposes each addition only until it is already active."""
    inner = fake_refiner_factory(operations)

    def refiner(*, feedback, fragments, profile, config, **kwargs):
        active = {fragment.get("text") for fragment in fragments}
        fresh = [op for op in operations if op.op != "add" or op.text not in active]
        if not fresh:
            return inner(feedback=feedback, fragments=fragments, profile=profile, config=config)[
                0
            ].model_copy(update={"operations": []}), {
                "input_tokens": 60,
                "output_tokens": 30,
                "total_tokens": 90,
                "cost_usd": 0.0005,
            }
        return inner(feedback=feedback, fragments=fragments, profile=profile, config=config)

    return refiner


class FakeTTS:
    name = "elevenlabs"
    capabilities = capabilities_for("elevenlabs")

    def synthesize(self, script: str, voice: str, fmt: str = "mp3") -> TTSResult:
        return TTSResult(audio=b"fake audio", chars=len(script), cost_usd=0.001, format=fmt)

    def list_voices(self):
        # Same voices the browser-side route mock serves, so a render can pair with "ben".
        return [Voice(id="ada", name="Ada"), Voice(id="ben", name="Ben")]


def _tiny_png() -> bytes:
    """A real 1x1 PNG, so the browser renders figures in the e2e flows."""
    import struct
    import zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    pixels = zlib.compress(b"\x00\x2b\x4c\x8c")
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", pixels)
        + chunk(b"IEND", b"")
    )


class FakeImageClient:
    def generate(self, prompt: str, *, model: str, aspect_ratio: str = "16:9", **kwargs):
        return ImageResult(data=_tiny_png(), media_type="image/png", cost_usd=0.04, model=model)


class FakeStillRenderer:
    def render(self, *, source, quality, timeout, cancel, config_quality, still, **kwargs):
        work = Path(tempfile.mkdtemp())
        path = work / "figure.png"
        path.write_bytes(_tiny_png())
        return RenderOutput(path=path, log="ok", work_dir=work)


class FakeTelegramTransport:
    def send_message(self, chat_id: str, text: str, reply_markup=None):
        return {"ok": True}

    def answer_callback(self, callback_id: str, text: str = ""):
        return {"ok": True}


class FakeWordPress:
    def publish(self, title: str, content: str, status: str = "draft", **kwargs) -> dict:
        return {"id": 7, "link": "https://site.example/post-7", "status": status}

    def fetch_metrics(self, post_id: int) -> dict:
        return {"views": 50, "clicks": 5, "impressions": 500}


class FakeRenderer:
    def render(
        self,
        *,
        source: str,
        quality: str,
        timeout: float,
        cancel,
        on_progress=None,
        config_quality: str = "1080p30",
    ) -> RenderOutput:
        if cancel():
            raise RenderCancelled("Render cancelled.", log="cancelled")
        if on_progress:
            on_progress(100)
        work = Path(tempfile.mkdtemp())
        path = work / f"{quality}.mp4"
        path.write_bytes(b"fake mp4 " + quality.encode())
        return RenderOutput(path=path, log=f"{quality} ok", work_dir=work)


def drafter_with_json_ld():
    """A drafter that embeds FAQ schema, as the real model did, so the UI is tested with it."""
    inner = fake_drafter_factory(figures=True)

    def drafter(**kwargs):
        draft, usage = inner(**kwargs)
        draft.markdown += (
            '\n\n<script type="application/ld+json">\n'
            '{"@context":"https://schema.org","@type":"FAQPage","mainEntity":[]}\n'
            "</script>"
        )
        return draft, usage

    return drafter


def main() -> int:
    port = int(sys.argv[1])
    ensure_home()
    config = load_config()
    config.port = port
    config.host = "127.0.0.1"
    save_config(config)
    app = create_app()
    fake_config = Config(
        provider="anthropic",
        model="test-model",
        decision_model="",
        defaults=Defaults(auto_refine=False, video_timeout_s=30),
        voice_consent=True,
    )
    app.state.research_service = ResearchService(
        config=fake_config,
        search_factory=lambda cfg: FakeSearch(),
        researcher=fake_researcher_factory(),
        drafter=drafter_with_json_ld(),
        seo=fake_seo_factory(),
        refiner=_once_refiner(
            [
                FragmentOperation(
                    op="add",
                    scope_type="global",
                    agent_role="drafter",
                    text="Open with a direct answer.",
                    rationale="Test feedback.",
                )
            ]
        ),
        assets=LocalAssetStore(),
    )
    def fake_audio_builder(clips, total_s, out: Path) -> Path:
        out.write_bytes(b"synced-voiceover")
        return out

    def fake_audio_muxer(video_path: Path, audio_path: Path, out: Path) -> Path:
        out.write_bytes(video_path.read_bytes() + b"+audio")
        return out

    video_service = VideoService(
        config=fake_config,
        renderer=FakeRenderer(),
        assets=LocalAssetStore(),
        # Voice-over renders run on the fake provider and fake ffmpeg, like the audio service.
        tts_factory=lambda name, cfg: FakeTTS(),
        audio_builder=fake_audio_builder,
        audio_muxer=fake_audio_muxer,
    )
    app.state.video_service = video_service
    audio_service = AudioService(
        config=fake_config,
        narrator=lambda **kwargs: (
            NarrationScript(script="Spoken narration for the article."),
            {"input_tokens": 10, "output_tokens": 10, "total_tokens": 20, "cost_usd": 0.0005},
        ),
        provider_factory=lambda name, cfg: FakeTTS(),
        assets=LocalAssetStore(),
    )
    app.state.audio_service = audio_service
    figure_service = FigureService(
        config=fake_config,
        assets=LocalAssetStore(),
        image_client_factory=FakeImageClient,
        renderer=FakeStillRenderer(),
    )
    app.state.figure_service = figure_service
    app.state.research_service.on_article_ready = figure_service.on_article_ready
    app.state.performance_service = PerformanceService(
        config=fake_config,
        managing_editor=lambda **kwargs: (
            EditProposalBatch(
                summary="Tighten the lede.",
                proposals=[
                    EditProposalItem(
                        headline="Sharpen the lede",
                        rationale="Answer the query sooner.",
                        evidence="CTR below cohort",
                        proposed_markdown="## Sharper lede\n\nAnswer first.",
                    )
                ],
            ),
            {"input_tokens": 10, "output_tokens": 10, "total_tokens": 20, "cost_usd": 0.0005},
        ),
        wordpress_factory=lambda cfg: FakeWordPress(),
    )
    app.state.telegram_service = TelegramService(
        config=fake_config,
        research=app.state.research_service,
        video=video_service,
        audio=audio_service,
        transport=FakeTelegramTransport(),
    )
    write_runtime(Runtime(host="127.0.0.1", port=port, pid=os.getpid()))
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
