from __future__ import annotations

from bloggy.agents.errors import clean_error_text
from bloggy.agents.schemas import (
    ArticleDraft,
    EditProposalBatch,
    NarrationScript,
    RefinementProposal,
    ResearchBrief,
    SeoReview,
    Storyboard,
    StoryboardScene,
)


def test_provider_json_error_is_cleaned() -> None:
    raw = (
        "Drafter failed: status_code: 400, model_name: claude-sonnet-5-5, "
        "body: {'type': 'error', 'error': {'type': 'invalid_request_error', "
        "'code': 'invalid_request', 'message': 'Invalid request. Check the request parameters.', "
        "'request_id': 'b97d11da-b690-47f4-a2c1-90abd6d51ea3'}}"
    )
    assert clean_error_text(raw) == (
        "Anthropic rejected the request (400): Invalid request. Check the request parameters."
    )
    assert "401" in clean_error_text("status_code: 401, body: {'error': {'message': 'bad key'}}")


def test_anthropic_output_schemas_put_required_fields_first() -> None:
    models = [
        ArticleDraft,
        Storyboard,
        StoryboardScene,
        SeoReview,
        ResearchBrief,
        RefinementProposal,
        EditProposalBatch,
        NarrationScript,
    ]
    for model in models:
        schema = model.model_json_schema()
        blocks = [schema, *schema.get("$defs", {}).values()]
        for block in blocks:
            required = set(block.get("required", []))
            seen_optional = False
            for name in block.get("properties", {}):
                if name in required:
                    assert not seen_optional, f"{model.__name__}: {name} required after optional"
                else:
                    seen_optional = True


def test_agents_use_non_strict_tool_output_for_large_schemas() -> None:
    """Anthropic rejects strict output schemas with many optional fields (bare 400)."""
    import inspect

    from pydantic_ai import ToolOutput

    from bloggy.agents import drafter, managing_editor, narrator, refiner, researcher, seo
    from bloggy.agents.schemas import ArticleDraft
    from bloggy.agents.settings import agent_output

    spec = agent_output(ArticleDraft)
    assert isinstance(spec, ToolOutput)
    assert spec.strict is False
    for module in (drafter, managing_editor, narrator, refiner, researcher, seo):
        source = inspect.getsource(module)
        assert "output_type=agent_output(" in source, module.__name__
