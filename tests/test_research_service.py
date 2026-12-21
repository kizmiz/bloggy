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

from bloggy.agents.schemas import FragmentOperation, RefinementProposal, SeoIssue
from bloggy.core.config import Config, Defaults
from bloggy.core.db import session_scope
from bloggy.core.repositories import (
    ArticleRepository,
    AudioRepository,
    BriefRepository,
    EventRepository,
    PublicationRepository,
    RunRepository,
    SnapshotRepository,
    VideoRepository,
)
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


def test_run_detail_lists_the_instructions_each_agent_was_told(db: str) -> None:
    service = make_service(db)
    service.prompts.editor_change(
        op="add",
        agent_role="drafter",
        scope_type="global",
        text="Open with a direct answer.",
    )
    # A category-scoped lesson only reaches runs in that category.
    service.prompts.editor_change(
        op="add",
        agent_role="seo",
        scope_type="category",
        scope_value="Agents",
        text="Name the framework in the meta description.",
    )
    service.prompts.editor_change(
        op="add",
        agent_role="seo",
        scope_type="category",
        scope_value="Cooking",
        text="List the substitutions up front.",
    )
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])
    detail = service.get_run(run["id"])
    instructions = detail["instructions"]
    assert [item["text"] for item in instructions["drafter"]] == ["Open with a direct answer."]
    # The run's category ("Agents", from the fake drafter) decides which scoped lesson applies.
    assert [item["text"] for item in instructions["seo"]] == [
        "Name the framework in the meta description."
    ]
    assert instructions["researcher"] == []


def test_run_list_marks_runs_with_narration_video_and_publishing(db: str) -> None:
    service = make_service(db)
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])
    before = {row["id"]: row for row in service.list_runs()}[run["id"]]
    assert before["has_audio"] is False
    assert before["has_video"] is False
    assert before["published"] is False
    with session_scope() as session:
        article = ArticleRepository(session).get_for_run(run["id"])
        assert article is not None
        audio = AudioRepository(session).create(
            run["id"], article.id, provider="elevenlabs", voice="v1", script="Hello."
        )
        AudioRepository(session).update(audio, status="ready", audio_key="audio/1.mp3")
        video = VideoRepository(session).create(run["id"], article.id, scene_count=1)
        VideoRepository(session).update(video, status="ready", final_key="video/1.mp4")
        ArticleRepository(session).update(article, status="published")
    after = {row["id"]: row for row in service.list_runs()}[run["id"]]
    assert after["has_audio"] is True
    assert after["has_video"] is True
    assert after["published"] is True


def test_scene_note_with_buttons_reaches_the_drafter(db: str) -> None:
    service = make_service(db)
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])
    scene_id = service.get_run(run["id"])["article"]["storyboard"]["scenes"][0]["id"]

    feedback = service.submit_feedback(
        run["id"],
        target_type="scene",
        target_id=scene_id,
        verdict="note",
        categories=["too_verbose"],
        comment="Trim this scene.",
    )
    assert feedback["stage"] == "draft"
    assert feedback["categories"] == ["too_verbose"]
    assert feedback["target_id"] == scene_id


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


def _scripted_seo(verdicts: list[str], seen: list[dict]):
    """An SEO specialist that gives the scripted verdicts in turn and records what it saw."""
    from bloggy.agents.schemas import SeoReview

    def seo(*, article, **kwargs):
        seen.append({"article": article["markdown"], **kwargs})
        verdict = verdicts[min(len(seen), len(verdicts)) - 1]
        return (
            SeoReview(
                verdict=verdict,
                redraft_note="Answer the query in the lede." if verdict == "send_back" else "",
                summary="Round review.",
                score=6 if verdict == "send_back" else 8,
                issues=[
                    SeoIssue(
                        section="Why order matters",
                        severity="high" if verdict == "send_back" else "low",
                        issue="The lede does not answer the query",
                        suggestion="Answer it in the first two sentences.",
                    )
                ],
            ),
            {"input_tokens": 80, "output_tokens": 40, "total_tokens": 120, "cost_usd": 0.001},
        )

    return seo


def test_seo_sends_drafts_back_until_it_passes(db: str) -> None:
    seen: list[dict] = []
    captured: dict = {}
    service = make_service(
        db,
        seo=_scripted_seo(["send_back", "send_back", "pass"], seen),
        drafter=fake_drafter_factory(captured),
    )
    service.config.defaults.seo_rounds = 4
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])

    detail = service.get_run(run["id"])
    reviews = detail["article"]["seo_review"]["reviews"]
    # Two send-backs, each redrafted and reviewed again, then a pass: no fourth review.
    assert [review["verdict"] for review in reviews] == ["send_back", "send_back", "pass"]
    assert [review["round"] for review in reviews] == [1, 2, 3]
    assert len(detail["versions"]) == 3
    assert not any(review.get("unresolved") for review in reviews)
    # The drafter revises from the specialist's own note, and each re-review sees the
    # review the revision answered.
    assert captured["seo_note"] == "Answer the query in the lede."
    assert seen[0]["previous_review"] is None
    assert seen[1]["previous_review"]["verdict"] == "send_back"
    assert [item["final_round"] for item in seen] == [False, False, False]
    with session_scope() as session:
        types = [event.type for event in EventRepository(session).since(0)]
    assert types.count("seo.sent_back") == 2
    assert "seo.unresolved" not in types


def test_seo_send_back_on_the_last_round_reaches_the_editor(db: str) -> None:
    seen: list[dict] = []
    service = make_service(db, seo=_scripted_seo(["send_back"], seen))
    service.config.defaults.seo_rounds = 2
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])

    detail = service.get_run(run["id"])
    reviews = detail["article"]["seo_review"]["reviews"]
    # One redraft, then the last review still wants changes: no unreviewed third version,
    # and the draft is handed to the editor flagged as unresolved.
    assert len(reviews) == 2 and len(detail["versions"]) == 2
    assert reviews[-1]["unresolved"] is True
    assert reviews[-1]["redraft_note"] == "Answer the query in the lede."
    assert seen[-1]["final_round"] is True
    assert detail["status"] == "article_ready"
    with session_scope() as session:
        assert "seo.unresolved" in [event.type for event in EventRepository(session).since(0)]


def _live_post(category: str, fmt: str) -> None:
    """A run published to WordPress in a category, carrying the given format."""
    with session_scope() as session:
        run = RunRepository(session).create(f"{category} {fmt} post")
        article = ArticleRepository(session).create(
            run.id, title="Old post", markdown="Body.", category=category
        )
        repo = PublicationRepository(session)
        pub = repo.create(
            run.id, article.id, target="wordpress", mode="publish", status="published"
        )
        repo.update(
            pub,
            video_url="https://site.example/v.mp4" if fmt == "video" else None,
            audio_url="https://site.example/a.mp3" if fmt == "audio" else None,
        )


def test_post_format_is_learned_from_what_the_editor_publishes(db: str) -> None:
    from bloggy.core.models import DEFAULT_TENANT
    from bloggy.services.post_format import editor_habit

    captured: dict = {}
    base_researcher = fake_researcher_factory()

    def researcher(**kwargs):
        brief, usage = base_researcher(**kwargs)
        brief.category = "Agents"
        return brief, usage

    service = make_service(
        db, researcher=researcher, drafter=fake_drafter_factory(captured)
    )
    # Two of the last three Agents posts went out as video; the rest of the blog is text.
    _live_post("Agents", "video")
    _live_post("Agents", "video")
    _live_post("Agents", "text")
    _live_post("Cooking", "text")
    with session_scope() as session:
        fmt, reason = editor_habit(session, DEFAULT_TENANT, "Agents")
        assert fmt == "video"
        assert reason == "You published 2 of your last 3 Agents posts as video posts."
        # Across the whole blog the history is split evenly, so no habit is claimed.
        assert editor_habit(session, DEFAULT_TENANT, "") is None
        # A category with too few posts of its own falls back to the whole blog.
        assert editor_habit(session, DEFAULT_TENANT, "Cooking") is None

    # The researcher files a new run under Agents, so it is drafted for video, and the
    # suggestion says why.
    run = service.create_run("topic")
    service.execute(run["id"])
    service.draft(run["id"])
    detail = service.get_run(run["id"])
    assert detail["article"]["category"] == "Agents"
    assert captured["post_format"] == "video"
    assert detail["post_format"] is None
    assert detail["post_format_suggested"] == "video"
    assert detail["post_format_reason"].startswith("You published 2 of your last 3 Agents")


def test_drafter_writes_for_the_planned_format() -> None:
    from bloggy.agents.drafter import _volatile_prompt

    assert "planned as a video post" in _volatile_prompt(post_format="video")
    assert "planned as an audio post" in _volatile_prompt(post_format="audio")
    text = _volatile_prompt(post_format="text")
    assert "planned as" not in text


def test_editor_edits_the_article_by_hand_and_the_drafter_learns(db: str) -> None:
    service = make_service(db)
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])
    before = service.get_run(run["id"])
    article = before["article"]
    original = article["display_markdown"]
    blocks = {block["heading"]: block["id"] for block in article["blocks"]}
    heading = next(iter(blocks))

    # Nothing changed: no version, no learning signal.
    same = service.edit_article(run["id"], markdown=original)
    assert same == {"changed": False, "version": None, "feedback_id": None}
    with pytest.raises(ValueError):
        service.edit_article(run["id"], markdown="   ")

    edited = original.replace(f"## {heading}", f"## {heading}\n\nThe editor's own line.", 1)
    edited += "\n## A new section\n\nWritten by hand.\n"
    result = service.edit_article(
        run["id"], markdown=edited, title="A sharper title", note="Lead with the claim."
    )
    assert result["changed"] is True

    detail = service.get_run(run["id"])
    assert detail["article"]["title"] == "A sharper title"
    assert "The editor's own line." in detail["article"]["display_markdown"]
    # The storyboard and section markers are rebuilt around the edit, and a section whose
    # heading survived keeps its id, so notes anchored to it still point at it.
    assert detail["article"]["storyboard"]["scenes"]
    new_blocks = {block["heading"]: block["id"] for block in detail["article"]["blocks"]}
    assert new_blocks[heading] == blocks[heading]
    assert "A new section" in new_blocks
    latest = detail["versions"][-1]
    assert latest["author"] == "editor" and latest["note"] == "Lead with the claim."
    assert latest["version"] == result["version"]

    # The edit is a learning decision with a diff the refiner reads.
    (decision,) = [f for f in detail["draft_feedback"] if f["verdict"] == "edited"]
    assert decision["comment"] == "Lead with the claim."
    assert decision["id"] == result["feedback_id"]
    with session_scope() as session:
        feedback, *_ = service._refine_context(session)
    (entry,) = [item for item in feedback if item["verdict"] == "edited"]
    assert "+The editor's own line." in entry["diff"]
    assert "+# A sharper title" in entry["diff"]


def test_hand_edit_summary_names_what_changed() -> None:
    from bloggy.services.research import _hand_edit_summary

    summary, diff = _hand_edit_summary(
        "Title", "Lede.\n\n## One\n\nOld.\n\n## Two\n\nKeep.",
        "Title", "Lede.\n\n## One\n\nNew.\n\n## Three\n\nAdded.",
    )
    assert summary == (
        "Edited the draft by hand: rewrote “One”; added “Three”; removed “Two”."
    )
    assert "-Old." in diff and "+New." in diff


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


def test_editor_can_write_reword_and_retire_instructions(db: str) -> None:
    from bloggy.core.repositories import EventRepository
    from bloggy.services.prompts import EDITOR_RATIONALE

    service = make_service(db)
    service.prompts.ensure_initial()

    # Writing an instruction commits it and marks it as the editor's own.
    added = service.edit_instruction(
        op="add", agent_role="drafter", text="  Open every article with a worked example.  "
    )
    assert added["commit"]["message"] == "Editor added an instruction for the drafter"
    assert [c["op"] for c in added["commit"]["changes"]] == ["added"]
    (fragment,) = added["fragments"]
    assert fragment["text"] == "Open every article with a worked example."
    assert fragment["by_editor"] is True and fragment["agent_role"] == "drafter"

    # Rewording keeps the same instruction, bumps its revision and records the old text.
    edited = service.edit_instruction(
        op="revise",
        fragment_id=fragment["id"],
        text="Open with a worked example readers can check.",
    )
    assert edited["commit"]["message"] == f"Editor edited instruction #{fragment['id']}"
    (change,) = edited["commit"]["changes"]
    assert change["op"] == "revised"
    assert change["previous"] == "Open every article with a worked example."
    assert edited["fragments"][0]["version"] == 2 and edited["fragments"][0]["by_editor"] is True

    # Nothing is committed for an empty, unchanged or unknown instruction.
    commits_before = len(service.prompts.timeline())
    with pytest.raises(ValueError, match="already says that"):
        service.edit_instruction(
            op="revise",
            fragment_id=fragment["id"],
            text="Open with a worked example readers can check.",
        )
    with pytest.raises(ValueError, match="cannot be empty"):
        service.edit_instruction(op="revise", fragment_id=fragment["id"], text="   ")
    with pytest.raises(ValueError, match="agent_role"):
        service.edit_instruction(op="add", agent_role="publisher", text="Ship it.")
    with pytest.raises(LookupError):
        service.edit_instruction(op="retire", fragment_id=9999)
    assert len(service.prompts.timeline()) == commits_before

    # The refiner is shown whose words each instruction is, and how long it has grown.
    captured: dict = {}

    def capture_refiner(*, feedback, fragments, profile, config, **kwargs):
        captured["fragments"] = fragments
        return RefinementProposal(message="No change", operations=[]), {}

    service.refiner = capture_refiner  # type: ignore[method-assign]
    run = service.create_run("topic")
    service.execute(run["id"])
    service._refine_safe(run["id"], "test")
    (seen,) = captured["fragments"]
    assert seen["by_editor"] is True
    assert seen["words"] == len("Open with a worked example readers can check.".split())

    # The refiner cannot reword or retire the editor's instruction, whatever it proposes.
    def meddling_refiner(*, feedback, fragments, profile, config, **kwargs):
        return (
            RefinementProposal(
                message="Rewrite the editor's instruction",
                operations=[
                    FragmentOperation(
                        op="revise",
                        fragment_id=fragment["id"],
                        text="Lead with a worked example.",
                        rationale="Feedback 12 asked for shorter openings.",
                    ),
                    FragmentOperation(
                        op="retire",
                        fragment_id=fragment["id"],
                        rationale="Feedback 13 contradicts it.",
                    ),
                ],
            ),
            {},
        )

    service.refiner = meddling_refiner  # type: ignore[method-assign]
    commits_before = len(service.prompts.timeline())
    service._refine_safe(run["id"], "test")
    (kept,) = service.prompts.snapshot()
    assert kept["text"] == "Open with a worked example readers can check."
    assert kept["by_editor"] is True and kept["version"] == 2
    assert len(service.prompts.timeline()) == commits_before  # no empty commit either
    with session_scope() as session:
        last = [e for e in EventRepository(session).since(0) if e.type.startswith("prompt.")][-1]
    assert last.type == "prompt.unchanged" and last.payload["skipped_editor"] == 2

    # A proposal that also teaches something new still lands, minus the protected part.
    mixed = service.prompts.apply(
        RefinementProposal(
            message="Add a lesson and try to reword the editor",
            operations=[
                FragmentOperation(
                    op="add", agent_role="seo", text="State the query in the title."
                ),
                FragmentOperation(
                    op="revise", fragment_id=fragment["id"], text="Something else entirely."
                ),
            ],
        ),
        provenance=[12],
    )
    assert mixed is not None and [c["op"] for c in mixed["changes"]] == ["added"]
    learned = next(f for f in service.prompts.snapshot() if f["agent_role"] == "seo")
    assert learned["by_editor"] is False

    # Checking out the commit with the editor's first wording keeps it the editor's.
    first_wording = added["commit"]["id"]
    service.prompts.checkout(first_wording)
    (restored,) = service.prompts.snapshot()
    assert restored["text"] == "Open every article with a worked example."
    assert restored["by_editor"] is True
    assert EDITOR_RATIONALE == "Written by the editor."

    # Retiring removes it from what agents see, keeps history, and lands on the wire.
    retired = service.edit_instruction(op="retire", fragment_id=fragment["id"])
    assert retired["fragments"] == []
    assert [c["op"] for c in retired["commit"]["changes"]] == ["retired"]
    assert service.prompts.active_for("drafter") == []
    with pytest.raises(LookupError):
        service.edit_instruction(op="retire", fragment_id=fragment["id"])
    with session_scope() as session:
        edits = [e for e in EventRepository(session).since(0) if e.type == "prompt.edited"]
    assert [e.payload["message"] for e in edits] == [
        "Editor added an instruction for the drafter",
        f"Editor edited instruction #{fragment['id']}",
        f"Editor retired instruction #{fragment['id']}",
    ]
    assert edits[-1].payload["retired"] == 1


def test_instruction_endpoints_add_edit_and_retire(app_client, auth: dict[str, str]) -> None:
    created = app_client.post(
        "/api/v1/prompts/fragments",
        headers=auth,
        json={"agent_role": "seo", "text": "State the query in the title.", "scope_type": "tag",
              "scope_value": "llm"},
    )
    assert created.status_code == 201
    fragment = created.json()["fragments"][0]
    assert fragment["scope_type"] == "tag" and fragment["scope_value"] == "llm"
    assert fragment["by_editor"] is True

    edited = app_client.patch(
        f"/api/v1/prompts/fragments/{fragment['id']}",
        headers=auth,
        json={"text": "Put the query in the title."},
    )
    assert edited.status_code == 200
    assert edited.json()["fragments"][0]["text"] == "Put the query in the title."

    assert app_client.patch(
        "/api/v1/prompts/fragments/9999", headers=auth, json={"text": "x"}
    ).status_code == 404
    assert app_client.post(
        "/api/v1/prompts/fragments", headers=auth, json={"agent_role": "seo", "text": "  "}
    ).status_code == 400

    retired = app_client.delete(f"/api/v1/prompts/fragments/{fragment['id']}", headers=auth)
    assert retired.status_code == 200 and retired.json()["fragments"] == []
    assert app_client.get("/api/v1/prompts", headers=auth).json()["fragments"] == []


def test_instruction_history_explains_each_revision(db: str) -> None:
    from bloggy.core.repositories import FeedbackRepository
    from bloggy.services.prompts import _decision_ids

    service = make_service(db)
    service.prompts.ensure_initial()
    run = service.create_run("prompt caching")
    service.execute(run["id"])
    detail = service.decide_research(
        run["id"], "reject", reasons=["Sources are too old"], comment="Prefer 2026 material"
    )
    reject_id = next(row["id"] for row in detail["feedback"] if row["verdict"] == "reject")
    note_id = service.submit_feedback(
        run["id"],
        target_type="research",
        target_id=None,
        verdict="note",
        comment="Cite the primary source.",
    )["id"]
    batch = [reject_id, note_id]

    # A refiner that names its decisions: only those are recorded, and only real ones.
    commit = service.prompts.apply(
        RefinementProposal(
            message="Prefer recent sources",
            operations=[
                FragmentOperation(
                    op="add",
                    agent_role="researcher",
                    text="Prefer sources from the last two years.",
                    rationale="The editor rejected a brief whose sources were too old.",
                    feedback_ids=[reject_id, 9999],
                )
            ],
        ),
        provenance=batch,
    )
    assert commit is not None
    fragment_id = commit["changes"][0]["id"]
    history = service.prompts.fragment_history(fragment_id)
    assert history["active"] is True and history["agent_role"] == "researcher"
    (first,) = history["versions"]
    assert first["rationale"] == "The editor rejected a brief whose sources were too old."
    (decision,) = first["decisions"]
    assert decision["id"] == reject_id and decision["run_id"] == run["id"]
    assert decision["run_title"] == "prompt caching"
    assert decision["verdict"] == "reject" and decision["comment"] == "Prefer 2026 material"

    # Older revisions recorded the whole batch: the ids cited in the rationale win, and a
    # weight such as 1.03 is not mistaken for decisions 1 and 3.
    service.prompts.apply(
        RefinementProposal(
            message="Ask for the primary source",
            operations=[
                FragmentOperation(
                    op="revise",
                    fragment_id=fragment_id,
                    text="Prefer sources from the last two years and cite the primary one.",
                    rationale=f"Feedback {note_id} (weight 1.03) asked for the primary source.",
                )
            ],
        ),
        provenance=batch,
    )
    newest = service.prompts.fragment_history(fragment_id)["versions"][0]
    assert newest["version"] == 2
    assert [item["id"] for item in newest["decisions"]] == [note_id]

    # The editor's own revision has no model rationale and no decisions behind it.
    service.edit_instruction(
        op="revise", fragment_id=fragment_id, text="Prefer recent primary sources."
    )
    mine = service.prompts.fragment_history(fragment_id)["versions"][0]
    assert mine["by_editor"] is True and mine["rationale"] == "" and mine["decisions"] == []
    assert [v["version"] for v in service.prompts.fragment_history(fragment_id)["versions"]] == [
        3,
        2,
        1,
    ]

    # A source decision is shown with the source it was about.
    source = service.get_run(run["id"])["sources"][0]
    service.update_source(run["id"], source["id"], status="rejected", note="Too old")
    with session_scope() as session:
        source_feedback = [
            row.id
            for row in FeedbackRepository(session).for_run(run["id"])
            if row.target_type == "source"
        ]
    service.prompts.apply(
        RefinementProposal(
            message="Distrust old pages",
            operations=[
                FragmentOperation(
                    op="add",
                    agent_role="researcher",
                    text="Check the publication date of every page.",
                    rationale="The editor dropped a source as too old.",
                    feedback_ids=source_feedback,
                )
            ],
        ),
        provenance=[*batch, *source_feedback],
    )
    dated = next(
        f for f in service.prompts.snapshot() if f["text"].startswith("Check the publication")
    )
    (about,) = service.prompts.fragment_history(dated["id"])["versions"][0]["decisions"]
    assert about["target_type"] == "source" and about["verdict"] == "rejected"
    assert about["source"]["url"] == source["url"]
    assert about["source"]["domain"] and "www." not in about["source"]["domain"]

    # Decisions the refiner names are shown exactly as recorded, however many there are and
    # whatever numbers its plain-language reason happens to contain.
    extra = [
        service.submit_feedback(
            run["id"],
            target_type="research",
            target_id=None,
            verdict="note",
            comment=f"Note {index}",
        )["id"]
        for index in range(6)
    ]
    assert note_id == 2  # the reason below mentions "2 years"; it must not be read as an id
    service.prompts.apply(
        RefinementProposal(
            message="Name many decisions",
            operations=[
                FragmentOperation(
                    op="add",
                    agent_role="researcher",
                    text="Say how old each source is.",
                    rationale="The editor kept asking for sources from the last 2 years.",
                    feedback_ids=[note_id, *extra],
                )
            ],
        ),
        provenance=[*batch, *extra, *source_feedback],
    )
    aged = next(f for f in service.prompts.snapshot() if f["text"].startswith("Say how old"))
    named = service.prompts.fragment_history(aged["id"])["versions"][0]["decisions"]
    assert [item["id"] for item in named] == [note_id, *extra]  # all seven, not one or none

    # With nothing cited, a small batch is shown whole and a large one not at all.
    assert _decision_ids("General tidy-up.", batch) == batch
    assert _decision_ids("General tidy-up.", list(range(1, 9))) == []
    assert _decision_ids("See 4, 12 and 7.5.", [4, 7, 12]) == [4, 12]

    # A decision deleted since (an undone source toggle) is simply absent from the history.
    with session_scope() as session:
        row = FeedbackRepository(session).by_ids([reject_id])[0]
        session.delete(row)
        session.commit()
    oldest = service.prompts.fragment_history(fragment_id)["versions"][-1]
    assert oldest["decisions"] == []
    with pytest.raises(LookupError):
        service.prompts.fragment_history(9999)


def test_instruction_history_endpoint(app_client, auth: dict[str, str]) -> None:
    created = app_client.post(
        "/api/v1/prompts/fragments",
        headers=auth,
        json={"agent_role": "drafter", "text": "Open with a worked example."},
    )
    fragment_id = created.json()["fragments"][0]["id"]
    history = app_client.get(f"/api/v1/prompts/fragments/{fragment_id}", headers=auth)
    assert history.status_code == 200
    body = history.json()
    assert body["text"] == "Open with a worked example." and body["active"] is True
    assert body["versions"][0]["by_editor"] is True
    assert app_client.get("/api/v1/prompts/fragments/9999", headers=auth).status_code == 404


def test_refiner_sees_which_decisions_are_new(db: str) -> None:
    captured: dict = {}

    def capture_refiner(*, feedback, fragments, profile, config, **kwargs):
        captured["feedback"] = feedback
        return RefinementProposal(message="No change", operations=[]), {}

    service = make_service(db)
    service.refiner = capture_refiner  # type: ignore[method-assign]
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])
    first = service.submit_feedback(
        run["id"], target_type="article", target_id=None, verdict="note", comment="One."
    )

    # The first update sees its decision as new; afterwards it is old news.
    service._refine_safe(run["id"], "test")
    assert [item["new"] for item in captured["feedback"]] == [True]
    service._refine_safe(run["id"], "test")
    assert [item["new"] for item in captured["feedback"]] == [False]

    # A decision made since the last update is marked new next to the older ones.
    second = service.submit_feedback(
        run["id"], target_type="article", target_id=None, verdict="note", comment="Two."
    )
    service._refine_safe(run["id"], "test")
    flags = {item["id"]: item["new"] for item in captured["feedback"]}
    assert flags[first["id"]] is False and flags[second["id"]] is True


def test_refine_preview_shows_operations_without_applying(db: str) -> None:
    operation = FragmentOperation(
        op="add",
        scope_type="global",
        agent_role="drafter",
        text="Open with a direct answer.",
        rationale="The editor asked for it.",
        feedback_ids=[],
    )
    service = make_service(db, refiner=fake_refiner_factory([operation]))
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])
    service.submit_feedback(
        run["id"], target_type="article", target_id=None, verdict="reject", comment="Answer first."
    )

    preview = service.refine_preview(run["id"])
    assert preview["new_decisions"] == 1
    (shown,) = preview["operations"]
    assert shown["op"] == "add" and shown["text"] == "Open with a direct answer."
    assert shown["rationale"] == "The editor asked for it."

    # Nothing was applied: no fragment, no prompt event, the decision still waits.
    assert service.prompts.snapshot() == []
    assert service.learning_status()["waiting"] == 1
    with session_scope() as session:
        prompt_events = [
            event for event in EventRepository(session).since(0) if event.type.startswith("prompt.")
        ]
    assert prompt_events == []

    # Applying afterwards still works and learns the same instruction.
    service._refine_safe(run["id"], "test")
    (applied,) = service.prompts.snapshot()
    assert applied["text"] == "Open with a direct answer."
    assert service.learning_status()["waiting"] == 0


def test_learning_status_counts_decisions_waiting_for_the_next_update(db: str) -> None:
    operation = FragmentOperation(
        op="add",
        scope_type="global",
        agent_role="drafter",
        text="Open with a direct answer.",
        rationale="The editor asked for it.",
    )
    service = make_service(db, refiner=fake_refiner_factory([operation]))
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])

    # Nothing to learn from yet.
    empty = service.learning_status()
    assert empty == {
        "waiting": 0,
        "waiting_ids": [],
        "waiting_decisions": [],
        "run_id": None,
        "last": None,
    }

    first = service.submit_feedback(
        run["id"], target_type="article", target_id=None, verdict="reject", comment="Answer first."
    )
    second = service.submit_feedback(
        run["id"],
        target_type="article",
        target_id=None,
        verdict="note",
        comment="Shorter sentences.",
    )
    before = service.learning_status()
    assert before["waiting"] == 2 and before["waiting_ids"] == [first["id"], second["id"]]
    assert before["run_id"] == run["id"] and before["last"] is None
    # The waiting decisions are listed newest first, with what the editor said.
    assert [item["id"] for item in before["waiting_decisions"]] == [second["id"], first["id"]]
    assert before["waiting_decisions"][0]["comment"] == "Shorter sentences."
    assert before["waiting_decisions"][0]["target_type"] == "article"
    assert {item["run_id"] for item in before["waiting_decisions"]} == {run["id"]}

    # Once learned, the decisions it looked at stop waiting; new ones wait again.
    service._refine_safe(run["id"], "test")
    after = service.learning_status()
    assert after["waiting"] == 0 and after["waiting_ids"] == []
    assert after["last"]["type"] == "refined"
    assert after["last"]["message"] == "Learn from recent decisions"
    assert after["last"]["added"] == 1 and after["last"]["revised"] == 0
    assert after["last"]["retired"] == 0
    assert [change["op"] for change in after["last"]["changes"]] == ["added"]
    assert after["last"]["changes"][0]["text"] == "Open with a direct answer."
    assert after["run_id"] == run["id"]

    third = service.submit_feedback(
        run["id"], target_type="article", target_id=None, verdict="note", comment="Add a summary."
    )
    waiting = service.learning_status()
    assert waiting["waiting"] == 1 and waiting["waiting_ids"] == [third["id"]]

    # An update that changes nothing still counts as having read the decisions.
    quiet = make_service(db)
    quiet._refine_safe(run["id"], "test")
    settled = quiet.learning_status()
    assert settled["waiting"] == 0 and settled["last"]["type"] == "unchanged"
    assert settled["last"]["changes"] == [] and settled["last"]["added"] == 0

    # Updates recorded before decision ids were kept fall back to their timestamp.
    with session_scope() as session:
        EventRepository(session).append(
            "prompt.unchanged",
            entity="run",
            entity_id=str(run["id"]),
            payload={"message": "Old-style update"},
        )
    old_style = quiet.learning_status()
    assert old_style["waiting"] == 0 and old_style["last"]["message"] == "Old-style update"
    quiet.submit_feedback(
        run["id"], target_type="article", target_id=None, verdict="note", comment="Later note."
    )
    assert quiet.learning_status()["waiting"] == 1

    # A failed update is reported with its error, and the decisions stay waiting.
    with session_scope() as session:
        EventRepository(session).append(
            "prompt.failed",
            entity="run",
            entity_id=str(run["id"]),
            payload={"error": "model unavailable"},
        )
    failed = quiet.learning_status()
    assert failed["last"]["type"] == "failed" and failed["last"]["error"] == "model unavailable"
    assert failed["waiting"] == 1


def test_learning_status_endpoint(app_client, auth: dict[str, str]) -> None:
    response = app_client.get("/api/v1/prompts/learning", headers=auth)
    assert response.status_code == 200
    body = response.json()
    assert body["waiting"] == 0 and "last" in body and "run_id" in body


def test_refine_preview_endpoint(db: str, app_client, auth: dict[str, str]) -> None:
    operation = FragmentOperation(
        op="add",
        scope_type="global",
        agent_role="drafter",
        text="Open with a direct answer.",
        rationale="The editor asked for it.",
    )
    service = make_service(db, refiner=fake_refiner_factory([operation]))
    app_client.app.state.research_service = service
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])
    service.submit_feedback(
        run["id"], target_type="article", target_id=None, verdict="reject", comment="Answer first."
    )

    response = app_client.post(
        "/api/v1/prompts/refine/preview", headers=auth, json={"run_id": run["id"]}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["message"] == "Learn from recent decisions"
    assert body["operations"][0]["text"] == "Open with a direct answer."


def test_accepted_draft_can_be_redrafted_with_an_addition(db: str) -> None:
    import time as _time

    captured: dict = {}
    service = make_service(db, drafter=fake_drafter_factory(captured))
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])
    service.decide_article(run["id"], "accept", comment="Good as is.")

    # Redrafting something you accepted needs a note saying what to add.
    with pytest.raises(InvalidState):
        service.redo_article(run["id"])

    service.redo_article(run["id"], note="Add a section on cache invalidation.")
    deadline = _time.time() + 5
    while _time.time() < deadline and service.get_run(run["id"])["status"] != "article_ready":
        _time.sleep(0.05)
    detail = service.get_run(run["id"])
    assert detail["status"] == "article_ready"
    # The drafter revises rather than rewrites, and the addition is what it is told to do,
    # not the old acceptance comment.
    assert captured["previous"]["revision"] is True
    assert captured["brief"]["editor_notes"]["comment"] == "Add a section on cache invalidation."
    # The addition is a draft note the agents can learn from.
    assert any(
        item["comment"] == "Add a section on cache invalidation."
        for item in detail["draft_feedback"]
    )
    # A rejected draft still redrafts from its rejection notes, as before.
    service.decide_article(run["id"], "reject", reasons=["Too long"], comment="Cut it down.")
    service.redo_article(run["id"])
    deadline = _time.time() + 5
    while _time.time() < deadline and service.get_run(run["id"])["status"] != "article_ready":
        _time.sleep(0.05)
    assert captured["previous"].get("revision") is False
    assert captured["brief"]["editor_notes"]["comment"] == "Cut it down."
