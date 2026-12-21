"""Weight editorial decisions with a decision model, falling back to a fixed rubric."""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from bloggy.core.config import Config, load_config
from bloggy.core.feedback_taxonomy import CATEGORY_BY_KEY, category_labels
from bloggy.core.secrets import get_key

log = logging.getLogger("bloggy.decisions")

WEIGHT_MIN = 0.1
WEIGHT_MAX = 4.0
DECISION_TIMEOUT_S = 8.0
ALLOWED_SCOPES = {"global", "category", "tag", "run_only"}

# Expected significance 0..4 maps onto a steep base scale, so a final article rejection
# counts for roughly an order of magnitude more than a source toggle.
SIGNIFICANCE_BASE = (0.25, 0.5, 1.0, 2.0, 4.0)

SIGNIFICANCE_CRITERIA = [
    "0 — Noise: a bare toggle, accept, reject or note with no reasons, comment, categories "
    "or quote, so there is nothing to learn from.",
    "1 — Minor: accepting or rejecting one individual source, or a small isolated note on a "
    "block, scene, visual, figure or audio that lacks broader reasoning.",
    "2 — Moderate: accepting a research brief, approving an article, a concrete "
    "section/scene/visual/figure/audio/research note saying what to change, or a reasoned "
    "approval.",
    "3 — Important: rejecting a research brief, rejecting an article, publishing an article, "
    "combined feedback across multiple research briefs, or a substantive reasoned note.",
    "4 — Critical: final article rejection with stated reasons, or a strongly reasoned "
    "research rejection / combined multi-research critique with explicit reasons or an editor "
    "note to steer future runs.",
]


@dataclass(frozen=True)
class DecisionWeight:
    weight: float
    source: str
    model: str | None = None
    significance: float | None = None
    confidence: float | None = None
    persistence: float | None = None
    scope: str = "global"
    scope_confidence: float | None = None
    rationale: str = ""
    error: str | None = None
    attempted_model: str | None = None

    def to_meta(self) -> dict[str, Any]:
        meta: dict[str, Any] = {
            "weight": round(float(self.weight), 3),
            "source": self.source,
            "scope": self.scope,
            "rationale": self.rationale,
        }
        if self.significance is not None:
            meta["significance"] = round(float(self.significance), 2)
        if self.confidence is not None:
            meta["confidence"] = round(float(self.confidence), 3)
        if self.persistence is not None:
            meta["persistence"] = round(float(self.persistence), 3)
        if self.scope_confidence is not None:
            meta["scope_confidence"] = round(float(self.scope_confidence), 3)
        if self.error:
            meta["error"] = self.error
        if self.attempted_model:
            meta["attempted_model"] = self.attempted_model
        return meta


def _clamp(value: float, low: float, high: float) -> float:
    return min(max(value, low), high)


def weight_from_signals(significance: float, confidence: float, persistence: float) -> float:
    """Turn decision-model answers into a bounded, human-readable learning weight."""
    score = _clamp(float(significance), 0.0, 4.0)
    low = int(math.floor(score))
    high = min(low + 1, 4)
    fraction = score - low
    base = SIGNIFICANCE_BASE[low] + (SIGNIFICANCE_BASE[high] - SIGNIFICANCE_BASE[low]) * fraction
    confidence = _clamp(float(confidence), 0.0, 1.0)
    persistence = _clamp(float(persistence), 0.0, 1.0)
    weight = base * (0.5 + 0.5 * confidence) * (0.4 + 0.6 * persistence)
    return round(_clamp(weight, WEIGHT_MIN, WEIGHT_MAX), 3)


def _heuristic_profile(
    target_type: str,
    verdict: str,
    reasons: list[str] | None,
    comment: str,
    *,
    run_count: int = 1,
    categories: list[str] | None = None,
    quote: str = "",
) -> tuple[float, float, str]:
    target = (target_type or "").strip().lower()
    decision = (verdict or "").strip().lower()
    cats = [c for c in (categories or []) if c in CATEGORY_BY_KEY]
    has_detail = (
        bool(reasons)
        or bool((comment or "").strip())
        or bool(cats)
        or bool((quote or "").strip())
    )
    combined = run_count > 1

    if target == "article":
        if decision == "reject":
            sig, pers, label = (4.0 if has_detail else 3.0), 0.85, "final article rejection"
        elif decision == "published":
            sig, pers, label = 3.0, 0.8, "article published"
        elif decision == "edited":
            # The editor rewrote the draft themselves: direct evidence of what they want.
            sig, pers, label = 3.0, 0.8, "editor's own edit"
        elif decision == "accept":
            sig, pers, label = (
                (2.5 if has_detail else 2.0),
                (0.8 if has_detail else 0.75),
                "article acceptance",
            )
        else:
            sig, pers, label = (2.0 if has_detail else 0.0), 0.65, "article note"
    elif target == "research":
        if combined:
            if decision == "reject":
                sig, pers, label = (
                    (4.0 if has_detail else 3.0),
                    0.9 if has_detail else 0.85,
                    f"combined research rejection across {run_count} runs",
                )
            elif decision == "accept":
                sig, pers, label = (
                    (3.0 if has_detail else 2.5),
                    0.82 if has_detail else 0.78,
                    f"combined research acceptance across {run_count} runs",
                )
            else:
                sig, pers, label = (
                    (3.0 if has_detail else 0.0),
                    0.85 if has_detail else 0.6,
                    f"combined research note across {run_count} runs",
                )
        elif decision == "reject":
            sig, pers, label = (3.0 if has_detail else 2.0), 0.8, "research rejection"
        elif decision == "accept":
            sig, pers, label = (
                (2.5 if has_detail else 2.0),
                (0.78 if has_detail else 0.75),
                "research acceptance",
            )
        else:
            sig, pers, label = (2.0 if has_detail else 0.0), 0.65, "research note"
    elif target == "source":
        sig = 1.0
        pers = 0.55 if has_detail else 0.45
        label = "individual source decision"
    elif target == "section":
        sig = (2.5 if (quote or "").strip() and has_detail else 2.0) if has_detail else 0.0
        pers = 0.75 if (quote or "").strip() else 0.7
        label = "quoted section feedback" if (quote or "").strip() else "section note"
    elif target in ("scene", "visual", "audio"):
        sig, pers, label = (2.0 if has_detail else 0.0), 0.65, f"{target} note"
    else:
        sig, pers, label = (2.0 if has_detail else 0.0), 0.6, "editorial note"

    if cats:
        cat_sig = max(CATEGORY_BY_KEY[c].significance for c in cats)
        cat_pers = max(CATEGORY_BY_KEY[c].persistence for c in cats)
        if target == "source":
            # Categorized source drops (e.g. source_unreliable) outweigh bare toggles.
            sig = max(sig, min(cat_sig, 2.5))
            pers = max(pers, min(cat_pers, 0.8))
        else:
            sig = max(sig, cat_sig)
            pers = max(pers, cat_pers)
        label = f"{label} [{', '.join(category_labels(cats))}]"

    return sig, pers, label


def _heuristic_scope(
    *,
    verdict: str,
    reasons: list[str] | None,
    comment: str,
    categories: list[str] | None,
    quote: str,
) -> tuple[str, str]:
    """Pick a conservative scope hint and its reason when no decision model is available.

    A decision with no reasons, categories, quote or comment gives the refiner nothing durable
    to learn from, so it stays run-specific instead of becoming a permanent instruction.
    Publishing is the exception: shipping an article is itself a durable approval signal.
    """
    if (verdict or "").strip().lower() == "published":
        return "global", "Publishing is a durable approval signal."
    has_detail = (
        bool(reasons)
        or bool((comment or "").strip())
        or bool([c for c in (categories or []) if c in CATEGORY_BY_KEY])
        or bool((quote or "").strip())
    )
    if not has_detail:
        return "run_only", "No stated reason, so it stays specific to this run."
    return "global", "Decision has stated detail; a durable lesson may apply to future runs."


def heuristic_weight(
    *,
    target_type: str,
    verdict: str,
    reasons: list[str] | None = None,
    comment: str = "",
    run_count: int = 1,
    categories: list[str] | None = None,
    quote: str = "",
    note: str | None = None,
    error: str | None = None,
    attempted_model: str | None = None,
) -> DecisionWeight:
    significance, persistence, label = _heuristic_profile(
        target_type,
        verdict,
        reasons,
        comment,
        run_count=run_count,
        categories=categories,
        quote=quote,
    )
    scope, scope_reason = _heuristic_scope(
        verdict=verdict,
        reasons=reasons,
        comment=comment,
        categories=categories,
        quote=quote,
    )
    weight = weight_from_signals(significance, 1.0, persistence)
    rationale = (
        f"Heuristic: {target_type} {verdict} — {label} "
        f"(significance {significance:.1f}/4, persistence {persistence:.2f}, scope {scope}). "
        f"{scope_reason}"
    )
    if note:
        rationale = f"{rationale} {note}"
    if error:
        rationale = f"{rationale} Decision model failed; used fallback."
    return DecisionWeight(
        weight=weight,
        source="heuristic",
        model=None,
        significance=significance,
        confidence=1.0,
        persistence=persistence,
        scope=scope,
        scope_confidence=0.6,
        rationale=rationale,
        error=error,
        attempted_model=attempted_model,
    )


def coerce_decision_weight(
    value: Any, usage: dict[str, Any] | None = None
) -> tuple[DecisionWeight, dict[str, Any]]:
    """Accept either a DecisionWeight or a dict from an injected weigher."""
    if isinstance(value, DecisionWeight):
        return value, dict(usage or {})
    data = dict(value or {})
    try:
        weight_value = float(data.get("weight", 1.0))
    except (TypeError, ValueError):
        weight_value = 1.0
    weight_value = _clamp(weight_value, WEIGHT_MIN, WEIGHT_MAX)
    result = DecisionWeight(
        weight=weight_value,
        source=str(data.get("source") or data.get("weight_source") or "heuristic"),
        model=data.get("model") or data.get("weight_model"),
        significance=data.get("significance"),
        confidence=data.get("confidence"),
        persistence=data.get("persistence"),
        scope=str(data.get("scope") or "global"),
        scope_confidence=data.get("scope_confidence"),
        rationale=str(data.get("rationale") or data.get("weight_basis") or ""),
        error=data.get("error"),
        attempted_model=data.get("attempted_model"),
    )
    return result, dict(usage or {})


def _build_request(
    *,
    target_type: str,
    verdict: str,
    reasons: list[str] | None,
    comment: str,
    context: dict[str, Any] | None,
    categories: list[str] | None = None,
    quote: str = "",
) -> Any:
    from pydantic_ai.models.decision import (
        ChoiceQuestion,
        DecisionRequest,
        NoulCriteria,
        NoulQuestion,
        ScoreQuestion,
    )

    decision_block: dict[str, Any] = {
        "target_type": target_type,
        "verdict": verdict,
        "reasons": list(reasons or []),
        "comment": comment or "",
    }
    if categories:
        decision_block["categories"] = list(categories)
        decision_block["category_labels"] = category_labels(categories)
    if quote:
        decision_block["quote"] = quote
    state = {
        "decision": decision_block,
        "context": context or {},
    }
    questions = {
        "significance": ScoreQuestion(
            instructions=(
                "Score how strong a learning signal this editor decision is for the agents "
                "that work on future runs: the researcher, drafter, seo and narrator. A strong "
                "signal is final (the editor rejected the finished article, or published it), "
                "reaches far (it says how work should be done, not only what this one piece "
                "needed), and is clear (the reasons, comment, categories or quote say what the "
                "editor wanted). Use the criteria for the scale. context.stage tells the two "
                "stages apart: research covers briefs and sources, draft covers the article "
                "and its parts. A combined decision (context.combined is true, "
                "context.run_count > 1) states a pattern across several briefs and counts for "
                "more than a single-run note. Performance notes (categories "
                "[\"performance\"], reasons [\"performance metrics\"]) report traffic on a "
                "published post together with what the post carried: score how strong a craft "
                "signal the change is, with a large, attributable change above a small one. "
                "Publishing an article is the editor's approval in itself, even without a "
                "comment. A hand edit (verdict \"edited\") is the editor rewriting the draft "
                "themselves, with the change in context.diff: a rewrite of phrasing, structure "
                "or emphasis is a strong signal, a typo or one-word fix is noise. Ignore "
                "whether you personally agree with the editor."
            ),
            criteria=list(SIGNIFICANCE_CRITERIA),
        ),
        "persistence": NoulQuestion(
            instructions=(
                "Will a lesson from this decision still be right for future unrelated runs, "
                "rather than only for this specific article or source?"
            ),
            criteria=NoulCriteria(
                true="Durable editorial preference likely to apply to future decisions.",
                false="One-off or run-specific reaction that should not generalise.",
            ),
        ),
        "scope": ChoiceQuestion(
            instructions=(
                "What is the broadest prompt scope where a lesson from this decision should "
                "apply? A decision with no reasons, categories, quote or comment gives nothing "
                "durable to learn, so choose run_only for it. The exception is publishing an "
                "article: shipping it is a durable approval and usually applies globally. A "
                "lesson about how the agents should work in general is global; one that holds "
                "only for this article's subject or audience fits its category or tag."
            ),
            criteria={
                "global": "Across all topics and categories.",
                "category": "Mainly within this article's category.",
                "tag": "Mainly for this topic or tag.",
                "run_only": "Only this run; do not turn it into a learned instruction.",
            },
        ),
    }
    return DecisionRequest(
        state=json.dumps(state, ensure_ascii=False, indent=2),
        questions=questions,
    )


def _decide_with_openrouter(
    model_name: str,
    api_key: str,
    request: Any,
    *,
    timeout: float = DECISION_TIMEOUT_S,
) -> Any:
    from pydantic_ai.models.openrouter_decisions import OpenRouterDecisionsModel
    from pydantic_ai.providers.openrouter import OpenRouterProvider

    model = OpenRouterDecisionsModel(
        model_name,
        provider=OpenRouterProvider(api_key=api_key, app_title="Bloggy"),
    )

    async def call() -> Any:
        try:
            return await model.decide(
                request, {"timeout": timeout, "max_retries": 0}
            )
        finally:
            close = getattr(model.client, "close", None)
            if close is not None:
                result = close()
                if inspect.isawaitable(result):
                    await result

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(call())
    # Sync service methods can occasionally run inside an existing event loop.
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, call()).result()


def _usage_dict(usage: Any) -> dict[str, Any]:
    if usage is None:
        return {}
    input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
    output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
    out: dict[str, Any] = {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": int(getattr(usage, "total_tokens", input_tokens + output_tokens) or 0),
        "requests": int(getattr(usage, "requests", 1) or 1),
    }
    cost = getattr(usage, "cost", None)
    if cost is not None:
        out["cost_usd"] = float(cost)
    return out


def _parse_response(response: Any, model_name: str) -> tuple[DecisionWeight, dict[str, Any]]:
    from pydantic_ai.models.decision import ChoiceAnswer, NoulAnswer, ScoreAnswer

    answers = getattr(response, "answers", {}) or {}
    significance_answer = answers.get("significance")
    persistence_answer = answers.get("persistence")
    scope_answer = answers.get("scope")
    if not isinstance(significance_answer, ScoreAnswer):
        raise ValueError("decision model did not return a significance score")
    if not isinstance(persistence_answer, NoulAnswer):
        raise ValueError("decision model did not return a persistence answer")
    if not isinstance(scope_answer, ChoiceAnswer):
        raise ValueError("decision model did not return a scope choice")

    significance = _clamp(float(significance_answer.score), 0.0, 4.0)
    confidence = _clamp(float(significance_answer.confidence), 0.0, 1.0)
    persistence = _clamp(float(persistence_answer.noul), 0.0, 1.0)
    scope = scope_answer.choice if scope_answer.choice in ALLOWED_SCOPES else "global"
    scope_confidence = _clamp(float(scope_answer.confidence), 0.0, 1.0)
    weight = weight_from_signals(significance, confidence, persistence)
    rationale = (
        f"Decision model rated significance {significance:.1f}/4 "
        f"(confidence {confidence:.2f}), persistence {persistence:.2f}, scope {scope}."
    )
    result = DecisionWeight(
        weight=weight,
        source="openrouter",
        model=model_name,
        significance=round(significance, 2),
        confidence=round(confidence, 3),
        persistence=round(persistence, 3),
        scope=scope,
        scope_confidence=round(scope_confidence, 3),
        rationale=rationale,
    )
    return result, _usage_dict(getattr(response, "usage", None))


def weigh_decision(
    *,
    target_type: str,
    verdict: str,
    reasons: list[str] | None = None,
    comment: str = "",
    context: dict[str, Any] | None = None,
    categories: list[str] | None = None,
    quote: str = "",
    config: Config | None = None,
    api_key: str | None = None,
    decision_model: str | None = None,
) -> tuple[DecisionWeight, dict[str, Any]]:
    """Score one editorial decision and return its weight metadata plus model usage."""
    config = config or load_config()
    ctx = context or {}
    cats = list(categories) if categories is not None else list(ctx.get("categories") or [])
    quoted = quote or str(ctx.get("quote") or "")
    raw_count = ctx.get("run_count", 1)
    try:
        run_count = max(1, int(raw_count))
    except (TypeError, ValueError):
        run_count = 1
    model_name = (
        decision_model if decision_model is not None else (config.decision_model or "")
    ).strip()
    if not model_name:
        return (
            heuristic_weight(
                target_type=target_type,
                verdict=verdict,
                reasons=reasons,
                comment=comment,
                run_count=run_count,
                categories=cats,
                quote=quoted,
                note="Decision model disabled; using heuristic weights.",
            ),
            {},
        )
    key = api_key if api_key is not None else get_key("openrouter")
    if not key:
        return (
            heuristic_weight(
                target_type=target_type,
                verdict=verdict,
                reasons=reasons,
                comment=comment,
                run_count=run_count,
                categories=cats,
                quote=quoted,
                note="No OpenRouter key; using heuristic weights.",
            ),
            {},
        )
    request = _build_request(
        target_type=target_type,
        verdict=verdict,
        reasons=reasons,
        comment=comment,
        context=context,
        categories=cats,
        quote=quoted,
    )
    try:
        response = _decide_with_openrouter(model_name, key, request)
        return _parse_response(response, model_name)
    except Exception as exc:  # noqa: BLE001 - weighting must never block a decision
        message = (str(exc) or exc.__class__.__name__).strip()[:300]
        log.warning("Decision model %s failed; using heuristic weight: %s", model_name, message)
        return (
            heuristic_weight(
                target_type=target_type,
                verdict=verdict,
                reasons=reasons,
                comment=comment,
                run_count=run_count,
                categories=cats,
                quote=quoted,
                error=message,
                attempted_model=model_name,
            ),
            {},
        )
