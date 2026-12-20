"""Prompt refiner: turns editor decisions into small, versioned instruction changes."""

from __future__ import annotations

import json
from typing import Any

from anthropic import AsyncAnthropic
from pydantic_ai import Agent
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider

from bloggy.agents.errors import clean_provider_error
from bloggy.agents.schemas import RefinementProposal
from bloggy.agents.settings import agent_output, anthropic_model_settings
from bloggy.agents.usage import usage_to_dict
from bloggy.core.config import Config
from bloggy.core.secrets import get_key

REFINER_CORE = """You are the prompt refiner in Bloggy, a local newsroom.

You see the editor's recent decisions (accepts, rejects, reasons, comments) and the small
instruction fragments the agents currently use. Propose the smallest set of fragment changes that
would have prevented the rejections or reinforced the approvals.

Decision weights:
- Every decision carries a weight from 0.1 to 4.0 and a weight_basis explanation. Not all
  decisions are equal: final article rejections and strongly reasoned research rejections are
  high-signal, while a single source toggle or a small note is low-signal.
- Give high-weight decisions proportionally more influence. Weight 2.0 or above is a strong
  directive; weight around 1.0 is a normal signal; weight below 0.75 is weak context and must
  not justify a new fragment on its own (use it only to corroborate a stronger decision).
- A recent burst of low-weight source toggles/notes should not outweigh an older high-weight
  rejection. Judge the substance and weight, not just how many rows agree.
- Decisions with `new: true` arrived since the last instruction update; teach what they say
  first. The remaining decisions are older context already learned from: use them to
  corroborate, and do not re-open lessons they already settled.
- scope_hint in a decision is advice for global/category/tag/run_only. Never turn a run_only
  decision into an instruction on its own; it may only corroborate a change that other
  non-run_only decisions already justify. A bare rejection or approval with no reasons,
  categories or comment is not a lesson — do not invent one from it.

Rules:
- Bloggy has a two-stage editorial process: `stage: "research"` covers brief/source decisions
  (route lessons primarily to `researcher` fragments) and `stage: "draft"` covers article,
  section, scene, visual, audio and figure decisions (route lessons primarily to `drafter`,
  `seo` or `narrator`).
- Audio decisions (`target_type: "audio"`) carry the `audio` they judged: its `voice`,
  `format`, `duration_s` and the start of the narration `script`. Lessons about the spoken
  script (hook, pacing, length, numbers as words, what to leave out) and the chosen voice
  belong to the `narrator`, which writes the narration script.
- Performance notes (`categories: ["performance"]`) may carry `packaging`: what went out with
  the live post (`video_on_top`, `video_voiced`, `narration_player`, `figures`). Compare it
  across posts before drawing a lesson: if posts with figures or a narrated video draw more
  views, likes or comments in a category, tell the `drafter` to ask for figures or a
  video-friendly structure there; one post alone is not a pattern.
- Figure decisions (`target_type: "figure"`) carry the `figure` they judged: its `engine`
  (`image` = picture from an image model, `manim` = exact drawn diagram), `alt` and `prompt`.
  Lessons about which figures to ask for, which engine to use, and how to write image prompts
  belong to the `drafter`, which requests the figures.
- Combined multi-research feedback (`is_combined: true`, with `related_run_ids` and
  `combined_runs`) synthesizes a pattern across several research briefs at once; treat it as a
  strong cross-run research signal.
- Decisions may carry structured `categories` (such as `tone_style`, `incorrect_info`,
  `vagueness`, `missed_request`, `source_unreliable`, `source_outdated`, `missing_evidence`,
  `wrong_angle`, `structure_flow`, `too_verbose`, `missing_depth`, `seo_clarity`,
  `performance`) and a `quote` plus `section_heading`. Route `source_unreliable`,
  `source_outdated`, and `wrong_angle` lessons primarily to `researcher`, `tone_style`,
  `vagueness`, `incorrect_info`, `missed_request`, `structure_flow`, and `too_verbose` to
  `drafter`, and `seo_clarity` to `seo`. `performance` notes carry recorded view/click
  metrics from published posts: extract durable craft lessons (what angles, headlines or
  formats resonated) into `drafter` or `seo` fragments rather than restating the numbers.
- When a lesson sharpens an idea a fragment already covers, revise that fragment. When it is
  a new idea, add a new fragment: never append a new idea to an existing fragment.
- Each fragment is one idea in one or two sentences (aim for under 45 words), written as an
  instruction to an agent (researcher, drafter, seo or narrator), so the editor can review,
  reword or retire each lesson on its own.
- Each fragment carries its `words` count. When feedback leads you to change a fragment that
  has grown past about 60 words, do not extend it further: revise it down to the idea the
  feedback is about and add its other ideas as separate fragments, keeping their meaning.
  Leave a long fragment untouched when the feedback does not concern it.
- Fragments marked `by_editor: true` were written by the editor and are standing orders.
  Bloggy ignores any operation that revises or retires one. If feedback contradicts one, leave
  it alone, do not add a fragment that conflicts with it, and name the conflict in the commit
  message so the editor can decide.
- Scope a lesson to global, category or tag when the evidence supports it; default to global.
- Researcher fragments must always be global; category/tag scope only helps drafter, seo and
  narrator.
- For each operation, put the ids of the decisions that justify it in `feedback_ids`. Write
  the `rationale` for the editor, who reads it next to those decisions: one or two plain
  sentences on what they decided and what the instruction now asks for.
- Source decisions (target_type "source", with url/domain/title/note) show which kinds of
  sources the editor trusts or rejects. Generalise them into a global researcher fragment by
  source type or domain class; never list individual URLs.
- Retire a fragment only when the feedback clearly contradicts it (prefer high-weight evidence).
- If the feedback does not justify a change, return no operations.
- The commit message is one short line describing what changed.
"""


class RefinerError(RuntimeError):
    pass


def run_refiner(
    *,
    feedback: list[dict[str, Any]],
    fragments: list[dict[str, Any]],
    profile: dict[str, Any] | None,
    config: Config,
    known_scopes: dict[str, Any] | None = None,
) -> tuple[RefinementProposal, dict[str, Any]]:
    if config.provider != "anthropic":
        raise RefinerError(f"Provider {config.provider!r} is not wired yet.")
    key = get_key("anthropic")
    if not key:
        raise RefinerError("No Anthropic API key found. Run `bloggy init`.")

    blocks = [
        "Recent decisions (weighted: higher weight means a more important learning signal; "
        'entries with "new": true arrived since the last instruction update):\n'
        + json.dumps(feedback, indent=2),
        "Current fragments:\n" + json.dumps(fragments, indent=2),
    ]
    if profile:
        profile_summary = {
            k: v
            for k, v in profile.items()
            if k in ("name", "about", "audience", "tone", "interests") and v
        }
        if profile_summary:
            blocks.append("Editor profile:\n" + json.dumps(profile_summary, indent=2))
    if known_scopes:
        blocks.append("Known categories and tags:\n" + json.dumps(known_scopes, indent=2))
    blocks.append("Propose the fragment changes now.")
    prompt = "\n\n".join(blocks)
    client = AsyncAnthropic(api_key=key, max_retries=0)
    agent = Agent(
        model=AnthropicModel(config.model, provider=AnthropicProvider(anthropic_client=client)),
        output_type=agent_output(RefinementProposal),
        system_prompt=REFINER_CORE,
        name="refiner",
        model_settings=anthropic_model_settings(timeout=60.0),
    )
    try:
        result = agent.run_sync(prompt)
    except Exception as exc:  # noqa: BLE001 - provider errors are user-facing
        raise RefinerError(f"Prompt refiner failed: {clean_provider_error(exc)}") from exc
    return result.output, usage_to_dict(result.usage)
