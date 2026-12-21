from __future__ import annotations

import pytest
from fakes import (
    FakeSearch,
    fake_drafter_factory,
    fake_refiner_factory,
    fake_researcher_factory,
    fake_seo_factory,
)
from fastapi.testclient import TestClient

from bloggy.agents.schemas import RefinementProposal
from bloggy.core.config import Config, Defaults
from bloggy.core.db import session_scope
from bloggy.core.repositories import FeedbackRepository, RunRepository
from bloggy.services.decision_weights import DecisionWeight, heuristic_weight
from bloggy.services.performance import PerformanceService
from bloggy.services.research import InvalidState, ResearchService


def _service(
    db: str,
    *,
    drafter=None,
    researcher=None,
    refiner=None,
    weigher=None,
) -> ResearchService:
    return ResearchService(
        config=Config(
            provider="anthropic",
            model="test-model",
            decision_model="",
            defaults=Defaults(auto_refine=False),
        ),
        search_factory=lambda config: FakeSearch(),
        researcher=researcher or fake_researcher_factory(),
        drafter=drafter or fake_drafter_factory(),
        seo=fake_seo_factory(),
        refiner=refiner or fake_refiner_factory(),
        weigher=weigher,
    )


def test_two_stage_separate_feedback_preserved_and_passed_to_drafter(db: str) -> None:
    drafter_briefs: list[dict] = []
    base_drafter = fake_drafter_factory()

    def spy_drafter(**kwargs):
        drafter_briefs.append(dict(kwargs["brief"]))
        return base_drafter(**kwargs)

    weigh_contexts: list[tuple[str, dict]] = []

    def spy_weigher(**kwargs):
        weigh_contexts.append((kwargs["target_type"], dict(kwargs["context"])))
        return heuristic_weight(
            target_type=kwargs["target_type"],
            verdict=kwargs["verdict"],
            reasons=kwargs["reasons"],
            comment=kwargs["comment"],
        ), {}

    service = _service(db, drafter=spy_drafter, weigher=spy_weigher)
    run = service.create_run("prompt caching")
    service.execute(run["id"])

    # Stage 1: standalone research note + research acceptance feedback.
    res_note = service.submit_feedback(
        run["id"],
        target_type="research",
        target_id=None,
        verdict="note",
        reasons=["Need latency benchmarks"],
        comment="Cite p95 numbers.",
    )
    assert res_note["stage"] == "research"
    assert res_note["is_combined"] is False

    # Accept research (synchronously draft afterwards so we control timing).
    service.decide_research(
        run["id"],
        "accept",
        reasons=["Good angle"],
        comment="Keep the benchmark table.",
    )
    # Wait for async draft or run synchronously if still queued.
    import time

    deadline = time.time() + 5
    while time.time() < deadline:
        detail = service.get_run(run["id"])
        if detail["status"] == "article_ready":
            break
        time.sleep(0.05)
    assert detail["status"] == "article_ready"
    assert drafter_briefs
    assert len(drafter_briefs[0]["research_feedback"]) == 2

    # Stage 2: leave separate draft feedback AND separate post-draft research feedback.
    block_id = detail["article"]["blocks"][0]["id"]
    section_fb = service.submit_feedback(
        run["id"],
        target_type="section",
        target_id=block_id,
        verdict="note",
        comment="Tighten the opening paragraph.",
    )
    assert section_fb["stage"] == "draft"

    # Also leave a separate research note AFTER the article already exists:
    # verify _feedback_context still sends research stage + brief angle/thesis.
    post_res_note = service.submit_feedback(
        run["id"],
        target_type="research",
        target_id=None,
        verdict="note",
        comment="Next time include a primary paper.",
    )
    assert post_res_note["stage"] == "research"
    last_research_ctx = [ctx for target, ctx in weigh_contexts if target == "research"][-1]
    assert last_research_ctx["stage"] == "research"
    assert last_research_ctx.get("brief_angle")

    # Reject the draft with separate drafting feedback.
    rejected = service.decide_article(
        run["id"],
        "reject",
        reasons=["Lede is slow"],
        comment="Open with the conclusion.",
    )
    assert rejected["research_verdict"]["verdict"] == "accept"
    assert rejected["research_verdict"]["comment"] == "Keep the benchmark table."
    assert rejected["draft_verdict"]["verdict"] == "reject"
    assert rejected["draft_verdict"]["comment"] == "Open with the conclusion."
    assert len(rejected["research_feedback"]) == 3
    assert len(rejected["draft_feedback"]) == 2
    assert all(item["stage"] == "research" for item in rejected["research_feedback"])
    assert all(item["stage"] == "draft" for item in rejected["draft_feedback"])

    # Redraft: drafter receives BOTH research_feedback AND draft_feedback (including section note).
    service.redo_article(run["id"])
    deadline = time.time() + 5
    while time.time() < deadline:
        redrafted = service.get_run(run["id"])
        if redrafted["status"] == "article_ready":
            break
        time.sleep(0.05)
    assert len(drafter_briefs) >= 2
    redraft_brief = drafter_briefs[-1]
    assert len(redraft_brief["research_feedback"]) == 3
    assert any(
        item["target_type"] == "section" and "Tighten" in item["comment"]
        for item in redraft_brief["draft_feedback"]
    )
    assert any(
        item["target_type"] == "article" and item["verdict"] == "reject"
        for item in redraft_brief["draft_feedback"]
    )


def test_combined_multiple_research_feedback_weighing_learning_and_verdicts(db: str) -> None:
    weigh_calls: list[dict] = []

    def spy_weigher(**kwargs):
        weigh_calls.append(kwargs)
        ctx = kwargs["context"]
        return heuristic_weight(
            target_type=kwargs["target_type"],
            verdict=kwargs["verdict"],
            reasons=kwargs["reasons"],
            comment=kwargs["comment"],
            run_count=ctx.get("run_count", 1),
        ), {
            "input_tokens": 25,
            "output_tokens": 0,
            "total_tokens": 25,
            "requests": 1,
            "cost_usd": 0.0005,
        }

    service = _service(db, weigher=spy_weigher)
    r1 = service.create_run("KV cache eviction strategies")
    r2 = service.create_run("Speculative decoding overhead")
    r3 = service.create_run("PagedAttention memory fragmentation")
    for r in (r1, r2, r3):
        service.execute(r["id"])

    # Single-run research note for weight comparison.
    single = service.submit_feedback(
        r1["id"],
        target_type="research",
        target_id=None,
        verdict="note",
        comment="Go deeper on hardware metrics.",
    )

    # Combined research note across 3 research runs.
    combined = service.submit_combined_research_feedback(
        [r1["id"], r2["id"], r3["id"]],
        verdict="note",
        reasons=["Need primary papers or benchmarks"],
        comment="All three briefs lean on secondary blog posts; cite primary papers.",
    )
    assert combined["is_combined"] is True
    assert combined["stage"] == "research"
    assert combined["run_ids"] == [r1["id"], r2["id"], r3["id"]]
    assert combined["weight"] > single["weight"]

    # Weigher was called ONCE for the combined feedback with all 3 runs in context.
    combined_call = weigh_calls[-1]
    assert combined_call["context"]["combined"] is True
    assert combined_call["context"]["run_count"] == 3
    assert len(combined_call["context"]["combined_runs"]) == 3

    # Every included run sees the combined feedback in both `feedback` and `research_feedback`.
    for rid in (r1["id"], r2["id"], r3["id"]):
        detail = service.get_run(rid)
        matching = [item for item in detail["research_feedback"] if item["id"] == combined["id"]]
        assert len(matching) == 1
        assert matching[0]["is_combined"] is True
        assert matching[0]["run_ids"] == [r1["id"], r2["id"], r3["id"]]

    # Refiner receives the combined feedback ONCE (no duplication) with combined_runs context.
    captured_feedback: list[dict] = []

    def capture_refiner(*, feedback, fragments, profile, config, **kwargs):
        captured_feedback.extend(feedback)
        return RefinementProposal(message="No change", operations=[]), {}

    service.refiner = capture_refiner  # type: ignore[method-assign]
    service._refine_safe(r1["id"], "test combined")
    combined_entries = [entry for entry in captured_feedback if entry["id"] == combined["id"]]
    assert len(combined_entries) == 1
    assert combined_entries[0]["stage"] == "research"
    assert combined_entries[0]["is_combined"] is True
    assert combined_entries[0]["related_run_ids"] == [r1["id"], r2["id"], r3["id"]]
    assert len(combined_entries[0]["combined_runs"]) == 3

    # Combined reject applies to multiple runs together.
    rejected = service.submit_combined_research_feedback(
        [r2["id"], r3["id"]],
        verdict="reject",
        reasons=["Angle is too broad"],
        comment="Narrow both briefs to a single production bottleneck.",
    )
    assert rejected["verdict"] == "reject"
    assert service.get_run(r2["id"])["status"] == "research_rejected"
    assert service.get_run(r3["id"])["status"] == "research_rejected"
    assert service.get_run(r1["id"])["status"] == "research_ready"

    # Validation edge cases.
    with pytest.raises(ValueError):
        service.submit_combined_research_feedback([r1["id"]], comment="Only one")
    with pytest.raises(ValueError):
        service.submit_combined_research_feedback([r1["id"], r2["id"]], verdict="note", comment="")
    with pytest.raises(InvalidState):
        # r2 is already research_rejected, so combined accept must reject cleanly.
        service.submit_combined_research_feedback([r1["id"], r2["id"]], verdict="accept")


def test_combined_research_feedback_api_endpoints(
    app_client: TestClient, auth: dict[str, str]
) -> None:
    service = _service("unused")
    app_client.app.state.research_service = service

    r1 = service.create_run("Topic alpha")
    r2 = service.create_run("Topic beta")
    service.execute(r1["id"])
    service.execute(r2["id"])

    resp = app_client.post(
        "/api/v1/research/feedback",
        headers=auth,
        json={
            "run_ids": [r1["id"], r2["id"]],
            "verdict": "note",
            "reasons": ["Sources are too generic"],
            "comment": "Both briefs need deeper primary sourcing.",
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["is_combined"] is True
    assert body["run_ids"] == [r1["id"], r2["id"]]
    assert body["stage"] == "research"

    # Also test routing via /api/v1/feedback with run_ids.
    resp2 = app_client.post(
        "/api/v1/feedback",
        headers=auth,
        json={
            "run_id": r1["id"],
            "run_ids": [r1["id"], r2["id"]],
            "target_type": "research",
            "verdict": "reject",
            "reasons": ["Angle is too broad"],
            "comment": "Redo both with sharper theses.",
        },
    )
    assert resp2.status_code == 201, resp2.text
    r1_after = app_client.get(f"/api/v1/runs/{r1['id']}", headers=auth).json()
    r2_after = app_client.get(f"/api/v1/runs/{r2['id']}", headers=auth).json()
    assert r1_after["status"] == "research_rejected"
    assert r2_after["status"] == "research_rejected"


def test_publishing_sets_published_at_validates_manual_url_and_records_weigher_cleanly(
    db: str,
) -> None:
    service = _service(db)
    run = service.create_run("Publish review topic", direct_draft=True)
    service.execute(run["id"])

    weighed: list[dict] = []

    def spy_weigher(**kwargs):
        assert kwargs["context"]["stage"] == "draft"
        weighed.append(kwargs)
        return (
            DecisionWeight(
                weight=2.4,
                source="openrouter",
                model="liquid/d1.3",
                significance=3.0,
                confidence=0.9,
                persistence=0.8,
                scope="global",
                rationale="Published article signal.",
            ),
            {"input_tokens": 50, "output_tokens": 0, "total_tokens": 50, "cost_usd": 0.0001},
        )

    perf = PerformanceService(
        config=Config(decision_model="liquid/d1.3"),
        weigher=spy_weigher,
    )

    with pytest.raises(ValueError, match="http:// or https://"):
        perf.publish(run["id"], target="manual", mode="manual", url="javascript:alert(1)")

    pub = perf.publish(
        run["id"], target="manual", mode="manual", url="https://blog.example/post-1"
    )
    assert pub["status"] == "published"
    assert pub["published_at"] is not None
    assert pub["newly_published"] is True

    detail = service.get_run(run["id"])
    assert detail["agent_usage"]["weigher"]["total_tokens"] == 50
    published_fb = [f for f in detail["draft_feedback"] if f["verdict"] == "published"]
    assert len(published_fb) == 1
    assert published_fb[0]["weight"] == 2.4
    # The publish reads as a sentence, not the post's URL; the link stays in the metadata.
    assert published_fb[0]["comment"] == "Published by hand."
    assert published_fb[0]["weight_meta"]["url"] == "https://blog.example/post-1"
    assert weighed[-1]["comment"] == "Published by hand."
    assert weighed[-1]["context"]["url"] == "https://blog.example/post-1"


def test_recent_for_learning_deprioritizes_run_only_scope(db: str) -> None:
    with session_scope() as session:
        run = RunRepository(session).create("scope priority test")
        repo = FeedbackRepository(session)
        durable = repo.create(
            run.id,
            target_type="article",
            target_id=None,
            verdict="reject",
            comment="Durable global rule",
            weight=2.5,
            weight_source="openrouter",
            weight_meta={"scope": "global", "rationale": "durable"},
        )
        run_only = repo.create(
            run.id,
            target_type="article",
            target_id=None,
            verdict="reject",
            comment="One-off typo",
            weight=3.9,
            weight_source="openrouter",
            weight_meta={"scope": "run_only", "rationale": "one-off"},
        )
        for index in range(10):
            repo.create(
                run.id,
                target_type="section",
                target_id=f"b-{index}",
                verdict="note",
                comment="recent small note",
                weight=0.3,
                weight_source="heuristic",
                weight_meta={"scope": "global"},
            )
        # limit=2 -> 1 newest + 1 best older; durable (2.5, global) must beat run_only (3.9)
        # for the older high-weight slot.
        selected = repo.recent_for_learning(2, max_sources=0)
    ids = {row.id for row in selected}
    assert durable.id in ids
    assert run_only.id not in ids


def test_sectional_feedback_quote_matching_categories_and_weighting(db: str) -> None:
    from bloggy.core.feedback_taxonomy import normalize_feedback_categories

    # Alias normalization works for both keys and human labels.
    assert normalize_feedback_categories(
        ["Tone and style", "vague", "unreliable source", "incorrect_info", "missed prompt"]
    ) == ["tone_style", "vagueness", "source_unreliable", "incorrect_info", "missed_request"]

    with pytest.raises(ValueError, match="Unknown feedback category"):
        normalize_feedback_categories(["not_a_real_category"])

    drafter_briefs: list[dict] = []
    base_drafter = fake_drafter_factory()

    def spy_drafter(**kwargs):
        drafter_briefs.append(dict(kwargs["brief"]))
        return base_drafter(**kwargs)

    service = _service(db, drafter=spy_drafter)
    run = service.create_run("prompt caching", direct_draft=True)
    service.execute(run["id"])
    detail = service.get_run(run["id"])
    assert detail["article"]["sections"]
    first_section = detail["article"]["sections"][0]

    # Quote matching auto-targets the exact section even when target_type defaults to "article".
    quoted = service.submit_feedback(
        run["id"],
        target_type="article",
        target_id=None,
        quote=first_section["text"][:28],
        categories=["tone and style", "vagueness"],
        comment="Sound more direct and give exact cache-hit latency numbers.",
    )
    assert quoted["target_type"] == "section"
    assert quoted["target_id"] == first_section["id"]
    assert quoted["section_heading"] == first_section["heading"]
    assert quoted["weight_meta"]["quote_matched"] is True
    assert quoted["categories"] == ["tone_style", "vagueness"]
    assert quoted["category_labels"] == ["Tone and style", "Too vague or hand-wavy"]
    assert quoted["quote"] == first_section["text"][:28]

    # High-severity category (incorrect_info / missed_request / source_unreliable) weighs higher
    # than a minor craft category (too_verbose).
    minor_sec = service.submit_feedback(
        run["id"],
        target_type="section",
        target_id=None,
        section="1",
        categories=["too_verbose"],
        comment="Trim filler.",
    )
    critical_sec = service.submit_feedback(
        run["id"],
        target_type="section",
        target_id=None,
        section=first_section["heading"],
        categories=["incorrect_info", "source_unreliable"],
        comment="That latency figure misquotes the benchmark paper.",
    )
    assert critical_sec["weight"] > minor_sec["weight"]

    # Source flagged as unreliable weighs more than a bare source drop.
    sources = detail["sources"]
    service.update_source(run["id"], sources[0]["id"], status="rejected")
    if len(sources) > 1:
        service.update_source(
            run["id"],
            sources[1]["id"],
            status="rejected",
            categories=["source_unreliable"],
            note="Vendor marketing page with unverified claims.",
        )
        fb_rows = service.get_run(run["id"])["research_feedback"]
        bare_src = next(f for f in fb_rows if f["target_id"] == str(sources[0]["id"]))
        flagged_src = next(f for f in fb_rows if f["target_id"] == str(sources[1]["id"]))
        assert flagged_src["categories"] == ["source_unreliable"]
        assert flagged_src["weight"] > bare_src["weight"]

    # Refiner receives categories, quote, and section_heading.
    refiner_rows: list[dict] = []

    def capture_refiner(*, feedback, fragments, profile, config, **kwargs):
        refiner_rows.extend(feedback)
        return RefinementProposal(message="No change", operations=[]), {}

    service.refiner = capture_refiner  # type: ignore[method-assign]
    service._refine_safe(run["id"], "test sectional")
    matched_entry = next(entry for entry in refiner_rows if entry["id"] == quoted["id"])
    assert matched_entry["categories"] == ["tone_style", "vagueness"]
    assert matched_entry["quote"] == first_section["text"][:28]
    assert matched_entry["section_heading"] == first_section["heading"]

    # Invalid section name gives clear error.
    with pytest.raises(ValueError, match="Section .* not found"):
        service.submit_feedback(
            run["id"],
            target_type="section",
            target_id=None,
            section="Nonexistent Heading",
            comment="Fix this.",
        )


def test_feedback_categories_and_sectional_api(
    app_client: TestClient, auth: dict[str, str]
) -> None:
    service = _service("unused")
    app_client.app.state.research_service = service

    cats_resp = app_client.get("/api/v1/feedback/categories", headers=auth)
    assert cats_resp.status_code == 200
    keys = {item["key"] for item in cats_resp.json()["categories"]}
    expected = {
        "tone_style",
        "incorrect_info",
        "vagueness",
        "missed_request",
        "source_unreliable",
    }
    assert expected <= keys

    run = service.create_run("API sectional test", direct_draft=True)
    service.execute(run["id"])
    detail = service.get_run(run["id"])
    snippet = detail["article"]["sections"][0]["text"][:24]

    resp = app_client.post(
        "/api/v1/feedback",
        headers=auth,
        json={
            "run_id": run["id"],
            "quote": snippet,
            "categories": ["tone_style", "missed_request"],
            "comment": "Stay focused on the practical migration steps.",
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["target_type"] == "section"
    assert body["section_heading"] == detail["article"]["sections"][0]["heading"]
    assert body["categories"] == ["tone_style", "missed_request"]
    assert body["quote"] == snippet


def test_wordpress_rest_retries_without_meta_on_403_and_strips_duplicate_h1(db: str) -> None:
    import json

    import httpx

    from bloggy.providers.wordpress import WordPressClient
    from bloggy.providers.wordpress_cli import WordPressCliClient

    attempts: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/posts"):
            payload = json.loads(request.content)
            attempts.append(payload)
            if "meta" in payload:
                return httpx.Response(
                    403,
                    json={
                        "code": "rest_cannot_edit",
                        "message": (
                            "Sorry, you are not allowed to edit the "
                            "_yoast_wpseo_metadesc custom field."
                        ),
                    },
                )
            return httpx.Response(
                201, json={"id": 99, "link": "https://site.example/p/99", "status": "publish"}
            )
        return httpx.Response(200, json=[])

    client = httpx.Client(transport=httpx.MockTransport(handler))
    wp = WordPressClient("https://site.example", "editor", "app-pass", client=client)
    res = wp.publish(
        "My Title",
        "<p>Hello</p>",
        status="publish",
        excerpt="Short desc",
        seo={"description": "Short desc", "focus_keyword": "caching"},
    )
    assert res["id"] == 99
    assert len(attempts) == 2
    assert "meta" in attempts[0]
    assert "meta" not in attempts[1]

    # WP-CLI fetch_metrics reads post_views_count when present.
    cli = WordPressCliClient(path="/var/www/wp")
    cli._run = lambda *args, **kwargs: "347" if "post_views_count" in args else ""  # type: ignore[method-assign]
    stats = cli.fetch_metrics(99)
    assert stats is not None and stats["views"] == 347

    # Duplicate H1 matching article title is stripped before HTML conversion.
    from bloggy.services.performance import _strip_duplicate_h1

    assert _strip_duplicate_h1("# My Title\n\nBody paragraph.", "My Title") == "Body paragraph."
    assert _strip_duplicate_h1("# Other Heading\n\nBody.", "My Title").startswith("# Other Heading")
