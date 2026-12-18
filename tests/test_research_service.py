from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from fakes import (
    FakeSearch,
    fake_drafter_factory,
    fake_refiner_factory,
    fake_researcher_factory,
    fake_seo_factory,
)

from bloggy.agents.schemas import FragmentOperation, SeoIssue
from bloggy.core.config import Config, Defaults
from bloggy.core.db import session_scope
from bloggy.core.repositories import ArticleRepository, BriefRepository, SnapshotRepository
from bloggy.providers.search.base import SearchError
from bloggy.services.research import InvalidState, NotFound, ResearchService


def make_service(
    db: str, *, search=None, researcher=None, drafter=None, seo=None, refiner=None
) -> ResearchService:
    return ResearchService(
        config=Config(
            provider="anthropic",
            model="test-model",
            decision_model="",
            defaults=Defaults(auto_refine=False),
        ),
        search_factory=lambda config: search or FakeSearch(),
        researcher=researcher or fake_researcher_factory(),
        drafter=drafter or fake_drafter_factory(),
        seo=seo or fake_seo_factory(),
        refiner=refiner or fake_refiner_factory(),
    )


def test_create_execute_and_read_run(db: str) -> None:
    service = make_service(db)
    run = service.create_run("prompt caching for agents")
    assert run["status"] == "queued"

    service.execute(run["id"])
    detail = service.get_run(run["id"])
    assert detail["status"] == "research_ready"
    assert detail["brief"]["angle"].startswith("Why caching")
    assert len(detail["sources"]) == 2
    assert detail["sources"][0]["status"] == "proposed"
    assert detail["usage"]["total_tokens"] == 150

    with session_scope() as session:
        snapshots = SnapshotRepository(session).list_for_run(run["id"])
        assert len(snapshots) == 1
        assert snapshots[0].agent == "researcher"
        assert "Researcher in Bloggy" in snapshots[0].text


def test_reference_text_is_passed_to_researcher(db: str, tmp_path: Path) -> None:
    note = tmp_path / "notes.md"
    note.write_text("Editor's own framing: cache-friendly prompts.")
    captured: dict = {}
    service = make_service(db, researcher=fake_researcher_factory(captured))

    run = service.create_run("prompt caching", [str(note)])
    service.execute(run["id"])

    assert any("cache-friendly prompts" in text for text in captured["references"])
    assert captured["topic"] == "prompt caching"


def test_accept_and_reject_rules(db: str) -> None:
    service = make_service(db)
    run = service.create_run("topic")
    service.execute(run["id"])

    accepted = service.decide_research(run["id"], "accept")
    assert accepted["verdict"] == "accept"
    assert accepted["status"] in ("research_accepted", "drafting", "article_ready")

    with pytest.raises(InvalidState):
        service.decide_research(run["id"], "reject", reasons=["late"])

    second = service.create_run("second")
    service.execute(second["id"])
    rejected = service.decide_research(
        second["id"], "reject", reasons=["Sources are old"], comment="Try 2026 material."
    )
    assert rejected["status"] == "research_rejected"
    assert rejected["verdict_reason"] == "Sources are old"
    assert rejected["verdict_comment"] == "Try 2026 material."


def test_direct_draft_skips_the_gate(db: str) -> None:
    service = make_service(db)
    run = service.create_run("prompt caching", direct_draft=True)
    service.execute(run["id"])

    detail = service.get_run(run["id"])
    assert detail["status"] == "article_ready"
    assert detail["verdict"] == "accept"
    assert detail["article"]["title"] == "Cache-safe prompt layouts"
    assert "Stable prefixes" in detail["article"]["markdown"]
    assert detail["usage"]["total_tokens"] == 1020
    assert set(detail["agent_usage"]) == {"research", "drafter", "seo"}
    assert detail["article"]["blocks"]


def test_manual_accept_drafts(db: str) -> None:
    service = make_service(db)
    run = service.create_run("topic")
    service.execute(run["id"])
    service.draft(run["id"])

    detail = service.get_run(run["id"])
    assert detail["status"] == "article_ready"
    assert detail["article"]["title"] == "Cache-safe prompt layouts"


def test_source_update(db: str) -> None:
    service = make_service(db)
    run = service.create_run("topic")
    service.execute(run["id"])
    source_id = service.get_run(run["id"])["sources"][0]["id"]

    updated = service.update_source(
        run["id"], source_id, status="rejected", note="Not primary"
    )
    assert updated["status"] == "rejected"
    assert updated["note"] == "Not primary"


def test_decimal_usage_is_persisted(db: str) -> None:
    """Pydantic AI reports cost as Decimal; it must survive the JSON column."""
    base = fake_researcher_factory()

    def researcher(**kwargs):
        brief, _ = base(**kwargs)
        return brief, {"total_tokens": 10, "cost_usd": Decimal("0.0123")}

    service = make_service(db, researcher=researcher)
    run = service.create_run("topic")
    service.execute(run["id"])

    detail = service.get_run(run["id"])
    assert detail["status"] == "research_ready"
    assert detail["usage"]["cost_usd"] == 0.0123


def test_delete_hides_run_but_keeps_memory(db: str) -> None:
    service = make_service(db)
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])
    assert service.get_run(run["id"])["article"] is not None

    service.delete_run(run["id"])

    with pytest.raises(NotFound):
        service.get_run(run["id"])
    assert service.list_runs() == []
    with session_scope() as session:
        assert BriefRepository(session).get_for_run(run["id"]) is not None
        assert ArticleRepository(session).get_for_run(run["id"]) is not None


def test_seo_revision_creates_versions(db: str) -> None:
    seo = fake_seo_factory(
        issues=[
            SeoIssue(
                section="Why order matters",
                severity="high",
                issue="The lede does not answer the query",
                suggestion="Answer it in the first two sentences.",
            )
        ]
    )
    service = make_service(db, seo=seo)
    service.config.defaults.seo_rounds = 2
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])

    detail = service.get_run(run["id"])
    assert detail["status"] == "article_ready"
    assert len(detail["versions"]) == 2
    assert detail["article"]["seo_review"]["reviews"]
    assert detail["article"]["blocks"]


def test_feedback_refines_prompt_and_checkout(db: str) -> None:
    operation = FragmentOperation(
        op="add",
        scope_type="global",
        scope_value="",
        agent_role="drafter",
        text="Open with a direct answer.",
        rationale="Editor wanted a faster lede.",
    )
    service = make_service(db, refiner=fake_refiner_factory([operation]))
    service.config.defaults.auto_refine = False
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])

    service.submit_feedback(
        run["id"],
        target_type="article",
        target_id=None,
        verdict="reject",
        reasons=["Lede is slow"],
        comment="Answer first.",
    )
    service._refine_safe(run["id"], "test")

    timeline = service.prompts.timeline()
    assert len(timeline) == 2
    fragments = service.prompts.snapshot()
    assert fragments and fragments[0]["text"] == "Open with a direct answer."
    refined = timeline[0]
    assert refined["added"] == 1 and refined["revised"] == 0 and refined["retired"] == 0
    assert refined["changes"] == [
        {
            "op": "added",
            "id": fragments[0]["id"],
            "agent_role": "drafter",
            "scope_type": "global",
            "scope_value": "",
            "text": "Open with a direct answer.",
        }
    ]
    assert timeline[1]["changes"] == []

    with session_scope() as session:
        from bloggy.core.repositories import EventRepository

        refined_event = next(
            event
            for event in EventRepository(session).latest()
            if event.type == "prompt.refined"
        )
        assert refined_event.payload["added"] == 1
        assert refined_event.payload["changes"][0]["op"] == "added"
        assert refined_event.payload["changes"][0]["text"] == "Open with a direct answer."

    initial = timeline[-1]["id"]
    service.prompts.checkout(initial)
    assert service.prompts.snapshot() == []
    after_checkout = service.prompts.timeline()[0]
    assert after_checkout["retired"] == 1
    assert after_checkout["changes"][0]["op"] == "retired"
    assert after_checkout["changes"][0]["text"] == "Open with a direct answer."


def test_prompt_snapshot_changes_detects_added_revised_retired() -> None:
    from bloggy.services.prompts import _snapshot_changes

    left = [
        {"id": 1, "agent_role": "drafter", "scope_type": "global", "scope_value": "", "text": "a"},
        {"id": 2, "agent_role": "seo", "scope_type": "global", "scope_value": "", "text": "b"},
    ]
    right = [
        {"id": 1, "agent_role": "drafter", "scope_type": "global", "scope_value": "", "text": "a2"},
        {
            "id": 3,
            "agent_role": "drafter",
            "scope_type": "category",
            "scope_value": "ml",
            "text": "c",
        },
    ]
    changes = _snapshot_changes(left, right)
    assert [(c["op"], c["id"]) for c in changes] == [
        ("revised", 1),
        ("added", 3),
        ("retired", 2),
    ]
    assert changes[0]["previous"] == "a" and changes[0]["text"] == "a2"
    assert changes[1]["scope_type"] == "category" and changes[1]["scope_value"] == "ml"
    assert changes[2]["text"] == "b"


def test_storyboard_fence_and_frontmatter_export(db: str) -> None:
    from bloggy.services.export import display_markdown, strip_block_markers

    service = make_service(db)
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])

    article = service.get_run(run["id"])["article"]
    assert "```bloggy-storyboard" in article["markdown"]
    assert "<!-- bloggy:block=" in article["markdown"]
    shown = display_markdown(article["markdown"])
    assert "bloggy-storyboard" not in shown
    assert "bloggy:block" not in shown
    assert "## Why order matters" in shown

    document = service.export_article(run["id"])
    assert document.startswith("---\n")
    assert 'title: "Cache-safe prompt layouts"' in document
    assert 'category: "Agents"' in document
    assert 'tags: ["prompt caching", "cost"]' in document
    assert "seo_score: 8" in document
    assert "<!-- bloggy:block=" not in document
    assert "```bloggy-storyboard" in document
    assert "## Why order matters" in document
    stripped = strip_block_markers(article["markdown"])
    assert "<!--" not in stripped
    assert "## Why order matters" in stripped


def test_costs_are_tracked_per_agent(db: str) -> None:
    service = make_service(db)
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])

    costs = service.costs()
    assert costs["totals"]["cost_usd"] > 0
    assert set(costs["agents"]) >= {"research", "drafter", "seo"}
    assert costs["runs"][0]["agents"]["drafter"]["cost_usd"] > 0


def test_failure_is_recorded_on_run(db: str) -> None:
    service = make_service(db, search=FakeSearch(error=SearchError("search exploded")))
    run = service.create_run("topic")
    service.execute(run["id"])

    detail = service.get_run(run["id"])
    assert detail["status"] == "failed"
    assert "search exploded" in detail["error"]
