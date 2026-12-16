"""Typed outputs shared by the agents."""

from __future__ import annotations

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


class StoryboardScene(BaseModel):
    id: str = Field(default="", description="Leave blank; Bloggy assigns a stable id")
    heading: str = Field(description="Section heading this scene illustrates")
    narration: str = Field(description="What the voice-over says")
    visual: str = Field(description="What moves on screen")
    equations: list[str] = Field(default_factory=list)
    duration: float = Field(
        default=0, ge=0, le=180, description="Estimated seconds; 0 lets Bloggy estimate"
    )


class Storyboard(BaseModel):
    title: str = ""
    scenes: list[StoryboardScene] = Field(default_factory=list)


class ArticleDraft(BaseModel):
    title: str = Field(description="Article title, specific and plain")
    markdown: str = Field(description="Full article in Markdown, with a short lede and sections")
    summary: str = Field(default="", description="Two-sentence summary of the article")
    category: str = Field(default="", description="One main category")
    tags: list[str] = Field(default_factory=list, description="3-6 topic tags")
    storyboard: Storyboard = Field(default_factory=Storyboard)


class SeoIssue(BaseModel):
    section: str = ""
    severity: str = Field(default="medium", description="low, medium or high")
    issue: str
    suggestion: str


class SeoReview(BaseModel):
    summary: str = ""
    score: int = Field(default=5, ge=1, le=10)
    issues: list[SeoIssue] = Field(default_factory=list)
    suggested_feedback: list[SuggestedFeedback] = Field(default_factory=list)


class FragmentOperation(BaseModel):
    op: str = Field(description="add, revise or retire")
    fragment_id: int | None = None
    scope_type: str = Field(default="global", description="global, category or tag")
    scope_value: str = ""
    agent_role: str = Field(default="drafter", description="researcher, drafter or seo")
    text: str = ""
    rationale: str = ""


class RefinementProposal(BaseModel):
    message: str = Field(description="One-line commit message")
    operations: list[FragmentOperation] = Field(default_factory=list)
