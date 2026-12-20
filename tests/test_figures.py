"""Figures: images the drafter asks for, made by an OpenRouter image model or by Manim."""

from __future__ import annotations

import base64
import io
import json
import time
import zipfile
from pathlib import Path

import httpx
import pytest
from fakes import (
    FakeSearch,
    fake_drafter_factory,
    fake_figures,
    fake_refiner_factory,
    fake_researcher_factory,
    fake_seo_factory,
)

from bloggy.core.assets import LocalAssetStore
from bloggy.core.config import Config, Defaults
from bloggy.core.db import session_scope
from bloggy.core.repositories import ArticleRepository, EventRepository, FigureRepository
from bloggy.providers.images import (
    DEFAULT_IMAGE_MODEL,
    ImageError,
    ImageResult,
    OpenRouterImageClient,
)
from bloggy.services.export import figure_keys_in, resolve_figure_refs
from bloggy.services.figures import FigureService
from bloggy.services.performance import PerformanceService
from bloggy.services.research import NotFound, ResearchService
from bloggy.video.compiler import compile_storyboard
from bloggy.video.renderer import RenderOutput

PNG = b"\x89PNG\r\n\x1a\nfake-figure"


def _config(**defaults) -> Config:
    return Config(
        provider="anthropic",
        model="test-model",
        decision_model="",
        defaults=Defaults(auto_refine=False, **defaults),
    )


class FakeImageClient:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[dict] = []

    def generate(self, prompt: str, *, model: str, aspect_ratio: str = "16:9", **kwargs):
        self.calls.append({"prompt": prompt, "model": model, "aspect_ratio": aspect_ratio})
        if self.error:
            raise self.error
        return ImageResult(data=PNG, media_type="image/png", cost_usd=0.04, model=model)


class FakeStillRenderer:
    def __init__(self) -> None:
        self.sources: list[str] = []

    def render(self, *, source, quality, timeout, cancel, config_quality, still, **kwargs):
        assert still is True
        self.sources.append(source)
        work = Path(__import__("tempfile").mkdtemp())
        path = work / "figure.png"
        path.write_bytes(b"\x89PNG\r\n\x1a\nmanim-still")
        return RenderOutput(path=path, log="ok", work_dir=work)


def _services(home: Path, *, images=None, config: Config | None = None, figures: bool = True):
    assets = LocalAssetStore(home / "assets")
    cfg = config or _config()
    image_client = images or FakeImageClient()
    renderer = FakeStillRenderer()
    figure_service = FigureService(
        config=cfg,
        assets=assets,
        image_client_factory=lambda: image_client,
        renderer=renderer,
    )
    research = ResearchService(
        config=cfg,
        search_factory=lambda c: FakeSearch(),
        researcher=fake_researcher_factory(),
        drafter=fake_drafter_factory(figures=figures),
        seo=fake_seo_factory(),
        refiner=fake_refiner_factory(),
        assets=assets,
    )
    research.on_article_ready = figure_service.on_article_ready
    return research, figure_service, image_client, renderer, assets


def _wait_figures(service: FigureService, run_id: int, timeout: float = 5.0) -> list[dict]:
    deadline = time.time() + timeout
    rows: list[dict] = []
    while time.time() < deadline:
        rows = service.list(run_id)
        if rows and all(row["status"] in ("ready", "failed") for row in rows):
            return rows
        time.sleep(0.02)
    raise AssertionError(f"figures did not finish: {rows}")


def _drafted(research: ResearchService) -> int:
    run = research.create_run("prompt caching", direct_draft=True)
    research.execute(run["id"])
    return run["id"]


# ---- provider ---------------------------------------------------------------


def test_openrouter_image_client_posts_to_the_images_api_and_decodes_the_image() -> None:
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(
            {
                "url": str(request.url),
                "auth": request.headers.get("authorization"),
                "body": json.loads(request.content),
            }
        )
        return httpx.Response(
            200,
            json={
                "data": [
                    {"b64_json": base64.b64encode(PNG).decode(), "media_type": "image/png"}
                ],
                "usage": {"cost": 0.04},
            },
        )

    client = OpenRouterImageClient(
        "sk-or-test", client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    result = client.generate("a stack of glowing blocks", aspect_ratio="4:3")
    assert result.data == PNG and result.extension == "png"
    assert result.cost_usd == pytest.approx(0.04)
    assert result.model == DEFAULT_IMAGE_MODEL == "meta/muse-image-2"
    (call,) = seen
    assert call["url"] == "https://openrouter.ai/api/v1/images"
    assert call["auth"] == "Bearer sk-or-test"
    assert call["body"]["model"] == "meta/muse-image-2"
    assert call["body"]["prompt"] == "a stack of glowing blocks"
    assert call["body"]["aspect_ratio"] == "4:3"
    assert call["body"]["response_format"] == "b64_json"


def test_openrouter_image_client_explains_failures() -> None:
    def rejected(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "No auth"}})

    client = OpenRouterImageClient(
        "bad", client=httpx.Client(transport=httpx.MockTransport(rejected))
    )
    with pytest.raises(ImageError, match="rejected the API key"):
        client.generate("anything")
    with pytest.raises(ImageError, match="needs a prompt"):
        client.generate("   ")

    def by_url(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/images":
            return httpx.Response(
                200, json={"data": [{"url": "https://cdn.example/x.png"}], "usage": {}}
            )
        return httpx.Response(200, content=PNG)

    linked = OpenRouterImageClient(
        "k", client=httpx.Client(transport=httpx.MockTransport(by_url))
    )
    assert linked.generate("a picture").data == PNG


# ---- compiler ---------------------------------------------------------------


def test_compile_storyboard_still_draws_one_scene_without_a_title_card() -> None:
    scene = fake_figures()[1].scene.model_dump()
    compiled = compile_storyboard(
        {"scenes": [scene, scene], "title": "Ignored"}, title="Ignored", still=True
    )
    assert compiled.scene_count == 1
    assert "STILL = True" in compiled.source
    assert "TITLE = ''" in compiled.source
    video = compile_storyboard({"scenes": [scene], "title": "Shown"})
    assert "STILL = False" in video.source and "TITLE = 'Shown'" in video.source


# ---- generation -------------------------------------------------------------


def test_draft_figures_are_made_with_the_image_model_and_manim(db: str, home: Path) -> None:
    research, figures, images, renderer, assets = _services(home)
    run_id = _drafted(research)
    rows = {row["key"]: row for row in _wait_figures(figures, run_id)}

    assert rows["fig-1"]["status"] == "ready" and rows["fig-1"]["engine"] == "image"
    assert rows["fig-1"]["model"] == "meta/muse-image-2"
    assert rows["fig-2"]["status"] == "ready" and rows["fig-2"]["model"] == "manim"
    # The image model got the drafter's prompt; Manim drew the scene as a still.
    assert images.calls == [
        {
            "prompt": "A neat stack of translucent blocks, the lower ones glowing, no text.",
            "model": "meta/muse-image-2",
            "aspect_ratio": "16:9",
        }
    ]
    assert len(renderer.sources) == 1 and "STILL = True" in renderer.sources[0]
    path, media_type = figures.file_path(run_id, "fig-1")
    assert Path(path).read_bytes() == PNG and media_type == "image/png"

    # Image cost lands on the run like any other agent's; Manim is free.
    detail = research.get_run(run_id)
    assert detail["agent_usage"]["images"]["cost_usd"] == pytest.approx(0.04)
    assert [row["key"] for row in detail["figures"]] == ["fig-1", "fig-2"]
    with session_scope() as session:
        types = [event.type for event in EventRepository(session).latest(limit=50)]
    assert types.count("figure.ready") == 2


def test_figures_follow_the_markdown_and_the_cap(db: str, home: Path) -> None:
    research, figures, *_ = _services(home, config=_config(max_figures=1))
    run_id = _drafted(research)
    rows = _wait_figures(figures, run_id)
    # Only the first figure the article places is made when the cap is one.
    assert [row["key"] for row in rows] == ["fig-1"]


def test_redraft_keeps_unchanged_figures_and_remakes_changed_ones(db: str, home: Path) -> None:
    research, figures, images, *_ = _services(home)
    run_id = _drafted(research)
    _wait_figures(figures, run_id)
    assert len(images.calls) == 1
    with session_scope() as session:
        article = ArticleRepository(session).get_for_run(run_id)
        repo = FigureRepository(session)
        specs = [figure.model_dump() for figure in fake_figures()]
        # Same requests again: nothing to make, the finished images stay.
        assert repo.sync_specs(run_id, article.id, specs) == []
        specs[0]["prompt"] = "A different picture, no text."
        assert repo.sync_specs(run_id, article.id, specs) == ["fig-1"]
        # A figure the new draft no longer asks for is removed.
        assert repo.sync_specs(run_id, article.id, specs[:1]) == ["fig-1"]
        assert [row.key for row in repo.list_for_run(run_id)] == ["fig-1"]


def test_a_redraft_shows_the_drafter_the_figures_it_asked_for(db: str, home: Path) -> None:
    captured: dict = {}
    research, figures, *_ = _services(home)
    run_id = _drafted(research)
    _wait_figures(figures, run_id)
    research.drafter = fake_drafter_factory(captured, figures=True)
    research.decide_article(run_id, "reject", reasons=["Too long"])
    research.redo_article(run_id)
    deadline = time.time() + 5
    while time.time() < deadline and research.get_run(run_id)["status"] != "article_ready":
        time.sleep(0.05)
    previous = captured.get("previous") or {}
    assert [figure["id"] for figure in previous.get("figures", [])] == ["fig-1", "fig-2"]
    assert previous["figures"][1]["scene"]["kind"] == "bars"


def test_failed_figures_say_why_and_can_be_made_again(db: str, home: Path) -> None:
    images = FakeImageClient(error=ImageError("Image generation needs an OpenRouter API key."))
    research, figures, *_ = _services(home, images=images)
    run_id = _drafted(research)
    rows = {row["key"]: row for row in _wait_figures(figures, run_id)}
    assert rows["fig-1"]["status"] == "failed"
    assert "OpenRouter API key" in rows["fig-1"]["error"]
    # Manim figures do not depend on OpenRouter.
    assert rows["fig-2"]["status"] == "ready"

    images.error = None
    queued = figures.regenerate(run_id, "fig-1", prompt="A calmer stack of blocks, no text.")
    assert queued["status"] == "pending"
    rows = {row["key"]: row for row in _wait_figures(figures, run_id)}
    assert rows["fig-1"]["status"] == "ready" and rows["fig-1"]["attempts"] == 2
    assert images.calls[-1]["prompt"] == "A calmer stack of blocks, no text."
    with pytest.raises(ValueError):
        figures.regenerate(run_id, "fig-2", prompt="Manim figures redraw from the scene.")


def test_image_figures_respect_the_cost_cap(db: str, home: Path) -> None:
    research, figures, images, *_ = _services(home)
    # The draft finishes under the cap; the run has spent it all by the time figures start.
    figures.config = _config(cost_cap_usd=0.0)
    run_id = _drafted(research)
    rows = {row["key"]: row for row in _wait_figures(figures, run_id)}
    assert rows["fig-1"]["status"] == "failed" and "cost cap" in rows["fig-1"]["error"]
    assert images.calls == []


def test_auto_figures_can_be_turned_off(db: str, home: Path) -> None:
    research, figures, images, *_ = _services(home, config=_config(auto_figures=False))
    run_id = _drafted(research)
    time.sleep(0.2)
    assert {row["status"] for row in figures.list(run_id)} == {"pending"}
    assert images.calls == []


# ---- exports and publishing -------------------------------------------------


def test_figure_refs_resolve_or_drop() -> None:
    markdown = "Intro\n\n![one](figure:fig-1)\n\n![two](figure:fig-2)\n\nEnd"
    assert figure_keys_in(markdown) == ["fig-1", "fig-2"]
    resolved = resolve_figure_refs(markdown, {"fig-1": "figures/fig-1.png"})
    assert "![one](figures/fig-1.png)" in resolved
    assert "figure:" not in resolved and "two" not in resolved


def test_exports_ship_finished_figures_and_never_broken_links(db: str, home: Path) -> None:
    research, figures, *_ = _services(home)
    run_id = _drafted(research)
    _wait_figures(figures, run_id)
    document = research.export_article(run_id)
    assert "](figures/fig-1.png)" in document and "](figures/fig-2.png)" in document
    assert "figure:" not in document
    archive = zipfile.ZipFile(io.BytesIO(research.export_bundle(run_id)))
    assert archive.read("figures/fig-1.png") == PNG
    assert archive.read("figures/fig-2.png").startswith(b"\x89PNG")


def test_wordpress_publish_uploads_figures_once_and_reuses_them(db: str, home: Path) -> None:
    research, figures, _, _, assets = _services(home)
    run_id = _drafted(research)
    _wait_figures(figures, run_id)

    class _WordPress:
        def __init__(self) -> None:
            self.uploads: list[tuple[str, str]] = []
            self.published: list[str] = []
            self.featured: list[int | None] = []

        def upload_media(self, filename, data, mime_type, *, title=None):
            self.uploads.append((filename, mime_type))
            return {
                "id": 300 + len(self.uploads),
                "source_url": f"https://site.example/uploads/{filename}",
            }

        def publish(self, title, content, status="draft", **kwargs):
            self.published.append(content)
            self.featured.append(kwargs.get("featured_media"))
            return {"id": 9, "link": "https://site.example/p/9", "status": status}

        def update(self, post_id, *, title, content, status, **kwargs):
            self.published.append(content)
            self.featured.append(kwargs.get("featured_media"))
            return {"id": post_id, "link": "https://site.example/p/9", "status": status}

    wp = _WordPress()
    cfg = _config()
    cfg.wordpress_url = "https://site.example"
    cfg.wordpress_username = "editor"
    perf = PerformanceService(
        config=cfg,
        managing_editor=lambda **kwargs: None,
        wordpress_factory=lambda c: wp,
        assets=assets,
    )
    pub = perf.publish(run_id, target="wordpress", mode="draft")
    assert pub["figures_attached"] == 2 and pub["figure_note"] == ""
    assert [mime for _, mime in wp.uploads] == ["image/png", "image/png"]
    assert wp.uploads[0][0].endswith("-fig-1.png")
    html = wp.published[0]
    assert '<img src="https://site.example/uploads/' in html
    assert "figure:" not in html
    # The first figure in the article becomes the post's featured image.
    with session_scope() as session:
        article_md = ArticleRepository(session).get_for_run(run_id).markdown
    first_key = figure_keys_in(article_md)[0]
    first_media = 301 + [name.endswith(f"-{first_key}.png") for name, _ in wp.uploads].index(True)
    assert pub["featured_figure"] == first_key
    assert wp.featured == [first_media]

    # Updating the post points at the uploaded copies instead of uploading again.
    again = perf.publish(run_id, target="wordpress", mode="draft")
    assert len(wp.uploads) == 2
    assert again["featured_figure"] == first_key and wp.featured[-1] == first_media
    assert "https://site.example/uploads/" in wp.published[-1]


# ---- API --------------------------------------------------------------------


def test_figure_endpoints(app_client, auth: dict[str, str], db: str, home: Path) -> None:
    research, figures, *_ = _services(home)
    app_client.app.state.research_service = research
    app_client.app.state.figure_service = figures
    run_id = _drafted(research)
    _wait_figures(figures, run_id)

    listing = app_client.get(f"/api/v1/runs/{run_id}/figures", headers=auth).json()
    assert [row["key"] for row in listing["figures"]] == ["fig-1", "fig-2"]
    image = app_client.get(f"/api/v1/runs/{run_id}/figures/fig-1/file", headers=auth)
    assert image.status_code == 200 and image.content == PNG
    assert image.headers["content-type"] == "image/png"
    queued = app_client.post(
        f"/api/v1/runs/{run_id}/figures/fig-1/regenerate",
        headers=auth,
        json={"prompt": "Another stack, no text."},
    )
    assert queued.status_code == 200 and queued.json()["prompt"] == "Another stack, no text."
    missing = app_client.post(f"/api/v1/runs/{run_id}/figures/nope/regenerate", headers=auth)
    assert missing.status_code == 404


# ---- learning ---------------------------------------------------------------


def test_figure_notes_reach_the_drafter_and_the_refiner(db: str, home: Path) -> None:
    from fakes import fake_refiner_factory as refiner_factory

    seen: dict = {}

    def capturing_refiner(*, feedback, fragments, profile, config, **kwargs):
        seen["feedback"] = feedback
        return refiner_factory()(
            feedback=feedback, fragments=fragments, profile=profile, config=config
        )

    research, figures, *_ = _services(home)
    research.refiner = capturing_refiner
    run_id = _drafted(research)
    _wait_figures(figures, run_id)

    note = research.submit_feedback(
        run_id,
        target_type="figure",
        target_id="fig-1",
        verdict="note",
        categories=["too_verbose"],
        comment="Show the cache as a shelf, not a stack.",
    )
    assert note["stage"] == "draft" and note["target_id"] == "fig-1"
    with pytest.raises(NotFound):
        research.submit_feedback(
            run_id, target_type="figure", target_id="fig-9", verdict="note", comment="x"
        )

    # The refiner sees what the figure was, so it can teach the drafter how to ask for it.
    research.refine_preview(run_id)
    (entry,) = [item for item in seen["feedback"] if item["target_type"] == "figure"]
    assert entry["figure"]["engine"] == "image"
    assert entry["figure"]["prompt"].startswith("A neat stack")

    # A redraft carries the note together with the figure it is about.
    captured: dict = {}
    research.drafter = fake_drafter_factory(captured, figures=True)
    research.decide_article(run_id, "reject", reasons=["Figure misses the point"])
    research.redo_article(run_id)
    deadline = time.time() + 5
    while time.time() < deadline and research.get_run(run_id)["status"] != "article_ready":
        time.sleep(0.05)
    figure_notes = [
        item for item in captured["brief"]["draft_feedback"] if item["target_type"] == "figure"
    ]
    assert figure_notes[0]["figure"]["key"] == "fig-1"
    assert figure_notes[0]["comment"] == "Show the cache as a shelf, not a stack."


def test_wordpress_clients_set_the_featured_image() -> None:
    from bloggy.providers.wordpress import WordPressClient
    from bloggy.providers.wordpress_cli import WordPressCliClient

    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"id": 9, "link": "https://site.example/p/9"})

    client = WordPressClient(
        "site.example", "user", "pass", client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    client.publish("Title", "<p>Body</p>", featured_media=301)
    client.update(9, content="<p>Body</p>", featured_media=302)
    client.update(9, content="<p>Body</p>")
    assert bodies[0]["featured_media"] == 301
    assert bodies[1]["featured_media"] == 302
    assert "featured_media" not in bodies[2]

    calls: list[tuple] = []

    def fake_run(*args, **kwargs):
        calls.append(args)
        return "55"

    cli = WordPressCliClient(path="/var/www/wp")
    cli._run = fake_run  # type: ignore[method-assign]
    cli._post_url = lambda post_id: f"https://cli.example/?p={post_id}"  # type: ignore[method-assign]
    cli.publish("Title", "Body", featured_media=301)
    cli.update(55, content="Body", featured_media=302)
    assert "--_thumbnail_id=301" in calls[0]
    assert "--_thumbnail_id=302" in calls[-1]
