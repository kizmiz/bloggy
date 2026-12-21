"""MCP server: exposes the local Bloggy API as tools for Hermes and other agents."""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer

from bloggy.cli import client

INSTRUCTIONS = """Bloggy is a local research and drafting newsroom.

Typical flow:
1. bloggy_create_run with a topic (and optional reference file paths).
2. Poll bloggy_get_run until status is "research_ready" (or "failed").
3. Show the editor the brief, sources and suggested feedback.
4. bloggy_accept_research or bloggy_reject_research with reasons.
5. Adjust individual sources with bloggy_update_source when the editor says so.

Never accept research on the editor's behalf without their explicit instruction.
"""


def build_server() -> MCPServer:
    server = MCPServer(
        name="bloggy",
        title="Bloggy",
        description="Local research and drafting newsroom",
        instructions=INSTRUCTIONS,
        version="0.1.0",
    )

    @server.tool(description="Start a research run for a topic.")
    def bloggy_create_run(topic: str, references: list[str] | None = None) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            "/api/v1/runs",
            json_body={"topic": topic, "references": references or []},
        )

    @server.tool(description="Get a run with its brief, sources and status.")
    def bloggy_get_run(run_id: int) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("GET", f"/api/v1/runs/{run_id}")

    @server.tool(
        description=(
            "List recent runs, optionally filtered by status, category, tag or verdict "
            "(active = not rejected, accept, reject, published)."
        )
    )
    def bloggy_list_runs(
        status: str | None = None,
        category: str | None = None,
        tag: str | None = None,
        verdict: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        from urllib.parse import urlencode

        client.ensure_daemon()
        params = {"limit": limit}
        for key, value in (
            ("status", status),
            ("category", category),
            ("tag", tag),
            ("verdict", verdict),
        ):
            if value:
                params[key] = value
        return client.request("GET", f"/api/v1/runs?{urlencode(params)}")

    @server.tool(description="List known categories and tags from the newsroom ontology.")
    def bloggy_taxonomy() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("GET", "/api/v1/taxonomy")

    @server.tool(description="Edit the category and tags on a run's research brief.")
    def bloggy_set_brief_scopes(
        run_id: int,
        category: str | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        client.ensure_daemon()
        body: dict[str, Any] = {}
        if category is not None:
            body["category"] = category
        if tags is not None:
            body["tags"] = tags
        return client.request("PATCH", f"/api/v1/runs/{run_id}/brief", json_body=body)

    @server.tool(
        description=(
            "Delete a run from the workspace. The brief and article are kept as learning memory."
        )
    )
    def bloggy_delete_run(run_id: int) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("DELETE", f"/api/v1/runs/{run_id}")

    @server.tool(
        description="Research a rejected brief again as a new run, carrying the rejection notes."
    )
    def bloggy_redo_research(run_id: int) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("POST", f"/api/v1/runs/{run_id}/research/redo")

    @server.tool(
        description=(
            "Redraft an article in place. A rejected article is redrafted from its rejection "
            "notes; an accepted one needs `note` saying what to add or change, and keeps the "
            "rest as it is."
        )
    )
    def bloggy_redraft_article(run_id: int, note: str | None = None) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST", f"/api/v1/runs/{run_id}/article/redo", json_body={"note": note}
        )

    @server.tool(description="Start or retry drafting for a run whose research is accepted.")
    def bloggy_retry_draft(run_id: int) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("POST", f"/api/v1/runs/{run_id}/draft")

    @server.tool(
        description="Refine the learned prompt fragments now from recent feedback for a run."
    )
    def bloggy_refine(run_id: int) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("POST", "/api/v1/prompts/refine", json_body={"run_id": run_id})

    @server.tool(
        description=(
            "List a run's attached reference files with extracted text (when readable) and "
            "the CLI command to open the original file."
        )
    )
    def bloggy_references(run_id: int) -> dict[str, Any]:
        client.ensure_daemon()
        detail = client.request("GET", f"/api/v1/runs/{run_id}")
        references = []
        for ref in detail.get("references") or []:
            item = dict(ref)
            if ref.get("has_text"):
                try:
                    text_data = client.request(
                        "GET", f"/api/v1/runs/{run_id}/references/{ref['id']}/text"
                    )
                    item["text"] = text_data.get("text", "")
                except Exception:  # noqa: BLE001 - keep listing the other refs
                    pass
            item["open_command"] = f"bloggy refs {run_id} --open {ref['id']}"
            references.append(item)
        return {"references": references}

    @server.tool(description="Retry a failed research run.")
    def bloggy_retry_research(run_id: int) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("POST", f"/api/v1/runs/{run_id}/research/retry")

    @server.tool(description="Accept the research brief, with optional notes for the drafter.")
    def bloggy_accept_research(
        run_id: int,
        categories: list[str] | None = None,
        reasons: list[str] | None = None,
        comment: str | None = None,
    ) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            f"/api/v1/runs/{run_id}/research/accept",
            json_body={
                "categories": categories or [],
                "reasons": reasons or [],
                "comment": comment,
            },
        )

    @server.tool(description="Reject the research brief with reasons and an optional comment.")
    def bloggy_reject_research(
        run_id: int,
        categories: list[str] | None = None,
        reasons: list[str] | None = None,
        comment: str | None = None,
    ) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            f"/api/v1/runs/{run_id}/research/reject",
            json_body={
                "categories": categories or [],
                "reasons": reasons or [],
                "comment": comment,
            },
        )

    @server.tool(description="Accept the drafted article, with optional notes.")
    def bloggy_accept_article(
        run_id: int,
        categories: list[str] | None = None,
        reasons: list[str] | None = None,
        comment: str | None = None,
    ) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            f"/api/v1/runs/{run_id}/article/accept",
            json_body={
                "categories": categories or [],
                "reasons": reasons or [],
                "comment": comment,
            },
        )

    @server.tool(description="Reject the drafted article with reasons and an optional comment.")
    def bloggy_reject_article(
        run_id: int,
        categories: list[str] | None = None,
        reasons: list[str] | None = None,
        comment: str | None = None,
    ) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            f"/api/v1/runs/{run_id}/article/reject",
            json_body={
                "categories": categories or [],
                "reasons": reasons or [],
                "comment": comment,
            },
        )

    @server.tool(
        description=(
            "Replace the drafted article with an edited version, as the editor would by hand. "
            "markdown is the full article as returned in the run's article.display_markdown "
            "(no section markers or storyboard); title is optional. The edit is saved as a new "
            "version and becomes a learning signal for the drafter; note says what changed and "
            "why. Fails while the run is still researching or drafting. Returns changed, "
            "version and feedback_id."
        )
    )
    def bloggy_edit_article(
        run_id: int,
        markdown: str,
        title: str | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        client.ensure_daemon()
        result = client.request(
            "PUT",
            f"/api/v1/runs/{run_id}/article",
            json_body={"markdown": markdown, "title": title, "note": note},
        )
        return {key: value for key, value in result.items() if key != "run"}

    @server.tool(
        description="List canonical editorial feedback categories (optionally filtered by stage)."
    )
    def bloggy_feedback_categories(stage: str | None = None) -> dict[str, Any]:
        client.ensure_daemon()
        suffix = f"?stage={stage}" if stage else ""
        return client.request("GET", f"/api/v1/feedback/categories{suffix}")

    @server.tool(
        description=(
            "Record feedback on a run, article, section (by target_id, section heading/number, "
            "or quoted text), visual, scene, audio, research or source. Supports structured "
            "categories such as tone_style, incorrect_info, vagueness, missed_request, "
            "source_unreliable, source_outdated, missing_evidence, wrong_angle, structure_flow."
        )
    )
    def bloggy_submit_feedback(
        run_id: int,
        target_type: str = "article",
        target_id: str | None = None,
        section: str | None = None,
        quote: str = "",
        categories: list[str] | None = None,
        verdict: str = "note",
        reasons: list[str] | None = None,
        comment: str = "",
    ) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            "/api/v1/feedback",
            json_body={
                "run_id": run_id,
                "target_type": target_type,
                "target_id": target_id,
                "section": section,
                "quote": quote,
                "categories": categories or [],
                "verdict": verdict,
                "reasons": reasons or [],
                "comment": comment,
            },
        )

    @server.tool(
        description=(
            "Record one combined research feedback signal across multiple research runs "
            "(2 or more run_ids). Verdict can be 'note', 'accept', or 'reject'."
        )
    )
    def bloggy_combined_research_feedback(
        run_ids: list[int],
        verdict: str = "note",
        categories: list[str] | None = None,
        reasons: list[str] | None = None,
        comment: str = "",
    ) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            "/api/v1/research/feedback",
            json_body={
                "run_ids": run_ids,
                "verdict": verdict,
                "categories": categories or [],
                "reasons": reasons or [],
                "comment": comment,
            },
        )

    @server.tool(description="Show spend by agent and by run.")
    def bloggy_costs(days: int = 30) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("GET", f"/api/v1/costs?days={days}")

    @server.tool(
        description="List the active learned instructions (by_editor marks the editor's own)."
    )
    def bloggy_list_instructions() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("GET", "/api/v1/prompts")

    @server.tool(
        description=(
            "Explain a learned instruction: every revision with its reason and the editor "
            "decisions (run, verdict, comment) it came from."
        )
    )
    def bloggy_instruction_history(fragment_id: int) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("GET", f"/api/v1/prompts/fragments/{fragment_id}")

    @server.tool(
        description=(
            "Add a standing instruction for an agent (researcher, drafter, seo or narrator), "
            "in the editor's words. Only when the editor asks for it. The refiner will not reword "
            "or retire it. scope_type is global, category or tag."
        )
    )
    def bloggy_add_instruction(
        text: str,
        agent_role: str = "drafter",
        scope_type: str = "global",
        scope_value: str = "",
    ) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            "/api/v1/prompts/fragments",
            json_body={
                "agent_role": agent_role,
                "text": text,
                "scope_type": scope_type,
                "scope_value": scope_value,
            },
            timeout=120.0,
        )

    @server.tool(
        description="Reword a learned instruction by id. Only when the editor asks for it."
    )
    def bloggy_edit_instruction(fragment_id: int, text: str) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "PATCH",
            f"/api/v1/prompts/fragments/{fragment_id}",
            json_body={"text": text},
            timeout=120.0,
        )

    @server.tool(
        description=(
            "Retire a learned instruction by id so agents stop following it; history is "
            "kept. Only when the editor asks for it."
        )
    )
    def bloggy_retire_instruction(fragment_id: int) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "DELETE", f"/api/v1/prompts/fragments/{fragment_id}", timeout=120.0
        )

    @server.tool(description="Show the learned-instruction commit history.")
    def bloggy_prompt_timeline() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("GET", "/api/v1/prompts/timeline")

    @server.tool(description="Move the learned instructions to an earlier commit.")
    def bloggy_checkout_prompts(commit_id: int) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST", "/api/v1/prompts/checkout", json_body={"commit_id": commit_id}
        )

    @server.tool(
        description=(
            "Start rendering the article storyboard as a Manim video. include_audio defaults "
            "to auto: when the run already has ready narration, the video gets a synced "
            "voice-over in that same voice (voice and video go together). Pass false for a "
            "silent render, or true with voice_id to choose the voice."
        )
    )
    def bloggy_render_video(
        run_id: int,
        quality: str = "final",
        include_audio: bool | None = None,
        voice_id: str | None = None,
        tts_provider: str | None = None,
    ) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            f"/api/v1/runs/{run_id}/video",
            json_body={
                "quality": quality,
                "include_audio": include_audio,
                "voice_id": voice_id,
                "tts_provider": tts_provider,
            },
        )

    @server.tool(description="Get the latest video render state for a run.")
    def bloggy_get_video(run_id: int) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("GET", f"/api/v1/runs/{run_id}/video")

    @server.tool(description="Cancel an active video render for a run.")
    def bloggy_cancel_video(run_id: int) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("POST", f"/api/v1/runs/{run_id}/video/cancel")

    @server.tool(description="Accept or reject one source on a run.")
    def bloggy_update_source(
        run_id: int,
        source_id: int,
        status: str,
        note: str | None = None,
        categories: list[str] | None = None,
    ) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "PATCH",
            f"/api/v1/runs/{run_id}/sources/{source_id}",
            json_body={"status": status, "note": note, "categories": categories or []},
        )

    @server.tool(description="Synthesize narration audio for a drafted article.")
    def bloggy_synthesize_audio(
        run_id: int,
        provider: str | None = None,
        voice: str | None = None,
        script: str | None = None,
    ) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            f"/api/v1/runs/{run_id}/audio",
            json_body={"provider": provider, "voice": voice, "script": script},
        )

    @server.tool(description="Get the latest narration audio state and script for a run.")
    def bloggy_get_audio(run_id: int) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("GET", f"/api/v1/runs/{run_id}/audio")

    @server.tool(
        description=(
            "Download the ready narration audio for a run to a local file. "
            "Returns the saved path, byte count and format."
        )
    )
    def bloggy_download_audio(run_id: int, out_path: str | None = None) -> dict[str, Any]:
        from pathlib import Path as _Path

        client.ensure_daemon()
        info = client.request("GET", f"/api/v1/runs/{run_id}/audio")
        track = info.get("audio") or {}
        fmt = str(info.get("download_format") or track.get("format") or "mp3").lower()
        target = _Path(out_path) if out_path else _Path(f"bloggy-run-{run_id}-audio.{fmt}")
        data = client.request_bytes("GET", f"/api/v1/runs/{run_id}/audio/file?download=1")
        target.write_bytes(data)
        return {
            "run_id": run_id,
            "path": str(target),
            "bytes": len(data),
            "format": fmt,
        }

    @server.tool(
        description=(
            "Download a rendered video for a run to a local file (final or preview "
            "quality), optionally its .srt subtitles too. Returns saved paths and sizes."
        )
    )
    def bloggy_download_video(
        run_id: int,
        quality: str = "final",
        subtitles: bool = False,
        out_path: str | None = None,
    ) -> dict[str, Any]:
        from pathlib import Path as _Path

        if quality not in ("final", "preview"):
            raise ValueError("quality must be final or preview")
        client.ensure_daemon()
        run = client.request("GET", f"/api/v1/runs/{run_id}")
        title = str((run.get("article") or {}).get("title") or "")
        from bloggy.services.export import file_stem

        stem = file_stem(title, run_id)
        target = _Path(out_path) if out_path else _Path(f"{stem}.mp4")
        data = client.request_bytes(
            "GET", f"/api/v1/runs/{run_id}/video/file?kind={quality}"
        )
        target.write_bytes(data)
        result = {
            "run_id": run_id,
            "path": str(target),
            "bytes": len(data),
            "quality": quality,
        }
        if subtitles:
            srt = client.request_bytes(
                "GET", f"/api/v1/runs/{run_id}/video/file?kind=subtitles"
            )
            srt_target = target.with_suffix(".srt")
            srt_target.write_bytes(srt)
            result["subtitles_path"] = str(srt_target)
            result["subtitles_bytes"] = len(srt)
        return result

    @server.tool(
        description=(
            "Export the drafted article as Markdown with YAML frontmatter. "
            "Writes it to out_path when given, otherwise returns the document."
        )
    )
    def bloggy_export_article(run_id: int, out_path: str | None = None) -> dict[str, Any]:
        from pathlib import Path as _Path

        client.ensure_daemon()
        document = client.request_text("GET", f"/api/v1/runs/{run_id}/export")
        if out_path:
            target = _Path(out_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(document, encoding="utf-8")
            return {
                "run_id": run_id,
                "path": str(target),
                "bytes": len(document.encode("utf-8")),
            }
        return {"run_id": run_id, "document": document}

    @server.tool(
        description=(
            "Download a run's export bundle: article, storyboard, metadata, subtitles, "
            "narration audio and script, and any rendered video/voice-over assets. "
            "Writes a .zip when out_path ends with .zip, otherwise extracts the folder."
        )
    )
    def bloggy_export_bundle(run_id: int, out_path: str | None = None) -> dict[str, Any]:
        import io
        import zipfile
        from pathlib import Path as _Path

        client.ensure_daemon()
        data = client.request_bytes("GET", f"/api/v1/runs/{run_id}/export/bundle")
        target = _Path(out_path) if out_path else _Path(f"bloggy-run-{run_id}-bundle")
        if target.suffix.lower() == ".zip":
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            return {"run_id": run_id, "path": str(target), "bytes": len(data), "files": None}
        target.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            archive.extractall(target)
            files = archive.namelist()
        return {"run_id": run_id, "path": str(target), "bytes": len(data), "files": files}

    @server.tool(description="Build a local fine-tuning dataset from accepted articles.")
    def bloggy_export_training(format: str = "jsonl", status: str = "approved") -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            "/api/v1/train/export",
            json_body={"format": format, "status": status},
        )

    @server.tool(
        description=(
            "Check that the saved WordPress sign-in works and can publish live before "
            "publishing. Returns ok, can_publish, username and a plain-language problem."
        )
    )
    def bloggy_wordpress_check() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("GET", "/api/v1/wordpress/check?refresh=true", timeout=90.0)

    @server.tool(
        description=(
            "Publish an article to WordPress or mark it published manually. "
            "post_format picks what goes on top and is remembered on the run: 'video' (the "
            "voiced video), 'audio' (the narration player) or 'text' (the article alone); it "
            "overrides the include flags. Otherwise include_audio attaches the ready "
            "narration as an audio block on top (default: "
            "yes, unless include_video puts a voiced video on top that already carries it); "
            "include_video also uploads the finished video above it. mode='schedule' with "
            "publish_at (ISO 8601 date and time) has WordPress publish the post then."
        )
    )
    def bloggy_publish(
        run_id: int,
        target: str = "wordpress",
        mode: str = "draft",
        url: str | None = None,
        include_audio: bool | None = None,
        include_video: bool = False,
        publish_at: str | None = None,
        post_format: str | None = None,
    ) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            f"/api/v1/runs/{run_id}/publish",
            json_body={
                "target": target,
                "mode": mode,
                "url": url,
                "include_audio": include_audio,
                "include_video": include_video,
                "publish_at": publish_at,
                "post_format": post_format,
            },
            timeout=300.0,
        )

    @server.tool(
        description=(
            "List the figures the drafter asked for on a run (image-model or Manim), or "
            "make one again with regenerate=<key>, optionally with a new prompt for an "
            "image figure."
        )
    )
    def bloggy_figures(
        run_id: int,
        regenerate: str | None = None,
        prompt: str | None = None,
    ) -> dict[str, Any]:
        client.ensure_daemon()
        if regenerate:
            return client.request(
                "POST",
                f"/api/v1/runs/{run_id}/figures/{regenerate}/regenerate",
                json_body={"prompt": prompt},
            )
        return client.request("GET", f"/api/v1/runs/{run_id}/figures")

    @server.tool(description="Record performance metrics for a run, or refresh from WordPress.")
    def bloggy_record_metrics(
        run_id: int,
        views: int = 0,
        clicks: int = 0,
        impressions: int = 0,
        avg_position: float | None = None,
        refresh: bool = False,
    ) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            f"/api/v1/runs/{run_id}/metrics",
            json_body={
                "views": views,
                "clicks": clicks,
                "impressions": impressions,
                "avg_position": avg_position,
                "refresh": refresh,
            },
        )

    @server.tool(
        description=(
            "Refresh WordPress stats for every live post. Changed numbers are recorded as "
            "performance learning signals; unchanged readings are skipped."
        )
    )
    def bloggy_refresh_all_metrics() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            "/api/v1/metrics/refresh",
            timeout=300.0,
            timeout_error=(
                "Refresh is still running on the daemon; call bloggy_digest shortly "
                "to see the results."
            ),
        )

    @server.tool(description="Ask the managing editor for edit proposals based on performance.")
    def bloggy_generate_proposals(run_id: int) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST", f"/api/v1/runs/{run_id}/proposals", timeout=300.0
        )

    @server.tool(description="List edit proposals for a run.")
    def bloggy_list_proposals(run_id: int) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("GET", f"/api/v1/runs/{run_id}/proposals")

    @server.tool(description="Apply an edit proposal as a new article version.")
    def bloggy_apply_proposal(proposal_id: int) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("POST", f"/api/v1/proposals/{proposal_id}/apply")

    @server.tool(description="Show the performance digest and pending edit proposals.")
    def bloggy_digest() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("GET", "/api/v1/digest")

    @server.tool(description="Generate a Telegram pairing code for the newsroom bot.")
    def bloggy_telegram_link() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("POST", "/api/v1/telegram/link")

    return server


def main() -> None:
    import asyncio

    asyncio.run(build_server().run_stdio_async())


if __name__ == "__main__":
    main()
