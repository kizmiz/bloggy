# Bloggy user guide

Bloggy is a local-first research and drafting studio. You are the chief editor; the agents
research, draft, check SEO/AEO fit, render a Manim explainer, and learn from every decision you
make.

## First run

You can hand setup to a coding agent with the prompt in [setup.html](setup.html) (also reproduced
in the README), or set it up manually:

1. `./startup.sh` (or `uv sync --extra dev && uv run bloggy init && uv run bloggy start`).
   After the first setup you never need `init` again: `bloggy start` runs the daemon in the
   background (`--open` opens the web UI), `bloggy stop` stops it, `bloggy restart` does both
   (after pulling new code or changing `.env`), and `bloggy serve` runs it in the foreground.
2. `bloggy init` walks through your profile, model provider and API key, optional OpenRouter key
   for decision-model weighting (`--openrouter-api-key`, or `OPENROUTER_API_KEY` in `.env`),
   optional Logfire tracing, publisher (WordPress: checks WP-CLI, auto-installing it via
   Homebrew/curl if missing, then REST fallback), voice TTS platform
   (ElevenLabs: checks the ElevenLabs CLI login, then asks for `ELEVENLABS_API_KEY`), optional
   Telegram, database, and starts the local daemon on http://127.0.0.1:7373. It asks whether to
   copy `ELEVENLABS_API_KEY` into `.env` (yes by default); `bloggy init -y` says yes to all
   prompts and writes it automatically.
   Already have `ELEVENLABS_API_KEY` in `.env` (this folder or `~/.bloggy/.env`)? Bloggy
   reads it from there without asking (`bloggy tts setup` reports the file), and the Connectors
   page has a "Use ELEVENLABS_API_KEY from .env" button that connects straight from that file
   (nothing is copied into the keychain; rotate the `.env` value and it applies on the next
   narration). The default voice id can come from `ELEVENLABS_VOICE_ID` the same way (in the
   environment or `.env`) whenever no voice is set in config; it is used for new narration
   scripts, synthesis and video voice-overs, and Connectors shows it came from there. A key
   saved in the keychain is used before the `.env` one; disconnect ElevenLabs in Connectors to
   switch back. Step-by-step: [setup page, Voice](https://kizmiz.github.io/bloggy/setup.html#elevenlabs).
3. Open the web UI. If your profile is empty, the Write tab offers a short first-run card; fill in
   your name, audience and subject, or skip it and set it later with `bloggy profile set`.

Everything lives under `~/.bloggy` (override with `BLOGGY_HOME`): config, SQLite database, local
assets, render work dir, logs. API keys go to the OS keychain, with a `0600` file fallback.

## The two gates

Every topic starts as a research run:

1. **Research gate** — the Researcher searches the web and returns a brief with sources, key
   claims and uncertainties. Accept it to draft, or reject it with suggested reasons and a note.
   Sources can be kept or dropped individually.
2. **Article gate** — the Drafter writes the article and the SEO/AEO specialist reviews it. The
   specialist decides on its own whether the draft is ready for you (`pass`) or goes back to the
   Drafter first (`send_back`, with a redraft note). Every redraft is reviewed again, and the
   specialist checks its earlier notes before raising new ones. `defaults.seo_rounds` caps the
   reviews (3 by default, so up to two redrafts); if the last review still wants changes, or the
   cost cap stops the loop, the draft reaches you anyway with the specialist's note shown above
   it. The draft line shows "SEO 8/10, after 2 redrafts", and the wire logs each send-back.
   Accept or reject the draft, give feedback on any section in place, or comment on storyboard
   scenes. You can also **edit the draft yourself**: Edit on the Draft tab opens the title and
   Markdown of the version you are looking at (`bloggy article-edit`, MCP `bloggy_edit_article`,
   `PUT /api/v1/runs/<id>/article`). Saving makes a new version by "editor"; sections whose
   heading survives keep their notes; narration, video and a live post made from the old text
   are marked out of date. Each edit is also a learning decision (verdict `edited`) carrying a
   compact diff, so the Refiner can teach the drafter how you rewrite its work; the optional
   "what did you change" note says why.

Every decision (research verdict, source choice, section/scene note, article verdict) is recorded
as feedback. The Refiner turns that feedback into learned prompt fragments after each decision,
unless you disable auto-refine. Each instruction holds one idea, so you can review them one by one.

You stay in charge of what was learned: on the Prompts tab (or with `bloggy prompts add`, `edit`
and `retire`) you can write a standing instruction in your own words, reword one, or retire it.
The Draft tab's "What the agents were told for this run" lists the instructions that applied to
that article, scoped to its category and tags.
Instructions you write are marked as yours, and the Refiner does not reword or retire them.
"Why?" on an instruction (or `bloggy prompts why <id>`) shows every revision with its reason and
the decisions of yours it came from, each linked to its run.

"See what it would change" (or `bloggy prompts preview <run>`) asks the Refiner what it would do
with the waiting decisions and shows each instruction it would add, revise or retire, with its
reason, before anything is applied. The Prompts tab also says how many decisions were made since
the last update, with an "Update
instructions now" button to learn from them straight away; `bloggy prompts list` prints the same
count with the `bloggy prompts refine <run>` command to run. Which decisions are waiting is
spelled out too ("Which decisions are waiting", each opening its run), the CLI lists them with
the count, and the Write tab says when decisions are waiting so nothing is learned late by
surprise. After an update, both say what
changed ("2 added, 1 revised"), and the instructions it added or revised are tagged "added in
the last update" or "revised in the last update" in the list.

Decisions are weighted rather than treated equally. With an `OPENROUTER_API_KEY` (in `.env`, the
environment, keychain, or `bloggy init --openrouter-api-key <key>`), Bloggy asks the decision model
`liquid/d1.3` how significant, durable and broad each decision is. The weight (0.1–4.0), rationale,
confidence, persistence and scope hint are stored with the feedback; `bloggy feedback` prints the
weight and `bloggy show` / the local API include it on each feedback row. The Refiner gives
high-weight decisions proportionally more influence, and recent weighted selection keeps important
older decisions in view despite bursts of low-weight source toggles or notes. The Refiner is told
which decisions arrived since the last update, so it teaches those first and uses the rest as
context. Final article
rejections therefore carry much more learning signal than source toggles or small notes.

If no OpenRouter key is configured, the decision model is disabled, or the network call fails,
Bloggy falls back to a deterministic heuristic rubric based on target and verdict so decisions
never block. Change the model with `bloggy init --decision-model <id>` or the `decision_model`
setting in `~/.bloggy/config.json`; an empty string disables model calls. `bloggy doctor` reports
whether decision-model weighting is active.

**Direct draft** skips the research gate when you already know the angle: tick "Draft directly" on
the Write tab or pass `--direct-draft` to `bloggy new`.

## Web UI

- **Write** — one composer: type a topic, attach images/documents as references, optionally draft
  directly.
- **Research** — the run list (Active, Rejected, Published, All; each entry carries Published,
  Narration and Video tags once those exist) and one run at a time in four
  views: **Research** (brief, sources, verdict), **Draft** (the article, feedback on any section
  in place, verdict), **Voice and video** (narration, storyboard, per-scene notes with the same pre-set buttons as
sections, render and
  player) and **Publish** (WordPress, performance, edit proposals, downloads). **The desk** has three
  tabs: Performance (WordPress stats refresh, totals, top articles), Learning (recent learning
  signals, what they say most, and the learned instructions) and Edit proposals. A top article
  or a proposal opens its run's Publish tab; a learning signal opens its run at the stage the
  decision was made on. The desk bar at the
  bottom shows what the newsroom is doing and offers "Give your verdict" when a brief or draft is
  waiting for you.
- **Activity** — the full one-line event wire.
- **Costs** — total spend, tokens, per-agent bars and per-run breakdown.
- **Prompts** — active learned instructions (write, edit or retire them) and the git-like
  commit history with checkout.

The UI reconnects automatically after a daemon restart, backfills missed events, and resyncs when
the tab becomes visible again.

## CLI

```bash
bloggy new "Why prompt caching order matters" --wait
bloggy new "A topic" --direct-draft --wait
bloggy list
bloggy show 1
bloggy accept 1
bloggy reject 1 --reason "Sources are too old" --comment "Prefer 2026 material"
bloggy redo 1                                # research again with the rejection notes
bloggy redraft 1                             # redraft a rejected article with your notes
bloggy redraft 1 --note "Add a FAQ"          # revise an accepted article: add this, keep the rest
bloggy refs 1 --open 3                       # open an attached reference file
bloggy source 1 2 --reject --note "Not a primary source"
bloggy draft 1
bloggy article-accept 1
bloggy article-reject 1 --reason "Lede is slow" --comment "Answer first"
bloggy article-edit 1 [--file draft.md] [--title ...] [--note "why"]   # edit the draft yourself
bloggy feedback 1 --target section --target-id <block-id> --comment "Name the query"
bloggy versions 1
bloggy export 1 --out draft.md          # Markdown + YAML frontmatter
bloggy export 1 --bundle --out bundle/   # article + storyboard + metadata + video assets
bloggy delete 1                          # hides the run; learning memory is kept
bloggy costs
bloggy prompts list | timeline | diff 1 2 | checkout 1 | tag 2 before-tone-change
bloggy prompts refine 1
bloggy video 1 --wait
bloggy video-download 1 --subtitles  # saves <title>.mp4 and .srt locally
bloggy video-cancel 1
bloggy video-setup
bloggy profile show
bloggy profile set --name "Editor" --about "ML systems" --audience "engineers"
bloggy doctor
bloggy mcp                               # stdio MCP server for agents
```

Add `--json` before the subcommand (`bloggy --json show 1`) for machine-readable output. The CLI is
a thin client of the daemon; every command works while the UI is open and changes appear in both.

## Video

Articles carry a storyboard (scenes with heading, narration, visual description, equations and
estimated duration). `bloggy video <run>` renders a fast draft preview and then the final video
(default 1080p30). Rendering needs `ffmpeg` on PATH and a Manim environment:

- `bloggy video-setup` reuses an existing Manim install (for example `~/tools/manim-venv`) or
  creates `~/.bloggy/render/env` with pinned Python 3.13 and Manim.
- LaTeX is optional and enables typeset equations; TinyTeX under `~/tools/TinyTeX` is detected.
- `bloggy doctor` reports ffmpeg, LaTeX and render-environment status.

If rendering fails, the article stays valid; the video is marked failed with logs and a retry
button.

## Figures

The drafter can ask helpers for up to three images per article (`defaults.max_figures`) and
places each in the markdown as `![alt text](figure:fig-1)` where the reader needs it:

- **Image model** (`engine: image`): illustrative pictures with no text in them, generated through
  OpenRouter's Image API with `meta/muse-image-2` by default. Change it with
  `bloggy init --image-model <openrouter-id>` (any model listed at
  `https://openrouter.ai/api/v1/images/models`). Needs `OPENROUTER_API_KEY`; the cost lands on the
  run as `images` and counts against its cost cap.
- **Manim** (`engine: manim`): anything with exact maths, numbers, axes or labels. The drafter
  writes a storyboard-style scene and Bloggy draws it as a crisp still on the same canvas as the
  explainer video. Free, and works without OpenRouter.

Figures are made as soon as the draft is saved (`defaults.auto_figures`). A redraft keeps every
figure whose request did not change, so it is not paid for twice. On the Draft tab each figure
shows in place with its caption, or its state (waiting, being made, or why it failed); the
**Figures** list lets you reword an image prompt and make it again, redraw a Manim figure, or
download it. Each figure also takes a note with the same pre-set buttons as sections; figure
notes are learning signals like any other, and the Refiner turns them into drafter lessons
about which figures to ask for, which engine to use and how to write image prompts. From the CLI: `bloggy figures <run>` lists them, `--regenerate fig-1 [--prompt ...]`
remakes one and `--download fig-1` saves it; agents get the MCP `bloggy_figures` tool.

Publishing uploads each finished figure to the WordPress Media Library once and reuses it on
updates; a figure with no image yet (or one the site refuses) is left out of the post instead of
shipping a broken link. The first figure the article shows becomes the post's featured image (the
picture themes, feeds and link previews use); the Publish view names it before you publish. With the video on top, a still from it
shows on the player before it plays, and stands in as the featured image when the article has no
figure; updates reuse the uploaded still. The Markdown export points figures at `figures/<key>.png`, and the bundle
ships those files. `bloggy doctor` says whether image figures are ready.

## Tracing (optional)

Add `LOGFIRE_TOKEN` to `.env` or run `bloggy init --logfire-token <token>` to send traces of agent
calls and background jobs to Logfire. HTTP request tracing is intentionally not installed. Without
a token, tracing is off and nothing leaves the machine. Secret-like strings are scrubbed.

## Integrations (M6)

- **Audio narration**: `bloggy audio-script <run> --generate` writes a spoken script from the
  article; edit it with `--file`, then `bloggy audio <run> --provider elevenlabs|fish --voice <id>
  --wait`. Cost is checked against the run cap and recorded per run. The web UI has script editing
  and an audio player; "Hear this voice" plays a short sample in the picked voice
  (`POST /api/v1/connectors/tts/preview`, nothing stored) before you commit to a full narration,
  and "Use this voice by default" next to the voice picker remembers the chosen
  voice so new runs (and video voice-overs) start with it. The narration takes a note
  ("Narration script" row, `bloggy feedback <run> --target audio --comment ...`) with the same
  pre-set buttons; the note carries the voice and script so the refiner can add instructions
  for the narrator agent (one of the roles on the Prompts tab), and the next generated script
  follows them.
- **Training export**: `bloggy train export --format jsonl|anthropic|openai [--status approved]
  --out file.jsonl` builds instruction, revision and preference pairs locally; rejected drafts
  only appear as preference negatives, never as targets.
- **WordPress and performance**: sign in through your own site. `bloggy wordpress connect --url
  <site>` (or "Approve Bloggy on WordPress" on the Connectors page) opens your site's approval
  page; approve it there and paste the Application Password WordPress shows. An account password
  will not work. Bloggy tests the sign-in before saving it and tells you if the user can only
  save drafts. Scripts can pass `--username` and `--app-password` instead, and WP-CLI installs use
  `bloggy wordpress connect --mode cli [--path /var/www/wordpress] [--ssh user@host]`.
  `bloggy wordpress status --check` (and the Publish view) reports whether the saved sign-in
  still works before you publish. Publish with `bloggy publish <run>
  --target wordpress --mode draft|publish` (or `--target manual --url ...` to mark published).
  WordPress publishing sends the excerpt, category, tags (created if missing) and SEO meta
  (Yoast/Rank Math description and focus keyword) with the post. Each post goes out in one of three
  **formats**, chosen once per run on the Voice and video tab or the Publish view (or with
  `bloggy publish <run> --format video|audio|text`, MCP `bloggy_publish(..., post_format=...)`;
  `PUT /api/v1/runs/<id>/post-format` sets it without publishing). The choice is saved on the
  run, so publishing, the CLI and agents all follow it. Until you pick, Bloggy suggests one and
  says why (`post_format_suggested`, `post_format_reason`): what is already on WordPress, else
  the format you usually publish in (a clear majority of your last posts in the article's
  category, else across the blog), else what is ready. The drafter is told the planned format:
  a video post's storyboard has to carry the argument on its own, and an audio post is written
  to be read aloud. The managing editor sees what a live post carried and how posts of the same
  format perform.
  - **Video**: the finished render on top of the post, speaking with its own voice-over. Voice
    and video go hand in hand: a video post's renders start with the voice-over on (even before
    any narration exists), and there is no separate narration player, so the voice never plays
    twice. A video post cannot go out before its video is rendered; a silent render goes out
    with a note saying so.
  - **Audio**: the narration player on top of the article.
  - **Text**: the article alone.
  Whatever the format, the narration downloads as a tagged MP3 for a podcast host. Each format
  card says what it needs and how far along it is ("Voiced video ready", "The video is silent",
  "No narration yet") with the step that fixes it. A site that refuses video uploads gets the
  post anyway, with a note saying so, and updates reuse the files already in the Media Library.
  The old `--include-audio`/`--include-video` flags still work when no format is given.
  When a redraft or an applied edit lands after the narration or the render was made, both
  views say so (`behind_draft` on the run's `audio` and `video`), and the Publish view warns
  before an out-of-date voice or video goes on top of the post. A post can also be scheduled: pick a date and time next to the
  publish buttons (or `bloggy publish <run> --at 2026-12-24T09:00`, MCP `bloggy_publish(...,
  mode="schedule", publish_at=...)`); WordPress publishes it then, saving changes keeps the
  time, "Publish now instead" moves it to now, and Bloggy counts the post as published, pulls
  its stats and learns from it once the time passes. The players on the post carry a caption with their running time:
  "Listen to this article (6 min)." above the narration, "Watch the narrated explainer (3 min)."
  under a voiced video. Downloaded MP3s (the UI links, `bloggy audio-download`, MCP
  `bloggy_download_audio`) come tagged as a podcast episode: the article's title, your name and
  publication, the summary, the live post's link and the first figure (or the video still) as
  cover art. Raw `<script>` or
  JSON-LD blocks a draft may contain are never published; the parsed structured data is in the
  export bundle as `seo/structured-data.json`. When the draft, the narration or the render
  changed since the post went up, the Publish view says so in one line ("Since the last
  publish, the draft changed and a new render is ready. Update the post to match.").
  The Desk's Performance view compares formats: average views and CTR of live video, audio
  and text posts, from the same packaging the learning notes give the Refiner.
  Record metrics with `bloggy metrics <run> --views ... --clicks ... --impressions ...`;
  `--refresh` reads view counts from WordPress: the small `wordpress/bloggy-stats.php` plugin
  (copy it into `wp-content/mu-plugins/`) when installed, otherwise Jetpack Stats through the
  site's own REST proxy (works on WordPress.com sites, no plugin needed; views, likes and
  comments — likes and comments show on the metrics line and in the learning note).
  Live posts have their stats pulled automatically every 12 hours
  (`defaults.metrics_refresh_hours`, 0 turns it off), so views feed the learning loop on
  their own; the Desk shows when the last and next refresh are. Sites with neither source
  fall back to metrics entered by hand.
  Each learning note also says what the live post carried (the narrated or silent video on top,
  the narration player, how many figures), e.g. "The post went out with the narrated video on
  top and 2 figures.", so the Refiner can tell over several posts whether video, narration or
  figures draw more readers in a category and teach the drafter accordingly.
- **Managing editor**: `bloggy proposals generate <run>` compares the article's metrics to the
  cohort and proposes edits with rationale and evidence; `bloggy proposals apply <id>` creates a
  new article version, and `bloggy digest` (or the Desk tab) shows the performance summary.
- **Telegram**: `bloggy telegram link` prints a 10-minute pairing code; send `/start <code>` to
  your bot. From chat: `/new`, `/status`, `/list`, `/show`, `/feedback`, `/refine`, `/video`,
  `/audio`, and Accept/Reject buttons on gate notifications.
- **Hermes**: the portable plugin package lives in `hermes-plugin/`; see
  [hermes.html](hermes.html) for agentic and manual setup.

## Cloud migration (AWS)

Move your local newsroom to your own AWS account: the SQLite database becomes a hosted Postgres
database (for example RDS) and every asset (videos, audio, uploads, exports, reference files)
moves to an S3 bucket. Nothing leaves your machine until you run the command.

```bash
uv pip install 'bloggy[aws]'      # or: uv sync --extra aws
bloggy migrate --aws --dry-run
bloggy migrate --aws --to postgresql://<user>:<password>@host:5432/bloggy \
  --bucket s3://my-bloggy-bucket --region us-east-1
```

- **Targets**: `--to` (or `BLOGGY_CLOUD_DATABASE_URL`) is a Postgres URL; `--bucket` (or
  `BLOGGY_AWS_BUCKET`) is `s3://bucket` or `s3://bucket/prefix`. AWS credentials come from the
  standard AWS chain (`aws configure`, environment, SSO or an IAM role) and are never logged.
- **What happens**: the daemon is stopped, the Postgres schema is upgraded, tables are copied in
  batches, assets are uploaded, then row counts and asset SHA-256 checksums are verified. Only if
  verification passes is the config switched to the cloud backends (the previous config is saved
  as `~/.bloggy/config.pre-migration.json`).
- **Resume**: progress is checkpointed in `~/.bloggy/migration.json` (mode 0600). If a copy is
  interrupted, re-run the same command with `--resume`.
- **Verify**: `--verify-only` re-runs the row-count and checksum comparison without copying.
- **Keep local**: the local SQLite file and assets are kept by default. `--no-keep-local`
  removes them after a verified cutover.
- **Rollback**: `bloggy migrate --rollback` restores the saved config and stops the daemon so the
  next CLI command starts it on the local database and disk assets again.
- **Limits**: only `--aws` is implemented; `--gcp` and `--azure` are planned. Postgres and S3 are
  the only supported cloud backends so far. After cutover, new assets go to S3 (the asset store
  is chosen by `asset_bucket` in `~/.bloggy/config.json`).

## Troubleshooting

- `bloggy doctor` checks keys, database, ffmpeg, LaTeX, render env, daemon and disk.
- Daemon log: `~/.bloggy/daemon.log`. Restart by stopping the process in `~/.bloggy/runtime.json`
  and running any CLI command (the CLI autostarts it).
- If a draft or render was interrupted by a restart, use the retry button in the UI or
  `bloggy draft <run>` / `bloggy video <run>`.
- Database: SQLite by default; pass `--database-url postgresql://...` to `bloggy init` (or edit
  `~/.bloggy/config.json`) to use a hosted Postgres you control.
