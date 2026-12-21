from __future__ import annotations

import json
import time
from pathlib import Path

import httpx
import pytest
from fakes import (
    FakeSearch,
    fake_drafter_factory,
    fake_refiner_factory,
    fake_researcher_factory,
    fake_seo_factory,
)

from bloggy.agents.schemas import (
    EditProposalBatch,
    EditProposalItem,
    FragmentOperation,
    NarrationScript,
    RefinementProposal,
)
from bloggy.core.assets import LocalAssetStore
from bloggy.core.config import Config, Defaults
from bloggy.core.db import session_scope
from bloggy.core.repositories import AudioRepository, RunRepository
from bloggy.providers.tts import (
    ElevenLabsProvider,
    FishAudioProvider,
    TTSResult,
    Voice,
    capabilities_for,
)
from bloggy.providers.wordpress import WordPressClient, WordPressError
from bloggy.services.audio import AudioService
from bloggy.services.performance import PerformanceService
from bloggy.services.prompts import PromptStore
from bloggy.services.research import InvalidState, NotFound, ResearchService
from bloggy.services.telegram import TelegramService
from bloggy.services.training import build_dataset
from bloggy.services.video import VideoService
from bloggy.video.renderer import RenderOutput


def _config(**overrides) -> Config:
    defaults = Defaults(auto_refine=False, video_timeout_s=30)
    for key, value in overrides.items():
        setattr(defaults, key, value)
    return Config(
        provider="anthropic",
        model="test-model",
        decision_model="",
        defaults=defaults,
        voice_consent=True,
    )


def _research(db: str, **kwargs) -> ResearchService:
    return ResearchService(
        config=_config(),
        search_factory=lambda config: FakeSearch(),
        researcher=fake_researcher_factory(),
        drafter=fake_drafter_factory(),
        seo=fake_seo_factory(),
        refiner=fake_refiner_factory(),
        assets=kwargs.pop("assets", None) or LocalAssetStore(),
        **kwargs,
    )


def _drafted_run(db: str, research: ResearchService | None = None) -> int:
    service = research or _research(db)
    run = service.create_run("prompt caching", direct_draft=True)
    service.execute(run["id"])
    return run["id"]


class FakeTTS:
    name = "elevenlabs"
    capabilities = capabilities_for("elevenlabs")

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[tuple[str, str, str]] = []

    def synthesize(self, script: str, voice: str, fmt: str = "mp3") -> TTSResult:
        self.calls.append((script, voice, fmt))
        if self.error:
            raise self.error
        return TTSResult(
            audio=b"ID3fake-audio",
            chars=len(script),
            cost_usd=round(len(script) * 0.00015, 6),
            format=fmt,
            duration_s=12.0,
        )

    def list_voices(self):
        return []


def _fake_narrator(**kwargs):
    return (
        NarrationScript(script="Hello and welcome. This is the spoken version."),
        {"input_tokens": 50, "output_tokens": 20, "total_tokens": 70, "cost_usd": 0.001},
    )


def _wait_audio(service: AudioService, run_id: int, status: str, timeout: float = 5.0) -> dict:
    deadline = time.time() + timeout
    track = None
    while time.time() < deadline:
        track = service.get_audio(run_id)["audio"]
        if track and track["status"] == status:
            return track
        time.sleep(0.02)
    raise AssertionError(f"audio did not reach {status}: {track}")


def test_elevenlabs_provider_synthesizes_and_lists_voices() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["xi-api-key"] == "test-key"
        if request.url.path.startswith("/v1/voices"):
            return httpx.Response(200, json={"voices": [{"voice_id": "v1", "name": "Editor"}]})
        body = json.loads(request.content)
        assert body["text"] == "hello"
        return httpx.Response(200, content=b"mp3-bytes")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = ElevenLabsProvider("test-key", client=client)
    result = provider.synthesize("hello", "v1")
    assert result.audio == b"mp3-bytes"
    assert result.chars == 5
    assert result.cost_usd == round(5 * provider.capabilities.per_char_cost, 6)
    assert provider.list_voices()[0].id == "v1"


def test_fish_provider_synthesizes() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer fish-key"
        body = json.loads(request.content)
        assert body["reference_id"] == "ref1"
        return httpx.Response(200, content=b"fish-mp3")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = FishAudioProvider("fish-key", client=client)
    result = provider.synthesize("hello", "ref1")
    assert result.audio == b"fish-mp3"
    assert result.format == "mp3"


def test_audio_service_generates_script_synthesizes_and_records_cost(db: str, home: Path) -> None:
    run_id = _drafted_run(db)
    provider = FakeTTS()
    service = AudioService(
        config=_config(),
        narrator=_fake_narrator,
        provider_factory=lambda name, config: provider,
        assets=LocalAssetStore(home / "assets"),
    )
    queued = service.start_synthesis(run_id, provider="elevenlabs", voice="v1")
    assert queued["status"] == "queued"
    ready = _wait_audio(service, run_id, "ready")
    assert ready["has_audio"] is True
    assert ready["script"].startswith("Hello and welcome")
    assert ready["cost_usd"] > 0
    assert provider.calls and provider.calls[0][1] == "v1"
    path, media_type = service.file_path(run_id)
    assert media_type == "audio/mpeg"
    assert Path(path).read_bytes() == b"ID3fake-audio"

    research = _research(db)
    detail = research.get_run(run_id)
    assert detail["audio"]["status"] == "ready"
    assert "audio" in detail["agent_usage"]
    assert "narrator" in detail["agent_usage"]


def test_narration_notes_reach_the_narrator_and_the_refiner(db: str, home: Path) -> None:
    run_id = _drafted_run(db)
    seen: dict = {}

    def capturing_refiner(*, feedback, fragments, profile, config, **kwargs):
        seen["feedback"] = feedback
        return fake_refiner_factory()(
            feedback=feedback, fragments=fragments, profile=profile, config=config
        )

    def capturing_narrator(**kwargs):
        seen.setdefault("prompts", []).append(kwargs.get("system_prompt") or "")
        return _fake_narrator(**kwargs)

    research = _research(db)
    research.refiner = capturing_refiner
    # No narration yet, so there is nothing to comment on.
    with pytest.raises(InvalidState):
        research.submit_feedback(
            run_id, target_type="audio", target_id=None, verdict="note", comment="x"
        )

    service = AudioService(
        config=_config(),
        narrator=capturing_narrator,
        provider_factory=lambda name, config: FakeTTS(),
        assets=LocalAssetStore(home / "assets"),
    )
    service.start_synthesis(run_id, provider="elevenlabs", voice="v1")
    first = _wait_audio(service, run_id, "ready")

    note = research.submit_feedback(
        run_id,
        target_type="audio",
        target_id=None,
        verdict="note",
        categories=["tone_style"],
        comment="Open with the puzzle, drop the welcome.",
    )
    assert note["stage"] == "draft"
    assert note["target_id"] == str(first["id"])
    # The note carries what the narration was, so the refiner can teach the narrator.
    assert note["weight_meta"]["audio"]["voice"] == "v1"
    assert note["weight_meta"]["audio"]["script"].startswith("Hello and welcome")

    research.refine_preview(run_id)
    (entry,) = [item for item in seen["feedback"] if item["target_type"] == "audio"]
    assert entry["audio"]["voice"] == "v1"
    assert entry["audio"]["script"].startswith("Hello and welcome")

    # A narrator instruction is kept for the narrator and reaches its next script prompt.
    research.prompts.editor_change(
        op="add",
        agent_role="narrator",
        text="Open the narration with the puzzle, never a greeting.",
    )
    assert research.get_run(run_id)["instructions"]["narrator"]
    service.generate_script(run_id, provider="elevenlabs", voice="v1")
    deadline = time.time() + 5
    second = None
    while time.time() < deadline:
        track = service.get_audio(run_id)["audio"]
        if track and track["id"] != first["id"] and track["status"] == "script_ready":
            second = track
            break
        time.sleep(0.02)
    assert second is not None
    assert "Open the narration with the puzzle" in seen["prompts"][-1]


def test_narration_and_video_say_when_the_draft_moved_on(db: str, home: Path) -> None:
    from datetime import timedelta

    from bloggy.core.repositories import ArticleRepository, VideoRepository

    run_id = _drafted_run(db)
    assets = LocalAssetStore(home / "assets")
    service = AudioService(
        config=_config(),
        narrator=_fake_narrator,
        provider_factory=lambda name, config: FakeTTS(),
        assets=assets,
    )
    service.start_synthesis(run_id, provider="elevenlabs", voice="v1")
    _wait_audio(service, run_id, "ready")
    with session_scope() as session:
        article = ArticleRepository(session).get_for_run(run_id)
        video = VideoRepository(session).create(run_id, article.id, quality="final")
        VideoRepository(session).update(
            video, status="ready", final_key=f"videos/{run_id}/{video.id}/final.mp4"
        )

    research = _research(db)
    detail = research.get_run(run_id)
    assert detail["audio"]["behind_draft"] is False
    assert detail["video"]["behind_draft"] is False

    # A redraft or applied edit after both were made leaves them telling an older version.
    with session_scope() as session:
        repo = ArticleRepository(session)
        article = repo.get_for_run(run_id)
        repo.update(article, markdown=article.markdown + "\n\nA new closing paragraph.")
        article.updated_at = article.updated_at + timedelta(seconds=5)
        session.commit()
    detail = research.get_run(run_id)
    assert detail["audio"]["behind_draft"] is True
    assert detail["video"]["behind_draft"] is True


def test_audio_file_falls_back_to_video_voiceover_without_narration(db: str, home: Path) -> None:
    from bloggy.core.db import session_scope
    from bloggy.core.repositories import ArticleRepository, VideoRepository

    run_id = _drafted_run(db)
    assets = LocalAssetStore(home / "assets")
    service = AudioService(
        config=_config(),
        narrator=_fake_narrator,
        provider_factory=lambda name, config: FakeTTS(),
        assets=assets,
    )

    # No narration track at all: only a video render with its synced voice-over.
    with pytest.raises(NotFound):
        service.file_path(run_id)
    with session_scope() as session:
        article = ArticleRepository(session).get_for_run(run_id)
        assert article is not None
        repo = VideoRepository(session)
        video = repo.create(run_id, article.id, quality="final", scene_count=1)
        repo.update(video, status="ready", audio_key=f"videos/{run_id}/{video.id}/audio.mp3")
        video_id = video.id
    assets.put(f"videos/{run_id}/{video_id}/audio.mp3", b"synced-voiceover")

    path, media_type = service.file_path(run_id)
    assert media_type == "audio/mpeg"
    assert Path(path).read_bytes() == b"synced-voiceover"
    info = service.get_audio(run_id)
    assert info["download_format"] == "mp3"
    assert info["download_source"] == "video"

    # A newer ready render without its audio file falls through to the older one, while a
    # cancelled render never serves a voice-over.
    with session_scope() as session:
        article = ArticleRepository(session).get_for_run(run_id)
        repo = VideoRepository(session)
        cancelled = repo.create(run_id, article.id, quality="final", scene_count=1)
        cancelled_key = f"videos/{run_id}/{cancelled.id}/audio.mp3"
        repo.update(cancelled, status="cancelled", audio_key=cancelled_key)
        assets.put(cancelled_key, b"cancelled-voiceover")
    path, _ = service.file_path(run_id)
    assert Path(path).read_bytes() == b"synced-voiceover"
    with session_scope() as session:
        repo = VideoRepository(session)
        silent = repo.create(run_id, article.id, quality="final", scene_count=1)
        repo.update(silent, status="ready")
    path, _ = service.file_path(run_id)
    assert Path(path).read_bytes() == b"synced-voiceover"

    # A legacy ready render (empty audio_key) is found by probing its asset path.
    with session_scope() as session:
        legacy = VideoRepository(session).create(run_id, article.id, quality="final", scene_count=1)
        legacy_id = legacy.id
    # Remove the explicit key on the first row and rely on the legacy path lookup.
    with session_scope() as session:
        first = VideoRepository(session).get(video_id)
        assert first is not None
        VideoRepository(session).update(first, audio_key="")
    path, _ = service.file_path(run_id)
    assert Path(path).read_bytes() == b"synced-voiceover"
    assert legacy_id > video_id

    # A ready narration track still wins over the video voice-over, and reports its format
    # even when a newer failed attempt used a different format.
    service.start_synthesis(run_id, provider="elevenlabs", voice="v1")
    ready = _wait_audio(service, run_id, "ready")
    assert ready["has_audio"] is True
    with session_scope() as session:
        from bloggy.core.repositories import AudioRepository

        article = ArticleRepository(session).get_for_run(run_id)
        repo = AudioRepository(session)
        failed = repo.create(
            run_id, article.id, provider="elevenlabs", voice="v1", fmt="wav"
        )
        repo.update(failed, status="failed", error="boom")
    info = service.get_audio(run_id)
    assert info["download_format"] == "mp3"
    assert info["download_source"] == "narration"
    path, _ = service.file_path(run_id)
    assert Path(path).read_bytes() == b"ID3fake-audio"


def test_audio_script_can_be_generated_and_edited_before_synthesis(db: str, home: Path) -> None:
    run_id = _drafted_run(db)
    service = AudioService(
        config=_config(),
        narrator=_fake_narrator,
        provider_factory=lambda name, config: FakeTTS(),
        assets=LocalAssetStore(home / "assets"),
    )
    service.generate_script(run_id, provider="elevenlabs", voice="v1")
    deadline = time.time() + 5
    track = None
    while time.time() < deadline:
        track = service.get_audio(run_id)["audio"]
        if track and track["status"] == "script_ready":
            break
        time.sleep(0.02)
    assert track and track["status"] == "script_ready"
    updated = service.update_script(run_id, "Edited script for the ear.")
    assert updated["script"] == "Edited script for the ear."
    assert updated["chars"] == len("Edited script for the ear.")


def test_audio_respects_cost_cap_and_failures(db: str, home: Path) -> None:
    run_id = _drafted_run(db)
    capped = AudioService(
        config=_config(cost_cap_usd=0.0000001),
        narrator=_fake_narrator,
        provider_factory=lambda name, config: FakeTTS(),
        assets=LocalAssetStore(home / "assets"),
    )
    with pytest.raises(InvalidState):
        capped.start_synthesis(run_id, provider="elevenlabs", voice="v1", script="long enough")

    failing = AudioService(
        config=_config(),
        narrator=_fake_narrator,
        provider_factory=lambda name, config: FakeTTS(error=RuntimeError("tts exploded")),
        assets=LocalAssetStore(home / "assets"),
    )
    failing.start_synthesis(run_id, provider="elevenlabs", voice="v1", script="hello")
    failed = _wait_audio(failing, run_id, "failed")
    assert "tts exploded" in (failed["error"] or "")
    assert _research(db).get_run(run_id)["article"]["title"]


def test_training_export_builds_pairs_and_keeps_rejected_out_of_targets(db: str) -> None:
    research = _research(db)
    approved_id = _drafted_run(db, research)
    rejected_run = research.create_run("prompt caching", direct_draft=True)
    research.execute(rejected_run["id"])
    research.decide_article(rejected_run["id"], "reject", reasons=["Lede is slow"])
    accepted = research.get_run(approved_id)
    research.decide_article(approved_id, "accept")

    dataset = build_dataset(fmt="jsonl", status="approved")
    records = [json.loads(line) for line in dataset["jsonl"].splitlines() if line]
    types = [record["type"] for record in records]
    assert "instruction" in types
    assert "preference" in types
    assert all(record.get("type") != "rejected" for record in records)
    preference = next(record for record in records if record["type"] == "preference")
    assert "Lede is slow" in preference["feedback"]
    assert preference["chosen"] == preference["chosen"] and "Cache-safe" in preference["chosen"]
    assert "rejected" in preference

    anthropic = build_dataset(fmt="anthropic")
    first = json.loads(anthropic["jsonl"].splitlines()[0])
    assert first["messages"][0]["role"] == "user"
    openai = build_dataset(fmt="openai")
    first_openai = json.loads(openai["jsonl"].splitlines()[0])
    assert first_openai["messages"][-1]["role"] == "assistant"
    assert accepted["article"]["title"]


class FakeWordPress:
    def __init__(self, metrics: dict | None = None) -> None:
        self.metrics = metrics
        self.published: list[tuple[str, str, str]] = []

    def publish(self, title: str, content: str, status: str = "draft", **kwargs) -> dict:
        self.published.append((title, content, status))
        self.last_kwargs = kwargs
        return {"id": 42, "link": "https://site.example/post-42", "status": status}

    def fetch_metrics(self, post_id: int) -> dict | None:
        return self.metrics


def _fake_managing_editor(**kwargs):
    return (
        EditProposalBatch(
            summary="CTR is low while views are healthy; tighten the title.",
            proposals=[
                EditProposalItem(
                    headline="Sharpen the lede",
                    rationale="Answer the query in the first two sentences.",
                    evidence="CTR 1.2% versus cohort 3.4%",
                    proposed_markdown="## A sharper lede\n\nAnswer first, then explain.",
                )
            ],
        ),
        {"input_tokens": 80, "output_tokens": 40, "total_tokens": 120, "cost_usd": 0.002},
    )


def test_wordpress_publish_metrics_and_managing_editor_loop(db: str) -> None:
    research = _research(db)
    run_id = _drafted_run(db, research)
    wp = FakeWordPress(metrics={"views": 120, "clicks": 4, "impressions": 500})
    config = _config()
    config.wordpress_url = "https://site.example"
    config.wordpress_username = "editor"
    service = PerformanceService(
        config=config,
        managing_editor=_fake_managing_editor,
        wordpress_factory=lambda cfg: wp,
    )
    publication = service.publish(run_id, target="wordpress", mode="publish")
    assert publication["status"] == "published"
    assert publication["wp_post_id"] == 42
    assert wp.published[0][2] == "publish"
    assert wp.last_kwargs["excerpt"]
    assert wp.last_kwargs["seo"]["focus_keyword"]
    assert publication["learning_weight"] is not None
    assert publication["learning_source"]
    assert research.get_run(run_id)["article"]["status"] == "published"

    refreshed = service.refresh_metrics(run_id)
    assert refreshed["views"] == 120
    assert refreshed["ctr"] == 0.008
    assert refreshed["learning_recorded"] is True
    manual = service.record_metrics(run_id, views=180, clicks=8, impressions=700)
    assert manual["source"] == "manual"
    assert manual["learning_recorded"] is True
    assert len(service.metrics(run_id)["history"]) == 2

    generated = service.generate_proposals(run_id)
    assert generated["proposals"][0]["headline"] == "Sharpen the lede"
    proposal_id = generated["proposals"][0]["id"]
    applied = service.apply_proposal(proposal_id)
    assert applied["status"] == "applied"
    assert applied["applied_version"] >= 2
    detail = research.get_run(run_id)
    assert "A sharper lede" in detail["article"]["markdown"]
    assert "managing_editor" in detail["agent_usage"]
    # Metrics fed back into the editorial loop as performance-category notes.
    perf_notes = [
        item for item in detail["draft_feedback"] if item["categories"] == ["performance"]
    ]
    assert len(perf_notes) == 2
    assert any("120 views" in item["comment"] for item in perf_notes)
    assert any("180 views" in item["comment"] for item in perf_notes)
    assert all(item["verdict"] == "note" and item["stage"] == "draft" for item in perf_notes)
    assert all(item["weight"] > 0 for item in perf_notes)
    digest = service.digest()
    assert digest["totals"]["views"] >= 120
    assert digest["top"][0]["run_id"] == run_id
    recent = digest["learning"]["recent"]
    assert recent
    assert any("performance" in item["categories"] for item in recent)
    assert any(item["verdict"] == "published" for item in recent)
    assert all(item["weight"] > 0 for item in recent)
    assert any("120 views" in item["comment"] for item in recent)
    by_category = digest["learning"]["by_category"]
    assert by_category
    perf = next(cat for cat in by_category if cat["key"] == "performance")
    assert perf["count"] >= 2
    assert perf["avg_weight"] > 0
    assert by_category == sorted(by_category, key=lambda c: (-c["count"], c["key"]))


def test_digest_surfaces_active_learned_fragments(db: str) -> None:
    store = PromptStore()
    store.ensure_initial()
    empty = PerformanceService(config=_config()).digest()
    assert empty["learning"]["fragments"] == []
    assert empty["learning"]["fragment_count"] == 0
    assert empty["learning"]["last_commit"] is None

    proposal = RefinementProposal(
        message="Answer first in the lede",
        operations=[
            FragmentOperation(
                op="add",
                scope_type="category",
                scope_value="ml",
                agent_role="drafter",
                text="Open with a direct answer before any preamble.",
                rationale="Editor rejected a slow lede.",
            )
        ],
    )
    store.apply(proposal, provenance=[1])
    digest = PerformanceService(config=_config()).digest()
    fragments = digest["learning"]["fragments"]
    assert digest["learning"]["fragment_count"] == 1
    assert len(fragments) == 1
    assert fragments[0]["agent_role"] == "drafter"
    assert fragments[0]["scope_type"] == "category"
    assert fragments[0]["scope_value"] == "ml"
    assert fragments[0]["text"] == "Open with a direct answer before any preamble."
    assert fragments[0]["version"] == 1
    assert digest["learning"]["last_commit"]["message"] == "Answer first in the lede"


def test_metrics_learning_signal_requires_publication_and_nonzero_numbers(db: str) -> None:
    research = _research(db)
    run_id = _drafted_run(db, research)
    service = PerformanceService(config=_config(), managing_editor=_fake_managing_editor)

    # Unpublished run: metrics are stored but not fed back as a learning signal.
    unpublished = service.record_metrics(run_id, views=50, clicks=2, impressions=100)
    assert unpublished["learning_recorded"] is False
    detail = research.get_run(run_id)
    assert not [
        item for item in detail["draft_feedback"] if item["categories"] == ["performance"]
    ]

    # Published run with all-zero metrics: still no empty learning note.
    service.publish(run_id, target="manual", mode="manual", url="https://example.com/p")
    zero = service.record_metrics(run_id, views=0, clicks=0, impressions=0)
    assert zero["learning_recorded"] is False
    detail = research.get_run(run_id)
    assert not [
        item for item in detail["draft_feedback"] if item["categories"] == ["performance"]
    ]


def test_metrics_learning_ignores_draft_and_failed_publications_and_small_changes(
    db: str,
) -> None:
    from bloggy.core.db import session_scope
    from bloggy.core.repositories import ArticleRepository, PublicationRepository

    research = _research(db)
    service = PerformanceService(config=_config(), managing_editor=_fake_managing_editor)

    for status, mode in (("draft", "draft"), ("failed", "publish")):
        run_id = _drafted_run(db, research)
        with session_scope() as session:
            article = ArticleRepository(session).get_for_run(run_id)
            assert article is not None
            PublicationRepository(session).create(
                run_id, article.id, target="wordpress", mode=mode, status=status
            )
        result = service.record_metrics(run_id, views=40, clicks=1, impressions=100)
        assert result["learning_recorded"] is False
        assert result["learning_skipped"] == "not published"

    live_run = _drafted_run(db, research)
    service.publish(live_run, target="manual", mode="manual", url="https://example.com/live")
    first = service.record_metrics(live_run, views=100, clicks=5, impressions=500)
    assert first["learning_recorded"] is True

    # Slow counter creep: readings are stored but do not flood the refiner with notes.
    small = service.record_metrics(live_run, views=105, clicks=5, impressions=505)
    assert small["learning_recorded"] is False
    assert small["learning_skipped"] == "change since last reading is too small to learn from"
    smaller = service.record_metrics(live_run, views=108, clicks=5, impressions=508)
    assert smaller["learning_recorded"] is False

    # A meaningful jump (60% views) is a new learning signal.
    jump = service.record_metrics(live_run, views=160, clicks=5, impressions=508)
    assert jump["learning_recorded"] is True
    notes = [
        item
        for item in research.get_run(live_run)["draft_feedback"]
        if item["categories"] == ["performance"]
    ]
    assert len(notes) == 2


def test_metrics_learning_baseline_is_last_learned_reading(db: str) -> None:
    from bloggy.core.db import session_scope
    from bloggy.core.repositories import ArticleRepository, PublicationRepository
    from bloggy.services.performance import _metric_change_is_meaningful

    # Boundary checks: at-threshold learns, one unit below does not.
    assert _metric_change_is_meaningful((100, 0, 0), (125, 0, 0)) is True
    assert _metric_change_is_meaningful((100, 0, 0), (124, 0, 0)) is False
    assert _metric_change_is_meaningful((4, 0, 0), (9, 0, 0)) is True
    assert _metric_change_is_meaningful((4, 0, 0), (8, 0, 0)) is False
    assert _metric_change_is_meaningful((100, 0, 0), (100, 0, 0)) is False

    research = _research(db)
    service = PerformanceService(config=_config(), managing_editor=_fake_managing_editor)
    run_id = _drafted_run(db, research)

    # Metrics recorded while the post was only a draft do not become a learning baseline.
    with session_scope() as session:
        article = ArticleRepository(session).get_for_run(run_id)
        assert article is not None
        PublicationRepository(session).create(
            run_id, article.id, target="wordpress", mode="draft", status="draft"
        )
    draft_reading = service.record_metrics(run_id, views=40, clicks=1, impressions=100)
    assert draft_reading["learning_skipped"] == "not published"
    service.publish(run_id, target="manual", mode="manual", url="https://example.com/p")
    first_live = service.record_metrics(run_id, views=44, clicks=1, impressions=100)
    assert first_live["learning_recorded"] is True

    # Steady growth is measured against the last learned reading (44), not the last stored
    # row: 50 -> 55 is only +5 against 50, but +11 against 44 (>= 25% of 44) and learns.
    small = service.record_metrics(run_id, views=50, clicks=1, impressions=100)
    assert small["learning_recorded"] is False
    assert small["learning_skipped"] == "change since last reading is too small to learn from"
    cumulative = service.record_metrics(run_id, views=55, clicks=1, impressions=100)
    assert cumulative["learning_recorded"] is True


def test_wordpress_publish_attaches_audio_only_as_audio_block_never_video(
    db: str, home: Path
) -> None:
    assets = LocalAssetStore(home / "assets")
    research = _research(db, assets=assets)
    run_id = _drafted_run(db, research)

    # Create a ready audio narration track.
    audio_service = AudioService(
        config=_config(),
        narrator=_fake_narrator,
        provider_factory=lambda name, cfg: FakeTTS(),
        assets=assets,
    )
    audio_service.start_synthesis(run_id, provider="elevenlabs", voice="v1")
    ready_audio = _wait_audio(audio_service, run_id, "ready")
    assert ready_audio["has_audio"] is True

    # Also render a ready video on the same run — WordPress must NOT upload or embed it.
    class _QuickRenderer:
        def render(
            self,
            *,
            source,
            quality,
            timeout,
            cancel,
            on_progress=None,
            config_quality="1080p30",
        ):
            work = home / f"quick-{quality}"
            work.mkdir(exist_ok=True)
            mp4 = work / f"{quality}.mp4"
            mp4.write_bytes(b"fake-video-mp4")
            return RenderOutput(path=mp4, log="ok", work_dir=None)

    video_service = VideoService(config=_config(), renderer=_QuickRenderer(), assets=assets)
    video_service.start_render(run_id, quality="final")
    deadline = time.time() + 5
    while time.time() < deadline:
        v = video_service.latest(run_id)
        if v and v["status"] == "ready":
            break
        time.sleep(0.02)
    assert video_service.latest(run_id)["has_final"] is True

    class _MediaWordPress(FakeWordPress):
        def __init__(self) -> None:
            super().__init__()
            self.uploads: list[tuple[str, bytes, str]] = []

        def upload_media(
            self, filename: str, data: bytes, mime_type: str, *, title: str | None = None
        ) -> dict:
            self.uploads.append((filename, data, mime_type))
            return {
                "id": 99,
                "source_url": f"https://site.example/wp-content/uploads/{filename}",
            }

    wp = _MediaWordPress()
    cfg = _config()
    cfg.wordpress_url = "https://site.example"
    cfg.wordpress_username = "editor"
    perf = PerformanceService(
        config=cfg,
        managing_editor=_fake_managing_editor,
        wordpress_factory=lambda c: wp,
        assets=assets,
    )
    pub = perf.publish(run_id, target="wordpress", mode="publish")
    assert pub["status"] == "published"
    assert pub["audio_attached"] is True
    assert pub["audio_url"].endswith(".mp3")

    # Only the audio track was uploaded, never the MP4 video.
    assert len(wp.uploads) == 1
    filename, data, mime_type = wp.uploads[0]
    assert filename.endswith("-narration.mp3") and not filename.startswith("bloggy-run-")
    assert mime_type == "audio/mpeg"
    assert data == b"ID3fake-audio"

    # Post HTML attaches audio strictly as a WordPress audio block (never video).
    published_html = wp.published[0][1]
    assert '<!-- wp:audio {"id":99} -->' in published_html
    assert "<audio controls src=" in published_html
    assert "<video" not in published_html
    assert ".mp4" not in published_html
    assert pub["audio_reused"] is False

    # Updating the post with the same narration reuses the file already on the site
    # instead of adding another copy to its Media Library.
    again = perf.publish(run_id, target="wordpress", mode="publish")
    assert again["status"] == "published" and again["audio_reused"] is True
    assert len(wp.uploads) == 1
    assert again["audio_url"] == pub["audio_url"]
    updated_html = wp.published[-1][1]
    assert '<!-- wp:audio {"id":99} -->' in updated_html

    # Nothing is out of date right after an update.
    up_to_date = research.get_run(run_id)["publication"]
    assert up_to_date["stale_article"] is False and up_to_date["stale_audio"] is False

    # Editing the article after it went up is called out, and updating the post clears it.
    from bloggy.core.db import session_scope
    from bloggy.core.repositories import ArticleRepository

    with session_scope() as session:
        article = ArticleRepository(session).get_for_run(run_id)
        ArticleRepository(session).update(
            article, markdown=(article.markdown or "") + "\n\nOne more point."
        )
    stale = research.get_run(run_id)["publication"]
    assert stale["stale_article"] is True and stale["stale_audio"] is False
    perf.publish(run_id, target="wordpress", mode="publish")
    fresh = research.get_run(run_id)["publication"]
    assert fresh["stale_article"] is False and fresh["stale_audio"] is False

    # A narration recorded after the post went up is called out too.
    audio_service.start_synthesis(run_id, provider="elevenlabs", voice="v2")
    _wait_audio(audio_service, run_id, "ready")
    recorded = research.get_run(run_id)["publication"]
    assert recorded["stale_audio"] is True and recorded["stale_article"] is False

    # New narration means a new upload.
    third = perf.publish(run_id, target="wordpress", mode="draft")
    assert third["audio_reused"] is False and len(wp.uploads) == 2
    assert research.get_run(run_id)["publication"]["stale_audio"] is False


def test_wordpress_publish_attaches_the_chosen_video_and_survives_upload_failure(
    db: str, home: Path
) -> None:
    assets = LocalAssetStore(home / "assets")
    research = _research(db, assets=assets)
    run_id = _drafted_run(db, research)

    audio_service = AudioService(
        config=_config(),
        narrator=_fake_narrator,
        provider_factory=lambda name, cfg: FakeTTS(),
        assets=assets,
    )
    audio_service.start_synthesis(run_id, provider="elevenlabs", voice="v1")
    assert _wait_audio(audio_service, run_id, "ready")["has_audio"] is True

    class _QuickRenderer:
        def render(
            self,
            *,
            source,
            quality,
            timeout,
            cancel,
            on_progress=None,
            config_quality="1080p30",
        ):
            work = home / f"quick-{quality}-{time.time_ns()}"
            work.mkdir(exist_ok=True)
            mp4 = work / f"{quality}.mp4"
            mp4.write_bytes(b"fake-video-mp4")
            return RenderOutput(path=mp4, log="ok", work_dir=None)

    video_service = VideoService(config=_config(), renderer=_QuickRenderer(), assets=assets)

    def _render_ready() -> None:
        before = video_service.latest(run_id)
        before_id = before["id"] if before else 0
        video_service.start_render(run_id, quality="final")
        deadline = time.time() + 5
        while time.time() < deadline:
            latest = video_service.latest(run_id)
            if latest and latest["id"] != before_id and latest["status"] == "ready":
                return
            time.sleep(0.02)
        raise AssertionError("video did not reach ready")

    _render_ready()

    class _MediaWordPress(FakeWordPress):
        def __init__(self) -> None:
            super().__init__()
            self.uploads: list[tuple[str, bytes, str]] = []
            self.fail_video = False

        def upload_media(
            self, filename: str, data: bytes, mime_type: str, *, title: str | None = None
        ) -> dict:
            if self.fail_video and mime_type.startswith("video/"):
                raise RuntimeError("This site's plan does not allow video uploads.")
            self.uploads.append((filename, data, mime_type))
            return {
                "id": 100 + len(self.uploads),
                "source_url": f"https://site.example/wp-content/uploads/{filename}",
            }

    wp = _MediaWordPress()
    cfg = _config()
    cfg.wordpress_url = "https://site.example"
    cfg.wordpress_username = "editor"
    perf = PerformanceService(
        config=cfg,
        managing_editor=_fake_managing_editor,
        wordpress_factory=lambda c: wp,
        assets=assets,
    )

    # Choosing the video uploads it and puts it on top, above the narration player.
    pub = perf.publish(run_id, target="wordpress", mode="publish", include_video=True)
    assert pub["status"] == "published"
    assert pub["audio_attached"] is True and pub["video_attached"] is True
    assert pub["video_reused"] is False and pub["video_note"] == ""
    assert [mime for _, _, mime in wp.uploads] == ["audio/mpeg", "video/mp4"]
    video_name, video_data, _ = wp.uploads[1]
    assert video_name.endswith(".mp4") and video_data == b"fake-video-mp4"
    published_html = wp.published[0][1]
    assert '<!-- wp:video {"id":102} -->' in published_html
    # Each player says what it is, so readers know the audio is the article read aloud.
    assert "Listen to this article" in published_html
    assert "Watch the explainer" in published_html
    assert "<video controls src=" in published_html
    assert published_html.index("<!-- wp:video") < published_html.index("<!-- wp:audio")
    # Publishing is a learning signal that says what went out, not the post's URL.
    (pub_note,) = [
        item
        for item in research.get_run(run_id)["draft_feedback"]
        if item["verdict"] == "published"
    ]
    assert pub_note["comment"] == (
        "Published to WordPress as a video post, the voiced video on top."
    )
    assert pub_note["weight_meta"]["url"] == "https://site.example/post-42"

    # Updating the post reuses both files already on the site.
    again = perf.publish(run_id, target="wordpress", mode="publish", include_video=True)
    assert again["audio_reused"] is True and again["video_reused"] is True
    assert len(wp.uploads) == 2
    assert '<!-- wp:video {"id":102} -->' in wp.published[-1][1]

    # A new render makes the post stale until it goes up again.
    assert research.get_run(run_id)["publication"]["stale_video"] is False
    _render_ready()
    assert research.get_run(run_id)["publication"]["stale_video"] is True

    # A new render is uploaded on the next update; if the site refuses video uploads,
    # the post still goes out with its article and narration.
    wp.fail_video = True
    third = perf.publish(run_id, target="wordpress", mode="publish", include_video=True)
    assert third["status"] == "published"
    assert third["video_attached"] is False
    assert "could not be uploaded" in third["video_note"]
    assert "plan does not allow video uploads" in third["video_note"]
    assert len(wp.uploads) == 2
    assert "<video" not in wp.published[-1][1]
    assert '<!-- wp:audio {"id":101} -->' in wp.published[-1][1]
    # The refused upload means the newest render is still not on the post, but the
    # publication itself is current (the render predates it).
    assert research.get_run(run_id)["publication"]["stale_video"] is False

    # Voice and video go hand in hand: once the video on top carries the voice-over, the
    # narration player is left off by default so the voice never plays twice.
    from bloggy.core.db import session_scope as _session_scope
    from bloggy.core.repositories import VideoRepository

    with _session_scope() as session:
        repo = VideoRepository(session)
        voiced = repo.latest_ready_for_run(run_id)
        repo.update(voiced, audio_key=f"videos/{run_id}/{voiced.id}/audio.mp3")
    wp.fail_video = False
    voiced_pub = perf.publish(run_id, target="wordpress", mode="publish", include_video=True)
    assert voiced_pub["video_attached"] is True
    assert voiced_pub["audio_attached"] is False
    assert "<!-- wp:audio" not in wp.published[-1][1]
    # Asking for the player explicitly still adds it.
    both = perf.publish(
        run_id, target="wordpress", mode="publish", include_video=True, include_audio=True
    )
    assert both["audio_attached"] is True and both["video_attached"] is True
    assert "<!-- wp:audio" in wp.published[-1][1]
    # Without the video, the voice alone becomes the audio player on top.
    voice_only = perf.publish(run_id, target="wordpress", mode="publish")
    assert voice_only["audio_attached"] is True and voice_only["video_attached"] is False

    # A still from the video becomes its poster and, with no figure in the article,
    # the post's featured image; updates reuse the uploaded still.
    with _session_scope() as session:
        repo = VideoRepository(session)
        current = repo.latest_ready_for_run(run_id)
        still_key = f"videos/{run_id}/{current.id}/thumbnail.png"
        repo.update(current, thumbnail_key=still_key)
    assets.put(still_key, b"\x89PNG still")
    uploads_before = len(wp.uploads)
    stilled = perf.publish(run_id, target="wordpress", mode="publish", include_video=True)
    assert stilled["video_attached"] is True and stilled["video_poster"] is True
    still_uploads = [u for u in wp.uploads[uploads_before:] if u[2] == "image/png"]
    assert len(still_uploads) == 1 and still_uploads[0][0].endswith("-video-still.png")
    still_id = 100 + wp.uploads.index(still_uploads[0]) + 1
    assert f'poster="https://site.example/wp-content/uploads/{still_uploads[0][0]}"' in (
        wp.published[-1][1]
    )
    assert stilled["featured_figure"] is None and stilled["featured_video_still"] is True
    assert wp.last_kwargs["featured_media"] == still_id
    assert stilled["video_poster_url"].endswith("-video-still.png")
    assert "Watch the narrated explainer" in wp.published[-1][1]
    # The downloaded narration uses the same still as its cover art (no figures here).
    tagged, mime, fmt = audio_service.download(run_id)
    assert mime == "audio/mpeg" and fmt == "mp3"
    assert b"\x00image/png\x00\x03\x00\x89PNG still" in tagged
    uploads_after = len(wp.uploads)
    reused = perf.publish(run_id, target="wordpress", mode="publish", include_video=True)
    assert reused["video_reused"] is True and len(wp.uploads) == uploads_after
    assert "poster=" in wp.published[-1][1]
    assert wp.last_kwargs["featured_media"] == still_id
    # Without the video on the post, its still is not the featured image either.
    perf.publish(run_id, target="wordpress", mode="publish")
    assert "featured_media" not in wp.last_kwargs

    # Traffic on the post is learned from together with what the post carried.
    perf.publish(run_id, target="wordpress", mode="publish", include_video=True)
    perf.record_metrics(run_id, views=120, clicks=6, impressions=900)
    (perf_note,) = [
        item
        for item in research.get_run(run_id)["draft_feedback"]
        if item["categories"] == ["performance"]
    ]
    assert "The post went out with the narrated video on top." in perf_note["comment"]
    assert perf_note["weight_meta"]["packaging"]["video_voiced"] is True
    assert perf_note["weight_meta"]["packaging"]["narration_player"] is False
    assert perf_note["weight_meta"]["packaging"]["format"] == "video"

    # One post format per run: chosen once, remembered, used when nothing else is said.
    assert research.get_run(run_id)["post_format"] is None
    assert research.get_run(run_id)["post_format_suggested"] == "video"
    chosen = perf.set_post_format(run_id, "audio")
    assert chosen["post_format"] == "audio"
    assert research.get_run(run_id)["post_format"] == "audio"
    as_audio = perf.publish(run_id, target="wordpress", mode="publish")
    assert as_audio["post_format"] == "audio"
    assert as_audio["audio_attached"] is True and as_audio["video_attached"] is False
    # Passing a format overrides the include flags and becomes the run's choice.
    as_text = perf.publish(
        run_id, target="wordpress", mode="publish", include_audio=True, post_format="text"
    )
    assert as_text["post_format"] == "text"
    assert as_text["audio_attached"] is False and as_text["video_attached"] is False
    assert research.get_run(run_id)["post_format"] == "text"
    assert research.get_run(run_id)["post_format_suggested"] == "text"
    # A video post is the voiced video alone: the voice never plays twice.
    as_video = perf.publish(run_id, target="wordpress", mode="publish", post_format="video")
    assert as_video["video_attached"] is True and as_video["audio_attached"] is False
    assert as_video["video_note"] == ""
    # The Desk compares formats the way the Refiner does.
    digest = perf.digest()
    (row,) = [item for item in digest["top"] if item["run_id"] == run_id]
    assert row["format"] == "video"
    assert [item["format"] for item in digest["formats"]] == ["video"]
    assert digest["formats"][0]["posts"] == 1
    with pytest.raises(ValueError):
        perf.set_post_format(run_id, "podcast")
    perf.set_post_format(run_id, None)
    assert research.get_run(run_id)["post_format"] is None


def test_video_post_needs_a_rendered_video_and_says_when_it_is_silent(
    db: str, home: Path
) -> None:
    assets = LocalAssetStore(home / "assets")
    research = _research(db, assets=assets)
    run_id = _drafted_run(db, research)
    wp = FakeWordPress()
    cfg = _config()
    cfg.wordpress_url = "https://site.example"
    cfg.wordpress_username = "editor"
    perf = PerformanceService(
        config=cfg,
        managing_editor=_fake_managing_editor,
        wordpress_factory=lambda c: wp,
        assets=assets,
    )
    perf.set_post_format(run_id, "video")
    with pytest.raises(InvalidState, match="no video is rendered yet"):
        perf.publish(run_id, target="wordpress", mode="draft")
    assert wp.published == []
    # Text and audio posts are still one choice away.
    text = perf.publish(run_id, target="wordpress", mode="draft", post_format="text")
    assert text["status"] == "draft" and text["post_format"] == "text"


def test_preview_voice_synthesizes_a_sample_without_touching_a_run(
    db: str, home: Path
) -> None:
    class _VoiceTTS(FakeTTS):
        def list_voices(self):
            return [Voice(id="ben", name="Ben"), Voice(id="ada", name="Ada")]

    tts = _VoiceTTS()
    service = AudioService(
        config=_config(),
        narrator=_fake_narrator,
        provider_factory=lambda name, cfg: tts,
        assets=LocalAssetStore(home / "assets"),
    )

    audio_bytes, fmt = service.preview_voice("ben")
    assert audio_bytes == b"ID3fake-audio" and fmt == "mp3"
    # One short line in the asked-for voice, and nothing recorded against a run.
    assert tts.calls == [(AudioService.PREVIEW_TEXT, "ben", "mp3")]
    with session_scope() as session:
        assert RunRepository(session).list() == []
        assert AudioRepository(session).latest_for_run(0) is None
    # The sample is returned, never stored: no preview files land in the asset store.
    assert not (home / "assets" / "audio" / "preview").exists()

    # A voice the provider does not have is refused before any synthesis.
    with pytest.raises(ValueError):
        service.preview_voice("nobody")
    assert len(tts.calls) == 1

    # So is an empty choice.
    with pytest.raises(ValueError):
        service.preview_voice("  ")


def test_wordpress_client_upload_media_rest() -> None:
    calls: list[tuple[str, str, dict[str, str], bytes]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(
            (request.method, request.url.path, dict(request.headers), request.content)
        )
        if request.url.path == "/wp-json/wp/v2/media":
            return httpx.Response(
                201,
                json={
                    "id": 77,
                    "source_url": "https://site.example/wp-content/uploads/narration.mp3",
                },
            )
        return httpx.Response(200, json={"id": 77})

    client = WordPressClient(
        "https://site.example",
        "editor",
        "app-pass",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    media = client.upload_media(
        "narration.mp3", b"mp3-data", "audio/mpeg", title="Episode Audio"
    )
    assert media == {
        "id": 77,
        "source_url": "https://site.example/wp-content/uploads/narration.mp3",
    }
    assert calls[0][0] == "POST"
    assert calls[0][1] == "/wp-json/wp/v2/media"
    assert calls[0][2]["content-type"] == "audio/mpeg"
    assert 'filename="narration.mp3"' in calls[0][2]["content-disposition"]
    assert calls[0][3] == b"mp3-data"


def test_manual_publish_and_dismiss_proposal(db: str) -> None:
    research = _research(db)
    run_id = _drafted_run(db, research)
    service = PerformanceService(
        config=_config(),
        managing_editor=_fake_managing_editor,
        wordpress_factory=lambda cfg: FakeWordPress(),
    )
    manual = service.publish(
        run_id, target="manual", mode="manual", url="https://blog.example/post"
    )
    assert manual["status"] == "published"
    proposal = service.generate_proposals(run_id)["proposals"][0]
    dismissed = service.dismiss_proposal(proposal["id"])
    assert dismissed["status"] == "dismissed"


def test_wordpress_url_is_normalized_without_protocol() -> None:
    from bloggy.providers.wordpress import normalize_wordpress_url

    assert normalize_wordpress_url("mlexplained.blog") == "https://mlexplained.blog"
    assert normalize_wordpress_url("http://site.example/") == "http://site.example"
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(
            200, json={"id": 1, "link": "https://mlexplained.blog/1", "status": "draft"}
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    wp = WordPressClient("mlexplained.blog", "user", "pass", client=client)
    wp.publish("Title", "Body")
    assert seen[0].startswith("https://mlexplained.blog/wp-json/wp/v2/posts")


def test_wordpress_client_publish_with_seo_tags_and_stats() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/stats/42"):
            return httpx.Response(200, json={"views": 10})
        if request.method == "GET" and request.url.path.endswith("/tags"):
            return httpx.Response(
                200, json=[{"id": 7, "name": "prompt caching", "slug": "prompt-caching"}]
            )
        if request.method == "POST" and request.url.path.endswith("/tags"):
            return httpx.Response(200, json={"id": 8, "name": "cost"})
        if request.method == "GET" and request.url.path.endswith("/categories"):
            return httpx.Response(200, json=[])
        if request.method == "POST" and request.url.path.endswith("/categories"):
            return httpx.Response(200, json={"id": 9, "name": "Agents"})
        captured["payload"] = json.loads(request.content)
        return httpx.Response(200, json={"id": 42, "link": "https://site/p", "status": "draft"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    wp = WordPressClient("https://site", "user", "pass", client=client)
    result = wp.publish(
        "Title",
        "Body",
        excerpt="Meta description",
        tags=["prompt caching", "cost"],
        category="Agents",
        seo={"description": "Meta description", "focus_keyword": "prompt caching"},
    )
    assert result["id"] == 42
    payload = captured["payload"]
    assert payload["excerpt"] == "Meta description"
    assert payload["tags"] == [7, 8]
    assert payload["categories"] == [9]
    assert payload["meta"]["_yoast_wpseo_metadesc"] == "Meta description"
    assert payload["meta"]["_yoast_wpseo_focuskw"] == "prompt caching"
    assert wp.fetch_metrics(42) == {"views": 10}


class FakeTransport:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, dict | None]] = []
        self.callbacks: list[str] = []

    def send_message(self, chat_id: str, text: str, reply_markup=None):
        self.sent.append((chat_id, text, reply_markup))
        return {"ok": True}

    def answer_callback(self, callback_id: str, text: str = ""):
        self.callbacks.append(callback_id)
        return {"ok": True}


class FakeVideoRenderer:
    def render(
        self, *, source, quality, timeout, cancel, on_progress=None, config_quality="1080p30"
    ):
        import tempfile

        work = Path(tempfile.mkdtemp())
        path = work / f"{quality}.mp4"
        path.write_bytes(b"fake mp4")
        return RenderOutput(path=path, log="ok", work_dir=work)


def test_telegram_pairing_commands_callbacks_and_notifications(db: str, home: Path) -> None:
    research = _research(db)
    video = VideoService(
        config=_config(), renderer=FakeVideoRenderer(), assets=LocalAssetStore(home / "assets")
    )
    audio = AudioService(
        config=_config(),
        narrator=_fake_narrator,
        provider_factory=lambda name, config: FakeTTS(),
        assets=LocalAssetStore(home / "assets"),
    )
    transport = FakeTransport()
    telegram = TelegramService(
        config=_config(),
        research=research,
        video=video,
        audio=audio,
        transport=transport,
    )
    # Unknown chats are ignored.
    assert telegram.handle_update({"message": {"chat": {"id": 9}, "text": "/new hi"}}) == []
    link = telegram.link()
    code = link["code"]
    replies = telegram.handle_update(
        {"message": {"chat": {"id": 1, "username": "editor"}, "text": f"/start {code}"}}
    )
    assert replies and "Linked" in replies[0]["text"]
    assert telegram.status()["linked"][0]["chat_id"] == "1"

    started = telegram.handle_update(
        {"message": {"chat": {"id": 1}, "text": "/new prompt caching"}}
    )
    assert "started" in started[0]["text"].lower()
    deadline = time.time() + 5
    detail = None
    while time.time() < deadline:
        detail = research.get_run(1)
        if detail["status"] == "research_ready":
            break
        time.sleep(0.05)
    assert detail and detail["status"] == "research_ready"

    notified = telegram.notify_event(
        {"type": "research.ready", "entity_id": "1", "payload": {"sources": 2}}
    )
    assert notified and notified[0]["reply_markup"]["inline_keyboard"][0][0]["text"] == "Accept"
    accepted = telegram.handle_update(
        {
            "callback_query": {
                "id": "cb1",
                "data": "gate:research:accept:1",
                "message": {"chat": {"id": 1}},
            }
        }
    )
    assert "accepted" in accepted[0]["text"]
    assert transport.callbacks == ["cb1"]

    show = telegram.handle_update({"message": {"chat": {"id": 1}, "text": "/show 1"}})
    assert "Open:" in show[0]["text"]
    feedback = telegram.handle_update(
        {"message": {"chat": {"id": 1}, "text": "/feedback 1 Answer first"}}
    )
    assert "Feedback recorded" in feedback[0]["text"]
    refine = telegram.handle_update({"message": {"chat": {"id": 1}, "text": "/refine 1"}})
    assert "Refinement queued" in refine[0]["text"]
    time.sleep(0.2)
    assert telegram.unlink()["unlinked"] == 1


def test_integration_api_endpoints(
    app_client, auth: dict[str, str], home: Path, monkeypatch
) -> None:
    import bloggy.services.performance as performance_module

    monkeypatch.setattr(performance_module, "store_key", lambda provider, key: "file")
    monkeypatch.setattr(
        performance_module,
        "get_key",
        lambda provider: "app-pass" if provider == "wordpress" else None,
    )
    research = _research(home / "bloggy.db")
    app_client.app.state.research_service = research
    audio = AudioService(
        config=_config(),
        narrator=_fake_narrator,
        provider_factory=lambda name, config: FakeTTS(),
        assets=LocalAssetStore(home / "assets"),
    )
    app_client.app.state.audio_service = audio
    performance = PerformanceService(
        config=_config(),
        managing_editor=_fake_managing_editor,
        wordpress_factory=lambda cfg: FakeWordPress(),
    )
    app_client.app.state.performance_service = performance
    app_client.app.state.telegram_service = TelegramService(
        config=_config(), research=research, audio=audio, transport=FakeTransport()
    )

    created = app_client.post(
        "/api/v1/runs", headers=auth, json={"topic": "prompt caching", "direct_draft": True}
    )
    run_id = created.json()["id"]
    deadline = time.time() + 5
    detail: dict = {}
    while time.time() < deadline:
        detail = app_client.get(f"/api/v1/runs/{run_id}", headers=auth).json()
        if detail["status"] == "article_ready":
            break
        time.sleep(0.05)
    assert detail["audio"] is None

    script = app_client.post(f"/api/v1/runs/{run_id}/audio/script", headers=auth, json={})
    assert script.status_code == 200
    deadline = time.time() + 5
    while time.time() < deadline:
        body = app_client.get(f"/api/v1/runs/{run_id}/audio", headers=auth).json()
        if body["audio"] and body["audio"]["status"] == "script_ready":
            break
        time.sleep(0.05)
    assert body["audio"]["status"] == "script_ready"
    edited = app_client.patch(
        f"/api/v1/runs/{run_id}/audio/script",
        headers=auth,
        json={"script": "Edited spoken script."},
    )
    assert edited.json()["script"] == "Edited spoken script."
    queued = app_client.post(
        f"/api/v1/runs/{run_id}/audio",
        headers=auth,
        json={"provider": "elevenlabs", "voice": "v1"},
    )
    assert queued.status_code == 201
    deadline = time.time() + 5
    while time.time() < deadline:
        body = app_client.get(f"/api/v1/runs/{run_id}/audio", headers=auth).json()
        if body["audio"] and body["audio"]["status"] == "ready":
            break
        time.sleep(0.05)
    assert body["audio"]["status"] == "ready"
    file_response = app_client.get(f"/api/v1/runs/{run_id}/audio/file", headers=auth)
    assert file_response.status_code == 200
    assert file_response.content == b"ID3fake-audio"
    # The player streams inline; a download is an attachment named after the article.
    assert "attachment" not in file_response.headers.get("content-disposition", "")
    download = app_client.get(f"/api/v1/runs/{run_id}/audio/file?download=1", headers=auth)
    assert download.status_code == 200 and download.content.endswith(b"ID3fake-audio")
    # The download is a ready podcast episode: ID3 tags name the article.
    assert download.content.startswith(b"ID3\x03\x00")
    from bloggy.services.export import file_stem

    title = app_client.get(f"/api/v1/runs/{run_id}", headers=auth).json()["article"]["title"]
    assert title.encode("utf-16")[2:] in download.content
    disposition = download.headers["content-disposition"]
    assert disposition.startswith("attachment")
    assert f"{file_stem(title, run_id)}-narration.mp3" in disposition
    assert not file_stem(title, run_id).startswith("bloggy-run-")
    markdown = app_client.get(f"/api/v1/runs/{run_id}/export", headers=auth)
    assert f'filename="{file_stem(title, run_id)}.md"' in markdown.headers["content-disposition"]

    connected = app_client.post(
        "/api/v1/wordpress/connect",
        headers=auth,
        json={
            "url": "https://site.example",
            "username": "editor",
            "app_password": "app-pass",
            "verify": False,
        },
    )
    assert connected.status_code == 200
    assert connected.json()["connected"] is True
    performance.config = app_client.app.state.performance_service.config
    published = app_client.post(
        f"/api/v1/runs/{run_id}/publish",
        headers=auth,
        json={"target": "wordpress", "mode": "publish"},
    )
    assert published.json()["status"] == "published"

    metrics = app_client.post(
        f"/api/v1/runs/{run_id}/metrics",
        headers=auth,
        json={"views": 100, "clicks": 4, "impressions": 400},
    )
    assert metrics.status_code == 201
    assert metrics.json()["ctr"] == 0.01
    proposals = app_client.post(f"/api/v1/runs/{run_id}/proposals", headers=auth)
    assert proposals.status_code == 200
    proposal_id = proposals.json()["proposals"][0]["id"]
    applied = app_client.post(f"/api/v1/proposals/{proposal_id}/apply", headers=auth)
    assert applied.json()["status"] == "applied"
    digest = app_client.get("/api/v1/digest", headers=auth).json()
    assert digest["totals"]["views"] >= 100

    exported = app_client.post(
        "/api/v1/train/export", headers=auth, json={"format": "jsonl", "status": "approved"}
    )
    assert exported.status_code == 200
    assert exported.json()["records"] >= 1

    link = app_client.post("/api/v1/telegram/link", headers=auth).json()
    assert link["code"]
    status = app_client.get("/api/v1/telegram/status", headers=auth).json()
    assert status["linked"] == []


def test_wp_cli_client_and_service_connect(db: str, home: Path, monkeypatch) -> None:
    from bloggy.providers.wordpress_cli import WordPressCliClient

    bin_dir = home / "bin"
    bin_dir.mkdir()
    wp = bin_dir / "wp"
    wp.write_text(
        "#!/usr/bin/env bash\n"
        'if [ "$1" = "option" ]; then echo "https://cli.example"; exit 0; fi\n'
        'if [ "$1" = "cli" ]; then echo "WP-CLI 2.11.0"; exit 0; fi\n'
        'if [ "$1" = "post" ] && [ "$2" = "create" ]; then cat >/dev/null; echo 55; exit 0; fi\n'
        'if [ "$1" = "post" ] && [ "$2" = "get" ]; then\n'
        '  echo "https://cli.example/?p=55"; exit 0; fi\n'
        'if [ "$1" = "post" ] && [ "$2" = "update" ]; then\n'
        '  cat >/dev/null; echo "Success"; exit 0; fi\n'
        "exit 1\n"
    )
    wp.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{Path('/usr/bin:/bin')}")

    client = WordPressCliClient(path="/var/www/wordpress")
    assert client.site_url() == "https://cli.example"
    assert client.me()["version"].startswith("WP-CLI")
    created = client.publish("Title", "Body", status="draft")
    assert created == {
        "id": 55,
        "link": "https://cli.example/?p=55",
        "status": "draft",
    }
    updated = client.update(55, title="New", content="New body", status="publish")
    assert updated["status"] == "publish"

    research = _research(db)
    run_id = _drafted_run(db, research)
    service = PerformanceService(config=_config())
    status = service.wordpress_connect(mode="cli", path="/var/www/wordpress", validate=True)
    assert status["connected"] is True
    assert status["mode"] == "cli"
    assert status["url"] == "https://cli.example"
    publication = service.publish(run_id, target="wordpress", mode="publish")
    assert publication["status"] == "published"
    assert publication["wp_post_id"] == 55


def test_connectors_api_lists_and_connects_elevenlabs(
    app_client, auth: dict[str, str], monkeypatch
) -> None:
    import bloggy.services.connectors as connectors

    stored: dict[str, str] = {}
    monkeypatch.setattr(
        connectors, "store_key", lambda provider, key: stored.update({provider: key}) or "file"
    )
    monkeypatch.setattr(connectors, "get_key", lambda provider: stored.get(provider))
    monkeypatch.setattr(connectors, "delete_key", lambda provider: stored.pop(provider, None))

    overview = app_client.get("/api/v1/connectors", headers=auth)
    assert overview.status_code == 200
    body = overview.json()
    assert body["elevenlabs"]["configured"] is False
    assert body["elevenlabs"]["env_var"] == "ELEVENLABS_API_KEY"
    assert "wordpress" in body

    connected = app_client.post(
        "/api/v1/connectors/elevenlabs",
        headers=auth,
        json={"api_key": "xi-test-key", "voice": "voice-1"},
    )
    assert connected.status_code == 200
    assert connected.json()["configured"] is True
    assert connected.json()["voice"] == "voice-1"
    assert stored["elevenlabs"] == "xi-test-key"

    disconnected = app_client.delete("/api/v1/connectors/elevenlabs", headers=auth)
    assert disconnected.json()["configured"] is False
    assert "elevenlabs" not in stored


def test_elevenlabs_setup_uses_cli_login_and_key_name(monkeypatch) -> None:
    import bloggy.cli.voice_setup as voice_setup

    stored: dict[str, str] = {}
    calls: list[list[str]] = []

    class Result:
        def __init__(self, returncode: int) -> None:
            self.returncode = returncode

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[-2:] == ["auth", "status"]:
            return Result(1)
        if cmd[-2:] == ["auth", "login"]:
            return Result(0)
        return Result(0)

    monkeypatch.setattr(voice_setup, "get_stored_key", lambda provider: stored.get(provider))
    monkeypatch.setattr(voice_setup, "get_dotenv_key", lambda provider: None)
    monkeypatch.setattr(
        voice_setup, "store_key", lambda provider, key: stored.update({provider: key}) or "file"
    )
    monkeypatch.setattr(voice_setup.shutil, "which", lambda name: "/usr/local/bin/elevenlabs")
    monkeypatch.setattr(voice_setup.subprocess, "run", fake_run)
    monkeypatch.setattr(voice_setup.typer, "prompt", lambda *args, **kwargs: "xi-from-prompt")
    monkeypatch.setattr(voice_setup.typer, "confirm", lambda *args, **kwargs: True)

    result = voice_setup.setup_elevenlabs(interactive=True, use_cli=True)
    assert result["configured"] is True
    assert result["env_var"] == "ELEVENLABS_API_KEY"
    assert stored["elevenlabs"] == "xi-from-prompt"
    assert any(cmd[-2:] == ["auth", "login"] for cmd in calls)

    direct = voice_setup.setup_elevenlabs(interactive=False, api_key="xi-direct")
    assert direct["source"] == "key"
    assert stored["elevenlabs"] == "xi-direct"


def test_wordpress_setup_checks_wp_cli_then_prompts_path(monkeypatch) -> None:
    import bloggy.cli.wordpress_setup as wp_setup

    prompts: list[str] = []

    class Result:
        def __init__(self, returncode: int, stdout: str = "") -> None:
            self.returncode = returncode
            self.stdout = stdout

    def fake_run(cmd, **kwargs):
        if "version" in cmd:
            return Result(0, "WP-CLI 2.11.0")
        if "option" in cmd and "siteurl" in cmd:
            if any(arg.startswith("--path=/var/www/wp") for arg in cmd):
                return Result(0, "https://cli.example")
            return Result(1)
        return Result(1)

    def fake_prompt(label, **kwargs):
        prompts.append(label)
        if label.startswith("Publisher"):
            return "wordpress"
        if label.startswith("WordPress files path"):
            return "/var/www/wp"
        return ""

    monkeypatch.setattr(wp_setup.shutil, "which", lambda name: "/usr/local/bin/wp")
    monkeypatch.setattr(wp_setup.subprocess, "run", fake_run)
    monkeypatch.setattr(wp_setup.typer, "prompt", fake_prompt)

    result = wp_setup.setup_wordpress(_config(), interactive=True)
    assert prompts[0].startswith("Publisher")
    assert result["mode"] == "cli"
    assert result["url"] == "https://cli.example"
    assert result["path"] == "/var/www/wp"


def test_wordpress_setup_falls_back_to_rest(monkeypatch) -> None:
    import webbrowser

    import bloggy.cli.wordpress_setup as wp_setup
    import bloggy.providers.wordpress as wp_provider

    stored: dict[str, str] = {}
    opened: list[str] = []
    # Publisher, site URL, username/email, then a wrong password and the real one.
    answers = iter(
        ["wordpress", "https://rest.example", "me@rest.example", "account-pass",
         "me@rest.example", "abcd efgh ijkl mnop qrst uvwx"]
    )

    class FakeClient:
        def __init__(self, url: str, username: str, password: str) -> None:
            self.password = password

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def identity(self) -> dict:
            if self.password != "abcd efgh ijkl mnop qrst uvwx":
                raise wp_provider.WordPressError("WordPress 401: You are not currently logged in.")
            return {"username": "editor", "can_publish": True, "can_edit": True}

    monkeypatch.setattr(wp_setup.shutil, "which", lambda name: None)
    monkeypatch.setattr(wp_setup, "ensure_wp_cli", lambda: None)
    monkeypatch.setattr(wp_setup.typer, "prompt", lambda *args, **kwargs: next(answers))
    monkeypatch.setattr(wp_setup.typer, "confirm", lambda *args, **kwargs: True)
    monkeypatch.setattr(
        wp_setup, "store_key", lambda provider, key: stored.update({provider: key}) or "file"
    )
    monkeypatch.setattr(
        wp_provider,
        "authorize_application_url",
        lambda url: {
            "site": url,
            "authorize_url": f"{url}/wp-admin/authorize-application.php?app_name=Bloggy",
        },
    )
    monkeypatch.setattr(wp_provider, "WordPressClient", FakeClient)
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url) or True)

    class _Tty:
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr("sys.stdin", _Tty())

    result = wp_setup.setup_wordpress(_config(), interactive=True)
    assert result["mode"] == "rest"
    assert result["url"] == "https://rest.example"
    # The login WordPress reports replaces the email the editor typed.
    assert result["username"] == "editor"
    assert stored["wordpress"] == "abcd efgh ijkl mnop qrst uvwx"
    assert opened and "authorize-application.php" in opened[0]


def test_ensure_wp_cli_falls_back_to_curl(home: Path, monkeypatch) -> None:
    import bloggy.cli.wordpress_setup as wp_setup

    target = home / "bin" / "wp"

    class Result:
        def __init__(self, returncode: int, stdout: str = "") -> None:
            self.returncode = returncode
            self.stdout = stdout

    def fake_which(name):
        return "/usr/bin/curl" if name == "curl" else None

    def fake_run(cmd, **kwargs):
        if cmd[0] == "/usr/bin/curl":
            target.write_text("#!/bin/sh\n")
            return Result(0)
        if cmd[0] == str(target) and "version" in cmd:
            return Result(0, "WP-CLI 2.11.0")
        return Result(1)

    monkeypatch.setattr(wp_setup.shutil, "which", fake_which)
    monkeypatch.setattr(wp_setup.subprocess, "run", fake_run)

    installed = wp_setup.ensure_wp_cli()
    assert installed == str(target)
    assert target.exists()


def test_editing_script_after_synthesis_keeps_finished_audio(db: str, home: Path) -> None:
    run_id = _drafted_run(db)
    service = AudioService(
        config=_config(),
        narrator=_fake_narrator,
        provider_factory=lambda name, config: FakeTTS(),
        assets=LocalAssetStore(home / "assets"),
    )
    service.start_synthesis(run_id, provider="elevenlabs", voice="v1", script="First take.")
    ready = _wait_audio(service, run_id, "ready")
    edited = service.update_script(run_id, "Second take, tighter.")
    assert edited["id"] != ready["id"]
    assert edited["status"] == "script_ready"
    path, _ = service.file_path(run_id)
    assert path
    from bloggy.services.research import ResearchService

    detail_audio = ResearchService(config=_config()).get_run(run_id)["audio"]
    assert detail_audio["has_audio"] is True
    assert detail_audio["ready_id"] == ready["id"]
    api_audio = service.get_audio(run_id)["audio"]
    assert api_audio["has_audio"] is True
    assert api_audio["ready_id"] == ready["id"]


def test_audio_requires_consent_and_rechecks_generated_cost(db: str, home: Path) -> None:
    run_id = _drafted_run(db)

    no_consent = AudioService(
        config=Config(
            provider="anthropic",
            model="test-model",
            defaults=Defaults(auto_refine=False),
            voice_consent=False,
        ),
    )
    with pytest.raises(InvalidState, match="consent"):
        no_consent.start_synthesis(run_id, provider="elevenlabs", voice="v1", script="hi")

    class FailingProvider:
        def synthesize(self, script, voice, fmt):
            raise AssertionError("should not synthesize")

    consenting = AudioService(
        config=Config(
            provider="anthropic",
            model="test-model",
            defaults=Defaults(auto_refine=False, cost_cap_usd=0.2),
            voice_consent=True,
        ),
        narrator=lambda **kwargs: ("long narration " * 100, {"cost_usd": 0.0}),
        provider_factory=lambda name, config: FailingProvider(),
    )
    consenting.start_synthesis(run_id, provider="elevenlabs", voice="v1")
    failed = _wait_audio(consenting, run_id, "failed")
    assert "cost cap" in (failed["error"] or "")


def test_refresh_all_metrics_sweeps_live_posts_and_skips_unchanged_learning(db: str) -> None:
    research = _research(db)
    live_run = _drafted_run(db, research)
    draft_run = _drafted_run(db, research)
    wp = FakeWordPress(metrics={"views": 50, "clicks": 2, "impressions": 200})
    config = _config()
    config.wordpress_url = "https://site.example"
    config.wordpress_username = "editor"
    service = PerformanceService(
        config=config,
        managing_editor=_fake_managing_editor,
        wordpress_factory=lambda cfg: wp,
    )
    service.publish(live_run, target="wordpress", mode="publish")
    service.publish(draft_run, target="wordpress", mode="draft")

    first = service.refresh_all_metrics()
    # Only the live post is swept; WordPress drafts have no traffic to learn from.
    assert first["posts"] == 1 and first["refreshed"] == 1 and first["failed"] == 0
    assert first["learned"] == 1
    assert first["results"][0]["run_id"] == live_run

    # Same numbers again: metrics are stored, but no duplicate learning note.
    second = service.refresh_all_metrics()
    assert second["refreshed"] == 1 and second["learned"] == 0
    assert second["results"][0]["learning_skipped"] == "unchanged since last reading"
    assert len(service.metrics(live_run)["history"]) == 2

    # Traffic moved: a new learning signal is recorded.
    wp.metrics = {"views": 80, "clicks": 3, "impressions": 260}
    third = service.refresh_all_metrics()
    assert third["learned"] == 1
    perf_notes = [
        item
        for item in research.get_run(live_run)["draft_feedback"]
        if item["categories"] == ["performance"]
    ]
    assert len(perf_notes) == 2

    # A failing post is reported without stopping the sweep.
    wp.metrics = None
    failed = service.refresh_all_metrics()
    assert failed["failed"] == 1 and failed["results"][0]["ok"] is False
    assert "analytics are not available" in failed["results"][0]["error"]


def test_wordpress_sign_in_verifies_publishing_and_stores_login(
    db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bloggy.core.config import load_config
    from bloggy.core.secrets import get_key
    from bloggy.providers import wordpress as wp_provider
    from bloggy.providers.wordpress import WordPressError

    # The approval page comes from the site's REST index (WordPress.com advertises it).
    def fake_get(url, **kwargs):
        assert url == "https://blog.example/wp-json/"
        return httpx.Response(
            200,
            json={
                "url": "https://blog.example",
                "authentication": {
                    "application-passwords": {
                        "endpoints": {
                            "authorization": "https://blog.example/wp-admin/authorize-application.php"
                        }
                    }
                },
            },
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(wp_provider.httpx, "get", fake_get)
    service = PerformanceService(config=_config(), managing_editor=_fake_managing_editor)
    info = service.wordpress_authorize("blog.example")
    assert info["site"] == "https://blog.example"
    assert info["authorize_url"].startswith(
        "https://blog.example/wp-admin/authorize-application.php?app_name=Bloggy&app_id="
    )

    identities = {
        "abcdefghijklmnopqrstuvwx": {
            "username": "maniceet",
            "roles": ["administrator"],
            "can_publish": True,
            "can_edit": True,
        },
        "draftonlyapppassword1234": {
            "username": "contrib",
            "roles": ["contributor"],
            "can_publish": False,
            "can_edit": True,
        },
        "subscriberapppassword123": {
            "username": "reader",
            "roles": ["subscriber"],
            "can_publish": False,
            "can_edit": False,
        },
    }

    class FakeRest:
        def __init__(self, url: str, username: str, password: str) -> None:
            self.password = password.replace(" ", "")

        def identity(self) -> dict:
            if self.password not in identities:
                raise WordPressError(
                    "WordPress 401: You are not currently logged in.",
                    body={"code": "rest_not_logged_in"},
                )
            return identities[self.password]

        def close(self) -> None:
            pass

    service.wordpress_rest_client = FakeRest

    # An account password (not an Application Password) is refused with guidance, unsaved.
    with pytest.raises(ValueError, match="doesn't look like an Application Password"):
        service.wordpress_connect(
            "https://blog.example", "me@example.com", "my-account-pass", validate=True
        )
    assert get_key("wordpress") in (None, "")

    # A real Application Password signs in by email and stores the WordPress login.
    status = service.wordpress_connect(
        "https://blog.example", "me@example.com", "abcd efgh ijkl mnop qrst uvwx", validate=True
    )
    assert status["connected"] is True
    assert status["identity"]["username"] == "maniceet"
    assert "warning" not in status
    assert load_config().wordpress_username == "maniceet"

    # A contributor can connect but is warned they can only save drafts.
    draft_only = service.wordpress_connect(
        "https://blog.example", "contrib", "draftonlyapppassword1234", validate=True
    )
    assert "only save drafts" in draft_only["warning"]

    # A user who cannot write posts at all is refused.
    with pytest.raises(ValueError, match="cannot write posts"):
        service.wordpress_connect(
            "https://blog.example", "reader", "subscriberapppassword123", validate=True
        )


def test_wordpress_identity_falls_back_when_edit_context_is_refused() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("context") == "edit":
            return httpx.Response(
                403,
                json={"code": "rest_forbidden_context", "message": "Sorry, not allowed."},
            )
        return httpx.Response(200, json={"id": 3, "slug": "author", "name": "Author"})

    client = WordPressClient(
        "https://site.example",
        "author",
        "xxxx",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    identity = client.identity()
    # A slug is not a login: never return it as the username.
    assert identity["username"] is None
    assert identity["slug"] == "author"
    assert identity["can_publish"] is None

    def logged_out(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401, json={"code": "rest_not_logged_in", "message": "You are not logged in."}
        )

    client = WordPressClient(
        "https://site.example",
        "author",
        "xxxx",
        client=httpx.Client(transport=httpx.MockTransport(logged_out)),
    )
    from bloggy.providers.wordpress import WordPressError

    with pytest.raises(WordPressError, match="401"):
        client.identity()

    # Transport and server errors raise at once instead of retrying the public profile.
    calls: list[str] = []

    def server_error(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(503, json={"code": "unavailable", "message": "Down"})

    client = WordPressClient(
        "https://site.example",
        "author",
        "xxxx",
        client=httpx.Client(transport=httpx.MockTransport(server_error)),
    )
    with pytest.raises(WordPressError, match="503"):
        client.identity()
    assert len(calls) == 1


def test_wordpress_check_reports_readiness_before_publishing(db: str) -> None:
    from bloggy.core.config import load_config, save_config
    from bloggy.core.secrets import store_key
    from bloggy.providers.wordpress import WordPressError

    state = {"mode": "ok", "calls": 0}

    class FakeRest:
        def identity(self) -> dict:
            state["calls"] += 1
            if state["mode"] == "rejected":
                raise WordPressError(
                    "WordPress 401: You are not currently logged in.",
                    body={"code": "rest_not_logged_in"},
                )
            if state["mode"] == "down":
                raise WordPressError("Could not reach https://blog.example: timed out")
            return {
                "username": "maniceet",
                "can_publish": state["mode"] == "ok",
                "can_edit": True,
            }

        def close(self) -> None:
            pass

    service = PerformanceService(
        config=_config(),
        managing_editor=_fake_managing_editor,
        wordpress_factory=lambda cfg: FakeRest(),
    )
    # The connect path verifies through this client instead of the network.
    service.wordpress_rest_client = lambda url, user, password: FakeRest()

    # Not connected: a plain-language problem, no network call.
    first = service.wordpress_check()
    assert first["ok"] is False and first["reason"] == "not_connected"
    assert "not connected" in first["problem"]
    assert state["calls"] == 0

    config = load_config()
    config.wordpress_url = "https://blog.example"
    config.wordpress_username = "maniceet"
    save_config(config)
    store_key("wordpress", "abcd efgh ijkl mnop qrst uvwx")

    ready = service.wordpress_check(refresh=True)
    assert ready["ok"] is True and ready["can_publish"] is True and ready["problem"] is None
    assert ready["username"] == "maniceet"
    # Cached: the publish panel can ask on every visit without re-testing the site.
    assert service.wordpress_check() == ready
    assert state["calls"] == 1

    # A changed password (e.g. from another process) misses the cache.
    store_key("wordpress", "zzzz zzzz zzzz zzzz zzzz zzzz")
    service.wordpress_check()
    assert state["calls"] == 2

    state["mode"] = "draft_only"
    draft_only = service.wordpress_check(refresh=True)
    assert draft_only["ok"] is True and draft_only["can_publish"] is False
    assert draft_only["reason"] == "role"
    assert "only save drafts" in draft_only["problem"]

    state["mode"] = "rejected"
    rejected = service.wordpress_check(refresh=True)
    assert rejected["ok"] is False and rejected["reason"] == "auth"
    assert "Sign in again" in rejected["problem"]
    # Re-connecting clears the cached rejection immediately.
    calls_before = state["calls"]
    state["mode"] = "ok"
    service.wordpress_connect(
        "https://blog.example",
        "maniceet",
        "abcd efgh ijkl mnop qrst uvwx",
        validate=True,
    )
    after_connect = state["calls"]
    assert after_connect == calls_before + 1  # the connect verification
    assert service.wordpress_check()["ok"] is True
    assert state["calls"] == after_connect + 1  # the check re-queried, not cached
    # Disconnecting clears it too.
    service.wordpress_disconnect()
    assert service.wordpress_check()["reason"] == "not_connected"

    # An unreachable site is "unverified", not a rejected sign-in, and is not cached.
    service.wordpress_connect(
        "https://blog.example",
        "maniceet",
        "abcd efgh ijkl mnop qrst uvwx",
        validate=True,
    )
    state["mode"] = "down"
    down = service.wordpress_check(refresh=True)
    assert down["ok"] is None and down["reason"] == "unreachable"
    assert "Could not reach" in down["problem"]
    calls = state["calls"]
    service.wordpress_check()
    assert state["calls"] == calls + 1


def test_wordpress_check_supports_wp_cli_without_identity(
    db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import bloggy.services.performance as performance_module
    from bloggy.core.config import load_config, save_config

    monkeypatch.setattr(performance_module, "_resolve_wp_bin", lambda cfg: "/usr/bin/wp")

    class FakeCli:
        def __init__(self) -> None:
            self.me_calls = 0

        def me(self) -> dict:
            self.me_calls += 1
            return {"url": "https://blog.example", "version": "WP-CLI 2.11.0"}

        def close(self) -> None:
            pass

    cli = FakeCli()
    service = PerformanceService(
        config=_config(),
        managing_editor=_fake_managing_editor,
        wordpress_factory=lambda cfg: cli,
    )
    config = load_config()
    config.wordpress_mode = "cli"
    config.wordpress_url = "https://blog.example"
    config.wordpress_path = "/var/www/wordpress"
    save_config(config)
    result = service.wordpress_check()
    assert result["ok"] is True and result["can_publish"] is True
    assert result["mode"] == "cli" and result["reason"] is None
    assert cli.me_calls == 1


def test_wordpress_authorize_uses_home_for_rest_base(monkeypatch) -> None:
    from bloggy.providers import wordpress as wp_provider

    def fake_get(url, **kwargs):
        return httpx.Response(
            200,
            json={
                "home": "https://example.com",
                "url": "https://example.com/wp",
                "authentication": {"application-passwords": {"endpoints": {}}},
            },
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(wp_provider.httpx, "get", fake_get)
    info = wp_provider.authorize_application_url("example.com")
    # REST lives under home; the wp-admin approval page lives under siteurl.
    assert info["site"] == "https://example.com"
    assert info["authorize_url"].startswith(
        "https://example.com/wp/wp-admin/authorize-application.php?"
    )


_FAQ_JSON_LD = (
    '<script type="application/ld+json">\n'
    '{"@context":"https://schema.org","@type":"FAQPage","mainEntity":[\n'
    '{"@type":"Question","name":"Why does order matter?",'
    '"acceptedAnswer":{"@type":"Answer","text":"A cache matches an exact prefix."}}]}\n'
    "</script>"
)


def test_script_blocks_are_stripped_but_code_samples_survive() -> None:
    from bloggy.services.export import (
        display_markdown,
        extract_structured_data,
        strip_script_blocks,
    )

    markdown = (
        "Wrap it in `<script>` tags when you must.\n\n"
        "```html\n<script>console.log('kept')</script>\n```\n\n"
        f"## FAQ\n\n**Why?** Because.\n\n{_FAQ_JSON_LD}\n\n"
        "An unclosed <script> tag must not swallow the rest.\n"
    )
    cleaned = strip_script_blocks(markdown)
    assert "ld+json" not in cleaned and "FAQPage" not in cleaned
    # Inline mentions, code samples and unclosed tags are left alone.
    assert "`<script>` tags when you must" in cleaned
    assert "<script>console.log('kept')</script>" in cleaned
    assert "An unclosed <script> tag must not swallow the rest." in cleaned
    assert "**Why?** Because." in cleaned
    assert "ld+json" not in display_markdown(markdown)

    data = extract_structured_data(markdown)
    assert len(data) == 1 and data[0]["@type"] == "FAQPage"
    # Invalid JSON-LD is skipped rather than raising.
    assert extract_structured_data('<script type="application/ld+json">{oops</script>') == []
    assert strip_script_blocks("No scripts here.") == "No scripts here."


def test_json_ld_never_reaches_readers_wordpress_or_the_narrator(db: str, home: Path) -> None:
    import zipfile
    from io import BytesIO

    from bloggy.core.db import session_scope
    from bloggy.core.repositories import ArticleRepository

    assets = LocalAssetStore(home / "assets")
    research = _research(db, assets=assets)
    run_id = _drafted_run(db, research)
    with session_scope() as session:
        article = ArticleRepository(session).get_for_run(run_id)
        assert article is not None
        head, sep, tail = article.markdown.rpartition("<!-- /bloggy:block -->")
        assert sep, "expected a closing block marker in the drafted article"
        article.markdown = f"{head}\n\n{_FAQ_JSON_LD}\n{sep}{tail}"
        session.commit()

    # The page view: no section shows the script as body text, and neither does the
    # whole-article text used when an older version is picked.
    detail = research.get_run(run_id)
    assert all("ld+json" not in sec["markdown"] for sec in detail["article"]["sections"])
    assert all("FAQPage" not in sec["text"] for sec in detail["article"]["sections"])
    assert "ld+json" not in detail["article"]["display_markdown"]
    assert "bloggy:block" not in detail["article"]["display_markdown"]
    assert "Why order matters" in detail["article"]["display_markdown"]

    # WordPress: the post body carries neither a script nor its escaped text.
    wp = FakeWordPress()
    config = _config()
    config.wordpress_url = "https://site.example"
    config.wordpress_username = "editor"
    performance = PerformanceService(
        config=config,
        managing_editor=_fake_managing_editor,
        wordpress_factory=lambda cfg: wp,
        assets=assets,
    )
    published = performance.publish(run_id, target="wordpress", mode="draft")
    assert published["status"] == "draft"
    html = wp.published[0][1]
    assert "script" not in html and "ld+json" not in html and "FAQPage" not in html
    assert "Why order matters" in html

    # Exports: clean Markdown, with the structured data shipped as its own bundle file.
    assert "ld+json" not in research.export_article(run_id)
    with zipfile.ZipFile(BytesIO(research.export_bundle(run_id)), "r") as archive:
        assert "ld+json" not in archive.read("article.md").decode()
        schema = json.loads(archive.read("seo/structured-data.json"))
        assert schema["@type"] == "FAQPage"
        metadata = json.loads(archive.read("metadata.json"))
        assert metadata["structured_data"] == {
            "file": "seo/structured-data.json",
            "types": ["FAQPage"],
        }

    # The narrator is handed the readable article, not the JSON.
    captured: dict = {}

    def narrator(**kwargs):
        captured.update(kwargs)
        return _fake_narrator(**kwargs)

    audio = AudioService(
        config=_config(),
        narrator=narrator,
        provider_factory=lambda name, cfg: FakeTTS(),
        assets=assets,
    )
    audio.start_synthesis(run_id, provider="elevenlabs", voice="v1")
    _wait_audio(audio, run_id, "ready")
    assert "ld+json" not in json.dumps(captured, default=str)
    assert "FAQPage" not in json.dumps(captured, default=str)


def test_file_stem_names_downloads_after_the_article() -> None:
    from bloggy.services.export import MAX_FILE_STEM, file_stem

    assert file_stem("Decision Trees: Entropy vs. Gini, by Hand!", 3) == (
        "decision-trees-entropy-vs-gini-by-hand"
    )
    assert file_stem("Café crème — naïve résumé", 1) == "cafe-creme-naive-resume"
    long = file_stem("word " * 40, 2)
    assert len(long) <= MAX_FILE_STEM and not long.endswith("-")
    assert file_stem("x" * 90, 4) == "x" * MAX_FILE_STEM
    # Nothing usable falls back to the run number; never an empty or path-like name.
    assert file_stem("", 5) == "bloggy-run-5"
    assert file_stem("日本語のタイトル", 6) == "bloggy-run-6"
    assert file_stem("../../etc/passwd", 7) == "etc-passwd"
    # A cut-short title does not end on a joining word.
    assert file_stem(
        "How Decision Trees Work: Entropy vs Gini, Worked by Hand and Checked in scikit-learn",
        4,
    ) == "how-decision-trees-work-entropy-vs-gini-worked-by-hand"
    assert file_stem("The", 8) == "the"


def test_stats_refresh_on_a_schedule_for_live_posts(db: str) -> None:
    from datetime import UTC, datetime, timedelta

    research = _research(db)
    live_run = _drafted_run(db, research)
    wp = FakeWordPress(metrics={"views": 50, "clicks": 2, "impressions": 200})
    config = _config(metrics_refresh_hours=12)
    config.wordpress_url = "https://site.example"
    config.wordpress_username = "editor"
    service = PerformanceService(
        config=config,
        managing_editor=_fake_managing_editor,
        wordpress_factory=lambda cfg: wp,
    )
    # Nothing live yet: nothing to pull.
    assert service.metrics_schedule()["due"] is False
    service.publish(live_run, target="wordpress", mode="publish")
    # A live post that was never measured is due straight away.
    first = service.metrics_schedule()
    assert first["due"] is True and first["last_at"] is None

    service.refresh_all_metrics(auto=True)
    after = service.metrics_schedule()
    assert after["due"] is False and after["last_auto"] is True
    next_at = datetime.fromisoformat(after["next_at"])
    last_at = datetime.fromisoformat(after["last_at"])
    assert next_at - last_at == timedelta(hours=12)
    # Twelve hours later the next pull is due.
    assert service.metrics_schedule(now=next_at + timedelta(minutes=1))["due"] is True
    assert service.digest()["metrics_schedule"]["every_hours"] == 12

    # Turning it off stops the timer from pulling.
    service.config.defaults.metrics_refresh_hours = 0
    off = service.metrics_schedule(now=datetime.now(UTC) + timedelta(days=2))
    assert off["enabled"] is False and off["due"] is False


def test_metrics_fall_back_to_jetpack_stats_when_the_plugin_is_missing() -> None:
    routes_index = {
        "routes": {
            "/jetpack/v4/stats-app/sites/213961192/stats/(?P<resource>[\\-\\w]+)": {},
            "/jetpack/v4/stats-app/sites/213961192/posts/(?P<resource_id>[\\d]+)": {},
        }
    }
    post_stats = {
        "date": "2026-12-20",
        "years": {"2026": {"11": 12, "12": 40}},
        "like_count": 3,
        "discussion": {"comment_count": 2},
    }
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path == "/wp-json/bloggy/v1/stats/7":
            return httpx.Response(404, json={"code": "rest_no_route"})
        if request.url.path == "/wp-json/jetpack/v4/stats-app":
            return httpx.Response(200, json=routes_index)
        if request.url.path == "/wp-json/jetpack/v4/stats-app/sites/213961192/stats/post/7":
            return httpx.Response(200, json=post_stats)
        return httpx.Response(404, json={})

    client = WordPressClient(
        "https://site.example",
        "editor",
        "app-pass",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    stats = client.fetch_metrics(7)
    assert stats is not None
    assert stats["views"] == 52 and stats["likes"] == 3 and stats["comments"] == 2
    assert stats["source"] == "jetpack"
    assert "/wp-json/bloggy/v1/stats/7" in seen
    assert "/wp-json/jetpack/v4/stats-app/sites/213961192/stats/post/7" in seen

    # A site with neither source returns None (metrics stay manual).
    bare = WordPressClient(
        "https://site.example",
        "editor",
        "app-pass",
        client=httpx.Client(
            transport=httpx.MockTransport(lambda request: httpx.Response(404, json={}))
        ),
    )
    assert bare.fetch_metrics(7) is None

    # Jetpack refusing the sign-in says so plainly instead of claiming no analytics exist.
    def refusing(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/wp-json/jetpack/v4/stats-app":
            return httpx.Response(200, json=routes_index)
        if request.url.path.endswith("/stats/post/7"):
            return httpx.Response(403, json={"code": "rest_forbidden", "message": "Sorry"})
        return httpx.Response(404, json={})

    denied = WordPressClient(
        "https://site.example",
        "editor",
        "app-pass",
        client=httpx.Client(transport=httpx.MockTransport(refusing)),
    )
    with pytest.raises(WordPressError, match="Jetpack Stats on this site refused"):
        denied.fetch_metrics(7)


def test_jetpack_likes_and_comments_show_in_the_metrics_and_the_learning_note(
    db: str,
) -> None:
    research = _research(db)
    run_id = _drafted_run(db, research)

    class _JetpackWordPress(FakeWordPress):
        def fetch_metrics(self, post_id: int) -> dict:
            return {"views": 60, "clicks": 0, "impressions": 0, "likes": 4, "comments": 2}

    config = _config()
    config.wordpress_url = "https://site.example"
    config.wordpress_username = "editor"
    service = PerformanceService(
        config=config,
        managing_editor=_fake_managing_editor,
        wordpress_factory=lambda cfg: _JetpackWordPress(),
    )
    service.publish(run_id, target="wordpress", mode="publish")
    refreshed = service.refresh_metrics(run_id)
    assert refreshed["views"] == 60
    metric = service.metrics(run_id)["latest"]
    assert metric["likes"] == 4 and metric["comments"] == 2
    notes = [
        item
        for item in research.get_run(run_id)["draft_feedback"]
        if item["categories"] == ["performance"]
    ]
    assert "60 views, 4 likes, 2 comments." in notes[-1]["comment"]
    # The note says what the post carried, so the Refiner can compare packaging across posts.
    assert "The post went out as text only." in notes[-1]["comment"]
    assert notes[-1]["weight_meta"]["packaging"] == {
        "video_on_top": False,
        "video_voiced": False,
        "narration_player": False,
        "figures": 0,
        "format": "text",
    }


def test_packaging_sentence_names_what_the_post_carried() -> None:
    from bloggy.services.performance import _packaging_sentence

    assert _packaging_sentence(
        {"video_on_top": True, "video_voiced": True, "narration_player": False, "figures": 2}
    ) == "The post went out with the narrated video on top and 2 figures."
    assert _packaging_sentence(
        {"video_on_top": False, "video_voiced": False, "narration_player": True, "figures": 1}
    ) == "The post went out with the narration player on top and 1 figure."
    assert _packaging_sentence(
        {"video_on_top": True, "video_voiced": False, "narration_player": True, "figures": 0}
    ) == "The post went out with the silent video on top and the narration player."


def test_wordpress_players_carry_a_caption_with_their_running_time() -> None:
    from bloggy.services.performance import _wordpress_audio_block, _wordpress_video_block

    audio = _wordpress_audio_block("https://s.example/a.mp3", 5, 372.0)
    assert '<figcaption class="wp-element-caption">Listen to this article (6 min).' in audio
    assert "Listen to this article.</figcaption>" in _wordpress_audio_block("https://s/a.mp3")
    assert "(1 min)" in _wordpress_audio_block("https://s/a.mp3", None, 20.0)
    video = _wordpress_video_block("https://s/v.mp4", 7, None, 185.0, True)
    assert "Watch the narrated explainer (3 min).</figcaption>" in video
    assert "Watch the explainer.</figcaption>" in _wordpress_video_block("https://s/v.mp4")


def test_scheduled_wordpress_posts_go_live_at_their_time_and_then_teach(db: str) -> None:
    from datetime import UTC, datetime, timedelta

    from bloggy.core.db import session_scope as _session_scope
    from bloggy.core.repositories import PublicationRepository

    research = _research(db)
    run_id = _drafted_run(db, research)

    class _SchedulingWordPress(FakeWordPress):
        def __init__(self) -> None:
            super().__init__()
            self.calls: list[tuple[str, str, dict]] = []

        def publish(self, title, content, status="draft", **kwargs):
            self.calls.append(("publish", status, kwargs))
            return {"id": 42, "link": "https://site.example/post-42", "status": status}

        def update(self, post_id, *, title, content, status, **kwargs):
            self.calls.append(("update", status, kwargs))
            return {"id": post_id, "link": "https://site.example/post-42", "status": status}

    wp = _SchedulingWordPress()
    cfg = _config()
    cfg.wordpress_url = "https://site.example"
    cfg.wordpress_username = "editor"
    perf = PerformanceService(
        config=cfg, managing_editor=_fake_managing_editor, wordpress_factory=lambda c: wp
    )

    with pytest.raises(ValueError, match="future"):
        perf.publish(
            run_id, mode="schedule", publish_at=datetime.now(UTC) - timedelta(hours=1)
        )
    when = (datetime.now(UTC) + timedelta(days=2)).replace(microsecond=0)
    pub = perf.publish(run_id, mode="schedule", publish_at=when)
    assert pub["status"] == "scheduled"
    assert wp.calls[-1][1] == "future"
    assert wp.calls[-1][2]["date_gmt"] == when.strftime("%Y-%m-%dT%H:%M:%S")
    detail = research.get_run(run_id)
    assert detail["publication"]["status"] == "scheduled"
    # Not live yet: no publishing signal, and the stats sweep leaves it alone.
    assert not any(f["verdict"] == "published" for f in detail["draft_feedback"])
    assert perf.promote_due_scheduled() == []

    # Saving changes keeps the post scheduled for the same time.
    kept = perf.publish(run_id, mode="draft")
    assert kept["status"] == "scheduled"
    assert wp.calls[-1][0] == "update" and wp.calls[-1][1] == "future"
    assert wp.calls[-1][2]["date_gmt"] == when.strftime("%Y-%m-%dT%H:%M:%S")

    # Once the time has passed, Bloggy counts it as published and learns from it.
    with _session_scope() as session:
        repo = PublicationRepository(session)
        row = repo.latest_wordpress_for_run(run_id)
        repo.update(row, published_at=datetime.now(UTC) - timedelta(minutes=5))
    assert perf.promote_due_scheduled() == [run_id]
    detail = research.get_run(run_id)
    assert detail["publication"]["status"] == "published"
    assert sum(1 for f in detail["draft_feedback"] if f["verdict"] == "published") == 1
    assert perf.promote_due_scheduled() == []

    # A live post cannot be scheduled again.
    with pytest.raises(InvalidState, match="already live"):
        perf.publish(run_id, mode="schedule", publish_at=when)


def test_publishing_a_scheduled_post_now_moves_its_date(db: str) -> None:
    from datetime import UTC, datetime, timedelta

    research = _research(db)
    run_id = _drafted_run(db, research)
    seen: list[tuple[str, dict]] = []

    class _WP(FakeWordPress):
        def update(self, post_id, *, title, content, status, **kwargs):
            seen.append((status, kwargs))
            return {"id": post_id, "link": "https://site.example/post-42", "status": status}

    cfg = _config()
    cfg.wordpress_url = "https://site.example"
    cfg.wordpress_username = "editor"
    perf = PerformanceService(
        config=cfg, managing_editor=_fake_managing_editor, wordpress_factory=lambda c: _WP()
    )
    perf.publish(run_id, mode="schedule", publish_at=datetime.now(UTC) + timedelta(days=1))
    now_pub = perf.publish(run_id, mode="publish")
    assert now_pub["status"] == "published"
    status, kwargs = seen[-1]
    assert status == "publish" and kwargs["date_gmt"] <= datetime.now(UTC).strftime(
        "%Y-%m-%dT%H:%M:%S"
    )


def test_wordpress_clients_send_the_schedule_date() -> None:
    from bloggy.providers.wordpress import WordPressClient
    from bloggy.providers.wordpress_cli import WordPressCliClient

    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"id": 9, "link": "https://site.example/p/9"})

    rest = WordPressClient(
        "site.example", "u", "p", client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    rest.publish("T", "C", status="future", date_gmt="2026-12-24T08:00:00")
    rest.update(9, status="future", date_gmt="2026-12-25T08:00:00")
    assert bodies[0]["status"] == "future" and bodies[0]["date_gmt"] == "2026-12-24T08:00:00"
    assert bodies[1]["date_gmt"] == "2026-12-25T08:00:00"

    calls: list[tuple] = []
    cli = WordPressCliClient(path="/var/www/wp")
    cli._run = lambda *args, **kwargs: calls.append(args) or "55"  # type: ignore[method-assign]
    cli._post_url = lambda post_id: f"https://cli.example/?p={post_id}"  # type: ignore[method-assign]
    cli.publish("T", "C", status="future", date_gmt="2026-12-24T08:00:00")
    assert "--post_date_gmt=2026-12-24 08:00:00" in calls[0]


def test_elevenlabs_connects_from_the_key_in_dotenv(
    app_client, auth: dict[str, str], home: Path, monkeypatch
) -> None:
    import bloggy.services.connectors as connectors

    monkeypatch.delenv("BLOGGY_IGNORE_DOTENV", raising=False)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.setattr(connectors, "get_stored_key", lambda provider: None)
    monkeypatch.setattr(connectors, "get_key", lambda provider: "xi-from-dotenv")
    found: dict[str, tuple[str, Path] | None] = {"value": None}
    monkeypatch.setattr(connectors, "get_dotenv_key", lambda provider: found["value"])
    stored: dict[str, str] = {}
    monkeypatch.setattr(
        connectors, "store_key", lambda provider, key: stored.update({provider: key}) or "file"
    )

    # Nothing to pick up yet: the error says where the key can live.
    missing = app_client.post(
        "/api/v1/connectors/elevenlabs", headers=auth, json={"from_dotenv": True}
    )
    assert missing.status_code == 400
    assert "No ELEVENLABS_API_KEY found in a .env file" in missing.json()["detail"]

    env_file = home / ".env"
    env_file.write_text("ELEVENLABS_API_KEY=xi-from-dotenv\n")
    found["value"] = ("xi-from-dotenv", env_file)
    overview = app_client.get("/api/v1/connectors", headers=auth).json()["elevenlabs"]
    assert overview["source"] == "dotenv" and overview["dotenv_path"] == str(env_file)

    connected = app_client.post(
        "/api/v1/connectors/elevenlabs",
        headers=auth,
        json={"from_dotenv": True, "voice": "voice-9"},
    )
    assert connected.status_code == 200
    body = connected.json()
    assert body["configured"] is True and body["source"] == "dotenv"
    assert body["voice"] == "voice-9" and body["dotenv_path"] == str(env_file)
    # The key stays in .env; nothing is copied into the keychain.
    assert "elevenlabs" not in stored
    from bloggy.core.config import load_config

    assert load_config().tts_provider == "elevenlabs"


def test_elevenlabs_voice_id_is_picked_up_from_env(home: Path, monkeypatch) -> None:
    import bloggy.core.secrets as secrets
    from bloggy.core.config import Config
    from bloggy.core.secrets import default_tts_voice
    from bloggy.services.audio import AudioService
    from bloggy.services.connectors import elevenlabs_status

    # Only look in this test's .env, not the developer's project .env.
    monkeypatch.setattr(secrets, "_dotenv_candidates", lambda: [home / ".env"])
    monkeypatch.delenv("BLOGGY_IGNORE_DOTENV", raising=False)
    monkeypatch.delenv("ELEVENLABS_VOICE_ID", raising=False)
    # A configured voice always wins.
    assert default_tts_voice("elevenlabs", "voice-config") == "voice-config"
    assert default_tts_voice("fish", None) == ""
    # ELEVENLABS_VOICE_ID from the environment or .env stands in when none is configured.
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", "voice-env")
    assert default_tts_voice("elevenlabs", None) == "voice-env"
    assert default_tts_voice("fish", None) == ""
    monkeypatch.delenv("ELEVENLABS_VOICE_ID")
    (home / ".env").write_text("ELEVENLABS_VOICE_ID=voice-dotenv\n")
    assert default_tts_voice("elevenlabs", "") == "voice-dotenv"
    assert AudioService._default_voice("elevenlabs") == "voice-dotenv"

    status = elevenlabs_status()
    assert status["voice"] == "voice-dotenv"
    assert status["voice_source"] == "ELEVENLABS_VOICE_ID"
    cfg = Config(tts_voice="voice-config")
    assert default_tts_voice("elevenlabs", cfg.tts_voice) == "voice-config"
