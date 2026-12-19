---
name: wordpress
description: Publish, update and improve WordPress posts from Bloggy. Use when the user asks to publish an article to WordPress, save a WordPress draft, edit a live post, check post SEO/AI search, humanize or proofread copy, refresh older posts, or connect a WordPress site (REST or WP-CLI). Works with Bloggy's own connector and, when present, the WordPress.com MCP server skills.
---

# WordPress publishing from Bloggy

Bloggy is the drafting newsroom; WordPress is the publishing destination. Use Bloggy's connector
for draft/live publishing and metrics, and the WordPress.com MCP skills when the user's Claude
plugin/connector exposes them.

## When to use

- The user says "publish this to WordPress", "save as a draft", "update the live post", or asks
  why an article isn't ranking.
- An article is accepted in Bloggy and needs to go live or be refreshed after a managing-editor
  proposal.
- The user wants SEO/AI-search, accessibility, proofreading or humanizing checks on a WordPress
  post or page.

## Connect WordPress (once)

1. Prefer **WP-CLI** when `wp` is available (Bloggy installs it with Homebrew or the curl phar
   during `bloggy init`):
   - `bloggy wordpress connect --mode cli --path /var/www/wordpress` (or `--ssh user@host`).
2. Otherwise use the REST API. WordPress only accepts an **Application Password** here, never
   the account password:
   - The user runs `bloggy wordpress connect --url https://site.example`. It opens the site's
     "Approve Bloggy" page; they approve it and paste the Application Password WordPress shows.
   - As an agent (no terminal prompt), `bloggy --json wordpress connect --url ...` returns
     `authorize_url` instead of prompting. Give the user that link, then finish with
     `--username ... --app-password ...` once they have the password. Never ask them to paste
     the password into chat if they can run the command themselves.
   - Bloggy tests the sign-in before saving it. Store the password only in the OS keychain /
     Bloggy secrets; never print it or commit `.env`.
3. The same sign-in lives in the web UI **Connectors** page (WordPress card).
4. Before publishing, run `bloggy wordpress status --check` (MCP: `bloggy_wordpress_check`). It
   exits 1 when the saved sign-in is rejected or the user can only save drafts, and says why.

## Publish from Bloggy

- CLI:
  - `bloggy publish <run> --target wordpress --mode draft`
  - `bloggy publish <run> --target wordpress --mode publish`
  - `bloggy publish <run> --target manual --url https://site.example/post` (mark published by hand)
- MCP/Hermes: `bloggy_publish(run_id, target="wordpress", mode="draft"|"publish")`.
- API: `POST /api/v1/runs/{run_id}/publish`.
- Confirm with the user before `mode="publish"` (live). Draft is safe to create first.
- After applying a managing-editor proposal (`bloggy proposals apply <id>`), republish the new
  version with `mode="publish"`.

## WordPress.com MCP skills (Claude plugin / connector)

When the WordPress.com MCP tools are available (tools such as `wpcom-user-sites`,
`wpcom-mcp-posts-list`, `wpcom-mcp-posts-create`, `wpcom-mcp-posts-update`,
`wpcom-mcp-posts-get`, `wpcom-site-settings`), use them for site-native edits and checks:

1. Find the site with `wpcom-user-sites` and pass `wpcom_site` to site operations. Name the site's
   platform (`simple`, `atomic`, `jetpack`) when relevant.
2. Load the matching skill with `docs({"topics": ["skill/<slug>"]})` before doing the task:
   - `skill/post-and-page-seo` — title, description, headings, answers to cite in AI search,
     structured data for one post.
   - `skill/site-seo-audit` — whole-site Google and AI-search audit with a score and fixes.
   - `skill/humanizer` — make copy sound less like AI while keeping the meaning.
   - `skill/proofread-a-post-page-or-whole-site` — spelling, grammar, site style; fixes only with
     approval.
   - `skill/post-and-page-accessibility` — image alt text, headings, links, contrast for one page.
   - `skill/add-missing-alt-text-to-images` — find and fix missing alt text.
   - `skill/refresh-your-top-older-posts` — find older posts with traffic and propose edits.
   - `skill/your-site-in-review` — stats recap for a period.
3. A change to an existing post or page also needs the `edit-content` guide. Read it before
   editing.
4. WordPress.com writes need the user's confirmation; explain the change and its consequences.
   Never touch a site the user did not name.

## Loop back into Bloggy

- Record performance with `bloggy metrics <run> --views ... --clicks ... --impressions ...`
  (`--refresh` reads views once the repo's `wordpress/bloggy-stats.php` is installed in
  `wp-content/mu-plugins/`; it uses Jetpack Stats or a post-views plugin).
- Ask the managing editor for edits with `bloggy proposals generate <run>`; apply with
  `bloggy proposals apply <id>`, then republish.
- Use the same WordPress post for the article so metrics and edit proposals stay linked.

## Safety

- Never print, echo, or commit API keys, application passwords, tokens or `.env` contents.
- Do not publish live, delete posts, or change site settings without explicit confirmation.
- Keep draft/live status visible to the user; publish drafts first when unsure.
