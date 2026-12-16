# Bloggy Hermes plugin

Portable Agent Plugins v1 package that exposes the local Bloggy newsroom to Hermes through MCP.

- `plugin.json` — manifest.
- `mcp.json` — starts `bloggy mcp` (uses Bloggy's own environment; no Python imports into Hermes).
- `skills/bloggy/SKILL.md` — when and how to drive the research → review → refine workflow.

Install locally by pointing Hermes at this folder, or copy it into a standalone
`hermes-plugin-bloggy` repository for catalog submission. Bloggy itself stays a standalone
product; the plugin is packaging over the same API.
