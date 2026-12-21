<p align="center">
  <img src="docs/favicon.svg" alt="Bloggy panda mascot" width="110" />
</p>

<h1 align="center">Bloggy</h1>

<p align="center">
  <strong>Bloggy — your open-source content assistant.</strong><br />
  Bring in your agents, blogs, and connectors, and use Bloggy to help you publish content better.
</p>

**Ship SLOP.** Self-Learning Orchestrated Publishing.

Bloggy is a local-first research and drafting studio. You are the chief editor; Bloggy's agents
research, draft, check SEO/AEO fit, and learn from every decision you make. Articles can ship with a
Manim explainer video and narrated audio.

This repository is at M6 (integrations): research gate, drafting with SEO review, feedback capture,
learned prompt history, cost tracking, Manim explainer video, audio narration, training export,
WordPress publishing, the managing-editor performance loop, Telegram, Hermes plugin, exports and
the web newsroom.

## Set up with your coding agent

Paste this into Claude Code, Cursor, Codex, Hermes or any agent with shell access:

```text
Set up Bloggy on this machine.

1. Clone https://github.com/kizmiz/bloggy and cd into it.
2. Check prerequisites: uv, Node 20+, and ffmpeg. Install anything missing.
3. Run `uv sync --extra dev` and `cd web && npm install && npm run build`.
4. If `.env` exists, use its keys; never print, echo, or commit key values. If it
   does not exist, ask me for ANTHROPIC_API_KEY (and optional OPENROUTER_API_KEY and
   LOGFIRE_TOKEN) and write them to `.env` with 0600 permissions.
5. Run `uv run bloggy init --yes --skip-validation` (or interactive
   `uv run bloggy init`), then `uv run bloggy doctor`.
6. If I want explainer videos, run `uv run bloggy video-setup`.
7. Run `uv run bloggy ping` to confirm the daemon starts and tell me
   http://127.0.0.1:7373 is ready.

Report what works and what is missing. Do not run research or spend API credits
without asking me first.
```

The full prompt and Docker steps live in [docs/setup.html](docs/setup.html).

## Manual quick start

```bash
./startup.sh
```

The script installs Python dependencies, builds the web shell if needed, runs the setup wizard on
first use, and serves the app at http://127.0.0.1:7373.

Or step by step:

```bash
cp .env.example .env      # keys stay local; .env is gitignored; OPENROUTER_API_KEY is optional
uv sync --extra dev
uv run bloggy init          # -y says yes to all prompts
uv run bloggy start         # run the daemon in the background (no setup); --open opens the UI
```

Day to day, without running setup again:

```bash
bloggy start            # start the background daemon; says so if it already runs
bloggy stop             # stop it; queued work picks up again on the next start
bloggy restart          # stop and start, e.g. after pulling new code or editing .env
bloggy serve            # or run it in the foreground of this terminal
```

See [docs/setup.html](docs/setup.html) for the complete manual setup and Docker one-liner.

## Research

```bash
bloggy new "Why prompt caching order matters" --wait
bloggy new "A topic" --direct-draft --wait   # skip the review, show the draft
bloggy show 1
bloggy accept 1
bloggy reject 1 --reason "Sources are too old" --comment "Prefer 2026 material"
bloggy redo 1                                # research again with the rejection notes
bloggy redraft 2                             # redraft a rejected article with your notes
bloggy source 1 2 --reject --note "Not a primary source"
bloggy article-accept 2                      # accept the draft
bloggy article-reject 2 --reason "Lede is slow" --comment "Answer first"
bloggy article-edit 2                        # edit the draft yourself ($EDITOR, or --file draft.md)
bloggy feedback 2 --target section --target-id <block-id> --comment "Name the query"
bloggy versions 2
bloggy export 2 --out draft.md               # Markdown + YAML frontmatter
bloggy export 2 --bundle --out bundle/       # article, storyboard, metadata, narration, video
bloggy delete 1                              # hides it; learning data is kept
bloggy list

# Costs and learned instructions
bloggy costs
bloggy prompts list | timeline | diff 1 2 | checkout 1 | tag 2 before-tone-change
bloggy prompts refine 2                     # learn from recent decisions now (`prompts list` says how many wait)
bloggy prompts add "Open with a worked example." --role drafter   # your own standing order
bloggy prompts edit 3 "New wording" | retire 3                    # correct what was learned
bloggy prompts why 3                          # each revision, its reason and your decisions

# M6 integrations
bloggy tts setup                          # ElevenLabs CLI login or ELEVENLABS_API_KEY
bloggy audio 2 --provider elevenlabs --voice <voice-id> --wait
bloggy audio-script 2 --generate | --file script.txt
bloggy audio-download 2 --out narration.mp3   # narration, or the video's voice-over
bloggy train export --format jsonl --out training.jsonl
bloggy wordpress connect --url https://site   # opens "Approve Bloggy" on your site, then
                                               # asks for the Application Password it shows
bloggy wordpress connect --url https://site --username editor --app-password <app-password>
bloggy wordpress connect --mode cli --path /var/www/wordpress  # or --ssh user@host
bloggy wordpress status --check               # does the saved sign-in work, and can it publish?
# Or sign in from the web UI Connectors page (ElevenLabs + WordPress)
bloggy publish 2 --target wordpress --mode publish   # sends excerpt, tags, category, SEO meta
bloggy publish 2 --target manual --url https://site/post
bloggy metrics 2 --views 120 --clicks 4 --impressions 500
bloggy metrics-refresh                        # pull WordPress stats for every live post
bloggy proposals generate 2 | list 2 | apply <id>
bloggy digest
bloggy telegram link | status | unlink
```

## Decision weighting

Every editorial decision gets a significance weight from 0.1 to 4.0 so the learning loop does not
treat a single source toggle the same as a final article rejection. With `OPENROUTER_API_KEY` set
in `.env`, the environment, or via `bloggy init --openrouter-api-key <key>`, Bloggy asks the
decision model (default `liquid/d1.3`) how important, durable and broad the decision is. It records
the weight, rationale, confidence, persistence and scope hint (`global`, `category`, `tag` or
`run_only`) on the feedback row. Without a key, or whenever the decision model is unavailable,
decisions still succeed using the deterministic heuristic rubric instead.

The Refiner receives weights and scope hints and gives high-weight decisions proportionally more
influence; recent weighted selection keeps important older decisions in view even when low-weight
toggles or notes are more frequent. Change the model with `bloggy init --decision-model <id>` (or
`"decision_model"` in `~/.bloggy/config.json`); set it to an empty string to disable model calls.
`bloggy doctor` shows the decision-model status, and `bloggy feedback` prints the recorded weight.

## Cloud migration (AWS)

```bash
uv pip install 'bloggy[aws]'            # adds psycopg (Postgres) and boto3 (S3)
bloggy migrate --aws --dry-run          # plan: row counts, asset sizes, estimate
bloggy migrate --aws --to postgresql://<user>:<password>@host/db --bucket s3://your-bucket --region us-east-1
bloggy migrate --aws --to ... --bucket ... --verify-only   # re-check counts + checksums
bloggy migrate --rollback               # restore the pre-migration local config
```

Copies the SQLite database into hosted Postgres and every asset into S3, with checkpoints for
`--resume`, row-count + checksum verification, and cutover only after verification passes. The
local copy is kept unless you pass `--no-keep-local`. AWS credentials come from the standard AWS
chain; `BLOGGY_CLOUD_DATABASE_URL` and `BLOGGY_AWS_BUCKET` can replace `--to`/`--bucket`. Only
`--aws` is implemented so far (`--gcp`/`--azure` are planned). See
[docs/USER_GUIDE.md](docs/USER_GUIDE.md#cloud-migration-aws) for details.

The same actions are available in the web UI and over MCP (`bloggy mcp`). For a full walkthrough
of the UI, CLI, video pipeline and troubleshooting, see [docs/USER_GUIDE.md](docs/USER_GUIDE.md),
or the static docs site in [`docs/`](docs/index.html), published by GitHub Pages from the
`main` branch `/docs` folder at https://kizmiz.github.io/bloggy/ (custom domain can be set in
repo Pages settings).

## Hermes integration

The `hermes-plugin/` folder is a portable Agent Plugins v1 package that exposes Bloggy over MCP:
`plugin.json`, `mcp.json` (`bloggy mcp`), `skills/bloggy/SKILL.md` and the WordPress publishing
skill `skills/wordpress/SKILL.md` (also mirrored in `.claude/skills/wordpress/`). Agentic and manual setup
steps are in [docs/hermes.html](docs/hermes.html). Hermes drives the same local daemon as the web
UI, so approvals and edits appear live in both.

## Docker (one-line deployment)

```bash
cp .env.example .env      # fill in ANTHROPIC_API_KEY locally; .env is gitignored
docker compose up -d --build
```

The app is served at http://127.0.0.1:7373 (bound to loopback by default; set `BLOGGY_PORT` to
change the host port). Data and assets persist in the `bloggy_data` volume. Keys are passed only
through your local `.env`/environment — `.env` and `.env.*` are excluded by `.gitignore` and
`.dockerignore`, and no keys are baked into the image. The image includes ffmpeg and Manim for
explainer video rendering; LaTeX is optional and not bundled.

## Figures

The drafter can ask for up to three figures per article: illustrative images generated through
OpenRouter (`meta/muse-image-2` by default, `bloggy init --image-model` to change; needs
`OPENROUTER_API_KEY`) and exact diagrams, graphs and equations drawn as Manim stills. They appear
in place on the Draft tab, upload with the WordPress post, and ship in the export bundle.

```bash
bloggy figures 2                              # what the draft asked for, and each state
bloggy figures 2 --regenerate fig-1 --prompt "a calmer scene, no text"
bloggy figures 2 --download fig-2
```

## Explainer video (Manim)

```bash
bloggy video-setup                 # isolated render venv with Manim (needs uv)
bloggy video 2 --wait              # draft preview pass, then 1080p30 final
bloggy video 2 --quality draft     # preview only
bloggy video-cancel 2
```

`bloggy video-setup` reuses an existing Manim environment when it finds one (including
`~/tools/manim-venv`), otherwise it creates one. Rendering also needs `ffmpeg` on PATH
(`brew install ffmpeg` on macOS); LaTeX is optional and only enables typeset equations (TinyTeX
under `~/tools/TinyTeX` is detected automatically). The web UI shows the storyboard, per-scene
notes, render progress, and the preview/final player.

Storyboards use a constrained Manim style modelled on the ML Explained pipeline: black
background, Latin Modern + Computer Modern type, Manim's cyan/amber/green/red palette with colour
carrying meaning, and five scene templates — `statement`, `equation` (LaTeX with
`TransformMatchingTex`), `steps`, `compare` and `bars` — with write/transform/grow motion instead
of plain fades.

## Tracing (optional)

Set a Logfire token to send traces of agent runs and background jobs to Logfire (HTTP request
instrumentation is intentionally not installed):

```bash
uv run bloggy init --logfire-token <token>    # stored in keychain
# or put LOGFIRE_TOKEN in .env / the environment
```

Without a token, tracing is off and nothing leaves the machine. `bloggy doctor` shows whether it is
enabled. Health checks and the SSE stream are excluded from request traces.

## Development

```bash
uv run pytest
uv run ruff check .
cd web && npm install && npm run build
cd web && npm run e2e          # Playwright flow against a fake-agent daemon (needs Chrome)
```
