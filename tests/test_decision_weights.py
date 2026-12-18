from __future__ import annotations

import httpx
from fakes import (
    FakeSearch,
    fake_drafter_factory,
    fake_refiner_factory,
    fake_researcher_factory,
    fake_seo_factory,
)

from bloggy.agents.schemas import RefinementProposal
from bloggy.core.config import Config, Defaults
from bloggy.core.db import session_scope
from bloggy.core.repositories import FeedbackRepository, RunRepository
from bloggy.services import decision_weights as dw
from bloggy.services.decision_weights import (
    DecisionWeight,
    coerce_decision_weight,
    heuristic_weight,
    weigh_decision,
    weight_from_signals,
)
from bloggy.services.research import ResearchService


def _service(db: str, *, weigher=None, refiner=None) -> ResearchService:
    return ResearchService(
        config=Config(
            provider="anthropic",
            model="test-model",
            decision_model="liquid/d1.3",
            defaults=Defaults(auto_refine=False),
        ),
        search_factory=lambda config: FakeSearch(),
        researcher=fake_researcher_factory(),
        drafter=fake_drafter_factory(),
        seo=fake_seo_factory(),
        refiner=refiner or fake_refiner_factory(),
        weigher=weigher,
    )


def test_heuristic_weights_rank_decisions_by_importance() -> None:
    article_reject = heuristic_weight(
        target_type="article",
        verdict="reject",
        reasons=["Lede is slow"],
        comment="Answer first.",
    )
    research_reject = heuristic_weight(
        target_type="research",
        verdict="reject",
        reasons=["Too generic"],
        comment="Go deeper",
    )
    article_accept = heuristic_weight(target_type="article", verdict="accept")
    section_note = heuristic_weight(
        target_type="section", verdict="note", comment="Name the query in the heading."
    )
    source_toggle = heuristic_weight(target_type="source", verdict="accepted")
    blank_note = heuristic_weight(target_type="article", verdict="note")

    assert article_reject.weight > research_reject.weight > article_accept.weight
    assert section_note.weight > source_toggle.weight > blank_note.weight
    assert article_reject.weight > 2.0
    assert source_toggle.weight < 1.0
    for result in (
        article_reject,
        research_reject,
        article_accept,
        section_note,
        source_toggle,
        blank_note,
    ):
        assert 0.1 <= result.weight <= 4.0
        assert result.source == "heuristic"
        assert result.significance is not None
        assert result.rationale
    # Reasoned decisions may teach a durable lesson; bare ones stay run-specific.
    assert article_reject.scope == "global"
    assert research_reject.scope == "global"
    assert section_note.scope == "global"
    assert source_toggle.scope == "run_only"
    assert blank_note.scope == "run_only"


def test_heuristic_scope_keeps_bare_decisions_run_only() -> None:
    bare_article_reject = heuristic_weight(target_type="article", verdict="reject")
    bare_research_reject = heuristic_weight(target_type="research", verdict="reject")
    bare_source_toggle = heuristic_weight(target_type="source", verdict="accepted")
    blank_scene_note = heuristic_weight(target_type="scene", verdict="note", comment="   ")
    categorized_source = heuristic_weight(
        target_type="source",
        verdict="rejected",
        categories=["source_unreliable"],
    )
    quoted_section = heuristic_weight(
        target_type="section",
        verdict="note",
        quote="A cited claim.",
    )
    for result in (
        bare_article_reject,
        bare_research_reject,
        bare_source_toggle,
        blank_scene_note,
    ):
        assert result.scope == "run_only"
        assert result.scope_confidence == 0.6
        assert "run_only" in result.rationale
    for result in (categorized_source, quoted_section):
        assert result.scope == "global"
        assert "global" in result.rationale
    meta = bare_research_reject.to_meta()
    assert meta["scope"] == "run_only"
    assert meta["scope_confidence"] == 0.6
    # Publishing is a durable approval even though its reason label is system-generated.
    published = heuristic_weight(
        target_type="article",
        verdict="published",
        reasons=["wordpress publish"],
        comment="https://example.com/post",
    )
    assert published.scope == "global"
    assert "Publishing is a durable approval" in published.rationale


def test_weight_from_signals_is_bounded_and_monotonic() -> None:
    low = weight_from_signals(0.0, 0.0, 0.0)
    mid = weight_from_signals(2.0, 0.8, 0.7)
    high = weight_from_signals(4.0, 1.0, 1.0)
    assert dw.WEIGHT_MIN <= low < mid < high <= dw.WEIGHT_MAX
    assert weight_from_signals(99, 99, 99) == dw.WEIGHT_MAX
    assert weight_from_signals(-10, -10, -10) == dw.WEIGHT_MIN


def test_weigh_decision_uses_model_response_and_usage(monkeypatch) -> None:
    from pydantic_ai.models.decision import (
        ChoiceAnswer,
        DecisionResponse,
        NoulAnswer,
        ScoreAnswer,
    )
    from pydantic_ai.usage import RequestUsage

    response = DecisionResponse(
        answers={
            "significance": ScoreAnswer(
                score=3.6,
                confidence=0.8,
                probabilities={0: 0.0, 1: 0.05, 2: 0.2, 3: 0.45, 4: 0.3},
            ),
            "persistence": NoulAnswer(noul=0.9),
            "scope": ChoiceAnswer(
                choice="category",
                confidence=0.7,
                probabilities={"global": 0.1, "category": 0.7, "tag": 0.15, "run_only": 0.05},
            ),
        },
        model_name="liquid/d1.3",
        usage=RequestUsage(input_tokens=120, output_tokens=0, cost=0.0002),
    )
    captured: dict = {}

    def fake_decide(model_name, api_key, request, **kwargs):
        captured.update(model_name=model_name, api_key=api_key, request=request)
        return response

    monkeypatch.setattr(dw, "_decide_with_openrouter", fake_decide)
    weight, usage = weigh_decision(
        target_type="article",
        verdict="reject",
        reasons=["Slow lede"],
        comment="Answer first.",
        context={"topic": "prompt caching", "category": "Agents"},
        config=Config(decision_model="liquid/d1.3"),
        api_key="sk-or-test",
    )

    assert captured["model_name"] == "liquid/d1.3"
    assert captured["api_key"] == "sk-or-test"
    assert "Slow lede" in captured["request"].state
    assert set(captured["request"].questions) == {"significance", "persistence", "scope"}
    assert "run_only" in captured["request"].questions["scope"].instructions
    assert weight.source == "openrouter"
    assert weight.model == "liquid/d1.3"
    assert weight.significance == 3.6
    assert weight.scope == "category"
    assert weight.weight == weight_from_signals(3.6, 0.8, 0.9)
    assert usage == {
        "input_tokens": 120,
        "output_tokens": 0,
        "total_tokens": 120,
        "requests": 1,
        "cost_usd": 0.0002,
    }
    meta = weight.to_meta()
    assert meta["scope"] == "category"
    assert meta["rationale"]


def test_weigh_decision_falls_back_when_disabled_missing_or_failing(monkeypatch) -> None:
    def fail(*args, **kwargs):
        raise AssertionError("decision model should not have been called")

    monkeypatch.setattr(dw, "_decide_with_openrouter", fail)
    disabled, usage = weigh_decision(
        target_type="article",
        verdict="reject",
        reasons=["Slow lede"],
        config=Config(decision_model=""),
        api_key="sk-or-test",
    )
    assert disabled.source == "heuristic"
    assert "disabled" in disabled.rationale
    assert usage == {}

    monkeypatch.setattr(dw, "get_key", lambda provider: None)
    missing, usage = weigh_decision(
        target_type="article",
        verdict="reject",
        reasons=["Slow lede"],
        config=Config(decision_model="liquid/d1.3"),
    )
    assert missing.source == "heuristic"
    assert "No OpenRouter key" in missing.rationale
    assert usage == {}

    def explode(*args, **kwargs):
        raise RuntimeError("network unavailable")

    monkeypatch.setattr(dw, "_decide_with_openrouter", explode)
    fallback, usage = weigh_decision(
        target_type="article",
        verdict="reject",
        reasons=["Slow lede"],
        comment="Answer first.",
        config=Config(decision_model="liquid/d1.3"),
        api_key="sk-or-test",
    )
    assert fallback.source == "heuristic"
    assert fallback.error == "network unavailable"
    assert fallback.attempted_model == "liquid/d1.3"
    assert fallback.weight > 2.0
    assert "fallback" in fallback.rationale
    assert usage == {}


def test_weigh_decision_falls_back_on_malformed_response(monkeypatch) -> None:
    class EmptyResponse:
        answers: dict = {}
        usage = None

    monkeypatch.setattr(dw, "_decide_with_openrouter", lambda *a, **k: EmptyResponse())
    weight, usage = weigh_decision(
        target_type="article",
        verdict="reject",
        reasons=["Slow lede"],
        config=Config(decision_model="liquid/d1.3"),
        api_key="sk-or-test",
    )
    assert weight.source == "heuristic"
    assert weight.error
    assert usage == {}


def test_coerce_decision_weight_accepts_dicts_and_clamps() -> None:
    weight, usage = coerce_decision_weight(
        {
            "weight": 99,
            "weight_source": "openrouter",
            "weight_model": "liquid/d1.3",
            "scope": "tag",
            "rationale": "strong signal",
        },
        {"input_tokens": 5},
    )
    assert weight.weight == dw.WEIGHT_MAX
    assert weight.source == "openrouter"
    assert weight.model == "liquid/d1.3"
    assert weight.scope == "tag"
    assert weight.rationale == "strong signal"
    assert usage == {"input_tokens": 5}


def test_recent_for_learning_keeps_old_high_weight_decisions(db: str) -> None:
    with session_scope() as session:
        run = RunRepository(session).create("topic")
        repo = FeedbackRepository(session)
        heavy = repo.create(
            run.id,
            target_type="article",
            target_id=None,
            verdict="reject",
            reasons=["Slow lede"],
            comment="Answer first.",
            weight=3.8,
            weight_source="openrouter",
            weight_model="liquid/d1.3",
            weight_meta={"scope": "global", "rationale": "final rejection"},
        )
        for index in range(30):
            repo.create(
                run.id,
                target_type="section",
                target_id=f"block-{index}",
                verdict="note",
                comment="small note",
                weight=0.2,
                weight_source="heuristic",
            )
        heavy_source = repo.create(
            run.id,
            target_type="source",
            target_id="source-heavy",
            verdict="rejected",
            comment="Not primary",
            weight=1.5,
            weight_source="openrouter",
        )
        for index in range(10):
            repo.create(
                run.id,
                target_type="source",
                target_id=f"source-{index}",
                verdict="accepted",
                weight=0.2,
                weight_source="heuristic",
            )
        selected = repo.recent_for_learning(4, max_sources=2)
        default_row = repo.create(
            run.id,
            target_type="article",
            target_id=None,
            verdict="note",
            comment="legacy",
        )

    selected_ids = {row.id for row in selected}
    assert heavy.id in selected_ids
    assert heavy_source.id in selected_ids
    assert sum(1 for row in selected if row.target_type == "source") == 2
    assert sum(1 for row in selected if row.target_type != "source") == 4
    assert [row.id for row in selected] == sorted(selected_ids)
    assert default_row.weight == 1.0
    assert default_row.weight_source == "default"


def test_service_weights_feedback_tracks_usage_and_sends_weights_to_refiner(db: str) -> None:
    calls: list[dict] = []

    def weigher(**kwargs):
        calls.append(kwargs)
        target = kwargs["target_type"]
        verdict = kwargs["verdict"]
        if target == "article" and verdict == "reject":
            weight = DecisionWeight(
                weight=3.6,
                source="openrouter",
                model="liquid/d1.3",
                significance=4.0,
                confidence=0.9,
                persistence=0.85,
                scope="global",
                rationale="Final rejection with clear editorial reasoning.",
            )
        else:
            weight = heuristic_weight(
                target_type=target,
                verdict=verdict,
                reasons=kwargs["reasons"],
                comment=kwargs["comment"],
            )
        return weight, {
            "input_tokens": 10,
            "output_tokens": 0,
            "total_tokens": 10,
            "requests": 1,
            "cost_usd": 0.001,
        }

    service = _service(db, weigher=weigher)
    run = service.create_run("prompt caching")
    service.execute(run["id"])
    source_id = service.get_run(run["id"])["sources"][0]["id"]

    service.update_source(run["id"], source_id, status="rejected", note="Not primary")
    section_feedback = service.submit_feedback(
        run["id"],
        target_type="section",
        target_id="block-1",
        comment="Name the query in the heading.",
    )
    assert section_feedback["weight_source"] == "heuristic"
    assert section_feedback["weight_meta"]["scope"] == "global"
    assert section_feedback["weight"] > 0.0

    detail = service.decide_research(
        run["id"], "reject", reasons=["Sources are too generic"], comment="Go deeper"
    )
    assert detail["agent_usage"]["weigher"]["total_tokens"] == 30
    research_feedback = [
        row
        for row in detail["feedback"]
        if row["target_type"] == "research" and row["verdict"] == "reject"
    ]
    assert research_feedback and research_feedback[0]["weight_source"] == "heuristic"
    source_feedback = [
        row for row in detail["feedback"] if row["target_type"] == "source"
    ]
    assert source_feedback and source_feedback[0]["weight_model"] is None
    assert source_feedback[0]["weight_meta"]["rationale"]
    assert research_feedback[0]["weight"] > source_feedback[0]["weight"]
    source_calls = [call for call in calls if call["target_type"] == "source"]
    assert source_calls and source_calls[0]["context"]["source"]["domain"] == "example.com"
    assert source_calls[0]["context"]["source"]["note"] == "Not primary"

    drafted = service.create_run("agent cost", direct_draft=True)
    service.execute(drafted["id"])
    article_detail = service.decide_article(
        drafted["id"], "reject", reasons=["Lede is slow"], comment="Answer first."
    )
    assert article_detail["agent_usage"]["weigher"]["total_tokens"] == 10
    article_feedback = [
        row
        for row in article_detail["feedback"]
        if row["target_type"] == "article" and row["verdict"] == "reject"
    ]
    assert article_feedback
    assert article_feedback[0]["weight"] == 3.6
    assert article_feedback[0]["weight_source"] == "openrouter"
    assert article_feedback[0]["weight_model"] == "liquid/d1.3"
    assert article_feedback[0]["weight_meta"]["significance"] == 4.0
    assert article_feedback[0]["weight_meta"]["rationale"]

    captured: dict = {}

    def capture_refiner(*, feedback, fragments, profile, config, **kwargs):
        captured["feedback"] = feedback
        return RefinementProposal(message="No change", operations=[]), {}

    service.refiner = capture_refiner  # type: ignore[method-assign]
    service._refine_safe(run["id"], "test")
    entries = captured["feedback"]
    assert entries
    article_entries = [
        entry
        for entry in entries
        if entry["target_type"] == "article" and entry["verdict"] == "reject"
    ]
    source_entries = [
        entry for entry in entries if entry["target_type"] == "source"
    ]
    assert article_entries
    assert "weight" in article_entries[0]
    assert article_entries[0]["weight"] == 3.6
    assert article_entries[0]["weight_source"] == "openrouter"
    assert article_entries[0]["weight_basis"]
    assert article_entries[0]["scope_hint"] == "global"
    assert source_entries and source_entries[0]["weight"] < article_entries[0]["weight"]
    section_entries = [entry for entry in entries if entry["target_type"] == "section"]
    assert section_entries
    assert section_entries[0]["scope_hint"] == "global"
    assert section_entries[0]["scope_confidence"] == 0.6


def test_service_survives_weigher_exception(db: str) -> None:
    def broken_weigher(**kwargs):
        raise RuntimeError("weigher exploded")

    service = _service(db, weigher=broken_weigher)
    run = service.create_run("topic")
    service.execute(run["id"])
    feedback = service.submit_feedback(
        run["id"], target_type="section", target_id="block-1", comment="Tighten this."
    )
    assert feedback["weight_source"] == "heuristic"
    assert 0.1 <= feedback["weight"] <= 4.0
    detail = service.decide_research(run["id"], "reject", reasons=["Too generic"])
    assert detail["status"] == "research_rejected"
    assert detail["feedback"]


def test_doctor_reports_decision_model_status(home, monkeypatch) -> None:
    from bloggy.cli import doctor_cmd

    monkeypatch.setattr(
        doctor_cmd,
        "get_key",
        lambda provider: "sk-or-test" if provider == "openrouter" else None,
    )
    checks = {item["check"]: item for item in doctor_cmd.collect()}
    assert checks["decision model"]["status"] == "ok"
    assert "openrouter" in checks["decision model"]["detail"]

    monkeypatch.setattr(doctor_cmd, "get_key", lambda provider: None)
    checks = {item["check"]: item for item in doctor_cmd.collect()}
    assert checks["decision model"]["status"] == "warn"
    assert "OPENROUTER_API_KEY" in checks["decision model"]["detail"]


def test_validate_provider_key_checks_openrouter(monkeypatch) -> None:
    from bloggy.cli import init_cmd

    def fake_get(url, headers, timeout):
        assert url == "https://openrouter.ai/api/v1/key"
        assert headers["Authorization"] == "Bearer sk-or-test"
        return httpx.Response(200)

    monkeypatch.setattr(init_cmd.httpx, "get", fake_get)
    assert init_cmd.validate_provider_key("openrouter", "sk-or-test") is True

    monkeypatch.setattr(init_cmd.httpx, "get", lambda *a, **k: httpx.Response(401))
    assert init_cmd.validate_provider_key("openrouter", "sk-or-test") is False

    def raise_http(*args, **kwargs):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(init_cmd.httpx, "get", raise_http)
    assert init_cmd.validate_provider_key("openrouter", "sk-or-test") is None


def test_run_init_stores_openrouter_key_and_decision_model(home, monkeypatch) -> None:
    from bloggy.cli import init_cmd
    from bloggy.core.config import load_config

    stored: dict[str, str] = {}

    def fake_store(provider: str, key: str) -> str:
        stored[provider] = key
        return "keychain"

    monkeypatch.setattr(init_cmd, "store_key", fake_store)
    monkeypatch.setattr(init_cmd, "get_stored_key", lambda provider: stored.get(provider))
    monkeypatch.setattr(init_cmd, "ensure_token", lambda: "token")
    monkeypatch.setenv("BLOGGY_IGNORE_DOTENV", "1")
    init_cmd.run_init(
        provider="anthropic",
        model="test-model",
        api_key="sk-ant-test",
        openrouter_api_key="sk-or-test",
        decision_model="custom/decision-model",
        yes=True,
        skip_validation=True,
        no_start=True,
    )
    assert stored["openrouter"] == "sk-or-test"
    assert load_config().decision_model == "custom/decision-model"
