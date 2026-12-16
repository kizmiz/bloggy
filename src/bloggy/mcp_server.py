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

    @server.tool(description="List recent runs, optionally filtered by status.")
    def bloggy_list_runs(status: str | None = None, limit: int = 20) -> dict[str, Any]:
        client.ensure_daemon()
        query = f"?limit={limit}" + (f"&status={status}" if status else "")
        return client.request("GET", f"/api/v1/runs{query}")

    @server.tool(
        description=(
            "Delete a run from the workspace. The brief and article are kept as learning memory."
        )
    )
    def bloggy_delete_run(run_id: int) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("DELETE", f"/api/v1/runs/{run_id}")

    @server.tool(description="Accept the research brief for a run.")
    def bloggy_accept_research(run_id: int) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("POST", f"/api/v1/runs/{run_id}/research/accept")

    @server.tool(description="Reject the research brief with reasons and an optional comment.")
    def bloggy_reject_research(
        run_id: int,
        reasons: list[str] | None = None,
        comment: str | None = None,
    ) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            f"/api/v1/runs/{run_id}/research/reject",
            json_body={"reasons": reasons or [], "comment": comment},
        )

    @server.tool(description="Accept the drafted article for a run.")
    def bloggy_accept_article(run_id: int) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("POST", f"/api/v1/runs/{run_id}/article/accept")

    @server.tool(description="Reject the drafted article with reasons and an optional comment.")
    def bloggy_reject_article(
        run_id: int,
        reasons: list[str] | None = None,
        comment: str | None = None,
    ) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            f"/api/v1/runs/{run_id}/article/reject",
            json_body={"reasons": reasons or [], "comment": comment},
        )

    @server.tool(
        description=(
            "Record feedback on a run, article, section, visual, scene or source. "
            "Section target ids come from article.blocks; scene ids come from article.storyboard."
        )
    )
    def bloggy_submit_feedback(
        run_id: int,
        target_type: str,
        target_id: str | None = None,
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
                "verdict": verdict,
                "reasons": reasons or [],
                "comment": comment,
            },
        )

    @server.tool(description="Show spend by agent and by run.")
    def bloggy_costs(days: int = 30) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("GET", f"/api/v1/costs?days={days}")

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

    @server.tool(description="Start rendering the article storyboard as a Manim video.")
    def bloggy_render_video(run_id: int, quality: str = "final") -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST", f"/api/v1/runs/{run_id}/video", json_body={"quality": quality}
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
    ) -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "PATCH",
            f"/api/v1/runs/{run_id}/sources/{source_id}",
            json_body={"status": status, "note": note},
        )

    return server


def main() -> None:
    import asyncio

    asyncio.run(build_server().run_stdio_async())


if __name__ == "__main__":
    main()
