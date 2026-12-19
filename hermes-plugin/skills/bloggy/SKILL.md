---
name: bloggy
description: Use the local Bloggy newsroom to research a topic, draft and review an article, render a Manim video or narration audio, publish to WordPress, and learn from editor feedback.
---

# Bloggy

Bloggy is a local-first research and drafting studio exposed over MCP by `bloggy mcp`. The user
is the chief editor; the agents research, draft, check SEO/AEO fit, render an explainer video and
learn from every decision.

## Workflow

1. `bloggy_create_run` with the topic (and optional local reference file paths).
2. Poll `bloggy_get_run` until the status is `research_ready` (or `failed`).
3. Show the editor the brief, sources and suggested feedback chips. Do not accept or reject on
   their behalf without an explicit instruction.
4. `bloggy_accept_research` starts drafting (optional `reasons`/`comment` become notes for the
   drafter); `bloggy_reject_research` takes reasons and a note. When the editor wants another
   attempt, `bloggy_redo_research(run_id)` starts a new run that carries the rejection notes and
   skips rejected sources. Per-source calls use `bloggy_update_source`.
5. Wait for `article_ready`, then present the draft, category/tags, SEO score and section blocks.
6. After `bloggy_reject_article`, `bloggy_redraft_article(run_id)` redrafts in place from the
   rejection notes and the previous version; `bloggy_retry_draft` restarts a failed draft.
   Record decisions with `bloggy_submit_feedback` (targets: `article`, `section`, `source`,
   `scene`, `audio`, `research`) and `bloggy_accept_article` / `bloggy_reject_article`.
7. `bloggy_refine(run_id)` (or automatic refinement) turns the feedback into learned prompt commits.
   `bloggy_list_instructions` shows what was learned and `bloggy_instruction_history(id)` why
   (each revision's reason and the decisions behind it). Only when the editor asks, correct it with
   `bloggy_add_instruction` (a standing order in their words), `bloggy_edit_instruction` or
   `bloggy_retire_instruction`.
8. Browse the ontology with `bloggy_taxonomy` and filter runs with
   `bloggy_list_runs(category=..., tag=..., verdict=...)`; fix scopes before drafting with
   `bloggy_set_brief_scopes`.
9. Optional extras: `bloggy_render_video` (pairs with the narration voice when one exists),
   `bloggy_synthesize_audio`, `bloggy_download_audio`, `bloggy_export_article`,
   `bloggy_export_bundle`, `bloggy_wordpress_check` (run it before `bloggy_publish`),
   `bloggy_publish`, `bloggy_record_metrics`, `bloggy_refresh_all_metrics`,
   `bloggy_generate_proposals`, `bloggy_apply_proposal`, `bloggy_export_training`.

## Feedback vocabulary

- `verdict`: `accept`, `reject`, `note`.
- `reasons`: short suggested labels shown to the editor, e.g. "Sources are too old",
  "Lede is slow".
- `comment`: freeform note; active voice and concrete ("Answer the query in the first two
  sentences") works best.
- Section target ids come from `article.blocks`; scene ids come from `article.storyboard.scenes`.

## Notes

- Every action is a thin call to the same local daemon the web UI uses, so changes appear live
  in both.
- Long articles should be summarized in chat with a link to `http://127.0.0.1:7373/#/research/<id>`.
- Never ask the editor to paste API keys into chat; keys live in Bloggy's keychain or `.env`.
