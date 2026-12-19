from __future__ import annotations

import json
import threading
import time
from datetime import UTC

import pytest
from fakes import (
    FakeSearch,
    fake_drafter_factory,
    fake_refiner_factory,
    fake_researcher_factory,
    fake_seo_factory,
)

from bloggy.core.config import Config, Defaults
from bloggy.core.db import session_scope
from bloggy.core.repositories import ArticleRepository, AudioRepository, RunRepository
from bloggy.providers.wordpress import WordPressError
from bloggy.services.performance import PerformanceService
from bloggy.services.research import InvalidState, ResearchService


def _config() -> Config:
    return Config(
        provider="anthropic",
        model="test-model",
        decision_model="",
        defaults=Defaults(auto_refine=False),
    )


def _service(**overrides) -> ResearchService:
    kwargs = {
        "config": _config(),
        "search_factory": lambda config: FakeSearch(),
        "researcher": fake_researcher_factory(),
        "drafter": fake_drafter_factory(),
        "seo": fake_seo_factory(),
        "refiner": fake_refiner_factory(),
    }
    kwargs.update(overrides)
    return ResearchService(**kwargs)


def test_create_run_with_missing_reference_leaves_no_orphan(db: str) -> None:
    service = _service()
    with pytest.raises(ValueError):
        service.create_run("topic", ["/definitely/missing.txt"])
    assert service.list_runs() == []


def test_unexpected_research_error_marks_run_failed(db: str) -> None:
    service = _service()
    run = service.create_run("topic")

    def broken_assemble(*args, **kwargs):
        raise RuntimeError("prompt store exploded")

    service.prompts.assemble = broken_assemble  # type: ignore[method-assign]
    service._execute_safe(run["id"])
    detail = service.get_run(run["id"])
    assert detail["status"] == "failed"
    assert "prompt store exploded" in detail["error"]


def test_unexpected_draft_error_returns_run_to_accepted(db: str) -> None:
    service = _service()
    run = service.create_run("topic")
    service.execute(run["id"])
    with session_scope() as session:
        repo = RunRepository(session)
        row = repo.get(run["id"])
        repo.update(row, status="research_accepted")
    def explode(markdown):
        raise RuntimeError("marker failure")

    import bloggy.services.research as research_module

    real = research_module.add_block_markers
    research_module.add_block_markers = explode
    try:
        service._draft_safe(run["id"])
    finally:
        research_module.add_block_markers = real
    detail = service.get_run(run["id"])
    assert detail["status"] == "research_accepted"
    assert "marker failure" in detail["error"]


def test_concurrent_drafts_are_deduplicated(db: str) -> None:
    calls: list[int] = []
    gate = threading.Event()
    base = fake_drafter_factory()

    def slow_drafter(**kwargs):
        calls.append(1)
        gate.wait(timeout=2)
        return base(**kwargs)

    service = _service(drafter=slow_drafter)
    run = service.create_run("topic")
    service.execute(run["id"])
    assert service.start_draft_async(run["id"]) is True
    time.sleep(0.1)
    with pytest.raises(InvalidState):
        service.retry_draft(run["id"])
    gate.set()
    deadline = time.time() + 5
    while time.time() < deadline and service.get_run(run["id"])["status"] != "article_ready":
        time.sleep(0.05)
    assert service.get_run(run["id"])["status"] == "article_ready"
    assert len(calls) == 1


class RecordingWordPress:
    def __init__(self) -> None:
        self.created = 0
        self.updated: list[int] = []
        self.update_kwargs: list[dict] = []
        self.content: list[str] = []

    def publish(self, title, content, status="draft", **kwargs):
        self.created += 1
        self.content.append(content)
        return {"id": 42, "link": "https://site.example/p42", "status": status}

    def update(self, post_id, **kwargs):
        self.updated.append(post_id)
        self.update_kwargs.append(kwargs)
        return {"id": post_id, "link": "https://site.example/p42", "status": kwargs.get("status")}

    def fetch_metrics(self, post_id):
        return {"views": 5, "clicks": 1, "impressions": 10}


def test_republish_updates_existing_post_and_metrics_survive_manual_publish(db: str) -> None:
    research = _service()
    run = research.create_run("topic", direct_draft=True)
    research.execute(run["id"])
    wp = RecordingWordPress()
    service = PerformanceService(config=_config(), wordpress_factory=lambda cfg: wp)
    service.publish(run["id"], target="wordpress", mode="draft")
    service.publish(run["id"], target="wordpress", mode="publish")
    assert wp.created == 1
    assert wp.updated == [42]
    assert "<h2>" in wp.content[0]
    assert "## " not in wp.content[0]
    # Saving a draft after publishing updates the live post without unpublishing it.
    service.publish(run["id"], target="wordpress", mode="draft")
    assert wp.update_kwargs[-1]["status"] == "publish"
    service.publish(run["id"], target="manual", mode="manual", url="https://elsewhere/p")
    refreshed = service.refresh_metrics(run["id"])
    assert refreshed["views"] == 5


def test_audio_scripting_counts_as_active(db: str) -> None:
    research = _service()
    run = research.create_run("topic", direct_draft=True)
    research.execute(run["id"])
    with session_scope() as session:
        article = ArticleRepository(session).get_for_run(run["id"])
        repo = AudioRepository(session)
        audio = repo.create(run["id"], article.id, provider="elevenlabs", voice="v")
        repo.update(audio, status="scripting")
        assert repo.active_for_run(run["id"]) is not None
        assert any(row.id == audio.id for row in repo.incomplete())


def test_wordpress_401_message_is_actionable() -> None:
    import httpx

    from bloggy.providers.wordpress import WordPressClient

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            json={
                "code": "rest_cannot_create",
                "message": "Sorry, you are not allowed to create posts as this user.",
            },
        )

    transport = httpx.MockTransport(handler)
    client = WordPressClient(
        "site.example", "user", "pass", client=httpx.Client(transport=transport)
    )
    with pytest.raises(WordPressError) as excinfo:
        client.publish("t", "c")
    # 401 means the request was not signed in: point at the sign-in flow.
    assert "did not accept the sign-in" in str(excinfo.value)
    assert "Approve Bloggy on WordPress" in str(excinfo.value)

    def forbidden(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={
                "code": "rest_cannot_create",
                "message": "Sorry, you are not allowed to create posts as this user.",
            },
        )

    client = WordPressClient(
        "site.example",
        "user",
        "pass",
        client=httpx.Client(transport=httpx.MockTransport(forbidden)),
    )
    with pytest.raises(WordPressError) as excinfo:
        client.publish("t", "c")
    # 403 means signed in but the role is too low: signing in again would not help.
    assert "not allowed to do that" in str(excinfo.value)
    assert "Author, Editor or Administrator" in str(excinfo.value)
    assert "sign-in" not in str(excinfo.value)


def test_reference_text_extracts_docx_and_txt() -> None:
    import io
    import zipfile

    from bloggy.services.research import extract_reference_text

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "word/document.xml",
            "<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'>"
            "<w:body><w:p><w:r><w:t>Hello PDF notes</w:t></w:r></w:p></w:body></w:document>",
        )
    text = extract_reference_text("notes.docx", "application/octet-stream", buffer.getvalue())
    assert text == "Hello PDF notes"
    assert extract_reference_text("a.txt", "text/plain", b"plain text") == "plain text"
    assert extract_reference_text("a.png", "image/png", b"\x89PNG") is None


def test_retry_research_recovers_failed_run(db: str) -> None:
    service = _service()
    run = service.create_run("topic")
    with session_scope() as session:
        repo = RunRepository(session)
        row = repo.get(run["id"])
        repo.update(row, status="failed", error="old failure")
    retried = service.retry_research(run["id"])
    assert retried["status"] in ("queued", "researching")
    deadline = time.time() + 5
    while time.time() < deadline:
        detail = service.get_run(run["id"])
        if detail["status"] == "research_ready":
            break
        time.sleep(0.05)
    assert service.get_run(run["id"])["status"] == "research_ready"


def test_resume_incomplete_marks_interrupted_research_failed(db: str) -> None:
    service = _service()
    run = service.create_run("topic")
    with session_scope() as session:
        repo = RunRepository(session)
        row = repo.get(run["id"])
        repo.update(row, status="researching")
    service.resume_incomplete()
    detail = service.get_run(run["id"])
    assert detail["status"] == "failed"
    assert "restarted" in detail["error"]


def test_same_named_references_get_distinct_asset_keys(db: str, tmp_path) -> None:
    from bloggy.core.repositories import ReferenceRepository

    first = tmp_path / "one"
    second = tmp_path / "two"
    first.mkdir()
    second.mkdir()
    (first / "image.png").write_bytes(b"first")
    (second / "image.png").write_bytes(b"second")
    service = _service()
    run = service.create_run(
        "topic", [str(first / "image.png"), str(second / "image.png")]
    )
    with session_scope() as session:
        rows = ReferenceRepository(session).list_for_run(run["id"])
        assert len({row.asset_key for row in rows}) == 2


def test_applying_proposal_supersedes_other_proposed_ones(db: str) -> None:
    from bloggy.agents.schemas import EditProposalBatch, EditProposalItem

    def two_proposals(**kwargs):
        item = EditProposalItem(
            headline="Edit",
            rationale="why",
            evidence="data",
            proposed_markdown="## New\n\nBody",
        )
        return EditProposalBatch(summary="", proposals=[item, item]), {}

    research = _service()
    run = research.create_run("topic", direct_draft=True)
    research.execute(run["id"])
    service = PerformanceService(config=_config(), managing_editor=two_proposals)
    proposals = service.generate_proposals(run["id"])["proposals"]
    service.apply_proposal(proposals[0]["id"])
    remaining = service.get_proposal(proposals[1]["id"])
    assert remaining["status"] == "superseded"


def test_prompt_scopes_are_case_insensitive(db: str) -> None:
    from bloggy.agents.schemas import FragmentOperation, RefinementProposal
    from bloggy.services.prompts import PromptStore

    store = PromptStore()
    store.apply(
        RefinementProposal(
            message="scope",
            operations=[
                FragmentOperation(
                    op="add",
                    scope_type="Category",
                    scope_value="Machine Learning",
                    agent_role="drafter",
                    text="Use concrete examples.",
                    rationale="test",
                )
            ],
        ),
        [1],
    )
    fragments = store.active_for("drafter", category="machine learning")
    assert fragments and fragments[0]["scope_type"] == "category"


def test_republish_after_site_reconnect_creates_new_post(db: str) -> None:
    research = _service()
    run = research.create_run("topic", direct_draft=True)
    research.execute(run["id"])
    wp = RecordingWordPress()
    config = _config()
    config.wordpress_url = "https://site.example"
    service = PerformanceService(config=config, wordpress_factory=lambda cfg: wp)
    service.publish(run["id"], target="wordpress", mode="publish")
    service.config.wordpress_url = "https://newsite.example"
    service.publish(run["id"], target="wordpress", mode="publish")
    assert wp.created == 2
    assert wp.updated == []


def test_researcher_fragments_are_forced_global(db: str) -> None:
    from bloggy.agents.schemas import FragmentOperation, RefinementProposal
    from bloggy.services.prompts import PromptStore

    store = PromptStore()
    store.apply(
        RefinementProposal(
            message="scope",
            operations=[
                FragmentOperation(
                    op="add",
                    scope_type="tag",
                    scope_value="llm",
                    agent_role="researcher",
                    text="Prefer primary sources.",
                    rationale="test",
                )
            ],
        ),
        [1],
    )
    fragments = store.active_for("researcher")
    assert fragments and fragments[0]["scope_type"] == "global"


def test_dismiss_applied_proposal_is_rejected(db: str) -> None:
    research = _service()
    run = research.create_run("topic", direct_draft=True)
    research.execute(run["id"])
    service = PerformanceService(config=_config(), managing_editor=_fake_managing_editor_for_test())
    proposal = service.generate_proposals(run["id"])["proposals"][0]
    service.apply_proposal(proposal["id"])
    with pytest.raises(InvalidState):
        service.dismiss_proposal(proposal["id"])


def _fake_managing_editor_for_test():
    from bloggy.agents.schemas import EditProposalBatch, EditProposalItem

    def advisor(**kwargs):
        return (
            EditProposalBatch(
                summary="",
                proposals=[
                    EditProposalItem(
                        headline="Edit",
                        rationale="why",
                        evidence="data",
                        proposed_markdown="## New\n\nBody",
                    )
                ],
            ),
            {},
        )

    return advisor


def test_wordpress_network_and_redirect_errors() -> None:
    import httpx

    from bloggy.providers.wordpress import WordPressClient, WordPressError

    def connect_error(request):
        raise httpx.ConnectError("dns failed")

    client = WordPressClient(
        "https://site.example",
        "user",
        "pass",
        client=httpx.Client(transport=httpx.MockTransport(connect_error)),
    )
    with pytest.raises(WordPressError) as excinfo:
        client.me()
    assert "Could not reach" in str(excinfo.value)

    def redirect(request):
        return httpx.Response(
            301, headers={"location": "https://www.site.example/wp-json/wp/v2/users/me"}
        )

    client = WordPressClient(
        "https://site.example",
        "user",
        "pass",
        client=httpx.Client(transport=httpx.MockTransport(redirect)),
    )
    with pytest.raises(WordPressError) as excinfo:
        client.me()
    assert "redirects to https://www.site.example;" in str(excinfo.value)
    assert "/wp-json" not in str(excinfo.value)


def test_researcher_uses_previously_scoped_fragments(db: str) -> None:
    from bloggy.core.repositories import PromptRepository
    from bloggy.services.prompts import PromptStore

    with session_scope() as session:
        PromptRepository(session).create_fragment(
            scope_type="category",
            scope_value="ML",
            agent_role="researcher",
            text="Prefer primary sources.",
            rationale="old",
            provenance=[],
        )
    fragments = PromptStore().active_for("researcher")
    assert fragments and fragments[0]["text"] == "Prefer primary sources."


def test_taxonomy_filters_and_brief_scope_update(db: str) -> None:
    service = _service()
    run = service.create_run("topic")
    service.execute(run["id"])
    brief = service.update_brief_scopes(run["id"], "Machine Learning", ["LLM", "Training"])
    assert brief["category"] == "Machine Learning"
    assert brief["tags"] == ["LLM", "Training"]
    rows = service.list_runs(category="machine learning")
    assert any(row["id"] == run["id"] for row in rows)
    rows = service.list_runs(tag="llm")
    assert any(row["id"] == run["id"] for row in rows)
    taxonomy = service.taxonomy()
    assert taxonomy["categories"][0]["name"] == "Machine Learning"
    assert any(tag["name"] == "LLM" for tag in taxonomy["tags"])


def test_wordpress_same_origin_redirect_message() -> None:
    import httpx

    from bloggy.providers.wordpress import WordPressClient, WordPressError

    def redirect(request):
        return httpx.Response(302, headers={"location": "/wp-login.php"})

    client = WordPressClient(
        "https://site.example",
        "user",
        "pass",
        client=httpx.Client(transport=httpx.MockTransport(redirect)),
    )
    with pytest.raises(WordPressError) as excinfo:
        client.me()
    assert "redirected to /wp-login.php" in str(excinfo.value)


def test_brief_scopes_override_draft_scopes(db: str) -> None:
    service = _service()
    run = service.create_run("topic")
    service.execute(run["id"])
    service.update_brief_scopes(run["id"], "Custom Category", ["custom-tag"])
    service.draft(run["id"])
    detail = service.get_run(run["id"])
    assert detail["article"]["category"] == "Custom Category"
    assert detail["article"]["tags"] == ["custom-tag"]


def test_list_runs_rejects_unknown_verdict(db: str) -> None:
    service = _service()
    with pytest.raises(ValueError):
        service.list_runs(verdict="accepted")


def test_list_runs_active_view_moves_rejected_runs_out(db: str) -> None:
    service = _service()
    kept = service.create_run("kept topic")
    service.execute(kept["id"])
    rejected = service.create_run("rejected topic")
    service.execute(rejected["id"])
    drafted = service.create_run("rejected draft", direct_draft=True)
    service.execute(drafted["id"])
    service.decide_research(rejected["id"], "reject", reasons=["Too generic"])
    service.decide_article(drafted["id"], "reject", reasons=["Slow lede"])

    active_ids = {row["id"] for row in service.list_runs(verdict="active")}
    rejected_ids = {row["id"] for row in service.list_runs(verdict="reject")}
    all_ids = {row["id"] for row in service.list_runs()}
    assert kept["id"] in active_ids
    assert rejected["id"] not in active_ids and drafted["id"] not in active_ids
    assert {rejected["id"], drafted["id"]} <= rejected_ids
    assert kept["id"] not in rejected_ids
    assert {kept["id"], rejected["id"], drafted["id"]} <= all_ids
    # Lists carry the article headline once a draft exists, and nothing before that.
    by_id = {row["id"]: row for row in service.list_runs()}
    assert by_id[drafted["id"]]["title"] == "Cache-safe prompt layouts"
    assert by_id[kept["id"]]["title"] == ""


def test_list_runs_api_rejects_bad_verdict(app_client, auth: dict[str, str]) -> None:
    response = app_client.get("/api/v1/runs?verdict=accepted", headers=auth)
    assert response.status_code == 400
    assert "verdict must be" in response.json()["detail"]


def test_update_scopes_after_draft_and_partial_patch(db: str) -> None:
    service = _service()
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])
    before = service.get_run(run["id"])["article"]
    service.update_brief_scopes(run["id"], category="New Category")
    after = service.get_run(run["id"])["article"]
    assert after["category"] == "New Category"
    assert after["tags"] == before["tags"]
    service.update_brief_scopes(run["id"], tags=["only-tag"])
    after = service.get_run(run["id"])["article"]
    assert after["category"] == "New Category"
    assert after["tags"] == ["only-tag"]


def test_tags_only_patch_on_drafted_run_keeps_article_category(db: str) -> None:
    service = _service()
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])
    before = service.get_run(run["id"])["article"]
    assert before["category"]
    service.update_brief_scopes(run["id"], tags=["only-tag"])
    after = service.get_run(run["id"])["article"]
    assert after["category"] == before["category"]
    assert after["tags"] == ["only-tag"]


def test_search_error_messages_are_friendly() -> None:
    import httpx

    from bloggy.providers.search.claude import _search_error

    def response(status: int, body: dict) -> httpx.Response:
        return httpx.Response(status, json=body)

    assert "API key" in _search_error(
        response(401, {"error": {"message": "invalid x-api-key"}})
    )
    assert "rate limit" in _search_error(
        response(429, {"error": {"message": "rate limited"}})
    )
    assert "server error (529)" in _search_error(
        response(529, {"error": {"message": "overloaded"}})
    )


def test_cleared_locked_scopes_stay_clear_after_redraft(db: str) -> None:
    service = _service()
    run = service.create_run("topic")
    service.execute(run["id"])
    service.update_brief_scopes(run["id"], "", [])
    service.draft(run["id"])
    article = service.get_run(run["id"])["article"]
    assert article["category"] == ""
    assert article["tags"] == []


def test_search_retries_and_surfaces_tool_errors(monkeypatch) -> None:
    import httpx

    from bloggy.providers.search.base import SearchError
    from bloggy.providers.search.claude import ClaudeSearchProvider

    calls: list[int] = []

    def fake_post(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(529, json={"error": {"message": "overloaded"}})
        return httpx.Response(200, json={"content": []})

    monkeypatch.setattr("bloggy.providers.search.claude.httpx.post", fake_post)
    monkeypatch.setattr("bloggy.providers.search.claude.time.sleep", lambda _: None)
    provider = ClaudeSearchProvider(model="test", api_key="k", fetch_pages=0)
    assert provider.search("topic") == []
    assert len(calls) == 2

    def tool_error_post(*args, **kwargs):
        return httpx.Response(
            200,
            json={
                "content": [
                    {
                        "type": "web_search_tool_result",
                        "content": {"error_code": "too_many_requests"},
                    }
                ]
            },
        )

    monkeypatch.setattr("bloggy.providers.search.claude.httpx.post", tool_error_post)
    with pytest.raises(SearchError) as excinfo:
        provider.search("topic")
    assert "rate limited" in str(excinfo.value)


def test_empty_exception_gets_class_name() -> None:
    from bloggy.services.research import _error_text

    assert _error_text(TimeoutError()) == "TimeoutError"


def test_seo_last_round_does_not_make_unreviewed_revision(db: str) -> None:
    from bloggy.agents.schemas import SeoIssue

    service = _service(
        seo=fake_seo_factory(
            [SeoIssue(issue="weak lede", suggestion="answer first", severity="high")]
        )
    )
    service.config.defaults.seo_rounds = 1
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])
    detail = service.get_run(run["id"])
    assert len(detail["versions"]) == 1
    assert detail["article"]["seo_review"]["reviews"][-1]["score"] == 8


def test_search_enrich_limits_pages_and_ignores_fetch_errors(monkeypatch) -> None:
    from bloggy.providers.search.base import SearchResult
    from bloggy.providers.search.claude import ClaudeSearchProvider

    seen: list[str] = []

    def fake_fetch(url: str) -> str:
        seen.append(url)
        raise ValueError("bad html")

    monkeypatch.setattr("bloggy.providers.search.claude.fetch_text", fake_fetch)
    provider = ClaudeSearchProvider(model="m", api_key="k", fetch_pages=1)
    results = [SearchResult(url="https://a"), SearchResult(url="https://b")]
    enriched = provider._enrich(results)
    assert seen == ["https://a"]
    assert enriched[0].content is None
    assert enriched[1].content is None


def test_search_enrich_drops_scraps_from_consent_walls(monkeypatch) -> None:
    from bloggy.providers.search.base import SearchResult
    from bloggy.providers.search.claude import ClaudeSearchProvider

    article = "Entropy measures how mixed the classes in a node are. " * 12
    pages = {
        "https://video.example/watch": "Info Press Copyright Contact Creators Terms Privacy",
        "https://docs.example/tree": article,
    }
    monkeypatch.setattr("bloggy.providers.search.claude.fetch_text", lambda url: pages[url])
    provider = ClaudeSearchProvider(model="m", api_key="k", fetch_pages=2)
    video, docs = provider._enrich(
        [SearchResult(url="https://video.example/watch"), SearchResult(url="https://docs.example/tree")]
    )
    # Footer links from a consent wall are not shown as an excerpt or fed to the researcher.
    assert video.content is None and video.snippet == ""
    assert docs.content == article
    assert docs.snippet.startswith("Entropy measures how mixed")


def test_accept_notes_reach_drafter_brief(db: str) -> None:
    captured: dict = {}
    service = _service(drafter=fake_drafter_factory(captured))
    run = service.create_run("topic")
    service.execute(run["id"])
    service.decide_research(
        run["id"],
        "accept",
        reasons=["Lead with benchmarks"],
        comment="Show the numbers first.",
    )
    deadline = time.time() + 5
    while time.time() < deadline:
        if service.get_run(run["id"])["status"] == "article_ready":
            break
        time.sleep(0.05)
    assert service.get_run(run["id"])["status"] == "article_ready"
    notes = captured["brief"]["editor_notes"]
    assert notes["reasons"] == "Lead with benchmarks"
    assert notes["comment"] == "Show the numbers first."


def test_republish_flags_only_first_published(db: str) -> None:
    research = _service()
    run = research.create_run("topic", direct_draft=True)
    research.execute(run["id"])
    wp = RecordingWordPress()
    service = PerformanceService(config=_config(), wordpress_factory=lambda cfg: wp)
    first = service.publish(run["id"], target="wordpress", mode="publish")
    second = service.publish(run["id"], target="wordpress", mode="publish")
    assert first["newly_published"] is True
    assert second["newly_published"] is False


def test_fetch_text_streams_with_limits(monkeypatch) -> None:
    import bloggy.providers.fetch as fetch_module

    class FakeResponse:
        status_code = 200

        def __init__(self, content_type: str, chunks: list[bytes]) -> None:
            self.headers = {"content-type": content_type}
            self._chunks = chunks
            self.encoding = "utf-8"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def raise_for_status(self):
            return None

        def iter_bytes(self):
            yield from self._chunks

    import socket

    monkeypatch.setattr(
        fetch_module.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ],
    )
    from contextlib import contextmanager

    def stream_for(response):
        @contextmanager
        def fake_stream(url, *, headers, timeout):
            yield response

        return fake_stream

    monkeypatch.setattr(
        fetch_module,
        "_guarded_stream",
        stream_for(FakeResponse("application/pdf", [b"%PDF"])),
    )
    assert fetch_module.fetch_text("https://example.com/a.pdf") == ""

    monkeypatch.setattr(
        fetch_module,
        "_guarded_stream",
        stream_for(
            FakeResponse(
                "text/html; charset=utf-8", [b"<html><body><p>Hello</p></body></html>"]
            )
        ),
    )
    assert "Hello" in fetch_module.fetch_text("https://example.com")


def test_fetch_text_blocks_private_addresses() -> None:
    from bloggy.providers.fetch import fetch_text

    with pytest.raises(RuntimeError, match="private or internal"):
        fetch_text("http://127.0.0.1:7373/health")


def test_rejected_source_is_not_passed_to_drafter(db: str) -> None:
    captured: dict = {}
    service = _service(drafter=fake_drafter_factory(captured))
    run = service.create_run("topic")
    service.execute(run["id"])
    with session_scope() as session:
        from bloggy.core.repositories import SourceRepository

        source = SourceRepository(session).list_for_run(run["id"])[0]
        SourceRepository(session).update(source, status="rejected")
        rejected_url = source.url
    service.draft(run["id"])
    urls = [source["url"] for source in captured["sources"]]
    assert rejected_url not in urls
    assert len(urls) == 1


def test_source_decision_undo_removes_feedback_and_skips_refine(db: str) -> None:
    from bloggy.core.repositories import FeedbackRepository

    service = _service()
    run = service.create_run("topic")
    service.execute(run["id"])
    source_id = service.get_run(run["id"])["sources"][0]["id"]
    refines: list[str] = []
    service.refine_async = lambda run_id, reason: refines.append(reason)  # type: ignore[method-assign]
    service.update_source(run["id"], source_id, status="rejected")
    service.update_source(run["id"], source_id, status="accepted")
    with session_scope() as session:
        rows = [
            row
            for row in FeedbackRepository(session).for_run(run["id"])
            if row.target_type == "source"
        ]
        assert [row.verdict for row in rows] == ["accepted"]
    service.update_source(run["id"], source_id, status="proposed")
    with session_scope() as session:
        assert not [
            row
            for row in FeedbackRepository(session).for_run(run["id"])
            if row.target_type == "source"
        ]
    assert refines == []


def test_redo_research_carries_notes_and_skips_rejected_sources(db: str) -> None:
    captured: dict = {}
    service = _service(researcher=fake_researcher_factory(captured))
    run = service.create_run("topic")
    service.execute(run["id"])
    detail = service.get_run(run["id"])
    rejected = detail["sources"][0]
    service.update_source(run["id"], rejected["id"], status="rejected")
    service.decide_research(run["id"], "reject", reasons=["Too generic"], comment="Go deeper")
    with pytest.raises(InvalidState):
        service.redo_research(service.create_run("other")["id"])
    fresh = service.redo_research(run["id"])
    assert fresh["id"] != run["id"]
    assert fresh["topic"] == "topic"
    deadline = time.time() + 5
    while time.time() < deadline and service.get_run(fresh["id"])["status"] != "research_ready":
        time.sleep(0.05)
    assert service.get_run(fresh["id"])["status"] == "research_ready"
    assert "Too generic" in captured["references"][0]
    assert "Go deeper" in captured["references"][0]
    assert rejected["url"] not in [source.url for source in captured["sources"]]


def test_drafter_gets_source_excerpts_and_reference_text(db: str, tmp_path) -> None:
    from bloggy.agents.drafter import _stable_prompt

    captured: dict = {}
    service = _service(drafter=fake_drafter_factory(captured))
    note = tmp_path / "notes.txt"
    note.write_text("Our benchmark: 41% cheaper with stable prefixes.")
    run = service.create_run("topic", [str(note)])
    service.execute(run["id"])
    service.draft(run["id"])
    assert "41% cheaper" in captured["brief"]["editor_references"][0]
    prompt = _stable_prompt("topic", captured["brief"], captured["sources"])
    assert "Excerpt: Caching reduces cost." in prompt


def test_redo_research_once_and_accumulates_rejected_sources(db: str) -> None:
    captured: dict = {}
    service = _service(researcher=fake_researcher_factory(captured))
    run = service.create_run("topic")
    service.execute(run["id"])
    first_sources = service.get_run(run["id"])["sources"]
    service.update_source(run["id"], first_sources[0]["id"], status="rejected")
    service.decide_research(run["id"], "reject", reasons=["Too generic"])
    second = service.redo_research(run["id"])
    assert service.get_run(run["id"])["redone_as"] == second["id"]
    assert second["redo_of"] == run["id"]
    with pytest.raises(InvalidState):
        service.redo_research(run["id"])
    deadline = time.time() + 5
    while time.time() < deadline and service.get_run(second["id"])["status"] != "research_ready":
        time.sleep(0.05)
    second_sources = service.get_run(second["id"])["sources"]
    service.update_source(second["id"], second_sources[0]["id"], status="rejected")
    service.decide_research(second["id"], "reject", reasons=["Still generic"])
    third = service.redo_research(second["id"])
    deadline = time.time() + 5
    while time.time() < deadline and service.get_run(third["id"])["status"] != "failed":
        if service.get_run(third["id"])["status"] == "research_ready":
            break
        time.sleep(0.05)
    with session_scope() as session:
        config = RunRepository(session).get(third["id"]).config
    assert first_sources[0]["url"] in config["prior_feedback"]["rejected_urls"]
    assert second_sources[0]["url"] in config["prior_feedback"]["rejected_urls"]


def test_deleting_redo_child_allows_parent_redo(db: str) -> None:
    service = _service()
    run = service.create_run("topic")
    service.execute(run["id"])
    service.decide_research(run["id"], "reject", reasons=["Too generic"])
    child = service.redo_research(run["id"])
    service.delete_run(child["id"])
    assert service.get_run(run["id"])["redone_as"] is None
    again = service.redo_research(run["id"])
    assert again["id"] != child["id"]


def test_redo_search_uses_feedback_query_and_excludes_before_cut(db: str) -> None:
    search = FakeSearch()
    service = _service(search_factory=lambda config: search)
    run = service.create_run("topic")
    service.execute(run["id"])
    source = service.get_run(run["id"])["sources"][0]
    service.update_source(run["id"], source["id"], status="rejected")
    service.decide_research(run["id"], "reject", reasons=["Too generic"], comment="Benchmarks")
    child = service.redo_research(run["id"])
    deadline = time.time() + 5
    while time.time() < deadline and service.get_run(child["id"])["status"] != "research_ready":
        time.sleep(0.05)
    assert "rejected because: Too generic" in search.queries[-1]
    assert "Editor note: Benchmarks" in search.queries[-1]
    assert "different angle" in search.queries[-1]
    urls = [row["url"] for row in service.get_run(child["id"])["sources"]]
    assert source["url"] not in urls and urls


def test_refiner_feedback_includes_source_details(db: str) -> None:
    seen: list = []

    def refiner(*, feedback, fragments, profile, config, **kwargs):
        seen.extend(feedback)
        return fake_refiner_factory()(
            feedback=feedback, fragments=fragments, profile=profile, config=config
        )

    service = _service(refiner=refiner)
    run = service.create_run("topic")
    service.execute(run["id"])
    source = service.get_run(run["id"])["sources"][0]
    service.update_source(run["id"], source["id"], status="rejected", note="Vendor blog")
    service._refine_locked(run["id"], "test")
    rows = [row for row in seen if row["target_type"] == "source"]
    assert rows[0]["source"]["url"] == source["url"]
    assert rows[0]["source"]["note"] == "Vendor blog"


def test_claude_search_prompt_lists_excluded_urls(monkeypatch) -> None:
    import httpx

    from bloggy.providers.search.claude import ClaudeSearchProvider

    sent: list[dict] = []

    def fake_post(*args, **kwargs):
        sent.append(kwargs["json"])
        return httpx.Response(200, json={"content": []})

    monkeypatch.setattr("bloggy.providers.search.claude.httpx.post", fake_post)
    provider = ClaudeSearchProvider(model="m", api_key="k", fetch_pages=0)
    provider.search("topic", exclude={"https://old.example/a"})
    content = sent[0]["messages"][0]["content"]
    assert "Do not return these URLs" in content
    assert "https://old.example/a" in content


def test_url_key_matches_trivial_variants() -> None:
    from bloggy.providers.search.base import url_key

    base = url_key("https://example.com/post")
    assert url_key("http://www.example.com/post/") == base
    assert url_key("https://example.com/post?utm_source=x#top") == base
    assert url_key("https://EXAMPLE.com/post?id=2") != base


def test_redo_skips_rejected_source_url_variants(db: str) -> None:
    from bloggy.providers.search.base import SearchResult

    search = FakeSearch(
        [
            SearchResult(url="https://example.com/caching", title="A", snippet="a"),
            SearchResult(url="https://example.com/agents", title="B", snippet="b"),
        ]
    )
    service = _service(search_factory=lambda config: search)
    run = service.create_run("topic")
    service.execute(run["id"])
    rejected = service.get_run(run["id"])["sources"][0]
    service.update_source(run["id"], rejected["id"], status="rejected")
    service.decide_research(run["id"], "reject", reasons=["Too generic"])
    search.results = [
        SearchResult(url=rejected["url"].replace("https://", "http://www.") + "/?utm_source=x"),
        SearchResult(url="https://example.com/new", title="C", snippet="c"),
    ]
    child = service.redo_research(run["id"])
    deadline = time.time() + 5
    while time.time() < deadline and service.get_run(child["id"])["status"] != "research_ready":
        time.sleep(0.05)
    urls = [row["url"] for row in service.get_run(child["id"])["sources"]]
    assert urls == ["https://example.com/new"]


def test_deleted_parent_hides_redo_of_link(db: str) -> None:
    service = _service()
    run = service.create_run("topic")
    service.execute(run["id"])
    service.decide_research(run["id"], "reject", reasons=["Too generic"])
    child = service.redo_research(run["id"])
    service.delete_run(run["id"])
    assert service.get_run(child["id"])["redo_of"] is None


def test_wordpress_term_resolution_handles_escaped_and_existing_terms() -> None:
    import httpx

    from bloggy.providers.wordpress import WordPressClient

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and "categories" in request.url.path:
            return httpx.Response(200, json=[{"id": 7, "name": "AI &amp; ML", "slug": "ai-ml"}])
        if request.method == "GET" and "tags" in request.url.path:
            return httpx.Response(200, json=[])
        if request.method == "POST" and "tags" in request.url.path:
            return httpx.Response(
                400,
                json={
                    "code": "term_exists",
                    "message": "A term with the name provided already exists.",
                    "data": {"status": 400, "term_id": 42},
                },
            )
        return httpx.Response(404, json={})

    client = WordPressClient(
        "https://site.example",
        "user",
        "pass",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert client._resolve_term("categories", "AI & ML") == 7
    assert client._resolve_term("tags", "R&D") == 42


def test_url_key_handles_malformed_citations() -> None:
    from bloggy.providers.search.base import url_key

    assert url_key("[1]") == "[1]"
    assert url_key("[Source 2]") == "[source 2]"
    assert url_key("see [3]") == "see [3]"


def test_costs_respects_days_window(db: str) -> None:
    from datetime import datetime, timedelta

    service = _service()
    old = service.create_run("old topic", direct_draft=True)
    service.execute(old["id"])
    with session_scope() as session:
        run = RunRepository(session).get(old["id"])
        run.created_at = datetime.now(UTC) - timedelta(days=60)
        session.commit()
    fresh = service.create_run("fresh topic", direct_draft=True)
    service.execute(fresh["id"])
    recent_ids = {row["id"] for row in service.costs(days=30)["runs"]}
    all_ids = {row["id"] for row in service.costs(days=0)["runs"]}
    assert old["id"] not in recent_ids
    assert fresh["id"] in recent_ids
    assert old["id"] in all_ids and fresh["id"] in all_ids


def test_training_export_formats_preference_and_revisions() -> None:
    from bloggy.services.training import _format_record

    pref = {
        "type": "preference",
        "run_id": 2,
        "prompt": "topic",
        "chosen": "good",
        "rejected": "bad",
    }
    anth = json.loads(_format_record(pref, "anthropic"))
    assert anth["messages"][1]["content"] == "good"
    assert anth["chosen"] == "good" and anth["rejected"] == "bad"
    revision = {
        "type": "revision",
        "run_id": 1,
        "prompt": "topic",
        "input": "old draft",
        "output": "new draft",
    }
    oai = json.loads(_format_record(revision, "openai"))
    assert "old draft" in oai["messages"][-2]["content"]
    assert oai["messages"][-1]["content"] == "new draft"
    rejected_instruction = {
        "type": "instruction",
        "run_id": 3,
        "prompt": "topic",
        "output": "draft",
        "verdict": "pending",
    }
    formatted = json.loads(_format_record(rejected_instruction, "openai"))
    assert formatted["verdict"] == "pending"


def test_redraft_rejected_article_uses_notes_and_previous(db: str) -> None:
    calls: list[dict] = []
    base = fake_drafter_factory()

    def drafter(**kwargs):
        calls.append(kwargs)
        return base(**kwargs)

    service = _service(drafter=drafter)
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])
    with pytest.raises(InvalidState):
        service.redo_article(run["id"])
    service.decide_article(run["id"], "reject", reasons=["Lede is slow"], comment="Answer first")
    calls.clear()
    service.redo_article(run["id"])
    deadline = time.time() + 5
    while time.time() < deadline and service.get_run(run["id"])["status"] != "article_ready":
        time.sleep(0.05)
    detail = service.get_run(run["id"])
    assert detail["status"] == "article_ready"
    assert calls[0]["previous"]["markdown"]
    assert calls[0]["brief"]["editor_notes"]["reasons"] == "Lede is slow"
    assert len(detail["versions"]) >= 2


def test_reference_file_served_only_for_its_run(db: str, tmp_path) -> None:
    from bloggy.services.research import NotFound

    service = _service()
    note = tmp_path / "notes.txt"
    note.write_text("hello")
    run = service.create_run("topic", [str(note)])
    other = service.create_run("other")
    ref = service.get_run(run["id"])["references"][0]
    path, media_type, filename = service.reference_file(run["id"], ref["id"])
    assert filename == "notes.txt" and media_type.startswith("text/")
    assert ref["url"].endswith(f"/references/{ref['id']}/file")
    with pytest.raises(NotFound):
        service.reference_file(other["id"], ref["id"])


def test_chat_training_formats_skip_unapproved_instructions(db: str) -> None:
    from bloggy.services.training import build_dataset

    service = _service()
    pending = service.create_run("pending topic", direct_draft=True)
    service.execute(pending["id"])
    jsonl = build_dataset(fmt="jsonl", status="all")
    assert '"verdict": "pending"' in jsonl["jsonl"]
    chat = build_dataset(fmt="openai", status="all")
    assert "pending topic" not in chat["jsonl"]


def test_redraft_failure_can_retry_and_clears_notes_on_success(db: str) -> None:
    calls: list[dict] = []
    base = fake_drafter_factory()
    fail = {"on": False}

    def drafter(**kwargs):
        calls.append(kwargs)
        if fail["on"]:
            raise RuntimeError("boom")
        return base(**kwargs)

    service = _service(drafter=drafter)
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])
    deadline = time.time() + 5
    while time.time() < deadline and service.get_run(run["id"])["status"] != "article_ready":
        time.sleep(0.05)
    service.decide_article(run["id"], "reject", reasons=["Lede is slow"], comment="Answer first")
    fail["on"] = True
    service.redo_article(run["id"])
    deadline = time.time() + 5
    while time.time() < deadline:
        detail = service.get_run(run["id"])
        if detail["status"] == "research_accepted" and detail["error"]:
            break
        time.sleep(0.05)
    assert service.get_run(run["id"])["error"]
    fail["on"] = False
    calls.clear()
    service.retry_draft(run["id"])
    deadline = time.time() + 5
    while time.time() < deadline and service.get_run(run["id"])["status"] != "article_ready":
        time.sleep(0.05)
    detail = service.get_run(run["id"])
    assert detail["status"] == "article_ready"
    assert calls[0]["previous"]["markdown"]
    assert detail["verdict"] == ""
    assert detail["verdict_reason"] == ""


def test_training_preference_requires_same_topic(db: str) -> None:
    from bloggy.services.training import build_dataset

    service = _service()
    approved = service.create_run("same topic", direct_draft=True)
    service.execute(approved["id"])
    service.decide_article(approved["id"], "accept")
    other = service.create_run("different topic", direct_draft=True)
    service.execute(other["id"])
    service.decide_article(other["id"], "reject", reasons=["Weak"])
    records = [
        json.loads(line)
        for line in build_dataset(fmt="jsonl", status="approved")["jsonl"].splitlines()
        if line
    ]
    assert not [record for record in records if record["type"] == "preference"]


def test_reference_text_endpoint_and_html_attachment(app_client, auth, db, tmp_path) -> None:

    note = tmp_path / "page.html"
    note.write_text("<html><body><script>alert(1)</script>hi</body></html>")
    service = _service()
    run = service.create_run("topic", [str(note)])
    ref = service.get_run(run["id"])["references"][0]
    text_response = app_client.get(
        f"/api/v1/runs/{run['id']}/references/{ref['id']}/text", headers=auth
    )
    assert text_response.status_code == 200
    file_response = app_client.get(
        f"/api/v1/runs/{run['id']}/references/{ref['id']}/file", headers=auth
    )
    assert file_response.status_code == 200
    assert file_response.headers["content-type"].startswith("application/octet-stream")
    assert "attachment" in file_response.headers["content-disposition"]
    assert file_response.headers["x-content-type-options"] == "nosniff"


def test_reject_research_after_direct_draft_keeps_draft(db: str) -> None:
    service = _service()
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])
    deadline = time.time() + 5
    while time.time() < deadline and service.get_run(run["id"])["status"] != "article_ready":
        time.sleep(0.05)
    detail = service.decide_research(run["id"], "reject", reasons=["Brief is thin"])
    assert detail["status"] == "research_rejected"
    assert detail["article"] is not None
    assert detail["verdict_reason"] == "Brief is thin"
    with pytest.raises(InvalidState):
        service.decide_research(run["id"], "accept")


def test_asset_response_streams_s3_location(monkeypatch) -> None:
    import io

    from bloggy.api import routes
    from bloggy.core.assets import S3AssetStore

    class Body(io.BytesIO):
        pass

    class FakeS3:
        def get_object(self, Bucket, Key):  # noqa: N803
            assert (Bucket, Key) == ("bucket", "prefix/audio/a.mp3")
            return {"Body": Body(b"mp3-bytes")}

    store = S3AssetStore("bucket", prefix="prefix", client=FakeS3())
    monkeypatch.setattr(routes, "get_asset_store", lambda: store)
    response = routes._asset_response(
        "s3://bucket/prefix/audio/a.mp3", "audio/mpeg"
    )

    async def collect() -> bytes:
        parts = []
        async for chunk in response.body_iterator:
            parts.append(chunk)
        return b"".join(parts)

    import asyncio

    assert asyncio.run(collect()) == b"mp3-bytes"


def test_asset_response_supports_s3_range(monkeypatch) -> None:
    import io

    from bloggy.api import routes
    from bloggy.core.assets import S3AssetStore

    class FakeS3:
        def get_object(self, Bucket, Key, Range=None):  # noqa: N803
            assert (Bucket, Key) == ("bucket", "prefix/v.mp4")
            assert Range == "bytes=0-3"
            return {
                "Body": io.BytesIO(b"mp4!"),
                "ContentRange": "bytes 0-3/10",
                "ContentLength": 4,
            }

    store = S3AssetStore("bucket", prefix="prefix", client=FakeS3())
    monkeypatch.setattr(routes, "get_asset_store", lambda: store)

    class FakeRequest:
        headers = {"range": "bytes=0-3"}

    response = routes._asset_response(
        "s3://bucket/prefix/v.mp4", "video/mp4", request=FakeRequest()
    )
    assert response.status_code == 206
    assert response.headers["content-range"] == "bytes 0-3/10"
    assert response.headers["accept-ranges"] == "bytes"


def test_asset_response_handles_special_filename_and_416(monkeypatch) -> None:
    import io

    from bloggy.api import routes
    from bloggy.core.assets import S3AssetStore

    class FakeS3:
        def get_object(self, Bucket, Key, Range=None):  # noqa: N803
            if Key == "prefix/refs/notes #2.pdf":
                return {"Body": io.BytesIO(b"pdf")}
            if Range:
                error = Exception("range")
                error.response = {
                    "ResponseMetadata": {"HTTPStatusCode": 416},
                    "Error": {"Code": "InvalidRange"},
                }
                raise error
            raise AssertionError(Key)

        def head_object(self, Bucket, Key):  # noqa: N803
            return {"ContentLength": 10}

    store = S3AssetStore("bucket", prefix="prefix", client=FakeS3())
    monkeypatch.setattr(routes, "get_asset_store", lambda: store)

    class NoRange:
        headers: dict[str, str] = {}

    class BadRange:
        headers = {"range": "bytes=99999999-"}

    ok = routes._asset_response(
        "s3://bucket/prefix/refs/notes #2.pdf", "application/pdf", request=NoRange()
    )
    assert ok.status_code == 200
    bad = routes._asset_response(
        "s3://bucket/prefix/v.mp4", "video/mp4", request=BadRange()
    )
    assert bad.status_code == 416
    assert bad.headers["content-range"] == "bytes */10"


def test_publish_from_rejected_article_upgrades_run(db: str) -> None:
    service = _service()
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])
    deadline = time.time() + 5
    while time.time() < deadline and service.get_run(run["id"])["status"] != "article_ready":
        time.sleep(0.05)
    service.decide_article(run["id"], "reject", reasons=["Lede is slow"])
    performance = PerformanceService(config=_config())
    performance.publish(run["id"], target="manual", mode="manual", url="https://example.com/post")
    detail = service.get_run(run["id"])
    assert detail["status"] == "article_accepted"
    assert detail["verdict"] == "accept"
    assert detail["verdict_reason"] == ""
    assert detail["verdict_comment"] == ""


def test_fetch_text_rejects_bad_port() -> None:
    from bloggy.providers.fetch import fetch_text

    with pytest.raises(RuntimeError, match="invalid port"):
        fetch_text("http://example.com:99999/")


def test_storyboard_drops_non_finite_values() -> None:
    from bloggy.video.storyboard import normalize_storyboard

    raw = {
        "title": "Explainer",
        "scenes": [
            {
                "heading": "Bars",
                "narration": "Numbers.",
                "kind": "bars",
                "items": ["A", "B"],
                "values": ["nan", "1.5", "inf", 2],
            }
        ],
    }
    scene = normalize_storyboard(raw)["scenes"][0]
    assert scene["values"] == [1.5, 2.0]


def test_wp_cli_resolves_category_name_to_id() -> None:
    from bloggy.providers.wordpress_cli import WordPressCliClient

    calls: list[tuple[str, ...]] = []

    def fake_run(*args, **kwargs):
        calls.append(args)
        if args[:3] == ("term", "list", "category"):
            return json.dumps(
                [{"term_id": 7, "name": "AI &amp; ML", "slug": "ai-ml"}]
            )
        return ""

    client = WordPressCliClient()
    client._run = fake_run  # type: ignore[method-assign]
    args = client._meta_args(None, ["tag"], "AI & ML", None)
    assert "--post_category=7" in args

    def create_run(*args, **kwargs):
        if args[:3] == ("term", "list", "category"):
            return "[]"
        if args[:3] == ("term", "create", "category"):
            return "9\n"
        return ""

    client._run = create_run  # type: ignore[method-assign]
    args = client._meta_args(None, None, "New Cat", None)
    assert "--post_category=9" in args


def test_init_rejects_unsupported_provider(home) -> None:
    import typer

    from bloggy.cli.init_cmd import run_init

    with pytest.raises(typer.Exit) as excinfo:
        run_init(
            provider="openai",
            api_key="sk-test",
            yes=True,
            skip_validation=True,
            no_start=True,
        )
    assert excinfo.value.exit_code == 2


def test_search_usage_is_recorded_and_counted(db: str, monkeypatch) -> None:
    import httpx

    from bloggy.providers.search.claude import ClaudeSearchProvider

    def fake_post(*args, **kwargs):
        return httpx.Response(
            200,
            json={
                "content": [
                    {
                        "type": "web_search_tool_result",
                        "content": [
                            {
                                "type": "web_search_result",
                                "url": "https://example.com/caching",
                                "title": "Caching",
                            }
                        ],
                    }
                ],
                "usage": {
                    "input_tokens": 1000,
                    "output_tokens": 200,
                    "server_tool_use": {"web_search_requests": 2},
                },
            },
        )

    monkeypatch.setattr("bloggy.providers.search.claude.httpx.post", fake_post)
    provider = ClaudeSearchProvider(model="m", api_key="k", fetch_pages=0)
    provider.search("topic")
    assert provider.last_usage is not None
    assert provider.last_usage["web_search_requests"] == 2
    assert provider.last_usage["cost_usd"] > 0.02

    class SearchWithUsage(FakeSearch):
        last_usage = {"web_search_requests": 2, "total_tokens": 1200, "cost_usd": 0.023}

    service = _service(search_factory=lambda config: SearchWithUsage())
    run = service.create_run("topic")
    service.execute(run["id"])
    detail = service.get_run(run["id"])
    assert detail["agent_usage"]["search"]["web_search_requests"] == 2
    assert detail["usage"]["web_search_requests"] == 2


def test_execute_can_defer_direct_draft(db: str) -> None:
    service = _service()
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"], auto_draft=False)
    detail = service.get_run(run["id"])
    assert detail["status"] == "drafting"
    assert detail["article"] is None
    assert service.start_draft_async(run["id"])
    deadline = time.time() + 5
    while time.time() < deadline and service.get_run(run["id"])["status"] != "article_ready":
        time.sleep(0.05)
    assert service.get_run(run["id"])["status"] == "article_ready"


def _extract(html: str) -> str:
    from bloggy.providers.fetch import _TextExtractor

    parser = _TextExtractor()
    parser.feed(html)
    return parser.text()


def test_page_text_prefers_main_content_over_navigation() -> None:
    passage = "Decision trees learn simple decision rules inferred from the data features. " * 8
    html = f"""<html><head><title>1.10. Decision Trees — docs</title>
    <style>body {{ color: red }}</style></head><body>
    <nav class="navbar"><a>Install</a><a>User Guide</a><a>API</a><a>Examples</a></nav>
    <div id="sk-sidebar-wrapper"><label>Toggle Menu</label><a>Prev</a><a>Up</a><a>Next</a></div>
    <div role="main"><h1>1.10. Decision Trees<a class="headerlink">¶</a></h1>
      <div><p>{passage}</p></div>
      <script>track()</script>
    </div>
    <footer>© 2007 - 2026, scikit-learn developers</footer></body></html>"""
    text = _extract(html)
    assert text.startswith("1.10. Decision Trees")
    assert "Decision trees learn simple decision rules" in text
    for chrome in ("Install", "User Guide", "Toggle Menu", "Prev", "developers", "track()", "¶"):
        assert chrome not in text
    # The page <title> duplicates the source title and is not part of the evidence.
    assert "— docs" not in text


def test_page_text_drops_chrome_without_a_main_region() -> None:
    body = "Entropy measures how mixed the classes in a node are, from zero upward. " * 4
    html = f"""<body><header><a>Home</a><a>Pricing</a></header>
    <div class="post"><p>{body}</p></div>
    <aside>Subscribe to the newsletter</aside><footer>All rights reserved</footer></body>"""
    text = _extract(html)
    assert "Entropy measures how mixed" in text
    for chrome in ("Home", "Pricing", "Subscribe", "All rights reserved"):
        assert chrome not in text


def test_page_text_ignores_layout_classes_on_the_page_itself() -> None:
    body = "Information gain is the parent entropy minus the weighted child entropy. " * 5
    # WordPress themes mark <body> with classes like "has-sidebar"; that is not a sidebar.
    html = f"""<html class="no-js"><body class="post-template has-sidebar navbar-fixed">
    <nav><a>Home</a></nav><main><p>{body}</p></main>
    <div class="sidebar"><p>Recent posts and other clutter</p></div></body></html>"""
    text = _extract(html)
    assert text.startswith("Information gain is the parent entropy")
    assert "Home" not in text and "Recent posts" not in text


def test_page_text_falls_back_when_markup_is_broken_or_thin() -> None:
    body = "Gini impurity is the chance a random sample is mislabeled. " * 6
    # An unclosed <nav> swallows the page: fall back to all visible text, never to nothing.
    broken = f"<body><nav><a>Menu</a><p>{body}</p></body>"
    assert "Gini impurity is the chance" in _extract(broken)
    # A tiny <article> teaser is not trusted over the rest of the page.
    thin = f"<body><article>Read more</article><div><p>{body}</p></div></body>"
    assert "Gini impurity is the chance" in _extract(thin)
    # A page wrapped in one big <form> (old ASP.NET sites) still yields its text.
    wrapped = f"<body><form><div><p>{body}</p></div></form></body>"
    assert "Gini impurity is the chance" in _extract(wrapped)
