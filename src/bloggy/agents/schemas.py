"""Typed outputs shared by the agents."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class SuggestedFeedback(BaseModel):
    label: str = Field(description="Short button text, e.g. 'Sources are too old'")
    target: str = Field(description='"research", "article", "section" or "source"')
    rationale: str = ""


class KeyClaim(BaseModel):
    claim: str
    source_urls: list[str] = Field(default_factory=list)


class ResearchBrief(BaseModel):
    angle: str = Field(description="The specific angle this article should take")
    thesis: str = Field(description="One-sentence argument the article will defend")
    outline: list[str] = Field(default_factory=list)
    key_claims: list[KeyClaim] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    suggested_feedback: list[SuggestedFeedback] = Field(default_factory=list)
    category: str = Field(
        default="", description="Proposed main category; reuse a known category when it fits"
    )
    tags: list[str] = Field(
        default_factory=list, description="3-6 proposed tags; reuse known tags when they fit"
    )


class GraphSeries(BaseModel):
    label: str = Field(
        default="", description="Short curve legend label, e.g. 'MSE' or 'Student'."
    )
    color: Literal["cyan", "amber", "green", "red", "white"] = Field(
        default="cyan",
        description="Curve colour following colour-as-meaning.",
    )
    points: list[list[float]] = Field(
        default_factory=list,
        description="Ordered [x, y] coordinate pairs along the curve (at least 2 points).",
    )


class StoryboardScene(BaseModel):
    heading: str = Field(description="Section heading this scene illustrates")
    narration: str = Field(
        description=(
            "Spoken-word voice-over (~140 wpm, one breath per sentence, numbers written as "
            "spoken words; never burned onto the video, exported to .srt separately)."
        )
    )
    visual: str = Field(description="What moves on screen")
    id: str = Field(default="", description="Leave blank; Bloggy assigns a stable id")
    equations: list[str] = Field(default_factory=list)
    duration: float = Field(
        default=0, ge=0, le=180, description="Estimated seconds; 0 lets Bloggy estimate"
    )
    kind: Literal[
        "statement",
        "equation",
        "steps",
        "compare",
        "bars",
        "graph",
        "numberline",
        "quiz",
        "flow",
    ] = Field(
        default="statement",
        description=(
            "Scene template: graph (live axes + 1-3 plotted curves + highlight point), "
            "numberline (dots on a number line with animated mean/median shift & outlier), "
            "quiz (pause-and-predict question + 2-4 options + 3-2-1 countdown + reveal), "
            "flow (3-5 token/process chips with arrows and optional per-step scores), "
            "equation (LaTeX maths, 1-4 morphing steps), bars (labelled comparison bars), "
            "compare (two columns), steps (3-5 points), statement (one big hook/close idea)."
        ),
    )
    items: list[str] = Field(
        default_factory=list,
        description=(
            "Steps, compare-left points, bar labels, quiz option chips, or flow node labels."
        ),
    )
    items_right: list[str] = Field(
        default_factory=list, description="Right-column points for compare scenes."
    )
    values: list[float] = Field(
        default_factory=list,
        description="Numbers for bars, data points for numberline, or per-node scores for flow.",
    )
    left_label: str = Field(default="", description="Left column label for compare scenes.")
    right_label: str = Field(default="", description="Right column label for compare scenes.")
    takeaway: str = Field(
        default="", description="One short sentence shown in the accent colour at the end."
    )
    accent: Literal["cyan", "amber", "green", "red", "white"] = Field(
        default="cyan",
        description=(
            "Colour with meaning: cyan observed/student/default, amber expected/teacher/caveat, "
            "green the answer/win, red mistake/outlier/misleading, white neutral."
        ),
    )
    source: str = Field(
        default="",
        description=(
            "Small footer citation (e.g. 'Qwen3 Technical Report, Table 21') "
            "or 'toy data — illustrative' for worked toy examples."
        ),
    )
    x_label: str = Field(default="", description="X-axis label for graph scenes.")
    y_label: str = Field(default="", description="Y-axis label for graph scenes.")
    series: list[GraphSeries] = Field(
        default_factory=list, description="1-3 curves to plot on graph scenes."
    )
    highlight_point: list[float] | None = Field(
        default=None, description="Optional [x, y] coordinate to highlight on a graph."
    )
    highlight_label: str = Field(
        default="", description="Short label next to highlight_point on a graph."
    )
    marker: float | None = Field(
        default=None, description="Primary dashed marker value on a numberline (e.g. mean)."
    )
    marker_after: float | None = Field(
        default=None,
        description="Second marker position to animate to on a numberline (e.g. shifted mean).",
    )
    highlight_index: int | None = Field(
        default=None,
        description=(
            "0-based index to highlight (outlier dot on numberline, or key node in flow)."
        ),
    )
    question: str = Field(
        default="", description="Pause-and-predict prompt for quiz scenes."
    )
    answer_index: int | None = Field(
        default=None,
        description="0-based index of the correct option in items for quiz scenes.",
    )


class Storyboard(BaseModel):
    scenes: list[StoryboardScene] = Field(default_factory=list)
    title: str = ""


class FigureRequest(BaseModel):
    """An image the drafter asks a helper to make, placed in the markdown as figure:<id>."""

    id: str = Field(
        description=(
            "Short stable id such as 'fig-1'. Place the figure in the markdown as "
            "![alt text](figure:fig-1) on its own line where it belongs."
        )
    )
    engine: Literal["image", "manim"] = Field(
        description=(
            "'manim' for anything with exact maths, numbers, axes or labelled diagrams "
            "(rendered precisely from `scene`); 'image' for an illustrative picture with no "
            "text or numbers in it (generated from `prompt` by an image model)."
        )
    )
    alt: str = Field(description="Alt text describing what the image shows, for readers")
    caption: str = Field(default="", description="One-line caption shown under the image")
    prompt: str = Field(
        default="",
        description=(
            "For engine 'image': a concrete visual description (subject, composition, style, "
            "lighting). Ask for no text, letters or numbers in the image."
        ),
    )
    aspect_ratio: Literal["16:9", "4:3", "3:2", "1:1", "2:3", "9:16"] = Field(
        default="16:9", description="Image shape for engine 'image'."
    )
    scene: StoryboardScene | None = Field(
        default=None,
        description=(
            "For engine 'manim': one storyboard-style scene (graph, equation, bars, flow, "
            "compare, steps, numberline or statement) drawn as a still. Narration may be empty."
        ),
    )


class ArticleDraft(BaseModel):
    title: str = Field(description="Article title, specific and plain")
    markdown: str = Field(description="Full article in Markdown, with a short lede and sections")
    storyboard: Storyboard = Field(default_factory=Storyboard)
    summary: str = Field(default="", description="Two-sentence summary of the article")
    category: str = Field(default="", description="One main category")
    tags: list[str] = Field(default_factory=list, description="3-6 topic tags")
    figures: list[FigureRequest] = Field(
        default_factory=list,
        description="0-3 images that help the reader, each referenced in the markdown.",
    )


class SeoIssue(BaseModel):
    issue: str = Field(description="What is wrong, in one sentence")
    suggestion: str = Field(description="The concrete change that would fix it")
    section: str = Field(
        default="", description="Heading of the section it is in; blank for the whole article"
    )
    severity: str = Field(default="medium", description="low, medium or high")


class SeoReview(BaseModel):
    verdict: Literal["pass", "send_back"] = Field(
        default="pass",
        description=(
            "send_back returns the draft to the drafter for another pass before the editor "
            "sees it; pass hands it to the editor"
        ),
    )
    redraft_note: str = Field(
        default="",
        description="With send_back: what the drafter must change, most important first",
    )
    summary: str = Field(default="", description="Two or three sentences for the editor")
    score: int = Field(default=5, ge=1, le=10)
    issues: list[SeoIssue] = Field(default_factory=list)
    suggested_feedback: list[SuggestedFeedback] = Field(default_factory=list)


class FragmentOperation(BaseModel):
    op: str = Field(description="add, revise or retire")
    fragment_id: int | None = None
    scope_type: str = Field(default="global", description="global, category or tag")
    scope_value: str = ""
    agent_role: str = Field(
        default="drafter", description="researcher, drafter, seo or narrator"
    )
    text: str = ""
    rationale: str = Field(
        default="", description="Why, in one or two plain sentences the editor can read"
    )
    feedback_ids: list[int] = Field(
        default_factory=list, description="Ids of the decisions that justify this operation"
    )


class RefinementProposal(BaseModel):
    message: str = Field(description="One-line commit message")
    operations: list[FragmentOperation] = Field(default_factory=list)


class NarrationScript(BaseModel):
    script: str = Field(description="Spoken-word narration script, plain text, no markdown")


class EditProposalItem(BaseModel):
    headline: str = Field(description="Short name for the edit")
    rationale: str = Field(description="Why this edit should help")
    evidence: str = Field(description="Metric or observation that supports it")
    proposed_markdown: str = Field(description="Full revised article in Markdown")


class EditProposalBatch(BaseModel):
    summary: str = Field(default="", description="One-paragraph performance read")
    proposals: list[EditProposalItem] = Field(default_factory=list)
