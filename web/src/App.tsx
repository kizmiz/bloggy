import { useCallback, useEffect, useRef, useState } from "react";
import ReactMarkdown, { defaultUrlTransform } from "react-markdown";
import { Composer } from "./Composer";
import { ElevenLabsIcon } from "./ElevenLabsIcon";
import { describeEvent } from "./events";
import { Newsroom } from "./Newsroom";
import { WordPressIcon } from "./WordPressIcon";

type Health = { version: string; database: string };
type RunSummary = {
  id: number;
  topic: string;
  title?: string;
  status: string;
  created_at: string;
  category?: string;
  tags?: string[];
  verdict?: string | null;
  published?: boolean;
  has_audio?: boolean;
  has_video?: boolean;
  redone_as?: number | null;
  redo_of?: number | null;
  // The editor's chosen post format; null until chosen.
  post_format?: PostFormat | null;
};
// How a post goes out: the voiced video on top, the narration player on top, or text alone.
type PostFormat = "video" | "audio" | "text";
type Feedback = { label: string; target: string; rationale: string };
type Claim = { claim: string; source_urls: string[] };
type Brief = {
  id?: number;
  angle: string;
  category?: string;
  tags?: string[];
  thesis: string;
  outline: string[];
  key_claims: Claim[];
  open_questions: string[];
  uncertainties: string[];
  suggested_feedback: Feedback[];
};
type Source = {
  id: number;
  url: string;
  title: string;
  snippet: string;
  page_age: string | null;
  status: string;
  note: string | null;
};
type SeoIssue = {
  section: string;
  severity: string;
  issue: string;
  suggestion: string;
};
type SeoReview = {
  // The specialist's own call: hand the draft to the editor, or send it back to the drafter.
  verdict?: "pass" | "send_back";
  redraft_note?: string;
  round?: number;
  // Still wanted changes when the rounds or the cost cap ran out.
  unresolved?: boolean;
  score?: number;
  summary?: string;
  issues?: SeoIssue[];
  suggested_feedback?: Feedback[];
};
type GraphSeries = {
  label?: string;
  color?: string;
  points?: number[][];
};
type Scene = {
  id: string;
  heading: string;
  narration: string;
  visual: string;
  equations: string[];
  duration: number;
  kind?: string;
  items?: string[];
  items_right?: string[];
  values?: number[];
  left_label?: string;
  right_label?: string;
  takeaway?: string;
  accent?: string;
  source?: string;
  x_label?: string;
  y_label?: string;
  series?: GraphSeries[];
  highlight_point?: number[] | null;
  highlight_label?: string;
  marker?: number | null;
  marker_after?: number | null;
  highlight_index?: number | null;
  question?: string;
  answer_index?: number | null;
};
type Storyboard = { title?: string; scenes?: Scene[] };
// An image the drafter asked for: made by the OpenRouter image model or drawn with Manim.
type FigureItem = {
  id: number;
  key: string;
  engine: "image" | "manim";
  alt: string;
  caption: string;
  prompt: string;
  aspect_ratio: string;
  status: "pending" | "generating" | "ready" | "failed";
  model: string;
  cost_usd: number;
  attempts: number;
  error: string | null;
  has_file: boolean;
  version: number;
};
type Video = {
  id: number;
  run_id: number;
  status: string;
  quality: string;
  progress: number;
  error: string | null;
  duration_s: number | null;
  scene_count: number;
  has_preview: boolean;
  has_final: boolean;
  has_thumbnail: boolean;
  has_audio?: boolean;
  behind_draft?: boolean;
};
type AudioTrack = {
  id: number;
  status: string;
  provider: string;
  voice: string;
  format: string;
  script: string;
  chars: number;
  cost_usd: number;
  duration_s: number | null;
  error: string | null;
  has_audio: boolean;
  ready_id?: number;
  behind_draft?: boolean;
};
type Publication = {
  id: number;
  target: string;
  mode: string;
  status: string;
  wp_post_id: number | null;
  url: string | null;
  error: string | null;
  published_at?: string | null;
  audio_url?: string | null;
  video_url?: string | null;
  stale_article?: boolean;
  stale_audio?: boolean;
  stale_video?: boolean;
};
type FeedbackCategoryOption = {
  key: string;
  label: string;
  description: string;
  stages: string[];
};
type ArticleSection = {
  id: string;
  heading: string;
  markdown: string;
  text: string;
};
type FeedbackItem = {
  id: number;
  run_id: number;
  run_ids: number[];
  is_combined: boolean;
  stage: "research" | "draft";
  target_type: string;
  target_id: string | null;
  section_heading?: string | null;
  verdict: string;
  categories?: string[];
  category_labels?: string[];
  reasons: string[];
  quote?: string;
  comment: string;
  weight: number;
  weight_source: string;
  weight_model: string | null;
  weight_meta: {
    scope?: string;
    rationale?: string;
    significance?: number;
    confidence?: number;
    persistence?: number;
    section_heading?: string;
  };
  created_at: string | null;
};
type StageVerdict = {
  verdict: string;
  reasons: string[];
  comment: string;
  weight: number;
  is_combined?: boolean;
  run_ids?: number[];
};
type Metric = {
  id: number;
  source: string;
  views: number;
  clicks: number;
  impressions: number;
  ctr: number | null;
  avg_position: number | null;
  likes?: number;
  comments?: number;
  collected_at: string;
};
type Proposal = {
  id: number;
  run_id: number;
  status: string;
  headline: string;
  rationale: string;
  evidence: string;
  proposed_markdown: string;
  applied_version: number | null;
};
type TTSVoiceOption = {
  id: string;
  name: string;
  description?: string;
};
type TTSVoicesState = {
  connected: boolean;
  provider: string;
  default_voice: string;
  voices: TTSVoiceOption[];
  error: string | null;
};
type ElevenLabsStatus = {
  configured: boolean;
  has_key: boolean;
  provider: string;
  voice: string;
  env_var: string;
  source?: "stored" | "dotenv" | null;
  dotenv_path?: string | null;
  voice_source?: "config" | "ELEVENLABS_VOICE_ID" | null;
  voice_consent?: boolean;
};
type WordPressStatus = {
  connected: boolean;
  mode: string;
  url: string | null;
  username: string | null;
  path: string | null;
  ssh: string | null;
  has_password: boolean;
  identity?: { username: string; roles: string[]; can_publish: boolean | null };
  warning?: string;
};
type Digest = {
  totals: { articles: number; views: number; clicks: number; impressions: number };
  top: {
    run_id: number;
    topic: string;
    title: string;
    views: number;
    clicks: number;
    ctr: number | null;
    format?: PostFormat | null;
  }[];
  // How each post format does on WordPress, from the latest readings of live posts.
  formats?: { format: PostFormat; posts: number; avg_views: number; ctr: number | null }[];
  pending_proposals: Proposal[];
  metrics_schedule?: {
    every_hours: number;
    enabled: boolean;
    last_at: string | null;
    last_auto: boolean;
    next_at: string | null;
    due: boolean;
  };
  learning?: {
    recent: {
      id: number;
      run_id: number;
      topic: string;
      stage: string;
      target_type: string;
      verdict: string;
      categories: string[];
      category_labels: string[];
      comment: string;
      quote: string;
      weight: number;
      weight_source: string;
      created_at?: string | null;
    }[];
    by_category?: { key: string; label: string; count: number; avg_weight: number }[];
    fragments?: {
      id: number;
      agent_role: string;
      scope_type: string;
      scope_value: string;
      text: string;
      version: number;
      updated_at: string | null;
    }[];
    fragment_count?: number;
    last_commit?: { id: number; message: string; created_at: string | null } | null;
  };
};
type Article = {
  id: number;
  title: string;
  markdown: string;
  display_markdown?: string;
  summary: string;
  category: string;
  tags: string[];
  storyboard: Storyboard;
  seo_review: { reviews?: SeoReview[] };
  blocks: { id: string; heading: string }[];
  sections?: ArticleSection[];
  status: string;
};
type Version = {
  version: number;
  author: string;
  note: string;
  title: string;
  markdown?: string;
  display_markdown?: string;
  created_at: string;
};
type AgentUsage = Record<string, { cost_usd?: number | null; total_tokens?: number | null }>;
type RunDetail = RunSummary & {
  // What Bloggy would pick when the editor has not chosen a post format.
  post_format_suggested?: PostFormat;
  // Why that format is suggested, e.g. "You published 3 of your last 4 Agents posts as video posts."
  post_format_reason?: string;
  brief: Brief | null;
  article: Article | null;
  figures?: FigureItem[];
  video: Video | null;
  audio: AudioTrack | null;
  publication: Publication | null;
  metrics: Metric | null;
  proposals: Proposal[];
  instructions?: Record<
    "researcher" | "drafter" | "seo" | "narrator",
    { id: number; text: string; by_editor: boolean }[]
  >;
  versions: Version[];
  feedback?: FeedbackItem[];
  research_feedback?: FeedbackItem[];
  draft_feedback?: FeedbackItem[];
  research_verdict?: StageVerdict | null;
  draft_verdict?: StageVerdict | null;
  sources: Source[];
  references: {
    id: number;
    filename: string;
    content_type?: string;
    has_text?: boolean;
    url?: string;
  }[];
  usage: Record<string, number | null>;
  agent_usage: AgentUsage;
  verdict: string | null;
  verdict_reason: string | null;
  verdict_comment: string | null;
  error: string | null;
};
type CostReport = {
  totals: { cost_usd?: number; total_tokens?: number };
  agents: AgentUsage;
  runs: {
    id: number;
    topic: string;
    status: string;
    cost_usd: number;
    tokens: number;
    agents: AgentUsage;
  }[];
};
type PromptChange = {
  op: "added" | "revised" | "retired";
  id: number;
  agent_role: string;
  scope_type: string;
  scope_value: string;
  text: string;
  previous?: string;
};
type Commit = {
  id: number;
  message: string;
  tag: string | null;
  parent_id: number | null;
  fragments: number;
  added?: number;
  revised?: number;
  retired?: number;
  changes?: PromptChange[];
  created_at: string;
};
type Fragment = {
  id: number;
  scope_type: string;
  scope_value: string;
  agent_role: string;
  text: string;
  by_editor?: boolean;
};
// Why an instruction says what it says: every revision, its reason and the decisions behind it.
type InstructionHistory = Fragment & {
  active: boolean;
  versions: {
    version: number;
    text: string;
    by_editor: boolean;
    rationale: string;
    decisions: (FeedbackItem & {
      run_title?: string;
      source?: { title: string; url: string; domain: string };
    })[];
    created_at: string | null;
  }[];
};
// Decisions waiting to be learned from, and how the last instruction update went.
type WaitingDecision = {
  id: number;
  run_id: number;
  stage: string;
  target_type: string;
  target_id: string | null;
  verdict: string;
  categories: string[];
  comment: string;
  at: string | null;
};
type LearningStatus = {
  waiting: number;
  waiting_ids: number[];
  waiting_decisions?: WaitingDecision[];
  run_id: number | null;
  last: {
    type: "refined" | "unchanged" | "failed";
    event_id: number;
    at: string | null;
    message: string;
    error: string;
    added: number;
    revised: number;
    retired: number;
    skipped_editor: number;
    changes: { op: string; id: number; text: string }[];
  } | null;
};
// What the refiner would do with the waiting decisions, before anything is applied.
type RefinePreviewOperation = {
  op: string;
  fragment_id: number | null;
  agent_role: string;
  scope_type: string;
  scope_value: string;
  text: string;
  rationale: string;
  feedback_ids: number[];
  current_text: string;
};
type RefinePreview = {
  run_id: number;
  message: string;
  operations: RefinePreviewOperation[];
  new_decisions: number;
};
// "2 added, 1 revised" for the last update, or "" when nothing changed.
function learningChangeSummary(last: LearningStatus["last"]): string {
  if (!last || last.type !== "refined") return "";
  const parts: string[] = [];
  if (last.added) parts.push(`${last.added} added`);
  if (last.revised) parts.push(`${last.revised} revised`);
  if (last.retired) parts.push(`${last.retired} retired`);
  return parts.join(", ");
}
// What changed since the post went up, in one line, or "" when it is current.
function stalePublicationHint(publication: Publication): string {
  const parts: string[] = [];
  if (publication.stale_article) parts.push("the draft changed");
  if (publication.stale_audio) parts.push("a new narration is ready");
  if (publication.stale_video) parts.push("a new render is ready");
  if (!parts.length) return "";
  const list =
    parts.length === 1
      ? parts[0]
      : `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`;
  return `Since the last publish, ${list}. Update the post to match.`;
}
// How the last update touched one instruction: "added", "revised" or "".
function lastUpdateChange(
  last: LearningStatus["last"],
  fragmentId: number,
): "added" | "revised" | "" {
  if (!last || last.type !== "refined") return "";
  const change = last.changes.find((item) => item.id === fragmentId);
  if (!change) return "";
  if (change.op === "added") return "added";
  if (change.op === "revised") return "revised";
  return "";
}
type EventItem = {
  id: number;
  type: string;
  entity?: string | null;
  entity_id?: string | null;
  payload: Record<string, unknown>;
};
type Profile = {
  name: string;
  about: string;
  interests: string[];
  audience: string;
  website: string;
  publisher: string;
  tone: string;
};
type Tab = "write" | "research" | "activity" | "costs" | "prompts" | "desk" | "connectors";
// One job per view of a run: the brief, the draft, its voice and video, and publishing.
type RunView = "research" | "draft" | "media" | "publish";

/** Server timestamps are UTC without a zone suffix; show them in the editor's local time. */
function formatWhen(iso: string | null | undefined): string {
  if (!iso) return "";
  const zoned = /(?:[zZ]|[+-]\d\d:?\d\d)$/.test(iso) ? iso : `${iso}Z`;
  const date = new Date(zoned);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(undefined, {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function shorten(text: string, limit: number): string {
  return text.length > limit ? `${text.slice(0, limit - 1).trimEnd()}…` : text;
}

const TTS_PROVIDER_NAMES: Record<string, string> = {
  elevenlabs: "ElevenLabs",
  fish: "Fish Audio",
};

function plural(count: number, noun: string): string {
  return `${count} ${noun}${count === 1 ? "" : "s"}`;
}

const TARGET_LABEL: Record<string, string> = {
  research: "Research",
  article: "Article",
  section: "Section",
  source: "Source",
  scene: "Scene",
  visual: "Visual",
  audio: "Audio",
  figure: "Figure",
  draft: "Draft",
};

/** "Article rejected", "Section note", "Source dropped": what the editor did, in words. */
function decisionLabel(target: string, verdict: string): string {
  const subject = TARGET_LABEL[target] ?? target.charAt(0).toUpperCase() + target.slice(1);
  const action =
    verdict === "accept"
      ? "accepted"
      : verdict === "reject"
        ? "rejected"
        : verdict === "accepted"
          ? "kept"
          : verdict === "rejected"
            ? "dropped"
            : verdict === "edited"
              ? "edited by you"
              : verdict === "published"
              ? "published"
              : "note";
  return `${subject} ${action}`;
}

const ROLE_LABEL: Record<string, string> = {
  researcher: "the researcher",
  drafter: "the drafter",
  seo: "the SEO specialist",
  narrator: "the narrator",
};

/** Who a learned instruction is for and where it applies, e.g. "For the drafter, in Agents". */
function instructionAudience(role: string, scopeType: string, scopeValue?: string | null): string {
  const where =
    scopeType === "category"
      ? scopeValue
        ? `in ${scopeValue}`
        : "in one category"
      : scopeType === "tag"
        ? scopeValue
          ? `tagged ${scopeValue}`
          : "for one tag"
        : "on every topic";
  return `For ${ROLE_LABEL[role] ?? role}, ${where}`;
}

/** Which way a decision went, for its mark: kept, turned down, or just a note. */
function verdictTone(verdict: string): "kept" | "turned" | "note" {
  if (verdict === "accept" || verdict === "accepted" || verdict === "published") return "kept";
  if (verdict === "reject" || verdict === "rejected") return "turned";
  return "note";
}

/** A signal's weight as one to three pips; weights sit around 1.0, traffic can push them higher. */
function weightPips(weight: number): number {
  return weight < 0.75 ? 1 : weight < 1.5 ? 2 : 3;
}

const AGENT_ORDER = ["researcher", "drafter", "seo", "narrator"] as const;
const AGENT_TITLE: Record<string, string> = {
  researcher: "Researcher",
  drafter: "Drafter",
  seo: "SEO and AEO",
  narrator: "Narrator",
};

/** Where an instruction applies, as a short label: "Every topic", "In Agents", "Tagged rag". */
function instructionScope(scopeType: string, scopeValue?: string | null): string {
  if (scopeType === "category") return scopeValue ? `In ${scopeValue}` : "One category";
  if (scopeType === "tag") return scopeValue ? `Tagged ${scopeValue}` : "One tag";
  return "Every topic";
}

/** "14 Dec": the day only, for compact lists. */
function formatDay(iso: string | null | undefined): string {
  if (!iso) return "";
  const zoned = /(?:[zZ]|[+-]\d\d:?\d\d)$/.test(iso) ? iso : `${iso}Z`;
  const date = new Date(zoned);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

/** The Desk's Learning view: what the agents now follow, the themes behind it, and the
    decisions that weigh most, read as a page rather than a log. */
function DeskLearning({
  lesson,
  status,
  busy,
  notice,
  onUpdate,
  onOpenRun,
  onOpenPrompts,
}: {
  lesson: Digest["learning"];
  status: LearningStatus | null;
  busy: boolean;
  notice: string | null;
  onUpdate: () => void;
  onOpenRun: (runId: number, view: RunView) => void;
  onOpenPrompts: () => void;
}) {
  const fragments = lesson?.fragments ?? [];
  const signals = lesson?.recent ?? [];
  const themes = lesson?.by_category ?? [];
  const total = lesson?.fragment_count ?? fragments.length;
  const roles = [
    ...new Set<string>([...AGENT_ORDER, ...fragments.map((fragment) => fragment.agent_role)]),
  ];
  const groups = roles
    .map((role) => ({ role, items: fragments.filter((fragment) => fragment.agent_role === role) }))
    .filter((group) => group.items.length);
  const topTheme = Math.max(1, ...themes.map((theme) => theme.count));
  const waiting = status && status.run_id !== null ? status.waiting : 0;
  const failed = status?.last?.type === "failed";

  return (
    <>
      <div className="flex flex-wrap items-end justify-between gap-x-10 gap-y-4 border-b border-[var(--rule)] pb-6">
        <div className="min-w-0">
          <p className="serif max-w-[46ch] text-2xl leading-snug tracking-tight text-[var(--ink)]">
            {total ? (
              <>
                The agents follow <span className="tabular-nums">{total}</span>{" "}
                {total === 1 ? "instruction" : "instructions"} learned from your decisions.
              </>
            ) : (
              "The agents have not learned anything yet."
            )}
          </p>
          <p
            className={`mt-2 text-sm ${failed && !busy ? "text-[var(--red)]" : "text-[var(--muted)]"}`}
          >
            {busy
              ? "Reading your recent decisions…"
              : failed
                ? `The last update failed${status?.last?.error ? `: ${status.last.error}` : "."}`
                : waiting
                  ? `${plural(waiting, "decision")} waiting. The agents will not use ${
                      waiting === 1 ? "it" : "them"
                    } until the instructions are updated.`
                  : status?.last?.at
                    ? `Up to date with your decisions. Last update ${formatWhen(status.last.at)}.`
                    : lesson?.last_commit?.created_at
                      ? `Last change ${formatWhen(lesson.last_commit.created_at)}.`
                      : ""}
          </p>
          {notice ? (
            <p role="status" className="mt-1 text-sm text-[var(--live)]">
              {notice}
            </p>
          ) : null}
        </div>
        <div className="flex items-center gap-4">
          {(waiting || failed) && status?.run_id != null ? (
            <button
              type="button"
              onClick={onUpdate}
              disabled={busy}
              className="rounded-full btn-primary px-4 py-1.5 text-sm disabled:opacity-40"
            >
              {busy ? "Updating…" : failed ? "Try the update again" : "Update instructions now"}
            </button>
          ) : null}
          <button
            type="button"
            onClick={onOpenPrompts}
            className="text-sm text-[var(--blue)] underline underline-offset-4 hover:text-[var(--ink)]"
          >
            History and diffs
          </button>
        </div>
      </div>

      {!fragments.length && !signals.length ? (
        <div className="mt-8 rounded-2xl bg-[var(--field)] px-6 py-12 text-center">
          <p className="serif text-2xl text-[var(--ink)]">Nothing learned yet</p>
          <p className="mx-auto mt-2 max-w-[48ch] text-[15px] leading-6 text-[var(--body)]">
            Accept, reject or annotate a brief or draft. Each decision becomes a lesson the
            agents carry into the next topic.
          </p>
        </div>
      ) : (
        <div className="mt-8 grid gap-x-14 gap-y-12 lg:grid-cols-[minmax(0,1fr)_340px]">
          <div className="min-w-0">
            <h2 className="text-sm text-[var(--muted)]">What the agents now do</h2>
            {groups.length ? (
              groups.map((group) => (
                <section key={group.role} className="mt-6">
                  <h3 className="flex items-baseline gap-2 text-xs font-semibold uppercase tracking-[0.08em] text-[var(--ink)]">
                    {AGENT_TITLE[group.role] ?? group.role}
                    <span className="font-normal tabular-nums text-[var(--muted)]">
                      {group.items.length}
                    </span>
                  </h3>
                  <ol className="mt-3 space-y-5">
                    {group.items.map((fragment) => {
                      const change = lastUpdateChange(status?.last ?? null, fragment.id);
                      const revisions = fragment.version - 1;
                      return (
                        <li
                          key={fragment.id}
                          className={`border-l-2 pl-4 ${
                            change ? "border-[var(--live)]" : "border-[var(--rule)]"
                          }`}
                        >
                          <p className="serif text-[17px] leading-7 text-[var(--ink)]">
                            {fragment.text}
                          </p>
                          <p className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-[var(--muted)]">
                            <span className="rounded-full bg-[var(--band)] px-2 py-0.5 text-[var(--body)]">
                              {instructionScope(fragment.scope_type, fragment.scope_value)}
                            </span>
                            <span>
                              {revisions > 0
                                ? `Revised ${revisions === 1 ? "once" : `${revisions} times`}`
                                : "First version"}
                            </span>
                            {fragment.updated_at ? (
                              <span>{formatDay(fragment.updated_at)}</span>
                            ) : null}
                            {change ? (
                              <span className="text-[var(--live)]">
                                {change === "added"
                                  ? "New in the last update"
                                  : "Revised in the last update"}
                              </span>
                            ) : null}
                          </p>
                        </li>
                      );
                    })}
                  </ol>
                </section>
              ))
            ) : (
              <p className="mt-3 text-[15px] text-[var(--body)]">
                No instructions yet. Update the instructions to turn your decisions into
                lessons.
              </p>
            )}
            {total > fragments.length ? (
              <button
                type="button"
                onClick={onOpenPrompts}
                className="mt-6 text-sm text-[var(--blue)] underline underline-offset-4 hover:text-[var(--ink)]"
              >
                See all {total} on Prompts
              </button>
            ) : null}
          </div>

          <aside className="min-w-0 space-y-12">
            {themes.length ? (
              <div>
                <h2 className="text-sm text-[var(--muted)]">What you keep pointing at</h2>
                <ul className="mt-4 space-y-3.5">
                  {themes.map((theme) => (
                    <li
                      key={theme.key}
                      title={`${plural(theme.count, "decision")}, average weight ${theme.avg_weight.toFixed(2)}`}
                    >
                      <div className="flex items-baseline justify-between gap-3 text-sm">
                        <span className="truncate text-[var(--ink)]">{theme.label}</span>
                        <span className="tabular-nums text-[var(--muted)]">{theme.count}</span>
                      </div>
                      <div className="mt-1.5 h-1 rounded-full bg-[var(--band)]">
                        <div
                          className="h-1 rounded-full bg-[var(--muted)]"
                          style={{ width: `${Math.max(4, (theme.count / topTheme) * 100)}%` }}
                        />
                      </div>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            <div>
              <h2 className="text-sm text-[var(--muted)]">Decisions carrying the most weight</h2>
              {signals.length ? (
                <ul className="-mx-3 mt-3 space-y-1">
                  {signals.map((signal) => {
                    const tone = verdictTone(signal.verdict);
                    const pips = weightPips(signal.weight);
                    return (
                      <li key={signal.id}>
                        <button
                          type="button"
                          onClick={() =>
                            onOpenRun(
                              signal.run_id,
                              signal.stage === "research" ? "research" : "draft",
                            )
                          }
                          title="Open the run this decision was made on"
                          className="block w-full rounded-2xl px-3 py-3 text-left hover:bg-[var(--field)]"
                        >
                          <span className="flex items-center gap-2 text-xs">
                            <span
                              aria-hidden="true"
                              className={`inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-[9px] font-bold leading-none ${
                                tone === "kept"
                                  ? "bg-[var(--live)] text-[var(--on-accent)]"
                                  : tone === "turned"
                                    ? "bg-[var(--red)] text-[var(--on-accent)]"
                                    : "border border-[var(--muted)]"
                              }`}
                            >
                              {tone === "kept" ? "✓" : tone === "turned" ? "✕" : ""}
                            </span>
                            <span className="font-medium text-[var(--ink)]">
                              {decisionLabel(signal.target_type, signal.verdict)}
                            </span>
                            <span className="ml-auto flex items-center gap-2.5 text-[var(--muted)]">
                              {signal.created_at ? (
                                <span>{formatDay(signal.created_at)}</span>
                              ) : null}
                              <span
                                className="pips"
                                role="img"
                                aria-label={`Weight ${signal.weight.toFixed(2)}`}
                                title={`Weight ${signal.weight.toFixed(2)}, from ${signal.weight_source}`}
                              >
                                {[0, 1, 2].map((index) => (
                                  <i key={index} className={index < pips ? "on" : ""} />
                                ))}
                              </span>
                            </span>
                          </span>
                          {signal.quote ? (
                            <span className="serif mt-2 block border-l-2 border-[var(--rule)] pl-3 text-[15px] italic leading-6 text-[var(--body)]">
                              “{shorten(signal.quote, 160)}”
                            </span>
                          ) : null}
                          {signal.comment ? (
                            <span className="mt-1.5 block text-sm leading-6 text-[var(--body)]">
                              {signal.comment}
                            </span>
                          ) : null}
                          <span className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs text-[var(--muted)]">
                            <span className="min-w-0 max-w-full truncate">
                              #{signal.run_id} {signal.topic}
                            </span>
                            {signal.category_labels.map((label) => (
                              <span
                                key={label}
                                className="rounded-full border border-[var(--rule)] px-2 py-px text-[11px]"
                              >
                                {label}
                              </span>
                            ))}
                          </span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <p className="mt-3 text-[15px] text-[var(--body)]">No decisions recorded yet.</p>
              )}
            </div>
          </aside>
        </div>
      )}
    </>
  );
}

const POST_FORMAT_OPTIONS: { key: PostFormat; title: string; blurb: string }[] = [
  { key: "video", title: "Video", blurb: "The video on top, speaking with its own voice-over." },
  { key: "audio", title: "Audio", blurb: "The narration player on top of the article." },
  { key: "text", title: "Text", blurb: "The article alone. The narration stays a download." },
];

type PostFormatState = {
  // Whether this format can go out as it stands.
  ready: boolean;
  // One line on what is there, in the editor's words.
  status: string;
  // Something is wrong with what would go out (a silent or outdated render).
  warn?: boolean;
  // The step that makes this format ready, if any.
  action?: { label: string; onClick: () => void };
};

/** Video, audio or text: one choice for how a post goes out, with what each one needs. */
function PostFormatPicker({
  value,
  chosen,
  busy,
  states,
  onChange,
  compact = false,
  reason,
}: {
  value: PostFormat;
  chosen: boolean;
  busy: boolean;
  states: Record<PostFormat, PostFormatState>;
  onChange: (next: PostFormat) => void;
  compact?: boolean;
  // Why the unchosen format is suggested.
  reason?: string;
}) {
  const keys = POST_FORMAT_OPTIONS.map((option) => option.key);
  return (
    <div>
      <div
        role="radiogroup"
        aria-label="Post format"
        className="grid gap-2 sm:grid-cols-3"
        onKeyDown={(event) => {
          const step =
            event.key === "ArrowRight" || event.key === "ArrowDown"
              ? 1
              : event.key === "ArrowLeft" || event.key === "ArrowUp"
                ? -1
                : 0;
          if (!step) return;
          event.preventDefault();
          const next = keys[(keys.indexOf(value) + step + keys.length) % keys.length];
          onChange(next);
          const group = event.currentTarget;
          window.setTimeout(() => {
            group.querySelector<HTMLButtonElement>(`[data-format="${next}"]`)?.focus();
          }, 0);
        }}
      >
        {POST_FORMAT_OPTIONS.map((option) => {
          const selected = value === option.key;
          const state = states[option.key];
          return (
            <div
              key={option.key}
              className={`flex flex-col rounded-2xl border transition-[border-color] ${
                selected
                  ? "border-[var(--ink)] bg-[var(--field)]"
                  : "border-[var(--rule)] hover:border-[var(--muted)]"
              }`}
            >
              <button
                type="button"
                role="radio"
                aria-checked={selected}
                tabIndex={selected ? 0 : -1}
                data-format={option.key}
                disabled={busy}
                onClick={() => onChange(option.key)}
                className="flex flex-1 flex-col justify-start rounded-2xl px-4 pt-3 pb-2 text-left disabled:cursor-wait"
              >
                <span className="flex items-center gap-2 text-sm font-medium text-[var(--ink)]">
                  <span
                    aria-hidden="true"
                    className={`inline-block h-3.5 w-3.5 shrink-0 rounded-full border ${
                      selected
                        ? "border-[var(--ink)] bg-[var(--ink)] shadow-[inset_0_0_0_3px_var(--field)]"
                        : "border-[var(--muted)]"
                    }`}
                  />
                  {option.title}
                </span>
                {compact ? null : (
                  <span className="mt-1 block text-xs leading-5 text-[var(--muted)]">
                    {option.blurb}
                  </span>
                )}
                <span
                  className={`mt-1.5 block text-xs leading-5 ${
                    state.warn
                      ? "text-[var(--red)]"
                      : state.ready
                        ? "text-[var(--live)]"
                        : "text-[var(--body)]"
                  }`}
                >
                  {state.status}
                </span>
              </button>
              {state.action ? (
                <button
                  type="button"
                  onClick={state.action.onClick}
                  className="mx-4 mb-3 self-start text-xs text-[var(--blue)] underline underline-offset-2 hover:text-[var(--ink)]"
                >
                  {state.action.label}
                </button>
              ) : (
                <span className="mb-1" />
              )}
            </div>
          );
        })}
      </div>
      <p className="mt-2 text-xs text-[var(--muted)]">
        {chosen
          ? "Your choice for this post. Publishing, the CLI and agents all follow it."
          : `Suggested: ${reason || "from what is ready."} Pick one to keep it.`}
      </p>
    </div>
  );
}

type ThemeChoice = "system" | "light" | "dark";
const THEME_NEXT: Record<ThemeChoice, ThemeChoice> = {
  system: "light",
  light: "dark",
  dark: "system",
};

function readTheme(): ThemeChoice {
  try {
    const saved = localStorage.getItem("bloggy-theme");
    return saved === "light" || saved === "dark" ? saved : "system";
  } catch {
    return "system";
  }
}

/** Cycles System, Light and Dark. System follows the OS; the others pin the palette. */
function ThemeToggle() {
  const [theme, setTheme] = useState<ThemeChoice>(readTheme);
  useEffect(() => {
    const root = document.documentElement;
    if (theme === "system") delete root.dataset.theme;
    else root.dataset.theme = theme;
    try {
      if (theme === "system") localStorage.removeItem("bloggy-theme");
      else localStorage.setItem("bloggy-theme", theme);
    } catch {
      // Private windows can refuse storage; the choice still holds for this visit.
    }
  }, [theme]);
  const label = theme === "system" ? "System" : theme === "light" ? "Light" : "Dark";
  return (
    <button
      type="button"
      onClick={() => setTheme(THEME_NEXT[theme])}
      title={`Theme: ${label}. Click for ${THEME_NEXT[theme]}.`}
      aria-label={`Theme: ${label}. Switch to ${THEME_NEXT[theme]}.`}
      className="inline-flex items-center gap-1.5 rounded-full border border-[var(--rule)] px-2.5 py-1 text-xs text-[var(--muted)] hover:border-[var(--ink)] hover:text-[var(--ink)]"
    >
      <svg width="13" height="13" viewBox="0 0 16 16" aria-hidden="true" fill="none">
        {theme === "light" ? (
          <>
            <circle cx="8" cy="8" r="3" fill="currentColor" />
            <path
              d="M8 1v2M8 13v2M1 8h2M13 8h2M3 3l1.4 1.4M11.6 11.6 13 13M3 13l1.4-1.4M11.6 4.4 13 3"
              stroke="currentColor"
              strokeWidth="1.4"
              strokeLinecap="round"
            />
          </>
        ) : theme === "dark" ? (
          <path d="M13.5 10A6 6 0 0 1 6 2.5a6 6 0 1 0 7.5 7.5Z" fill="currentColor" />
        ) : (
          <>
            <circle cx="8" cy="8" r="6" stroke="currentColor" strokeWidth="1.4" />
            <path d="M8 2a6 6 0 0 1 0 12Z" fill="currentColor" />
          </>
        )}
      </svg>
      {label}
    </button>
  );
}

const TABS: Tab[] = [
  "write",
  "research",
  "activity",
  "costs",
  "prompts",
  "desk",
  "connectors",
];

function readRoute(): { tab: Tab; run: number | null } {
  const raw = window.location.hash.replace(/^#\/?/, "");
  const [name, id] = raw.split("/");
  const tab = (TABS as string[]).includes(name) ? (name as Tab) : "write";
  const parsed = tab === "research" && id ? Number(id) : Number.NaN;
  return { tab, run: Number.isFinite(parsed) ? parsed : null };
}

function extractDetailMessage(payload: unknown): string | null {
  if (!payload) return null;
  if (typeof payload === "string") return payload.trim() || null;
  if (Array.isArray(payload)) {
    const parts = payload
      .map((item) => {
        if (typeof item === "string") return item.trim();
        if (item && typeof item === "object") {
          const rec = item as Record<string, unknown>;
          const loc = Array.isArray(rec.loc)
            ? rec.loc.filter((seg) => seg !== "body").join(".")
            : "";
          const msg = typeof rec.msg === "string" ? rec.msg : extractDetailMessage(rec);
          if (msg) return loc ? `${loc}: ${msg}` : msg;
        }
        return "";
      })
      .filter(Boolean);
    return parts.length ? parts.join("; ") : null;
  }
  if (typeof payload === "object") {
    const rec = payload as Record<string, unknown>;
    for (const key of ["detail", "message", "error", "msg"]) {
      if (rec[key] !== undefined && rec[key] !== null) {
        const nested = extractDetailMessage(rec[key]);
        if (nested) return nested;
      }
    }
  }
  return null;
}

function cleanErrorText(input: unknown): string {
  const raw = (input instanceof Error ? input.message : String(input ?? "")).trim();
  if (!raw) return "Something went wrong. Please try again.";

  // Strip raw JS Error prefixes like "Error: " or "SyntaxError: ".
  const text = raw.replace(/^(?:(?:Type|Syntax|Reference)?Error):\s*/i, "").trim();

  // Friendly message for HTML returned instead of JSON (e.g. stale daemon or proxy page).
  if (
    /unexpected token\s*['"]?<['"]?/i.test(text) ||
    /<!doctype\s+html/i.test(text) ||
    /<html[\s>]/i.test(text)
  ) {
    return (
      "The Bloggy server returned an HTML page instead of JSON. " +
      "Restart the Bloggy daemon (`bloggy stop && bloggy start`) so the latest API endpoints are loaded."
    );
  }

  // Friendly network/connection failure message.
  if (/^(failed to fetch|load failed|networkerror)/i.test(text)) {
    return "Could not reach the Bloggy daemon. Make sure it is running and try again.";
  }

  // Parse whole-string JSON error payloads.
  if (
    (text.startsWith("{") && text.endsWith("}")) ||
    (text.startsWith("[") && text.endsWith("]"))
  ) {
    try {
      const parsed = JSON.parse(text);
      const extracted = extractDetailMessage(parsed);
      if (extracted) return extracted;
    } catch {
      /* fall through */
    }
  }

  // Parse provider prefix + embedded JSON, e.g. "ElevenLabs 401: {\"detail\":{\"message\":\"...\"}}".
  const prefixedJson = text.match(/^([A-Za-z][A-Za-z0-9 _.-]{1,40})\s+(\d{3}):\s*(\{[\s\S]*\})$/);
  if (prefixedJson) {
    try {
      const parsed = JSON.parse(prefixedJson[3]);
      const extracted = extractDetailMessage(parsed);
      if (extracted) return `${prefixedJson[1]} (${prefixedJson[2]}): ${extracted}`;
    } catch {
      /* fall through */
    }
  }

  // Parse Python-dict style provider messages.
  const message = text.match(/['"]message['"]:\s*['"]([^'"]+)['"]/);
  if (message) {
    const status = text.match(/status_code:\s*(\d{3})/);
    return status
      ? `Provider rejected the request (${status[1]}): ${message[1]}`
      : message[1];
  }

  // Collapse excessive whitespace and clamp runaway payloads.
  const compact = text.replace(/\s+/g, " ").trim();
  return compact.length > 420 ? `${compact.slice(0, 417)}...` : compact;
}

// Narration downloads come tagged, so they drop straight into a podcast host or player.
const AUDIO_DOWNLOAD_HINT =
  "MP3 tagged with the article’s title, author, summary, link and cover art, ready for a podcast host or player";

function figureUrl(runId: number, figure: FigureItem, download = false): string {
  return `/api/v1/runs/${runId}/figures/${figure.key}/file?v=${figure.version}${download ? "&download=1" : ""}`;
}

function figureMaker(figure: FigureItem): string {
  return figure.engine === "manim" ? "Manim" : figure.model || "the image model";
}

// Article markdown with figure:<key> images shown as the figure, or as its current state.
function ArticleMarkdown({
  markdown,
  runId,
  figures,
  onRemake,
}: {
  markdown: string;
  runId: number;
  figures: FigureItem[];
  onRemake: (key: string) => void;
}) {
  return (
    <ReactMarkdown
      urlTransform={(url) => (url.startsWith("figure:") ? url : defaultUrlTransform(url))}
      components={{
        img: ({ src, alt }) => {
          const source = typeof src === "string" ? src : "";
          if (!source.startsWith("figure:")) return <img src={source} alt={alt ?? ""} />;
          const key = source.slice("figure:".length);
          const figure = figures.find((item) => item.key === key);
          if (figure?.status === "ready" && figure.has_file) {
            return (
              <span className="my-6 block">
                <img
                  src={figureUrl(runId, figure)}
                  alt={figure.alt || alt || ""}
                  className="block w-full rounded-xl border border-[var(--rule)]"
                />
                {figure.caption ? (
                  <span className="mt-2 block text-sm leading-6 text-[var(--muted)]">
                    {figure.caption}
                  </span>
                ) : null}
              </span>
            );
          }
          return (
            <span
              role="img"
              aria-label={`Figure ${key}: ${alt ?? ""}`}
              className="my-6 flex aspect-video w-full flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-[var(--rule)] bg-[var(--field)] px-6 text-center text-sm leading-6 text-[var(--muted)]"
            >
              <span className="text-[var(--body)]">{alt}</span>
              {!figure ? (
                <span>No figure was requested for {key}.</span>
              ) : figure.status === "failed" ? (
                <>
                  <span className="text-[var(--red)]">
                    {figureMaker(figure)} could not make this figure
                    {figure.error ? `: ${figure.error}` : "."}
                  </span>
                  <button
                    type="button"
                    onClick={() => onRemake(key)}
                    className="text-xs text-[var(--blue)] underline underline-offset-4"
                  >
                    Try again
                  </button>
                </>
              ) : figure.status === "generating" ? (
                <span>Making this figure with {figureMaker(figure)}…</span>
              ) : (
                <>
                  <span>Waiting to be made with {figureMaker(figure)}.</span>
                  <button
                    type="button"
                    onClick={() => onRemake(key)}
                    className="text-xs text-[var(--blue)] underline underline-offset-4"
                  >
                    Make it now
                  </button>
                </>
              )}
            </span>
          );
        },
      }}
    >
      {markdown}
    </ReactMarkdown>
  );
}

function InlineError({
  message,
  className = "mt-2",
}: {
  message: unknown;
  className?: string;
}) {
  const formatted = cleanErrorText(message);
  return (
    <div
      role="alert"
      className={`${className} rounded-xl border border-[var(--red)]/25 bg-[var(--red)]/8 px-3.5 py-2 text-xs leading-5 text-[var(--red)] break-words`}
    >
      {formatted}
    </div>
  );
}

function money(value: number | null | undefined): string {
  return `$${(value ?? 0).toFixed(4)}`;
}

function SectionNote({
  runId,
  block,
  onSent,
  targetType = "section",
  categories = [],
}: {
  runId: number;
  block: { id: string; heading: string };
  onSent: () => void;
  targetType?: string;
  categories?: FeedbackCategoryOption[];
}) {
  const [note, setNote] = useState("");
  const [chosen, setChosen] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  async function send() {
    if ((!note.trim() && !chosen.length) || busy) return;
    setBusy(true);
    try {
      await api("/api/v1/feedback", {
        method: "POST",
        body: JSON.stringify({
          run_id: runId,
          target_type: targetType,
          target_id: block.id,
          verdict: "note",
          comment: note,
          categories: chosen,
        }),
      });
      setNote("");
      setChosen([]);
      onSent();
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="flex flex-col gap-2 rounded-2xl border border-[var(--rule)] bg-[var(--field)] px-3 py-2">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
        <span className="min-w-0 flex-1 truncate text-sm text-[var(--body)]">{block.heading}</span>
        <input
          value={note}
          onChange={(event) => setNote(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") send();
          }}
          placeholder={
            targetType === "scene"
              ? "Note on this scene"
              : targetType === "figure"
                ? "What should this figure do better?"
                : targetType === "audio"
                  ? "Note on the narration"
                  : "Note on this section"
          }
          aria-label={`Note on ${block.heading}`}
          className="min-w-0 flex-1 rounded-full border border-[var(--rule)] bg-[var(--paper)] px-3 py-1.5 text-sm placeholder:text-[var(--muted)]"
        />
        <button
          onClick={send}
          disabled={busy || (!note.trim() && !chosen.length)}
          className="rounded-full border border-[var(--rule)] px-3 py-1.5 text-sm text-[var(--body)] disabled:opacity-40"
        >
          Send
        </button>
      </div>
      {/* The pre-set buttons appear once the editor starts writing, keeping scenes compact. */}
      {(note.trim() || chosen.length > 0) && categories.length ? (
        <CategoryPicker
          options={categories}
          selected={chosen}
          onToggle={(key) =>
            setChosen((current) =>
              current.includes(key) ? current.filter((item) => item !== key) : [...current, key],
            )
          }
        />
      ) : null}
    </li>
  );
}

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    });
  } catch (exc) {
    throw new Error(cleanErrorText(exc));
  }
  const contentType = (response.headers.get("content-type") || "").toLowerCase();
  const rawText = await response.text();
  const trimmed = rawText.trim();
  const looksHtml =
    contentType.includes("text/html") ||
    /^<!doctype\s+html/i.test(trimmed) ||
    /^<html[\s>]/i.test(trimmed);

  let parsed: unknown = null;
  if (trimmed && !looksHtml) {
    try {
      parsed = JSON.parse(trimmed);
    } catch {
      parsed = null;
    }
  }

  if (!response.ok) {
    const detail =
      extractDetailMessage(parsed) ||
      (!looksHtml && trimmed ? trimmed : "") ||
      response.statusText ||
      `Request failed (${response.status})`;
    throw new Error(cleanErrorText(detail));
  }

  if (looksHtml) {
    throw new Error(
      `The Bloggy server returned an HTML page instead of JSON for ${path}. ` +
        "Restart the Bloggy daemon (`bloggy stop && bloggy start`) so the latest API endpoints are loaded.",
    );
  }
  if (!trimmed) {
    return {} as T;
  }
  if (parsed === null) {
    throw new Error(`Unexpected response from server for ${path}.`);
  }
  return parsed as T;
}

const STATUS_LABEL: Record<string, string> = {
  queued: "Queued",
  researching: "Researching",
  research_ready: "Ready for review",
  research_accepted: "Research accepted",
  research_rejected: "Research rejected",
  drafting: "Drafting",
  seo_review: "SEO review",
  article_ready: "Draft ready",
  article_accepted: "Article accepted",
  article_rejected: "Article rejected",
  failed: "Failed",
};

const SCOPE_INFO: Record<string, { label: string; title: string }> = {
  global: {
    label: "global lesson",
    title: "Applies across all topics and categories.",
  },
  category: {
    label: "category lesson",
    title: "Applies mainly within this article's category.",
  },
  tag: {
    label: "tag lesson",
    title: "Applies mainly to this topic or tag.",
  },
  run_only: {
    label: "this run only",
    title:
      "Stays specific to this run; the refiner will not turn it into a learned instruction.",
  },
};

function scopeLabel(scope?: string): string {
  const key = scope || "global";
  return SCOPE_INFO[key]?.label ?? key;
}

function FeedbackHistory({
  items,
  emptyLabel,
  onSelectRun,
}: {
  items: FeedbackItem[];
  emptyLabel: string;
  onSelectRun: (runId: number) => void;
}) {
  if (!items.length) {
    return <p className="mt-3 text-xs text-[var(--muted)]">{emptyLabel}</p>;
  }
  return (
    <ul className="mt-4 space-y-2">
      {items.map((item) => {
        const basis = item.weight_model
          ? `${item.weight_source}: ${item.weight_model}`
          : item.weight_source;
        const rationale = item.weight_meta?.rationale || "";
        const scope = item.weight_meta?.scope || "global";
        const scopeInfo = SCOPE_INFO[scope] ?? { label: scope, title: "" };
        return (
          <li
            key={item.id}
            className="rounded-2xl border border-[var(--rule)] bg-[var(--field)] px-3.5 py-2.5 text-sm"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className="rounded-full bg-[var(--band)] px-2 py-0.5 text-[var(--ink)]">
                  {decisionLabel(item.target_type, item.verdict)}
                </span>
                {item.section_heading ? (
                  <span className="rounded-full border border-[var(--rule)] bg-[var(--paper)] px-2 py-0.5 text-[var(--body)]">
                    {item.section_heading}
                  </span>
                ) : null}
                {item.is_combined ? (
                  <span className="flex flex-wrap items-center gap-1 text-[var(--blue)]">
                    Combined:
                    {item.run_ids.map((rid) => (
                      <button
                        key={rid}
                        type="button"
                        onClick={() => onSelectRun(rid)}
                        className="underline underline-offset-2 hover:text-[var(--ink)]"
                      >
                        #{rid}
                      </button>
                    ))}
                  </span>
                ) : null}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <span
                  title={scopeInfo.title}
                  className={
                    scope === "run_only"
                      ? "rounded-full border border-[var(--rule)] bg-[var(--paper)] px-2 py-0.5 text-[11px] text-[var(--muted)]"
                      : "rounded-full bg-[var(--band)] px-2 py-0.5 text-[11px] text-[var(--ink)]"
                  }
                >
                  {scopeInfo.label}
                </span>
                <span
                  title={[`Weighed by ${basis}.`, rationale].filter(Boolean).join(" ")}
                  className="text-[11px] tabular-nums text-[var(--muted)]"
                >
                  weight {Number(item.weight ?? 1).toFixed(2)}
                </span>
              </div>
            </div>
            {(item.category_labels ?? []).length ? (
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {(item.category_labels ?? []).map((label) => (
                  <span
                    key={label}
                    className="rounded-full bg-[var(--paper)] border border-[var(--rule)] px-2 py-0.5 text-[11px] text-[var(--ink)]"
                  >
                    {label}
                  </span>
                ))}
              </div>
            ) : null}
            {item.quote ? (
              <blockquote className="mt-2 border-l-2 border-[var(--blue)] pl-3 text-xs italic leading-5 text-[var(--body)]">
                “{item.quote}”
              </blockquote>
            ) : null}
            {item.reasons.length ? (
              <p className="mt-1.5 text-xs text-[var(--body)]">
                Reasons: {item.reasons.join("; ")}
              </p>
            ) : null}
            {item.comment ? (
              <p className="mt-1 text-sm leading-6 text-[var(--ink)]">{item.comment}</p>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}

const DEFAULT_FEEDBACK_CATEGORIES: FeedbackCategoryOption[] = [
  {
    key: "tone_style",
    label: "Tone and style",
    description: "Voice, formality, pacing, readability, or AI-sounding phrasing.",
    stages: ["draft"],
  },
  {
    key: "incorrect_info",
    label: "Incorrect or inaccurate info",
    description: "Factual mistake, wrong statistic, misquoted claim, or hallucination.",
    stages: ["research", "draft"],
  },
  {
    key: "vagueness",
    label: "Too vague or hand-wavy",
    description: "Lacks concrete numbers, specifics, examples, or direct answers.",
    stages: ["research", "draft"],
  },
  {
    key: "missed_request",
    label: "Doesn't capture user's request",
    description: "Missed the core question, angle, audience, or scope requested.",
    stages: ["research", "draft"],
  },
  {
    key: "source_unreliable",
    label: "Source inaccurate or unreliable",
    description: "Weak, biased, vendor-heavy, non-primary, or factually unreliable source.",
    stages: ["research", "draft"],
  },
  {
    key: "source_outdated",
    label: "Sources are outdated",
    description: "Relies on stale material when newer data or releases exist.",
    stages: ["research", "draft"],
  },
  {
    key: "missing_evidence",
    label: "Missing evidence or citations",
    description: "Unsupported claims, missing primary sources, or missing benchmarks.",
    stages: ["research", "draft"],
  },
  {
    key: "wrong_angle",
    label: "Angle or thesis is off",
    description: "Wrong framing, too survey-like, or weak central thesis.",
    stages: ["research", "draft"],
  },
  {
    key: "structure_flow",
    label: "Structure or flow",
    description: "Disorganized sections, slow lede, weak transitions, or poor pacing.",
    stages: ["draft"],
  },
  {
    key: "too_verbose",
    label: "Too long or repetitive",
    description: "Wordy, padded, filler sentences, or repeated arguments.",
    stages: ["draft"],
  },
  {
    key: "missing_depth",
    label: "Needs more depth or examples",
    description: "Surface-level coverage; needs technical depth, tradeoffs, or examples.",
    stages: ["research", "draft"],
  },
  {
    key: "seo_clarity",
    label: "Headings, SEO or clarity",
    description: "Unclear headings, poor scannability, or weak search/AEO clarity.",
    stages: ["draft"],
  },
];

function CategoryPicker({
  options,
  selected,
  onToggle,
}: {
  options: FeedbackCategoryOption[];
  selected: string[];
  onToggle: (key: string) => void;
}) {
  return (
    <div className="mt-3 flex flex-wrap gap-1.5">
      {options.map((cat) => {
        const active = selected.includes(cat.key);
        return (
          <button
            key={cat.key}
            type="button"
            title={cat.description}
            onClick={() => onToggle(cat.key)}
            className={`rounded-full border px-3 py-1 text-xs transition-colors ${
              active
                ? "border-[var(--ink)] bg-[var(--ink)] text-[var(--paper)]"
                : "border-[var(--rule)] bg-[var(--paper)] text-[var(--body)] hover:border-[var(--ink)]"
            }`}
          >
            {cat.label}
          </button>
        );
      })}
    </div>
  );
}

function BriefScopeForm({
  category,
  tags,
  busy,
  onChange,
  onSave,
}: {
  category: string;
  tags: string;
  busy: boolean;
  onChange: (next: { category: string; tags: string }) => void;
  onSave: () => void;
}) {
  return (
    <div className="mt-2 flex flex-wrap items-end gap-2">
      <label className="flex flex-col gap-1 text-xs text-[var(--muted)]">
        Category
        <input
          value={category}
          onChange={(event) => onChange({ category: event.target.value, tags })}
          placeholder="e.g. Agents"
          className="w-48 rounded-xl border border-[var(--rule)] bg-[var(--field)] px-3 py-1.5 text-sm text-[var(--ink)]"
        />
      </label>
      <label className="flex flex-1 flex-col gap-1 text-xs text-[var(--muted)]">
        Tags (comma separated)
        <input
          value={tags}
          onChange={(event) => onChange({ category, tags: event.target.value })}
          placeholder="prompt caching, cost"
          className="w-full rounded-xl border border-[var(--rule)] bg-[var(--field)] px-3 py-1.5 text-sm text-[var(--ink)]"
        />
      </label>
      <button
        onClick={onSave}
        disabled={busy}
        className="btn-primary rounded-full px-3 py-1.5 text-xs disabled:opacity-40"
      >
        Save scopes
      </button>
    </div>
  );
}

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(() => readRoute().run);
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [events, setEvents] = useState<EventItem[]>([]);
  const [live, setLive] = useState(false);
  const [tab, setTab] = useState<Tab>(() => readRoute().tab);
  const [feedbackCategories, setFeedbackCategories] = useState<FeedbackCategoryOption[]>(
    DEFAULT_FEEDBACK_CATEGORIES,
  );
  const [researchCategories, setResearchCategories] = useState<string[]>([]);
  const [researchReasons, setResearchReasons] = useState<string[]>([]);
  const [researchComment, setResearchComment] = useState("");
  const [draftCategories, setDraftCategories] = useState<string[]>([]);
  const [draftReasons, setDraftReasons] = useState<string[]>([]);
  const [draftComment, setDraftComment] = useState("");
  const [selectedSectionId, setSelectedSectionId] = useState<string>("");
  const [sectionCategories, setSectionCategories] = useState<string[]>([]);
  const [sectionQuote, setSectionQuote] = useState("");
  const [sectionComment, setSectionComment] = useState("");
  const [pendingSelection, setPendingSelection] = useState<{
    text: string;
    sectionId?: string;
  } | null>(null);
  const [combineMode, setCombineMode] = useState(false);
  const [combinedRunIds, setCombinedRunIds] = useState<number[]>([]);
  // Snapshots taken at selection time: the runs list is filtered, but a combined
  // selection must keep acting on (and showing) runs hidden by the current filter.
  const [combinedRunSnapshots, setCombinedRunSnapshots] = useState<Record<number, RunSummary>>(
    {},
  );
  const [combinedCategories, setCombinedCategories] = useState<string[]>([]);
  const [combinedReasons, setCombinedReasons] = useState<string[]>([]);
  const [combinedComment, setCombinedComment] = useState("");
  const [combinedNotice, setCombinedNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [costsReport, setCostsReport] = useState<CostReport | null>(null);
  const [commits, setCommits] = useState<Commit[]>([]);
  const [fragments, setFragments] = useState<Fragment[]>([]);
  // Editing the learned instructions by hand: one draft at a time.
  const [instructionDraft, setInstructionDraft] = useState({ role: "drafter", text: "" });
  const [editingInstruction, setEditingInstruction] = useState<{
    id: number;
    text: string;
  } | null>(null);
  const [retiringInstruction, setRetiringInstruction] = useState<number | null>(null);
  const [instructionBusy, setInstructionBusy] = useState(false);
  const [learning, setLearning] = useState<LearningStatus | null>(null);
  const [learningBusy, setLearningBusy] = useState(false);
  const [learningNotice, setLearningNotice] = useState<string | null>(null);
  const [refinePreview, setRefinePreview] = useState<RefinePreview | null>(null);
  const [refinePreviewBusy, setRefinePreviewBusy] = useState(false);
  const [instructionWhy, setInstructionWhy] = useState<{
    id: number;
    data: InstructionHistory | null;
  } | null>(null);
  const [expandedCommit, setExpandedCommit] = useState<number | null>(null);
  const [versionIndex, setVersionIndex] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [profileDismissed, setProfileDismissed] = useState(false);
  const [profileBusy, setProfileBusy] = useState(false);
  const [profileForm, setProfileForm] = useState({
    name: "",
    about: "",
    audience: "",
    website: "",
    publisher: "none",
    tone: "",
  });
  const [audioScript, setAudioScript] = useState("");
  const [audioVoice, setAudioVoice] = useState("");
  const [savedDefaultVoice, setSavedDefaultVoice] = useState("");
  const [voiceDefaultBusy, setVoiceDefaultBusy] = useState(false);
  const [voiceDefaultNotice, setVoiceDefaultNotice] = useState<string | null>(null);
  const [deskView, setDeskView] = useState<"performance" | "learning" | "proposals">(
    "performance",
  );
  const [figurePrompts, setFigurePrompts] = useState<Record<string, string>>({});
  const [figureBusy, setFigureBusy] = useState<string | null>(null);
  const [voicePreviewUrl, setVoicePreviewUrl] = useState("");
  const [voicePreviewBusy, setVoicePreviewBusy] = useState(false);
  const [videoIncludeAudio, setVideoIncludeAudio] = useState(false);
  const [videoVoiceId, setVideoVoiceId] = useState("");
  const [ttsVoices, setTtsVoices] = useState<TTSVoicesState | null>(null);
  const [ttsVoicesLoading, setTtsVoicesLoading] = useState(false);
  const [publishUrl, setPublishUrl] = useState("");
  // datetime-local value (editor's local time) for scheduling the WordPress post.
  const [publishAt, setPublishAt] = useState("");
  // One post format per run: the voiced video, the narration player, or the article alone.
  // The editor's choice is saved on the run (the CLI and agents see it too); until then Bloggy
  // suggests one from what is ready or already on WordPress.
  const postFormat: PostFormat =
    (detail && detail.id === selectedId
      ? (detail.post_format ?? detail.post_format_suggested)
      : null) ?? "text";
  const postFormatChosen = Boolean(detail && detail.id === selectedId && detail.post_format);
  const [postFormatBusy, setPostFormatBusy] = useState(false);
  const [publishNotice, setPublishNotice] = useState<{
    text: string;
    url: string | null;
  } | null>(null);
  const [metricForm, setMetricForm] = useState({ views: "", clicks: "", impressions: "" });
  const [metricsNotice, setMetricsNotice] = useState<string | null>(null);
  const [digest, setDigest] = useState<Digest | null>(null);
  const [metricsSweepBusy, setMetricsSweepBusy] = useState(false);
  const [metricsSweep, setMetricsSweep] = useState<{
    posts: number;
    refreshed: number;
    failed: number;
    learned: number;
    results: {
      run_id: number;
      topic: string;
      ok: boolean;
      error?: string;
      learning_skipped?: string | null;
    }[];
  } | null>(null);
  // Default to active work: rejected briefs and drafts live in their own Rejected view.
  const [runFilter, setRunFilter] = useState({ category: "", tag: "", verdict: "active" });
  const [taxonomy, setTaxonomy] = useState<{
    categories: { name: string; count: number; tags: string[] }[];
    tags: { name: string; count: number }[];
  } | null>(null);
  const [briefScopes, setBriefScopes] = useState({ category: "", tags: "" });
  const [reviewTab, setReviewTab] = useState<RunView>("research");
  const [sectionNotice, setSectionNotice] = useState<string | null>(null);
  // Editing the draft by hand: the working copy, while the editor is open.
  const [articleEdit, setArticleEdit] = useState<{
    title: string;
    markdown: string;
    note: string;
  } | null>(null);
  const [articleEditBusy, setArticleEditBusy] = useState(false);
  const [articleEditNotice, setArticleEditNotice] = useState<string | null>(null);
  const [wpStatus, setWpStatus] = useState<WordPressStatus | null>(null);
  const [elevenlabsStatus, setElevenlabsStatus] = useState<ElevenLabsStatus | null>(null);
  const [elevenlabsForm, setElevenlabsForm] = useState({ api_key: "", voice: "" });
  const [wpForm, setWpForm] = useState({
    mode: "rest",
    url: "",
    username: "",
    app_password: "",
    path: "",
    ssh: "",
  });
  const [wpReauth, setWpReauth] = useState(false);
  const [wpCheck, setWpCheck] = useState<{
    ok: boolean | null;
    reason: string | null;
    can_publish: boolean | null;
    username: string | null;
    problem: string | null;
    url: string | null;
  } | null>(null);
  const [wpChecking, setWpChecking] = useState(false);
  const [wpCheckError, setWpCheckError] = useState<string | null>(null);
  const [wpAuthorizeUrl, setWpAuthorizeUrl] = useState<string | null>(null);
  const [wpNotice, setWpNotice] = useState<{ text: string; warning: boolean } | null>(null);
  const selectedRef = useRef<number | null>(null);
  const pairedVoiceRunRef = useRef<number | null>(null);
  const voicedVideoRunRef = useRef<number | null>(null);
  // A link that opens a run on a particular view (a research decision opens Research).
  const pendingRunViewRef = useRef<{ runId: number; view: RunView } | null>(null);
  selectedRef.current = selectedId;
  const lastEventIdRef = useRef(0);
  const refreshTimerRef = useRef<number | null>(null);
  const detailDirtyRef = useRef(false);
  const sourceRef = useRef<EventSource | null>(null);
  const runFilterRef = useRef(runFilter);
  runFilterRef.current = runFilter;

  const loadRuns = useCallback(async () => {
    const filter = runFilterRef.current;
    const params = new URLSearchParams({ limit: "200" });
    if (filter.category) params.set("category", filter.category);
    if (filter.tag) params.set("tag", filter.tag);
    if (filter.verdict) params.set("verdict", filter.verdict);
    const data = await api<{ runs: RunSummary[] }>(`/api/v1/runs?${params.toString()}`);
    setRuns(data.runs);
  }, []);

  useEffect(() => {
    loadRuns().catch(() => undefined);
  }, [runFilter, loadRuns]);

  const loadTaxonomy = useCallback(async () => {
    const data = await api<{
      categories: { name: string; count: number; tags: string[] }[];
      tags: { name: string; count: number }[];
    }>("/api/v1/taxonomy");
    setTaxonomy(data);
  }, []);

  const loadDetail = useCallback(async (id: number) => {
    const data = await api<RunDetail>(`/api/v1/runs/${id}`);
    if (selectedRef.current === id) setDetail(data);
  }, []);

  const appendEvents = useCallback((incoming: EventItem[]): boolean => {
    const fresh = incoming
      .filter((event) => event.id > lastEventIdRef.current)
      .sort((left, right) => left.id - right.id);
    if (!fresh.length) return false;
    lastEventIdRef.current = fresh[fresh.length - 1].id;
    setEvents((previous) => [...previous.slice(-199), ...fresh]);
    return true;
  }, []);

  const resync = useCallback(async () => {
    try {
      const data = await api<{ events: EventItem[] }>(
        lastEventIdRef.current === 0
          ? "/api/v1/events/recent?latest=1&limit=200"
          : `/api/v1/events/recent?after=${lastEventIdRef.current}&limit=500`,
      );
      appendEvents(data.events);
    } catch {
      /* offline; the next reconnect retries */
    }
    loadRuns().catch(() => undefined);
    loadTaxonomy().catch(() => undefined);
    const current = selectedRef.current;
    if (current !== null) loadDetail(current).catch(() => undefined);
  }, [appendEvents, loadRuns, loadTaxonomy, loadDetail]);

  const refreshSoon = useCallback(() => {
    if (refreshTimerRef.current !== null) return;
    refreshTimerRef.current = window.setTimeout(() => {
      refreshTimerRef.current = null;
      loadRuns().catch(() => undefined);
      if (detailDirtyRef.current) {
        detailDirtyRef.current = false;
        const current = selectedRef.current;
        if (current !== null) loadDetail(current).catch(() => undefined);
      }
    }, 150);
  }, [loadRuns, loadDetail]);

  useEffect(() => {
    fetch("/health")
      .then((r) => r.json())
      .then(setHealth)
      .catch(() => setHealth(null));
    api<Profile>("/api/v1/profile")
      .then((data) => {
        setProfile(data);
        setProfileForm({
          name: data.name ?? "",
          about: data.about ?? "",
          audience: data.audience ?? "",
          website: data.website ?? "",
          publisher: data.publisher || "none",
          tone: data.tone ?? "",
        });
      })
      .catch(() => undefined);
    api<{
      categories: { name: string; count: number; tags: string[] }[];
      tags: { name: string; count: number }[];
    }>("/api/v1/taxonomy")
      .then(setTaxonomy)
      .catch(() => undefined);
    api<{ elevenlabs: ElevenLabsStatus; wordpress: WordPressStatus }>("/api/v1/connectors")
      .then((data) => {
        setElevenlabsStatus(data.elevenlabs);
        setWpStatus(data.wordpress);
      })
      .catch(() => undefined);
    api<{ categories: FeedbackCategoryOption[] }>("/api/v1/feedback/categories")
      .then((data) => {
        if (data.categories?.length) setFeedbackCategories(data.categories);
      })
      .catch(() => undefined);
  }, [loadRuns]);

  useEffect(() => {
    let cancelled = false;
    let reconnectTimer: number | undefined;
    let attempt = 0;

    const connect = () => {
      if (cancelled) return;
      const start = async () => {
        if (lastEventIdRef.current === 0) {
          try {
            const data = await api<{ events: EventItem[] }>(
              "/api/v1/events/recent?latest=1&limit=200",
            );
            appendEvents(data.events);
          } catch {
            /* offline; SSE will retry */
          }
        }
        if (cancelled) return;
        const source = new EventSource(`/api/v1/events?after=${lastEventIdRef.current}`);
        sourceRef.current = source;
      source.onopen = () => {
        if (cancelled) return;
        setLive(true);
        attempt = 0;
        resync().catch(() => undefined);
      };
      source.onmessage = (message) => {
        try {
          const event = JSON.parse(message.data) as EventItem;
          const hadGap =
            lastEventIdRef.current > 0 && event.id > lastEventIdRef.current + 1;
          if (appendEvents([event])) {
            const current = selectedRef.current;
            const payloadRun =
              event.payload && typeof event.payload === "object"
                ? (event.payload as Record<string, unknown>).run_id
                : undefined;
            if (
              current !== null &&
              (event.entity_id === String(current) || String(payloadRun) === String(current))
            ) {
              detailDirtyRef.current = true;
            }
            refreshSoon();
            if (
              [
                "research.ready",
                "brief.updated",
                "article.ready",
                "article.published",
                "run.deleted",
                "run.created",
                "run.failed",
              ].includes(event.type)
            ) {
              loadTaxonomy().catch(() => undefined);
            }
            if (hadGap) resync().catch(() => undefined);
          }
        } catch {
          /* ignore malformed events */
        }
      };
      source.onerror = () => {
        setLive(false);
        source.close();
        if (sourceRef.current === source) sourceRef.current = null;
        if (cancelled) return;
        const base = Math.min(10000, 500 * 2 ** Math.min(attempt, 5));
        attempt += 1;
        reconnectTimer = window.setTimeout(connect, base + Math.random() * 400);
      };
      };
      void start();
    };

    connect();
    const onVisible = () => {
      if (document.visibilityState === "visible") resync().catch(() => undefined);
    };
    const onOnline = () => resync().catch(() => undefined);
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("online", onOnline);
    const fallback = window.setInterval(() => {
      if (!sourceRef.current || sourceRef.current.readyState !== EventSource.OPEN) {
        resync().catch(() => undefined);
      }
    }, 5000);
    return () => {
      cancelled = true;
      sourceRef.current?.close();
      sourceRef.current = null;
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      window.clearInterval(fallback);
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("online", onOnline);
    };
  }, [appendEvents, refreshSoon, resync]);

  useEffect(() => {
    if (selectedId !== null) {
      setDetail((previous) => (previous && previous.id === selectedId ? previous : null));
      loadDetail(selectedId).catch((exc) => setError(cleanErrorText(exc)));
    }
  }, [selectedId, loadDetail]);

  useEffect(() => {
    setVersionIndex(null);
    setError(null);
    setResearchCategories([]);
    setResearchReasons([]);
    setResearchComment("");
    setDraftCategories([]);
    setDraftReasons([]);
    setDraftComment("");
    setSelectedSectionId("");
    setSectionCategories([]);
    setSectionQuote("");
    setSectionComment("");
    setPendingSelection(null);
    setPublishNotice(null);
    setMetricsNotice(null);
    setVoiceDefaultNotice(null);
    setFigurePrompts({});
    setVoicePreviewUrl((previous) => {
      if (previous) URL.revokeObjectURL(previous);
      return "";
    });
    // Video voice pairing is per-run: clear the previous run's choice so the pairing
    // effect applies this run's narration voice once its detail loads.
    pairedVoiceRunRef.current = null;
    voicedVideoRunRef.current = null;
    setVideoIncludeAudio(false);
    setVideoVoiceId("");
  }, [selectedId]);

  // Block ids are regenerated on every redraft: drop any selection that no longer
  // points at a section of the current article so feedback never targets a dead id.
  const articleSectionKey = (
    detail?.article?.sections?.length
      ? detail.article.sections.map((sec) => sec.id)
      : (detail?.article?.blocks ?? []).map((block) => block.id)
  ).join(",");
  useEffect(() => {
    const validIds = articleSectionKey ? articleSectionKey.split(",") : [];
    setSelectedSectionId((current) =>
      current && !validIds.includes(current) ? "" : current,
    );
    setPendingSelection((current) =>
      current?.sectionId && !validIds.includes(current.sectionId) ? null : current,
    );
  }, [articleSectionKey]);

  useEffect(() => {
    if (!detail?.id) return;
    const pending = pendingRunViewRef.current;
    pendingRunViewRef.current = null;
    setReviewTab(
      pending?.runId === detail.id ? pending.view : detail.article ? "draft" : "research",
    );
  }, [detail?.id, detail?.article?.id]);

  useEffect(() => {
    setSectionNotice(null);
    setArticleEdit(null);
    setArticleEditNotice(null);
  }, [selectedId, selectedSectionId]);

  const scopeSource = detail?.article ?? detail?.brief;
  const scopeCategory = scopeSource?.category ?? "";
  const scopeTagsKey = JSON.stringify(scopeSource?.tags ?? []);
  useEffect(() => {
    const tags = JSON.parse(scopeTagsKey) as string[];
    setBriefScopes({
      category: scopeCategory,
      tags: tags.join(", "),
    });
  }, [selectedId, scopeCategory, scopeTagsKey]);

  useEffect(() => {
    setAudioScript(detail?.audio?.script ?? "");
    setAudioVoice(detail?.audio?.voice || elevenlabsStatus?.voice || "");
    setMetricForm({
      views: detail?.metrics ? String(detail.metrics.views) : "",
      clicks: detail?.metrics ? String(detail.metrics.clicks) : "",
      impressions: detail?.metrics ? String(detail.metrics.impressions) : "",
    });
    setPublishUrl(detail?.publication?.url ?? "");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    selectedId,
    detail?.audio?.id,
    detail?.audio?.script,
    detail?.audio?.voice,
    elevenlabsStatus?.voice,
    detail?.metrics?.id,
    detail?.publication?.id,
  ]);

  useEffect(() => {
    if (tab === "desk") {
      setLearningNotice(null);
      Promise.all([
        api<Digest>("/api/v1/digest"),
        api<LearningStatus>("/api/v1/prompts/learning"),
      ])
        .then(([nextDigest, status]) => {
          setDigest(nextDigest);
          setLearning(status);
        })
        .catch((exc) => setError(cleanErrorText(exc)));
    }
    if (tab === "connectors") {
      api<{
        elevenlabs: ElevenLabsStatus;
        wordpress: WordPressStatus;
        voice_consent: boolean;
      }>("/api/v1/connectors")
        .then((data) => {
          setElevenlabsStatus({ ...data.elevenlabs, voice_consent: data.voice_consent });
          setWpStatus(data.wordpress);
        })
        .catch((exc) => setError(cleanErrorText(exc)));
    }
  }, [tab]);

  useEffect(() => {
    if (tab === "costs") {
      api<CostReport>("/api/v1/costs?days=3650")
        .then(setCostsReport)
        .catch((exc) => setError(cleanErrorText(exc)));
    }
  }, [tab]);

  useEffect(() => {
    if (tab === "prompts") {
      setLearningNotice(null);
      setRefinePreview(null);
      refreshPrompts().catch((exc) => setError(cleanErrorText(exc)));
    }
  }, [tab]);

  useEffect(() => {
    setError(null);
  }, [tab]);

  useEffect(() => {
    const hash =
      tab === "research" && selectedId !== null ? `#/research/${selectedId}` : `#/${tab}`;
    if (window.location.hash !== hash) {
      window.history.replaceState(null, "", hash);
    }
  }, [tab, selectedId]);

  useEffect(() => {
    const onHash = () => {
      const route = readRoute();
      setTab(route.tab);
      setSelectedId(route.run);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    if (selectedId === null || live) return;
    const videoActive = ["queued", "rendering", "preview_ready"].includes(
      detail?.video?.status ?? "",
    );
    const audioActive = ["queued", "synthesizing", "scripting"].includes(
      detail?.audio?.status ?? "",
    );
    const runActive =
      ["queued", "researching", "drafting", "seo_review"].includes(detail?.status ?? "") ||
      (detail?.status === "research_accepted" && !detail?.article && !detail?.error);
    const figuresActive = (detail?.figures ?? []).some(
      (figure) => figure.status === "generating",
    );
    if (!runActive && !videoActive && !audioActive && !figuresActive) return;
    const timer = setInterval(() => {
      loadDetail(selectedId).catch(() => undefined);
    }, 1200);
    return () => clearInterval(timer);
  }, [
    selectedId,
    live,
    detail?.status,
    detail?.error,
    detail?.article,
    detail?.video?.status,
    detail?.audio?.status,
    detail?.figures,
    loadDetail,
  ]);

  async function startRun(topic: string, files: File[], directDraft: boolean): Promise<boolean> {
    if (!topic.trim()) return false;
    setBusy(true);
    setError(null);
    try {
      const references: string[] = [];
      for (const file of files) {
        const form = new FormData();
        form.append("file", file);
        const response = await fetch("/api/v1/uploads", { method: "POST", body: form });
        const uploadRaw = await response.text();
        let uploadData: Record<string, unknown> | null = null;
        try {
          uploadData = uploadRaw ? (JSON.parse(uploadRaw) as Record<string, unknown>) : null;
        } catch {
          uploadData = null;
        }
        if (!response.ok) {
          const detail =
            extractDetailMessage(uploadData) || `Could not upload ${file.name}.`;
          throw new Error(cleanErrorText(detail));
        }
        if (!uploadData || typeof uploadData.path !== "string") {
          throw new Error(`Unexpected upload response for ${file.name}.`);
        }
        references.push(uploadData.path);
      }
      const run = await api<RunDetail>("/api/v1/runs", {
        method: "POST",
        body: JSON.stringify({ topic, references, direct_draft: directDraft }),
      });
      setSelectedId(run.id);
      setTab("research");
      await loadRuns();
      return true;
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function decide(verdict: "accept" | "reject") {
    if (selectedId === null) return;
    const runId = selectedId;
    setBusy(true);
    setError(null);
    try {
      await api(`/api/v1/runs/${runId}/research/${verdict}`, {
        method: "POST",
        body: JSON.stringify({
          categories: researchCategories,
          reasons: researchReasons,
          comment: researchComment,
        }),
      });
      if (selectedRef.current === runId) {
        setResearchCategories([]);
        setResearchReasons([]);
        setResearchComment("");
      }
      await loadDetail(runId);
      await loadRuns();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  async function saveStageFeedback(stage: "research" | "draft") {
    if (selectedId === null) return;
    const runId = selectedId;
    const activeCats = stage === "research" ? researchCategories : draftCategories;
    const activeReasons = stage === "research" ? researchReasons : draftReasons;
    const activeComment = (stage === "research" ? researchComment : draftComment).trim();
    if (!activeCats.length && !activeReasons.length && !activeComment) return;
    setBusy(true);
    setError(null);
    try {
      await api("/api/v1/feedback", {
        method: "POST",
        body: JSON.stringify({
          run_id: runId,
          target_type: stage === "research" ? "research" : "article",
          verdict: "note",
          categories: activeCats,
          reasons: activeReasons,
          comment: activeComment,
        }),
      });
      if (selectedRef.current === runId) {
        if (stage === "research") {
          setResearchCategories([]);
          setResearchReasons([]);
          setResearchComment("");
        } else {
          setDraftCategories([]);
          setDraftReasons([]);
          setDraftComment("");
        }
      }
      await loadDetail(runId);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  async function submitSectionalFeedback() {
    if (selectedId === null) return;
    const runId = selectedId;
    const trimmedComment = sectionComment.trim();
    const trimmedQuote = sectionQuote.trim();
    if (!sectionCategories.length && !trimmedComment && !trimmedQuote) return;
    setBusy(true);
    setError(null);
    try {
      await api("/api/v1/feedback", {
        method: "POST",
        body: JSON.stringify({
          run_id: runId,
          target_type: "section",
          target_id: selectedSectionId || null,
          categories: sectionCategories,
          quote: trimmedQuote,
          verdict: "note",
          comment: trimmedComment,
        }),
      });
      if (selectedRef.current === runId) {
        setSectionCategories([]);
        setSectionQuote("");
        setSectionComment("");
        setPendingSelection(null);
        setSectionNotice("Saved. The next draft learns from it.");
      }
      await loadDetail(runId);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  async function submitCombinedResearchFeedback(verdict: "note" | "accept" | "reject") {
    const targetIds = combinedRunIds
      .map((id) => runs.find((run) => run.id === id) ?? combinedRunSnapshots[id])
      .filter((run): run is RunSummary => Boolean(run))
      .map((run) => run.id);
    if (targetIds.length < 2) return;
    if (
      verdict === "note" &&
      !combinedCategories.length &&
      !combinedReasons.length &&
      !combinedComment.trim()
    ) {
      return;
    }
    setBusy(true);
    setError(null);
    setCombinedNotice(null);
    try {
      const result = await api<FeedbackItem & { updated_run_ids: number[] }>(
        "/api/v1/research/feedback",
        {
          method: "POST",
          body: JSON.stringify({
            run_ids: targetIds,
            verdict,
            categories: combinedCategories,
            reasons: combinedReasons,
            comment: combinedComment,
          }),
        },
      );
      setCombinedCategories([]);
      setCombinedReasons([]);
      setCombinedComment("");
      setCombinedNotice(
        `Saved combined research ${verdict} across ${result.run_ids.map((id) => `#${id}`).join(", ")} (weight ${Number(result.weight).toFixed(2)}, ${scopeLabel(result.weight_meta?.scope)}).`,
      );
      await loadRuns();
      if (selectedId !== null && targetIds.includes(selectedId)) {
        await loadDetail(selectedId);
      }
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  async function toggleSource(
    source: Source,
    status: string,
    categories: string[] = [],
    note?: string,
  ) {
    if (selectedId === null) return;
    const next = source.status === status && !categories.length ? "proposed" : status;
    try {
      await api(`/api/v1/runs/${selectedId}/sources/${source.id}`, {
        method: "PATCH",
        body: JSON.stringify({ status: next, categories, note: note ?? source.note }),
      });
      await loadDetail(selectedId);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    }
  }

  async function decideArticle(verdict: "accept" | "reject") {
    if (selectedId === null) return;
    const runId = selectedId;
    setBusy(true);
    setError(null);
    try {
      await api(`/api/v1/runs/${runId}/article/${verdict}`, {
        method: "POST",
        body: JSON.stringify({
          categories: draftCategories,
          reasons: draftReasons,
          comment: draftComment,
        }),
      });
      if (selectedRef.current === runId) {
        setDraftCategories([]);
        setDraftReasons([]);
        setDraftComment("");
      }
      await loadDetail(runId);
      await loadRuns();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  async function refreshPrompts() {
    const [timeline, active, status] = await Promise.all([
      api<{ commits: Commit[] }>("/api/v1/prompts/timeline"),
      api<{ fragments: Fragment[] }>("/api/v1/prompts"),
      api<LearningStatus>("/api/v1/prompts/learning"),
    ]);
    setCommits(timeline.commits);
    setFragments(active.fragments);
    setLearning(status);
  }

  // Ask the refiner what it would change, without applying anything.
  async function previewInstructions() {
    if (!learning?.run_id || refinePreviewBusy) return;
    setRefinePreviewBusy(true);
    setError(null);
    try {
      setRefinePreview(
        await api<RefinePreview>("/api/v1/prompts/refine/preview", {
          method: "POST",
          body: JSON.stringify({ run_id: learning.run_id }),
        }),
      );
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setRefinePreviewBusy(false);
    }
  }

  // Learn from the decisions made since the last update, then show what changed.
  async function updateInstructions() {
    if (!learning?.run_id || learningBusy) return;
    const before = learning.last?.event_id ?? 0;
    setLearningBusy(true);
    setError(null);
    setLearningNotice(null);
    setRefinePreview(null);
    try {
      await api("/api/v1/prompts/refine", {
        method: "POST",
        body: JSON.stringify({ run_id: learning.run_id }),
      });
      const deadline = Date.now() + 120_000;
      while (Date.now() < deadline) {
        await new Promise((resolve) => window.setTimeout(resolve, 1500));
        const next = await api<LearningStatus>("/api/v1/prompts/learning");
        const last = next.last;
        if (!last || last.event_id <= before) continue;
        await refreshPrompts();
        if (tab === "desk") setDigest(await api<Digest>("/api/v1/digest"));
        if (last.type === "failed") {
          setError(`The update failed: ${last.error || "unknown error"}`);
        } else if (last.type === "refined") {
          const summary = learningChangeSummary(last);
          setLearningNotice(
            `Instructions updated: ${last.message}${summary ? ` (${summary})` : ""}`,
          );
        } else {
          setLearningNotice(`Nothing needed changing: ${last.message}`);
        }
        return;
      }
      setError("The update is taking longer than expected. Reload to see the result.");
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setLearningBusy(false);
    }
  }

  // Add, reword or retire an instruction; the server commits it like any other change.
  async function changeInstruction(path: string, method: string, body?: unknown) {
    setInstructionBusy(true);
    setError(null);
    try {
      await api(path, {
        method,
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      setEditingInstruction(null);
      setRetiringInstruction(null);
      setInstructionWhy(null);
      await refreshPrompts();
      return true;
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
      return false;
    } finally {
      setInstructionBusy(false);
    }
  }

  // Open a run from elsewhere in the app, optionally on the view the link is about.
  function openRun(runId: number, view?: RunView) {
    if (view) {
      if (detail?.id === runId) setReviewTab(view);
      else pendingRunViewRef.current = { runId, view };
    }
    setSelectedId(runId);
    setTab("research");
  }

  // Open or close the history of one instruction; it is fetched when first opened.
  async function toggleInstructionWhy(fragmentId: number) {
    if (instructionWhy?.id === fragmentId) {
      setInstructionWhy(null);
      return;
    }
    setInstructionWhy({ id: fragmentId, data: null });
    try {
      const data = await api<InstructionHistory>(`/api/v1/prompts/fragments/${fragmentId}`);
      setInstructionWhy((current) => (current?.id === fragmentId ? { id: fragmentId, data } : current));
    } catch (exc) {
      setInstructionWhy((current) => (current?.id === fragmentId ? null : current));
      setError(exc instanceof Error ? exc.message : String(exc));
    }
  }

  async function addInstruction() {
    const text = instructionDraft.text.trim();
    if (!text) return;
    const saved = await changeInstruction("/api/v1/prompts/fragments", "POST", {
      agent_role: instructionDraft.role,
      text,
    });
    if (saved) setInstructionDraft((draft) => ({ ...draft, text: "" }));
  }

  async function checkoutCommit(commitId: number) {
    try {
      await api("/api/v1/prompts/checkout", {
        method: "POST",
        body: JSON.stringify({ commit_id: commitId }),
      });
      await refreshPrompts();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    }
  }

  async function saveBriefScopes() {
    if (selectedId === null) return;
    setBusy(true);
    setError(null);
    try {
      const tags = briefScopes.tags
        .split(",")
        .map((tag) => tag.trim())
        .filter(Boolean);
      await api(`/api/v1/runs/${selectedId}/brief`, {
        method: "PATCH",
        body: JSON.stringify({ category: briefScopes.category, tags }),
      });
      await loadDetail(selectedId);
      await loadRuns();
      await loadTaxonomy();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  async function retryResearch() {
    if (selectedId === null) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/api/v1/runs/${selectedId}/research/retry`, { method: "POST" });
      await loadDetail(selectedId);
      await loadRuns();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  // Redraft in place. An accepted draft takes the note in the feedback box as what to add.
  async function redraftArticle(addition?: { note: string; categories: string[] }) {
    if (selectedId === null) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/api/v1/runs/${selectedId}/article/redo`, {
        method: "POST",
        body: JSON.stringify(addition ?? {}),
      });
      if (addition) {
        setDraftComment("");
        setDraftCategories([]);
      }
      await loadDetail(selectedId);
      await loadRuns();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  async function redoResearch() {
    if (selectedId === null) return;
    setBusy(true);
    setError(null);
    try {
      const fresh = await api<{ id: number }>(`/api/v1/runs/${selectedId}/research/redo`, {
        method: "POST",
      });
      await loadRuns();
      setSelectedId(fresh.id);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  async function retryDraft() {
    if (selectedId === null) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/api/v1/runs/${selectedId}/draft`, { method: "POST" });
      await loadDetail(selectedId);
      await loadRuns();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  async function loadTtsVoices() {
    setTtsVoicesLoading(true);
    try {
      const data = await api<TTSVoicesState>("/api/v1/connectors/tts/voices");
      setTtsVoices(data);
      if (data.voices.length) {
        setVideoVoiceId((current) => {
          if (current && data.voices.some((v) => v.id === current)) return current;
          if (data.default_voice && data.voices.some((v) => v.id === data.default_voice)) {
            return data.default_voice;
          }
          return data.voices[0].id;
        });
      } else {
        setVideoVoiceId("");
      }
    } catch (exc) {
      setTtsVoices({
        connected: false,
        provider: "",
        default_voice: "",
        voices: [],
        error: cleanErrorText(exc),
      });
    } finally {
      setTtsVoicesLoading(false);
    }
  }

  // Voice and video go hand in hand: once a run has narration, default the video render
  // to the synced voice-over with the same voice (once per run, so the editor can opt out).
  // Only trust detail that belongs to the selected run; a stale detail from the previous
  // selection would otherwise pair this run with the wrong voice.
  const narrationVoice =
    detail && detail.id === selectedId && detail.audio?.has_audio ? detail.audio.voice : "";
  useEffect(() => {
    if (selectedId === null || !narrationVoice) return;
    if (pairedVoiceRunRef.current === selectedId) return;
    pairedVoiceRunRef.current = selectedId;
    setVideoIncludeAudio(true);
    setVideoVoiceId(narrationVoice);
    if (!ttsVoices || !ttsVoices.connected || !ttsVoices.voices.length) {
      void loadTtsVoices();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId, narrationVoice]);

  // Save the editor's own edit as a new version; the drafter learns from it.
  async function saveArticleEdit() {
    if (selectedId === null || !articleEdit || articleEditBusy) return;
    const runId = selectedId;
    setArticleEditBusy(true);
    setError(null);
    try {
      const result = await api<{ changed: boolean; version: number | null }>(
        `/api/v1/runs/${runId}/article`,
        {
          method: "PUT",
          body: JSON.stringify({
            markdown: articleEdit.markdown,
            title: articleEdit.title,
            note: articleEdit.note,
          }),
        },
      );
      if (selectedRef.current !== runId) return;
      setArticleEdit(null);
      setVersionIndex(null);
      setArticleEditNotice(
        result.changed
          ? `Saved as version ${result.version}. The drafter learns from your edit.`
          : "No changes to save.",
      );
      await loadDetail(runId);
    } catch (exc) {
      setError(cleanErrorText(exc));
    } finally {
      setArticleEditBusy(false);
    }
  }

  // Save the run's post format; the server remembers it for the CLI, agents and publishing.
  async function choosePostFormat(next: PostFormat) {
    if (selectedId === null || postFormatBusy) return;
    if (next === postFormat && postFormatChosen) return;
    const runId = selectedId;
    setPostFormatBusy(true);
    setError(null);
    try {
      const saved = await api<{
        post_format: PostFormat | null;
        post_format_suggested: PostFormat;
        post_format_reason?: string;
      }>(`/api/v1/runs/${runId}/post-format`, {
        method: "PUT",
        body: JSON.stringify({ post_format: next }),
      });
      if (selectedRef.current === runId) {
        setDetail((current) =>
          current && current.id === runId
            ? {
                ...current,
                post_format: saved.post_format,
                post_format_suggested: saved.post_format_suggested,
                post_format_reason: saved.post_format_reason,
              }
            : current,
        );
      }
    } catch (exc) {
      setError(cleanErrorText(exc));
    } finally {
      setPostFormatBusy(false);
    }
  }

  // A video post carries its own voice: its renders start with the voice-over on, once per
  // run, so the editor can still turn it off for a deliberate silent cut.
  useEffect(() => {
    if (selectedId === null || postFormat !== "video") return;
    if (voicedVideoRunRef.current === selectedId) return;
    voicedVideoRunRef.current = selectedId;
    setVideoIncludeAudio(true);
    if (!ttsVoices || !ttsVoices.connected || !ttsVoices.voices.length) {
      void loadTtsVoices();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId, postFormat]);

  async function renderVideo(quality: "draft" | "final" = "final") {
    if (selectedId === null) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/api/v1/runs/${selectedId}/video`, {
        method: "POST",
        body: JSON.stringify({
          quality,
          include_audio: videoIncludeAudio,
          tts_provider: videoIncludeAudio && ttsVoices?.provider ? ttsVoices.provider : null,
          voice_id: videoIncludeAudio ? videoVoiceId || null : null,
        }),
      });
      await loadDetail(selectedId);
      await loadRuns();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  async function cancelVideo() {
    if (selectedId === null) return;
    setError(null);
    try {
      await api(`/api/v1/runs/${selectedId}/video/cancel`, { method: "POST" });
      await loadDetail(selectedId);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    }
  }

  async function saveProfile() {
    setProfileBusy(true);
    setError(null);
    try {
      const updated = await api<Profile>("/api/v1/profile", {
        method: "PUT",
        body: JSON.stringify(profileForm),
      });
      setProfile(updated);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setProfileBusy(false);
    }
  }

  async function generateAudioScript() {
    if (selectedId === null) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/api/v1/runs/${selectedId}/audio/script`, {
        method: "POST",
        body: JSON.stringify({ voice: audioVoice }),
      });
      await loadDetail(selectedId);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  async function saveAudioScript() {
    if (selectedId === null) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/api/v1/runs/${selectedId}/audio/script`, {
        method: "PATCH",
        body: JSON.stringify({ script: audioScript }),
      });
      await loadDetail(selectedId);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  async function synthesizeAudio() {
    if (selectedId === null) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/api/v1/runs/${selectedId}/audio`, {
        method: "POST",
        body: JSON.stringify({
          voice: audioVoice,
          script: audioScript || null,
          provider: ttsVoices?.connected && ttsVoices.provider ? ttsVoices.provider : null,
        }),
      });
      await loadDetail(selectedId);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  // Remember the picked voice so narration and video voice-overs start with it.
  async function saveDefaultVoice() {
    if (!audioVoice) return;
    setVoiceDefaultBusy(true);
    setError(null);
    try {
      await api("/api/v1/connectors/tts/voice", {
        method: "POST",
        body: JSON.stringify({ voice: audioVoice }),
      });
      setSavedDefaultVoice(audioVoice);
      setVoiceDefaultNotice(`New runs will start with ${voiceName(audioVoice)}.`);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setVoiceDefaultBusy(false);
    }
  }

  // Make a figure again: image figures can take a reworded prompt, Manim ones redraw.
  async function remakeFigure(key: string) {
    if (selectedId === null || figureBusy) return;
    const runId = selectedId;
    const figure = detail?.figures?.find((item) => item.key === key);
    const edited = figurePrompts[key];
    const prompt =
      figure?.engine === "image" && edited !== undefined && edited.trim() !== figure.prompt
        ? edited.trim()
        : null;
    setFigureBusy(key);
    setError(null);
    try {
      await api(`/api/v1/runs/${runId}/figures/${key}/regenerate`, {
        method: "POST",
        body: JSON.stringify({ prompt }),
      });
      await loadDetail(runId);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setFigureBusy(null);
    }
  }

  // Hear a short sample of the picked voice before committing to a full narration.
  async function previewVoice() {
    if (!audioVoice || voicePreviewBusy) return;
    setVoicePreviewBusy(true);
    setError(null);
    try {
      const response = await fetch("/api/v1/connectors/tts/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          voice: audioVoice,
          provider: ttsVoices?.provider || undefined,
        }),
      });
      if (!response.ok) {
        const text = await response.text();
        let detail = text;
        try {
          detail = JSON.parse(text)?.detail ?? text;
        } catch {
          /* not JSON; show the raw text */
        }
        throw new Error(cleanErrorText(detail || response.statusText));
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      setVoicePreviewUrl((previous) => {
        if (previous) URL.revokeObjectURL(previous);
        return url;
      });
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setVoicePreviewBusy(false);
    }
  }

  // Test the saved WordPress sign-in before the editor clicks Publish (server caches briefly).
  const loadWpCheck = useCallback(async (refresh = false) => {
    setWpChecking(true);
    try {
      setWpCheck(
        await api(`/api/v1/wordpress/check${refresh ? "?refresh=true" : ""}`),
      );
      setWpCheckError(null);
    } catch (exc) {
      setWpCheck(null);
      setWpCheckError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setWpChecking(false);
    }
  }, []);

  // Open the Connectors re-sign-in form prefilled from the current connection.
  function openWpReauth() {
    setWpForm((form) => ({
      ...form,
      mode: wpStatus?.mode === "cli" ? "cli" : "rest",
      url: form.url || wpStatus?.url || "",
      username: form.username || wpStatus?.username || "",
      path: form.path || wpStatus?.path || "",
      ssh: form.ssh || wpStatus?.ssh || "",
    }));
    setWpNotice(null);
    setWpReauth(true);
    setTab("connectors");
  }
  const hasArticle = Boolean(detail?.article);
  const wpConnected = Boolean(wpStatus?.connected);
  const wantsWpCheck =
    wpConnected && ((tab === "research" && hasArticle) || tab === "connectors");
  useEffect(() => {
    if (wantsWpCheck) void loadWpCheck();
    if (!wpConnected) setWpCheck(null);
  }, [wantsWpCheck, wpConnected, selectedId, loadWpCheck]);

  async function publishArticle(
    target: "wordpress" | "manual",
    mode: "draft" | "publish" | "manual" | "schedule",
  ) {
    if (selectedId === null) return;
    const scheduleAt =
      mode === "schedule" && publishAt ? new Date(publishAt).toISOString() : null;
    if (mode === "schedule" && !scheduleAt) {
      setError("Pick the date and time WordPress should publish the post.");
      return;
    }
    const runId = selectedId;
    setBusy(true);
    setError(null);
    try {
      const result = await api<
        Publication & {
          audio_attached?: boolean;
          audio_reused?: boolean;
          video_attached?: boolean;
          video_reused?: boolean;
          video_note?: string;
          figures_attached?: number;
          figure_note?: string;
          featured_figure?: string | null;
          featured_video_still?: boolean;
          video_poster?: boolean;
          learning_weight?: number | null;
          learning_source?: string | null;
        }
      >(`/api/v1/runs/${runId}/publish`, {
        method: "POST",
        body: JSON.stringify({
          target,
          mode,
          url: target === "manual" ? publishUrl : null,
          post_format: target === "wordpress" ? postFormat : null,
          publish_at: scheduleAt,
        }),
      });
      if (selectedRef.current === runId) {
        if (result?.status === "failed") {
          setError(result.error || "Publishing to WordPress failed.");
          setPublishNotice(null);
        } else {
          const bits: string[] = [];
          if (target === "manual") {
            bits.push("Marked as published.");
          } else if (result?.status === "scheduled") {
            bits.push(
              `Scheduled: WordPress publishes it on ${formatWhen(result.published_at ?? scheduleAt ?? "")}.`,
            );
          } else if (result?.status === "draft") {
            bits.push(wpLive ? "Live post updated; it stays published." : "WordPress draft saved.");
          } else {
            bits.push(wpLive ? "Live post updated." : "Published live to WordPress.");
          }
          if (result?.audio_attached) {
            bits.push(
              result.audio_reused
                ? "The narration player stays at the top, using the file already on your site."
                : "Audio player attached at the top of the post.",
            );
          }
          if (result?.video_attached) {
            bits.push(
              result.video_reused
                ? "The video stays at the top, using the file already on your site."
                : "Video attached at the top of the post.",
            );
          }
          if (result?.video_note) {
            bits.push(result.video_note);
          }
          if (result?.figures_attached) {
            bits.push(
              `${result.figures_attached === 1 ? "1 figure" : `${result.figures_attached} figures`} uploaded with the post.`,
            );
          }
          if (result?.featured_figure) {
            bits.push(`${result.featured_figure} is the post’s featured image.`);
          } else if (result?.featured_video_still) {
            bits.push("A still from the video is the post’s featured image.");
          }
          if (result?.video_poster && !result?.featured_video_still) {
            bits.push("A still from the video shows on the player before it plays.");
          }
          if (result?.figure_note) bits.push(result.figure_note);
          if (result?.learning_weight != null) {
            bits.push("Bloggy will learn from this post: publishing counts as your approval.");
          }
          setPublishNotice({ text: bits.join(" "), url: result?.url ?? null });
        }
      }
      if (result?.status === "failed" && target === "wordpress") void loadWpCheck(true);
      await loadDetail(runId);
      await loadRuns();
    } catch (exc) {
      if (selectedRef.current === runId) {
        setError(exc instanceof Error ? exc.message : String(exc));
      }
    } finally {
      setBusy(false);
    }
  }

  async function refreshAllMetrics() {
    setMetricsSweepBusy(true);
    setError(null);
    try {
      const result = await api<NonNullable<typeof metricsSweep>>("/api/v1/metrics/refresh", {
        method: "POST",
      });
      setMetricsSweep(result);
      setDigest(await api<Digest>("/api/v1/digest"));
    } catch (exc) {
      setError(cleanErrorText(exc));
    } finally {
      setMetricsSweepBusy(false);
    }
  }

  async function recordMetrics(refresh = false) {
    if (selectedId === null) return;
    const runId = selectedId;
    setBusy(true);
    setError(null);
    try {
      const result = await api<{
        learning_recorded?: boolean;
        learning_weight?: number;
        learning_skipped?: string | null;
      }>(`/api/v1/runs/${runId}/metrics`, {
        method: "POST",
        body: JSON.stringify({
          views: Number(metricForm.views || 0),
          clicks: Number(metricForm.clicks || 0),
          impressions: Number(metricForm.impressions || 0),
          refresh,
        }),
      });
      if (selectedRef.current === runId) {
        setMetricsNotice(
          result?.learning_recorded
            ? `Metrics recorded as a learning signal (weight ${Number(result.learning_weight ?? 1).toFixed(2)}).`
            : result?.learning_skipped
              ? `Metrics saved; no new learning signal (${result.learning_skipped}).`
              : null,
        );
      }
      await loadDetail(runId);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  async function generateProposals() {
    if (selectedId === null) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/api/v1/runs/${selectedId}/proposals`, { method: "POST" });
      await loadDetail(selectedId);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  async function applyProposal(proposalId: number) {
    if (selectedId === null) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/api/v1/proposals/${proposalId}/apply`, { method: "POST" });
      await loadDetail(selectedId);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  async function dismissProposal(proposalId: number) {
    if (selectedId === null) return;
    try {
      await api(`/api/v1/proposals/${proposalId}/dismiss`, { method: "POST" });
      await loadDetail(selectedId);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    }
  }

  async function connectWordPress() {
    setBusy(true);
    setError(null);
    setWpNotice(null);
    try {
      const status = await api<WordPressStatus>("/api/v1/wordpress/connect", {
        method: "POST",
        body: JSON.stringify({ ...wpForm, verify: true }),
      });
      setWpStatus(status);
      setWpForm((form) => ({ ...form, app_password: "" }));
      setWpReauth(false);
      void loadWpCheck(true);
      // The status line under the connection reports success; only warnings need a notice.
      setWpNotice(status.warning ? { text: status.warning, warning: true } : null);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  // WordPress's own "Authorize Application" page: the signed-in user approves Bloggy and
  // WordPress shows a new Application Password to paste back here.
  async function approveOnWordPress() {
    const siteUrl = wpForm.url.trim() || wpStatus?.url || "";
    if (!siteUrl) {
      setError("Enter your WordPress site URL first.");
      return;
    }
    setWpAuthorizeUrl(null);
    setError(null);
    // Open the tab synchronously so the browser doesn't treat it as a pop-up.
    const tab = window.open("about:blank", "_blank");
    try {
      const info = await api<{ site: string; authorize_url: string }>(
        `/api/v1/wordpress/authorize?url=${encodeURIComponent(siteUrl)}`,
      );
      setWpForm((form) => ({ ...form, url: info.site }));
      if (tab) {
        // Cut the opener link so an untrusted site can't reach back into Bloggy.
        tab.opener = null;
        tab.location.href = info.authorize_url;
      } else {
        // The popup was blocked, and opening again after the await would be blocked too.
        setWpAuthorizeUrl(info.authorize_url);
      }
    } catch (exc) {
      tab?.close();
      setError(exc instanceof Error ? exc.message : String(exc));
    }
  }

  async function toggleVoiceConsent() {
    setBusy(true);
    setError(null);
    try {
      const next = !(elevenlabsStatus?.voice_consent ?? false);
      await api("/api/v1/config/voice-consent", {
        method: "POST",
        body: JSON.stringify({ consent: next }),
      });
      setElevenlabsStatus((status) =>
        status ? { ...status, voice_consent: next } : status,
      );
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  async function disconnectWordPress() {
    setBusy(true);
    setError(null);
    try {
      const status = await api<WordPressStatus>("/api/v1/wordpress/connect", {
        method: "DELETE",
      });
      setWpStatus(status);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  async function connectElevenLabs(fromDotenv = false) {
    setBusy(true);
    setError(null);
    try {
      const status = await api<ElevenLabsStatus>("/api/v1/connectors/elevenlabs", {
        method: "POST",
        body: JSON.stringify(
          fromDotenv
            ? { from_dotenv: true, voice: elevenlabsForm.voice }
            : elevenlabsForm,
        ),
      });
      setElevenlabsStatus(status);
      setElevenlabsForm((form) => ({ ...form, api_key: "" }));
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  async function disconnectElevenLabs() {
    setBusy(true);
    setError(null);
    try {
      const status = await api<ElevenLabsStatus>("/api/v1/connectors/elevenlabs", {
        method: "DELETE",
      });
      setElevenlabsStatus(status);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  async function deleteRun() {
    if (selectedId === null) return;
    try {
      await api(`/api/v1/runs/${selectedId}`, { method: "DELETE" });
      setConfirmDelete(false);
      setDetail(null);
      setSelectedId(null);
      await loadRuns();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    }
  }

  function toggleListItem(
    setter: React.Dispatch<React.SetStateAction<string[]>>,
    value: string,
  ) {
    setter((previous) =>
      previous.includes(value) ? previous.filter((item) => item !== value) : [...previous, value],
    );
  }

  function toggleResearchReason(label: string) {
    toggleListItem(setResearchReasons, label);
  }

  function toggleDraftReason(label: string) {
    toggleListItem(setDraftReasons, label);
  }

  function toggleCombinedRun(runId: number) {
    setCombinedNotice(null);
    const selected = combinedRunIds.includes(runId);
    setCombinedRunIds((previous) =>
      selected ? previous.filter((id) => id !== runId) : [...previous, runId],
    );
    setCombinedRunSnapshots((previous) => {
      if (selected) {
        const next = { ...previous };
        delete next[runId];
        return next;
      }
      const found = runs.find((run) => run.id === runId);
      return found ? { ...previous, [runId]: found } : previous;
    });
  }

  function handleDraftTextSelection(
    sectionId?: string,
    event?: { target: EventTarget | null },
  ) {
    // Clicking a button/link inside the draft must not clear an existing highlight.
    const target = event?.target as Element | null;
    if (
      target &&
      typeof target.closest === "function" &&
      target.closest("button, a, input, select, textarea")
    ) {
      return;
    }
    const selected = window.getSelection()?.toString().trim() ?? "";
    if (selected.length >= 6) {
      setPendingSelection({ text: selected.slice(0, 600), sectionId });
    } else {
      setPendingSelection(null);
    }
  }

  const researchCategoryOptions = feedbackCategories.filter((cat) =>
    cat.stages.includes("research"),
  );
  const draftCategoryOptions = feedbackCategories.filter((cat) => cat.stages.includes("draft"));
  const articleSections: ArticleSection[] =
    detail?.article?.sections && detail.article.sections.length
      ? detail.article.sections
      : (detail?.article?.blocks ?? []).map((block) => ({
          id: block.id,
          heading: block.heading,
          markdown: "",
          text: "",
        }));

  // Only a live WordPress post makes the next WordPress publish an update. A manual
  // "mark published" record or a failed update must not flip the WordPress buttons.
  const wpLive = Boolean(
    detail?.publication &&
      detail.publication.target === "wordpress" &&
      detail.publication.status === "published" &&
      detail.publication.wp_post_id,
  );
  const wpScheduled = Boolean(
    detail?.publication &&
      detail.publication.target === "wordpress" &&
      detail.publication.status === "scheduled",
  );
  const reviewable = detail?.status === "research_ready";
  const articleReviewable = detail?.status === "article_ready";
  const hasBrief = Boolean(detail?.brief);
  const runView: RunView = !hasArticle
    ? "research"
    : reviewTab === "research" && !hasBrief
      ? "draft"
      : reviewTab;
  const showResearch = hasBrief && runView === "research";
  const showDraft = hasArticle && runView === "draft";
  const showMedia = hasArticle && runView === "media";
  const showPublish = hasArticle && runView === "publish";
  // Sources belong to the brief; a draft without a brief still needs them somewhere.
  const showSources = showResearch || (showDraft && !hasBrief);
  const runHeading = detail?.article?.title || detail?.topic || "";
  const usageEntries = Object.entries(detail?.agent_usage ?? {});
  const usageTotal = usageEntries.reduce((sum, [, usage]) => sum + (usage.cost_usd ?? 0), 0);
  const researchRejectable = Boolean(
    detail?.brief &&
      ["research_ready", "article_ready", "article_rejected"].includes(detail?.status ?? ""),
  );
  const researchFeedbackList =
    detail?.research_feedback ??
    (detail?.feedback ?? []).filter((item) => item.stage === "research");
  const draftFeedbackList =
    detail?.draft_feedback ??
    (detail?.feedback ?? []).filter((item) => item.stage === "draft");
  const runViews: { key: RunView; label: string; count?: number }[] = [
    ...(hasBrief
      ? [{ key: "research" as const, label: "Research", count: researchFeedbackList.length }]
      : []),
    { key: "draft", label: "Draft", count: draftFeedbackList.length },
    { key: "media", label: "Voice and video" },
    { key: "publish", label: "Publish" },
  ];
  const selectedCombinedRuns = combinedRunIds
    .map((id) => runs.find((run) => run.id === id) ?? combinedRunSnapshots[id])
    .filter((run): run is RunSummary => Boolean(run));
  const combinedCanAccept =
    selectedCombinedRuns.length >= 2 &&
    selectedCombinedRuns.every((run) => run.status === "research_ready");
  const combinedCanReject =
    selectedCombinedRuns.length >= 2 &&
    selectedCombinedRuns.every((run) =>
      ["research_ready", "article_ready", "article_rejected"].includes(run.status),
    );
  const running = ["queued", "researching", "drafting", "seo_review"].includes(
    detail?.status ?? "",
  );
  const activeVersion =
    detail && versionIndex !== null ? (detail.versions[versionIndex] ?? null) : null;
  const draftTitle = activeVersion?.title || detail?.article?.title || "";
  // The server's reader-ready text never carries markers, the storyboard or script blocks;
  // the raw fields are only a fallback for older daemons.
  const draftMarkdown = (
    activeVersion
      ? (activeVersion.display_markdown ?? activeVersion.markdown ?? "")
      : (detail?.article?.display_markdown ?? detail?.article?.markdown ?? "")
  )
    .replace(/^\s*#\s+.*\n+/, "")
    .replace(/<!--\s*\/?bloggy:block(?:=[a-f0-9]+)?\s*-->\s*/g, "")
    .replace(/\n*```bloggy-storyboard\s*\n[\s\S]*?\n```\s*/g, "");
  const seoReview = detail?.article?.seo_review?.reviews?.slice(-1)[0];
  const seoSuggestions = seoReview?.suggested_feedback ?? [];
  // How many times the SEO specialist sent this draft back before it reached the editor.
  const seoSendBacks = (detail?.article?.seo_review?.reviews ?? []).filter(
    (review) => review.verdict === "send_back" && !review.unresolved,
  ).length;
  const storyboardScenes = detail?.article?.storyboard?.scenes ?? [];
  const video = detail?.video ?? null;
  const videoActive = ["queued", "rendering", "preview_ready"].includes(video?.status ?? "");
  // Load the shared voice list when the Voice and video view opens.
  useEffect(() => {
    if (runView !== "media" || ttsVoicesLoading) return;
    // Ask again each time the view opens until a provider answers with voices.
    if (!ttsVoices?.connected || !ttsVoices.voices.length) void loadTtsVoices();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runView]);

  const audio = detail?.audio ?? null;
  const audioActive = ["queued", "synthesizing", "scripting"].includes(audio?.status ?? "");
  // One voice list serves narration and the video voice-over, so both can use the same voice.
  const voiceOptions = ttsVoices?.connected ? ttsVoices.voices : [];
  const voiceName = (id: string) => {
    const match = voiceOptions.find((v) => v.id === id);
    return match?.name || id;
  };
  // The voice new runs start with: the saved default, seen through the last save.
  const defaultVoice =
    savedDefaultVoice || ttsVoices?.default_voice || elevenlabsStatus?.voice || "";
  const ttsProviderName = ttsVoices?.provider
    ? TTS_PROVIDER_NAMES[ttsVoices.provider] || ttsVoices.provider
    : "ElevenLabs";
  const narrationVoiceDiffers = Boolean(
    videoIncludeAudio && audio?.has_audio && audio.voice && videoVoiceId && audio.voice !== videoVoiceId,
  );
  const wpBlocked = Boolean(
    wpCheck && (wpCheck.ok === false || wpCheck.can_publish === false),
  );
  // A rejected sign-in blocks every WordPress action; a draft-only role blocks live posts.
  const wpDraftBlocked = !wpStatus?.connected || wpCheck?.ok === false;
  const wpLiveBlocked = wpDraftBlocked || wpCheck?.can_publish === false;
  const wpCliMode = wpStatus?.mode === "cli";
  const wpProblem =
    wpCheck?.reason === "auth" && !wpCliMode
      ? "WordPress rejected the saved sign-in."
      : (wpCheck?.problem ?? "");
  const wpReadiness = wpStatus?.connected ? (
    <span className="flex flex-wrap items-center gap-2 text-xs">
      {wpChecking && !wpCheck ? (
        <span className="text-[var(--muted)]">Checking WordPress sign-in…</span>
      ) : wpCheckError ? (
        <span className="text-[var(--muted)]">
          Couldn’t check WordPress sign-in ({wpCheckError}).
        </span>
      ) : wpCheck && wpBlocked ? (
        <>
          <span className="text-[var(--red)]">{wpProblem}</span>
          {wpCheck.reason === "auth" && !wpCliMode ? (
            <button
              type="button"
              onClick={openWpReauth}
              className="text-[var(--blue)] underline underline-offset-2 hover:text-[var(--ink)]"
            >
              Sign in again
            </button>
          ) : wpCliMode ? (
            <button
              type="button"
              onClick={openWpReauth}
              className="text-[var(--blue)] underline underline-offset-2 hover:text-[var(--ink)]"
            >
              Manage WP-CLI connection
            </button>
          ) : null}
        </>
      ) : wpCheck && wpCheck.ok ? (
        <span className="text-[var(--live)]">
          Ready to publish{wpCheck.username ? ` as ${wpCheck.username}` : ""}
        </span>
      ) : wpCheck ? (
        /* The site could not be reached: not tested, so publishing stays enabled. */
        <span className="text-[var(--muted)]">{wpCheck.problem}</span>
      ) : null}
      <button
        type="button"
        onClick={() => void loadWpCheck(true)}
        disabled={wpChecking}
        className="text-[var(--muted)] underline underline-offset-2 hover:text-[var(--ink)] disabled:opacity-40"
      >
        {wpChecking ? "Checking…" : "Re-check"}
      </button>
    </span>
  ) : null;
  const videoVoiceoverReady =
    video?.status === "ready" && Boolean(video?.has_audio);
  // Sections render one by one when the current draft is on screen; older versions and
  // drafts without section markers fall back to one block with a separate feedback form.
  const inlineSections = !activeVersion && articleSections.some((sec) => sec.markdown);
  const sectionFeedbackForm = (
    <>
      <CategoryPicker
        options={draftCategoryOptions}
        selected={sectionCategories}
        onToggle={(key) => toggleListItem(setSectionCategories, key)}
      />
      <textarea
        rows={2}
        value={sectionQuote}
        onChange={(event) => setSectionQuote(event.target.value)}
        aria-label="Quoted passage"
        placeholder="Quote the passage this is about (optional)"
        className="mt-3 w-full resize-none rounded-2xl border border-[var(--rule)] bg-[var(--paper)] px-4 py-2 text-xs italic leading-5 text-[var(--body)]"
      />
      <textarea
        rows={2}
        value={sectionComment}
        onChange={(event) => setSectionComment(event.target.value)}
        aria-label="Section feedback"
        placeholder="What should change in this section?"
        className="mt-2 w-full resize-none rounded-2xl border border-[var(--rule)] bg-[var(--paper)] px-4 py-2.5 text-sm leading-6"
      />
      <div className="mt-2 flex flex-wrap items-center gap-3">
        <button
          type="button"
          onClick={submitSectionalFeedback}
          disabled={
            busy || (!sectionCategories.length && !sectionComment.trim() && !sectionQuote.trim())
          }
          className="rounded-full btn-primary px-4 py-1.5 text-sm disabled:opacity-40"
        >
          Send section feedback
        </button>
        {sectionNotice ? (
          <span role="status" className="text-xs text-[var(--live)]">
            {sectionNotice}
          </span>
        ) : null}
      </div>
    </>
  );
  // Jump to the part of the Voice and video view that makes a post format ready.
  const goToMedia = (anchor: "audio-narration" | "video-render") => {
    setReviewTab("media");
    window.setTimeout(() => {
      document.getElementById(anchor)?.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 60);
  };
  const runningTime = (seconds?: number | null) =>
    seconds ? (seconds >= 90 ? `${Math.round(seconds / 60)} min` : `${Math.round(seconds)} s`) : "";
  // What each post format needs, and how far along it is.
  const formatStates: Record<PostFormat, PostFormatState> = {
    video: videoActive
      ? { ready: false, status: `Rendering, ${video?.progress ?? 0}%.` }
      : video?.has_final
        ? video.behind_draft
          ? {
              ready: false,
              warn: true,
              status: "Rendered from an earlier draft.",
              action: { label: "Render it again", onClick: () => goToMedia("video-render") },
            }
          : video.has_audio
            ? {
                ready: true,
                status: `Voiced video ready${
                  runningTime(video.duration_s) ? `, ${runningTime(video.duration_s)}` : ""
                }.`,
              }
            : {
                ready: false,
                warn: true,
                status: "The video is silent.",
                action: {
                  label: "Render it with the voice-over",
                  onClick: () => goToMedia("video-render"),
                },
              }
        : {
            ready: false,
            status: "No video yet.",
            action: { label: "Render the video", onClick: () => goToMedia("video-render") },
          },
    audio: audioActive
      ? { ready: false, status: "Recording the narration." }
      : audio?.has_audio
        ? audio.behind_draft
          ? {
              ready: false,
              warn: true,
              status: "Narration is from an earlier draft.",
              action: { label: "Record it again", onClick: () => goToMedia("audio-narration") },
            }
          : {
              ready: true,
              status: `Narration ready${
                runningTime(audio.duration_s) ? `, ${runningTime(audio.duration_s)}` : ""
              }.`,
            }
        : {
            ready: false,
            status: "No narration yet.",
            action: { label: "Record the narration", onClick: () => goToMedia("audio-narration") },
          },
    text: {
      ready: true,
      status: audio?.has_audio ? "Ready. The narration stays a download." : "Ready.",
    },
  };
  const audioDownload =
    detail && audio?.has_audio ? (
      <a
        href={`/api/v1/runs/${detail.id}/audio/file?v=${audio.ready_id ?? audio.id}&download=1`}
        title={AUDIO_DOWNLOAD_HINT}
        download
        className="text-[var(--blue)] underline underline-offset-4"
      >
        download the narration
      </a>
    ) : detail && videoVoiceoverReady ? (
      <a
        href={`/api/v1/runs/${detail.id}/audio/file?v=video-${video?.id ?? "latest"}&download=1`}
        title={AUDIO_DOWNLOAD_HINT}
        download
        className="text-[var(--blue)] underline underline-offset-4"
      >
        download the video’s voice-over
      </a>
    ) : null;
  const sendsVideo = postFormat === "video" && Boolean(video?.has_final);
  const sendsAudio = postFormat === "audio" && Boolean(audio?.has_audio);
  // A video post needs a video and an audio post needs narration; text can always go.
  const formatBlocked =
    postFormat === "video"
      ? !video?.has_final
        ? "Render the video before publishing this as a video post."
        : ""
      : postFormat === "audio" && !audio?.has_audio
        ? "Record the narration before publishing this as an audio post."
        : "";
  const publishPackageLine = formatBlocked
    ? formatBlocked
    : sendsVideo
      ? video?.has_audio
        ? "WordPress gets the article with the video on top, speaking with its voice-over."
        : "WordPress gets the article with a silent video on top. Render it with the voice-over so voice and video go together."
      : sendsAudio
        ? "WordPress gets the article with the narration player on top."
        : `WordPress gets the article alone.${
            audio?.has_audio || videoVoiceoverReady ? " The narration stays here to download." : ""
          }`;
  // The first figure the article shows becomes the post's featured image on WordPress.
  const featuredFigureKey = (() => {
    const ready = new Set(
      (detail?.figures ?? []).filter((figure) => figure.status === "ready").map((figure) => figure.key),
    );
    const markdown = detail?.article?.markdown ?? "";
    for (const match of markdown.matchAll(/!\[[^\]]*\]\(figure:([A-Za-z0-9_-]+)\)/g)) {
      if (ready.has(match[1])) return match[1];
    }
    return null;
  })();
  const featuredFigureLine = featuredFigureKey
    ? `${featuredFigureKey}, the first figure in the article, becomes the featured image.${
        sendsVideo && video?.has_thumbnail ? " A still from the video shows on the player before it plays." : ""
      }`
    : sendsVideo && video?.has_thumbnail
      ? "A still from the video shows on the player and becomes the featured image."
      : "";
  const behindParts = [
    sendsVideo && video?.behind_draft ? "the video" : "",
    sendsAudio && audio?.behind_draft ? "the narration" : "",
  ].filter(Boolean);
  const behindDraftLine = behindParts.length
    ? `${behindParts.join(" and ").replace(/^./, (c) => c.toUpperCase())} ${
        behindParts.length > 1 ? "were" : "was"
      } made from an earlier draft; redo ${behindParts.length > 1 ? "them" : "it"} on the Voice and video tab, or pick another format for this post.`
    : "";
  const publication = detail?.publication ?? null;
  // What actually went to WordPress, as a post format.
  const sentAs = !publication || publication.target === "manual"
    ? ""
    : publication.video_url
      ? " as a video post"
      : publication.audio_url
        ? " as an audio post, narration player on top"
        : " as a text post";
  const publicationLine = !publication
    ? "Not published yet."
    : publication.status === "published"
      ? `Published${publication.target === "manual" ? " (marked by hand)" : " to WordPress"}${sentAs}${
          publication.published_at ? ` on ${formatWhen(publication.published_at)}` : ""
        }.`
      : publication.status === "scheduled"
        ? `Scheduled to go live on WordPress${sentAs} on ${formatWhen(
            publication.published_at ?? "",
          )}. Bloggy counts it as published, and learns from it, once that time passes.`
      : publication.status === "draft"
        ? `Saved as a WordPress draft${sentAs}.`
        : "The last publish attempt failed.";
  // A rejected sign-in is already explained by the readiness line; don't repeat the raw error.
  const showPublicationError = Boolean(
    publication?.status === "failed" && publication.error && wpCheck?.reason !== "auth",
  );
  // The desk bar carries the one thing the editor is being asked to do.
  const deskAction =
    tab === "research" &&
    detail &&
    (detail.status === "research_ready" || detail.status === "article_ready")
      ? {
          label: "Give your verdict",
          onClick: () => {
            setReviewTab(detail.status === "article_ready" ? "draft" : "research");
            window.setTimeout(() => {
              document
                .getElementById("verdict")
                ?.scrollIntoView({ behavior: "smooth", block: "center" });
            }, 60);
          },
        }
      : null;
  const runCategories = taxonomy
    ? taxonomy.categories.map((category) => category.name)
    : Array.from(
        new Set(runs.map((run) => run.category).filter((value): value is string => !!value)),
      ).sort();
  const selectedCategory = taxonomy?.categories.find(
    (category) => category.name === runFilter.category,
  );
  const runTags = runFilter.category && selectedCategory
    ? selectedCategory.tags
    : taxonomy
      ? taxonomy.tags.map((tag) => tag.name)
      : Array.from(new Set(runs.flatMap((run) => run.tags ?? []))).sort();
  const filteredRuns = runs;
  const profileNeedsSetup =
    profile !== null &&
    !profileDismissed &&
    !profile.name.trim() &&
    !profile.about.trim();
  const agentCosts = Object.entries(costsReport?.agents ?? {});
  const maxAgentCost = Math.max(
    0.0001,
    ...agentCosts.map(([, usage]) => usage.cost_usd ?? 0),
  );

  const wireEvents =
    selectedId !== null
      ? events.filter((event) => event.entity_id === String(selectedId))
      : events;

  return (
    <div className="min-h-screen flex flex-col pb-20">
      <header className="border-b border-[var(--rule)]">
        <div className="mx-auto flex w-full max-w-6xl flex-wrap items-center justify-between gap-x-6 gap-y-2 px-6 py-4">
          <div className="flex min-w-0 flex-wrap items-baseline gap-x-8 gap-y-2">
            <button
              type="button"
              onClick={() => setTab("write")}
              title="Go to Write"
              className="serif cursor-pointer text-2xl font-semibold tracking-tight"
            >
              Bloggy
            </button>
            <nav aria-label="Sections" className="flex flex-wrap gap-x-6 gap-y-1 text-sm">
              {(
                [
                  ["write", "Write"],
                  ["research", "Research"],
                  ["activity", "Activity"],
                  ["costs", "Costs"],
                  ["prompts", "Prompts"],
                  ["desk", "Desk"],
                  ["connectors", "Connectors"],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  onClick={() => setTab(key)}
                  aria-current={tab === key ? "page" : undefined}
                  className={`pb-0.5 ${
                    tab === key
                      ? "border-b border-[var(--ink)] text-[var(--ink)]"
                      : "border-b border-transparent text-[var(--muted)] hover:text-[var(--ink)]"
                  }`}
                >
                  {label}
                </button>
              ))}
              <a
                href="https://kizmiz.github.io/bloggy/"
                target="_blank"
                rel="noreferrer"
                title="Bloggy docs: visual tour, user guide and setup"
                className="border-b border-transparent pb-0.5 text-[var(--muted)] hover:text-[var(--ink)]"
              >
                Docs
              </a>
            </nav>
          </div>
          <div className="flex items-center gap-4 text-sm text-[var(--muted)]">
            <ThemeToggle />
            <span className="flex items-center gap-2">
              <span
                className="inline-block h-2 w-2 rounded-full"
                style={{ background: live ? "var(--live)" : "var(--red)" }}
              />
              <span>{live ? "Live" : "Reconnecting"}</span>
            </span>
          </div>
        </div>
      </header>

      {error ? (
        <div className="mx-auto w-full max-w-6xl px-6 pt-4">
          <div className="flex items-start justify-between gap-3 rounded-xl bg-[var(--red)]/8 px-4 py-2.5 text-sm leading-6 text-[var(--red)]">
            <p>{cleanErrorText(error)}</p>
            <button
              onClick={() => setError(null)}
              aria-label="Dismiss error"
              className="shrink-0 text-xs underline underline-offset-4"
            >
              Dismiss
            </button>
          </div>
        </div>
      ) : null}

      {tab === "write" ? (
        <main className="flex-1 flex items-center justify-center px-6 py-16">
          <div className="w-full max-w-2xl -mt-16">
            <h1 className="serif mb-8 text-center text-4xl leading-tight tracking-tight">
              What are we working on?
            </h1>
            {profileNeedsSetup ? (
              <section className="mb-6 rounded-2xl border border-[var(--rule)] bg-[var(--field)] p-5 text-left">
                <div className="flex items-start justify-between gap-4">
                  <div>
                    <h2 className="serif text-xl">First, a little about you</h2>
                    <p className="mt-1 text-sm leading-6 text-[var(--body)]">
                      Bloggy uses this to set the voice and audience of every draft. You can
                      change it later with <code>bloggy profile set</code>.
                    </p>
                  </div>
                </div>
                <div className="mt-4 grid gap-3 sm:grid-cols-2">
                  <label className="flex flex-col gap-1 text-xs text-[var(--muted)]">
                    Your name
                    <input
                      value={profileForm.name}
                      onChange={(event) =>
                        setProfileForm((form) => ({ ...form, name: event.target.value }))
                      }
                      placeholder="Editor"
                      className="rounded-xl border border-[var(--rule)] bg-[var(--paper)] px-3 py-2 text-sm text-[var(--ink)]"
                    />
                  </label>
                  <label className="flex flex-col gap-1 text-xs text-[var(--muted)]">
                    Blog website
                    <input
                      value={profileForm.website}
                      onChange={(event) =>
                        setProfileForm((form) => ({ ...form, website: event.target.value }))
                      }
                      placeholder="https://yourblog.example"
                      className="rounded-xl border border-[var(--rule)] bg-[var(--paper)] px-3 py-2 text-sm text-[var(--ink)]"
                    />
                  </label>
                  <label className="flex flex-col gap-1 text-xs text-[var(--muted)]">
                    Blog publisher
                    <select
                      value={profileForm.publisher}
                      onChange={(event) =>
                        setProfileForm((form) => ({ ...form, publisher: event.target.value }))
                      }
                      className="rounded-xl border border-[var(--rule)] bg-[var(--paper)] px-3 py-2 text-sm text-[var(--ink)]"
                    >
                      <option value="none">None for now</option>
                      <option value="wordpress">WordPress</option>
                    </select>
                  </label>
                  <label className="flex flex-col gap-1 text-xs text-[var(--muted)] sm:col-span-2">
                    What do you write about?
                    <input
                      value={profileForm.about}
                      onChange={(event) =>
                        setProfileForm((form) => ({ ...form, about: event.target.value }))
                      }
                      placeholder="ML systems, developer tools, and how things work"
                      className="rounded-xl border border-[var(--rule)] bg-[var(--paper)] px-3 py-2 text-sm text-[var(--ink)]"
                    />
                  </label>
                </div>
                <div className="mt-4 flex items-center gap-3">
                  <button
                    onClick={saveProfile}
                    disabled={profileBusy}
                    className="rounded-full btn-primary px-4 py-1.5 text-sm disabled:opacity-40"
                  >
                    {profileBusy ? "Saving…" : "Save and start writing"}
                  </button>
                  <button
                    onClick={() => setProfileDismissed(true)}
                    className="text-sm text-[var(--muted)] underline underline-offset-4"
                  >
                    Skip for now
                  </button>
                </div>
              </section>
            ) : null}
            <Composer busy={busy} onSubmit={startRun} />
            {learning && learning.waiting > 0 && learning.run_id !== null ? (
              <p className="mt-3 flex flex-wrap items-center justify-center gap-x-2 gap-y-1 text-xs text-[var(--body)]">
                <span>
                  {plural(learning.waiting, "decision")} from your latest runs{" "}
                  {learning.waiting === 1 ? "is" : "are"} waiting to be learned from. The agents
                  will not use {learning.waiting === 1 ? "it" : "them"} until the instructions
                  are updated.
                </span>
                <button
                  type="button"
                  onClick={() => void updateInstructions()}
                  disabled={learningBusy}
                  className="rounded-full border border-[var(--rule)] px-3 py-1 text-xs text-[var(--ink)] hover:border-[var(--live)] disabled:opacity-40"
                >
                  {learningBusy ? "Updating…" : "Update instructions now"}
                </button>
              </p>
            ) : null}
          </div>
        </main>
      ) : null}

      {tab === "research" ? (
        <div className="mx-auto w-full max-w-6xl flex-1 grid md:grid-cols-[280px_1fr]">
          <aside className="px-6 py-8 md:sticky md:top-0 md:max-h-[calc(100vh-5rem)] md:self-start md:overflow-y-auto">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm text-[var(--muted)]">Runs</h2>
              <div className="flex items-center gap-3">
                <button
                  onClick={() => {
                    setCombineMode((prev) => {
                      const next = !prev;
                      if (!next) {
                        setCombinedRunIds([]);
                        setCombinedRunSnapshots({});
                        setCombinedNotice(null);
                      }
                      return next;
                    });
                  }}
                  className={`text-xs underline underline-offset-4 ${
                    combineMode ? "text-[var(--ink)] font-medium" : "text-[var(--muted)] hover:text-[var(--ink)]"
                  }`}
                >
                  {combineMode ? "Done" : "Combine"}
                </button>
                <button
                  onClick={() => setTab("write")}
                  className="text-sm text-[var(--blue)] underline underline-offset-4"
                >
                  New topic
                </button>
              </div>
            </div>
            <div className="mt-3 grid gap-2">
              <select
                aria-label="Filter by category"
                value={runFilter.category}
                onChange={(event) =>
                  setRunFilter((filter) => ({
                    ...filter,
                    category: event.target.value,
                    tag: "",
                  }))
                }
                className="rounded-xl border border-[var(--rule)] bg-[var(--field)] px-2.5 py-1.5 text-xs text-[var(--body)]"
              >
                <option value="">All categories</option>
                {runCategories.map((category) => (
                  <option key={category} value={category}>
                    {category}
                  </option>
                ))}
              </select>
              <select
                aria-label="Filter by tag"
                value={runFilter.tag}
                onChange={(event) =>
                  setRunFilter((filter) => ({ ...filter, tag: event.target.value }))
                }
                className="rounded-xl border border-[var(--rule)] bg-[var(--field)] px-2.5 py-1.5 text-xs text-[var(--body)]"
              >
                <option value="">All tags</option>
                {runTags.map((tag) => (
                  <option key={tag} value={tag}>
                    {tag}
                  </option>
                ))}
              </select>
            </div>
            <div
              role="tablist"
              aria-label="Run views"
              className="mt-3 flex justify-between border-b border-[var(--rule)]"
            >
              {(
                [
                  ["active", "Active"],
                  ["reject", "Rejected"],
                  ["published", "Published"],
                  ["", "All"],
                ] as const
              ).map(([value, label]) => {
                const selected = runFilter.verdict === value;
                return (
                  <button
                    key={label}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    onClick={() => setRunFilter((filter) => ({ ...filter, verdict: value }))}
                    className={`-mb-px whitespace-nowrap border-b-2 px-1.5 py-1.5 text-xs ${
                      selected
                        ? "border-[var(--ink)] font-medium text-[var(--ink)]"
                        : "border-transparent text-[var(--muted)] hover:text-[var(--ink)]"
                    }`}
                  >
                    {label}
                  </button>
                );
              })}
            </div>
            <ul className="mt-4 space-y-2">
              {filteredRuns.length === 0 ? (
                <li className="text-sm text-[var(--body)]">No runs match.</li>
              ) : (
                filteredRuns.map((run) => {
                  const hasBrief = !["queued", "researching", "failed"].includes(run.status);
                  const checked = combinedRunIds.includes(run.id);
                  return (
                    <li key={run.id} className="flex items-start gap-2">
                      {combineMode ? (
                        <input
                          type="checkbox"
                          aria-label={`Select run #${run.id} for combined research feedback`}
                          disabled={!hasBrief}
                          checked={checked}
                          onChange={() => toggleCombinedRun(run.id)}
                          className="mt-3 h-3.5 w-3.5 shrink-0 accent-[var(--ink)] disabled:opacity-30"
                        />
                      ) : null}
                      <button
                        onClick={() => {
                          setSelectedId(run.id);
                          setConfirmDelete(false);
                        }}
                        className={`min-w-0 flex-1 rounded-xl text-left px-3 py-2 ${
                          selectedId === run.id
                            ? "bg-[var(--band)]"
                            : "hover:bg-[var(--band)]/60"
                        }`}
                      >
                        <span className="line-clamp-3 text-sm leading-5" title={run.topic}>
                          {run.title || run.topic}
                        </span>
                        {run.category || (run.tags ?? []).length ? (
                          <span className="mt-0.5 block truncate text-[11px] text-[var(--muted)]">
                            {[run.category, ...(run.tags ?? []).slice(0, 3)]
                              .filter(Boolean)
                              .join(", ")}
                          </span>
                        ) : null}
                        <span
                          className={`mt-0.5 block text-xs ${
                            run.status === "research_ready"
                              ? "text-[var(--blue)]"
                              : run.status === "failed"
                                ? "text-[var(--red)]"
                                : "text-[var(--muted)]"
                          }`}
                        >
                          {STATUS_LABEL[run.status] ?? run.status}
                        </span>
                        {run.published || run.has_audio || run.has_video ? (
                          <span className="mt-1 flex flex-wrap gap-1">
                            {run.published ? (
                              <span className="rounded-full bg-[var(--live)]/10 px-1.5 py-px text-[11px] text-[var(--live)]">
                                Published
                              </span>
                            ) : null}
                            {run.has_audio ? (
                              <span className="rounded-full bg-[var(--band)] px-1.5 py-px text-[11px] text-[var(--body)]">
                                Narration
                              </span>
                            ) : null}
                            {run.has_video ? (
                              <span className="rounded-full bg-[var(--band)] px-1.5 py-px text-[11px] text-[var(--body)]">
                                Video
                              </span>
                            ) : null}
                          </span>
                        ) : null}
                      </button>
                    </li>
                  );
                })
              )}
            </ul>
          </aside>

          <main className="min-w-0 border-[var(--rule)] px-6 py-8 md:border-l md:px-10">
            {combineMode || combinedRunIds.length >= 2 ? (
              <section
                aria-label="Combined research feedback"
                className="mb-8 rounded-2xl border border-[var(--rule)] bg-[var(--field)] p-5"
              >
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <h2 className="serif text-xl">Combined research feedback</h2>
                  <span className="text-xs text-[var(--muted)]">
                    {combinedRunIds.length} research{" "}
                    {combinedRunIds.length === 1 ? "run" : "runs"} selected
                  </span>
                </div>
                <p className="mt-1 text-sm text-[var(--body)]">
                  Select 2 or more research runs on the left to record one weighted editorial lesson
                  across all of them, or accept/reject them together.
                </p>
                {selectedCombinedRuns.length ? (
                  <div className="mt-3 flex flex-wrap gap-2">
                    {selectedCombinedRuns.map((run) => (
                      <span
                        key={run.id}
                        className="inline-flex items-center gap-1.5 rounded-full border border-[var(--rule)] bg-[var(--paper)] px-3 py-1 text-xs text-[var(--ink)]"
                      >
                        <button
                          type="button"
                          onClick={() => setSelectedId(run.id)}
                          className="hover:underline"
                        >
                          #{run.id} {run.topic.slice(0, 36)}
                        </button>
                        <button
                          type="button"
                          aria-label={`Remove run #${run.id}`}
                          onClick={() => toggleCombinedRun(run.id)}
                          className="text-[var(--muted)] hover:text-[var(--red)]"
                        >
                          ×
                        </button>
                      </span>
                    ))}
                  </div>
                ) : null}
                <CategoryPicker
                  options={researchCategoryOptions}
                  selected={combinedCategories}
                  onToggle={(key) => toggleListItem(setCombinedCategories, key)}
                />
                <textarea
                  rows={2}
                  value={combinedComment}
                  onChange={(event) => setCombinedComment(event.target.value)}
                  placeholder="Combined feedback across the selected research briefs…"
                  className="mt-3 w-full resize-none rounded-2xl border border-[var(--rule)] bg-[var(--paper)] px-4 py-2.5 text-sm leading-6"
                />
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => submitCombinedResearchFeedback("note")}
                    disabled={
                      busy ||
                      combinedRunIds.length < 2 ||
                      (!combinedCategories.length &&
                        !combinedReasons.length &&
                        !combinedComment.trim())
                    }
                    className="rounded-full btn-primary px-4 py-1.5 text-xs disabled:opacity-40"
                  >
                    Save combined feedback
                  </button>
                  {combinedCanAccept ? (
                    <button
                      type="button"
                      onClick={() => submitCombinedResearchFeedback("accept")}
                      disabled={busy}
                      className="rounded-full border border-[var(--rule)] bg-[var(--paper)] px-4 py-1.5 text-xs text-[var(--ink)] hover:border-[var(--live)] disabled:opacity-40"
                    >
                      Accept all &amp; draft
                    </button>
                  ) : null}
                  {combinedCanReject ? (
                    <button
                      type="button"
                      onClick={() => submitCombinedResearchFeedback("reject")}
                      disabled={busy}
                      className="rounded-full btn-danger rounded-full px-4 py-1.5 text-xs disabled:opacity-40"
                    >
                      Reject all selected
                    </button>
                  ) : null}
                  {combinedRunIds.length ? (
                    <button
                      type="button"
                      onClick={() => {
                        setCombinedRunIds([]);
                        setCombinedRunSnapshots({});
                        setCombinedNotice(null);
                      }}
                      className="ml-auto text-xs text-[var(--muted)] underline underline-offset-4"
                    >
                      Clear selection
                    </button>
                  ) : null}
                </div>
                {combinedNotice ? (
                  <p className="mt-2 text-xs text-[var(--live)]">{combinedNotice}</p>
                ) : null}
              </section>
            ) : null}
            {!detail ? (
              <section>
                <h1 className="serif text-4xl leading-tight tracking-tight">Research desk</h1>
                <p className="mt-3 max-w-[52ch] text-[16px] leading-7 text-[var(--body)]">
                  Pick a run on the left, or start a new topic. Each brief waits for your call before
                  the drafter picks up the pen.
                </p>
              </section>
            ) : (
              <article>
                <div className="flex items-center justify-between gap-4">
                  <p className="text-sm text-[var(--muted)]">
                    Run {detail.id}
                    <span className="ml-3">{STATUS_LABEL[detail.status] ?? detail.status}</span>
                    {detail.verdict && detail.verdict_reason ? (
                      <span className="ml-3">Reason: {detail.verdict_reason}</span>
                    ) : null}
                  </p>
                  {confirmDelete ? (
                    <span className="flex items-center gap-2 text-xs text-[var(--muted)]">
                      Delete this run? Its memory is kept.
                      <button
                        onClick={deleteRun}
                        className="btn-danger rounded-full px-3 py-1"
                      >
                        Delete
                      </button>
                      <button
                        onClick={() => setConfirmDelete(false)}
                        className="rounded-full border border-[var(--rule)] px-3 py-1 text-[var(--body)]"
                      >
                        Cancel
                      </button>
                    </span>
                  ) : (
                    <button
                      onClick={() => setConfirmDelete(true)}
                      className="text-xs font-semibold text-[var(--red)] hover:underline"
                    >
                      Delete
                    </button>
                  )}
                </div>
                <h1
                  className={`serif mt-2 max-w-[32ch] leading-tight tracking-tight first-letter:uppercase ${
                    runHeading.length > 90 ? "text-2xl" : "text-4xl"
                  }`}
                >
                  {runHeading}
                </h1>
                {detail.article?.title ? (
                  <p
                    className="mt-2 line-clamp-2 max-w-[70ch] text-sm leading-6 text-[var(--muted)]"
                    title={detail.topic}
                  >
                    Assignment: {detail.topic}
                  </p>
                ) : null}
                {usageEntries.length ? (
                  <details className="mt-2 text-xs text-[var(--muted)]">
                    <summary className="cursor-pointer select-none">
                      Cost so far {money(usageTotal)}
                    </summary>
                    <ul className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
                      {usageEntries.map(([agent, usage]) => (
                        <li key={agent}>
                          {agent} {money(usage.cost_usd)},{" "}
                          {(usage.total_tokens ?? 0).toLocaleString()} tokens
                        </li>
                      ))}
                    </ul>
                  </details>
                ) : null}
                {detail.references.length ? (
                  <div className="mt-2 flex flex-wrap gap-2 text-xs text-[var(--muted)]">
                    {detail.references.map((ref) => (
                      <a
                        key={ref.id}
                        href={ref.url ?? `/api/v1/runs/${detail.id}/references/${ref.id}/file`}
                        target="_blank"
                        rel="noreferrer"
                        title={`Open ${ref.filename}`}
                        className="rounded-full border border-[var(--rule)] px-2.5 py-0.5 hover:border-[var(--ink)] hover:text-[var(--ink)]"
                      >
                        {ref.filename}
                        {ref.has_text === false
                          ? ["image/jpeg", "image/png", "image/gif", "image/webp"].includes(
                              ref.content_type ?? "",
                            )
                            ? " (image)"
                            : ref.content_type === "application/pdf"
                              ? " (pdf)"
                              : " (not readable)"
                          : ""}
                      </a>
                    ))}
                  </div>
                ) : null}

                {running ? (
                  <div className="mt-8 border-t border-[var(--rule)] pt-6">
                    <p className="text-[17px] text-[var(--body)]">
                      {detail.status === "drafting"
                        ? "Drafting the article…"
                        : detail.status === "seo_review"
                          ? "Checking SEO and AEO…"
                          : "Researching the web and drafting a brief…"}
                    </p>
                    <p className="mt-2 text-sm text-[var(--muted)]">
                      This page updates by itself. You can also run{" "}
                      <code>bloggy show {detail.id}</code>.
                    </p>
                  </div>
                ) : null}

                {detail.status === "research_accepted" &&
                (!detail.article || detail.error) ? (
                  <div className="mt-8 rounded-2xl border border-[var(--rule)] bg-[var(--field)] px-4 py-3">
                    {detail.error ? (
                      <div>
                        <p className="text-sm font-medium text-[var(--red)]">Drafting stopped</p>
                        <p className="mt-1 text-sm leading-6 text-[var(--body)]">
                          {cleanErrorText(detail.error)}
                        </p>
                      </div>
                    ) : (
                      <p className="text-sm text-[var(--body)]">
                        Drafting has not started for this run.
                      </p>
                    )}
                    <button
                      onClick={retryDraft}
                      disabled={busy}
                      className="mt-2 rounded-full btn-primary px-4 py-1.5 text-sm disabled:opacity-40"
                    >
                      {detail.error ? "Retry draft" : "Start draft"}
                    </button>
                  </div>
                ) : null}

                {detail.status === "article_rejected" ? (
                  <div className="mt-8 border-l-2 border-[var(--rule)] pl-3">
                    <p className="text-sm text-[var(--body)]">
                      Draft rejected. Redraft it and the drafter will work from your notes and the
                      previous version.
                    </p>
                    <button
                      onClick={() => void redraftArticle()}
                      disabled={busy}
                      className="mt-2 rounded-full btn-primary px-4 py-1.5 text-sm disabled:opacity-40"
                    >
                      Redraft with these notes
                    </button>
                  </div>
                ) : null}

                {detail.status === "article_accepted" && hasArticle ? (
                  <div className="mt-8 border-l-2 border-[var(--rule)] pl-3">
                    <p className="text-sm text-[var(--body)]">
                      Accepted. Remembered something to add? The drafter adds it and keeps the
                      rest as it is.
                    </p>
                    <button
                      type="button"
                      onClick={() => {
                        setReviewTab("draft");
                        window.setTimeout(() => {
                          const box = document.querySelector<HTMLTextAreaElement>(
                            'textarea[aria-label="Draft feedback"]',
                          );
                          box?.scrollIntoView({ behavior: "smooth", block: "center" });
                          box?.focus();
                        }, 60);
                      }}
                      className="mt-2 rounded-full border border-[var(--rule)] px-4 py-1.5 text-sm text-[var(--ink)] hover:border-[var(--ink)]"
                    >
                      Add something and redraft
                    </button>
                  </div>
                ) : null}

                {detail.redo_of ? (
                  <p className="mt-4 text-sm text-[var(--muted)]">
                    Researched again from{" "}
                    <button
                      onClick={() => setSelectedId(detail.redo_of ?? null)}
                      className="text-[var(--blue)] underline underline-offset-4"
                    >
                      #{detail.redo_of}
                    </button>
                    , with your rejection notes.
                  </p>
                ) : null}

                {detail.status === "research_rejected" ? (
                  <div className="mt-8 border-l-2 border-[var(--rule)] pl-3">
                    <p className="text-sm text-[var(--body)]">
                      Brief rejected. Research it again and the researcher will see your notes
                      and skip the sources you rejected.
                    </p>
                    {detail.redone_as ? (
                      <button
                        onClick={() => setSelectedId(detail.redone_as ?? null)}
                        className="mt-2 text-sm text-[var(--blue)] underline underline-offset-4"
                      >
                        Researched again as #{detail.redone_as}
                      </button>
                    ) : (
                      <button
                        onClick={redoResearch}
                        disabled={busy}
                        className="mt-2 rounded-full btn-primary px-4 py-1.5 text-sm disabled:opacity-40"
                      >
                        Research again with these notes
                      </button>
                    )}
                  </div>
                ) : null}

                {detail.status === "failed" ? (
                  <div className="mt-8 border-l-2 border-[var(--red)] pl-3">
                    <p className="text-[var(--red)]">
                      {cleanErrorText(detail.error ?? "The run failed.")}
                    </p>
                    {!detail.brief ? (
                      <button
                        onClick={retryResearch}
                        disabled={busy}
                        className="mt-2 rounded-full btn-primary px-4 py-1.5 text-sm disabled:opacity-40"
                      >
                        Retry research
                      </button>
                    ) : null}
                  </div>
                ) : null}

                {detail.brief || detail.article ? (
                  <div className="mt-8 space-y-8">
                    {hasArticle ? (
                      <div
                        role="tablist"
                        aria-label="Run sections"
                        className="flex flex-wrap gap-2 border-b border-[var(--rule)] pb-2"
                      >
                        {runViews.map((view) => (
                          <button
                            key={view.key}
                            role="tab"
                            aria-selected={runView === view.key}
                            onClick={() => setReviewTab(view.key)}
                            className={`rounded-full px-3.5 py-1 text-sm ${
                              runView === view.key
                                ? "bg-[var(--ink)] text-[var(--paper)]"
                                : "text-[var(--body)] hover:bg-[var(--band)]"
                            }`}
                          >
                            {view.label}
                            {view.count ? (
                              <span
                                title={`${plural(view.count, "feedback note")} recorded`}
                                className="ml-1.5 rounded-full bg-[var(--band)] px-1.5 py-px text-[11px] text-[var(--body)]"
                              >
                                {view.count}
                              </span>
                            ) : null}
                          </button>
                        ))}
                      </div>
                    ) : null}
                    {detail.article && showDraft ? (
                      <section>
                        <div className="flex items-baseline justify-between gap-4">
                          <h2 className="text-sm text-[var(--muted)]">Draft</h2>
                          <span className="flex items-center gap-3 text-xs text-[var(--muted)]">
                            {activeVersion
                              ? `Version ${activeVersion.version} by ${activeVersion.author}`
                              : "Written from the research brief"}
                            {!articleEdit && !running ? (
                              <button
                                type="button"
                                onClick={() => {
                                  setArticleEditNotice(null);
                                  setPendingSelection(null);
                                  setSelectedSectionId("");
                                  setArticleEdit({
                                    title: draftTitle,
                                    markdown: draftMarkdown,
                                    note: "",
                                  });
                                }}
                                title={
                                  activeVersion
                                    ? "Edit starting from this version; saving makes it the current draft"
                                    : "Edit the draft yourself; it is saved as a new version"
                                }
                                className="rounded-full border border-[var(--rule)] px-3 py-1 text-xs text-[var(--ink)] hover:border-[var(--ink)]"
                              >
                                Edit
                              </button>
                            ) : null}
                          </span>
                        </div>
                        {draftTitle && draftTitle !== runHeading ? (
                          <h2 className="serif mt-2 max-w-[30ch] text-3xl leading-tight">
                            {draftTitle}
                          </h2>
                        ) : null}
                        <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-[var(--muted)]">
                          {detail.article.category ? (
                            <span>Category {detail.article.category}</span>
                          ) : null}
                          {detail.article.tags.map((tag) => (
                            <span key={tag} className="rounded-full bg-[var(--band)] px-2 py-0.5">
                              {tag}
                            </span>
                          ))}
                          {seoReview?.score ? (
                            <span
                              title={
                                seoSendBacks
                                  ? "The SEO specialist sent the draft back and reviewed each redraft"
                                  : undefined
                              }
                            >
                              SEO {seoReview.score}/10
                              {seoSendBacks
                                ? `, after ${seoSendBacks === 1 ? "1 redraft" : `${seoSendBacks} redrafts`}`
                                : ""}
                            </span>
                          ) : null}
                          {detail.versions.length > 1 ? (
                            <select
                              aria-label="Draft version"
                              value={versionIndex ?? detail.versions.length - 1}
                              onChange={(event) => setVersionIndex(Number(event.target.value))}
                              className="rounded-full border border-[var(--rule)] bg-[var(--field)] px-2 py-0.5 text-xs"
                            >
                              {detail.versions.map((version, index) => (
                                <option key={version.version} value={index}>
                                  v{version.version} {version.author}
                                </option>
                              ))}
                            </select>
                          ) : null}
                        </div>
                        {articleEditNotice ? (
                          <p role="status" className="mt-3 text-sm text-[var(--live)]">
                            {articleEditNotice}
                          </p>
                        ) : null}
                        {seoReview?.unresolved && seoReview.redraft_note ? (
                          <p className="mt-3 rounded-2xl border border-[var(--rule)] bg-[var(--field)] px-4 py-2.5 text-sm leading-6 text-[var(--body)]">
                            <span className="text-[var(--red)]">
                              The SEO specialist still wanted changes
                              {seoReview.round ? ` after ${plural(seoReview.round, "review")}` : ""}:
                            </span>{" "}
                            {seoReview.redraft_note}
                          </p>
                        ) : null}
                        {pendingSelection ? (
                          <div className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-[var(--blue)] bg-[var(--field)] px-4 py-2 text-xs">
                            <span className="min-w-0 flex-1 truncate text-[var(--body)]">
                              Selected: “{pendingSelection.text}”
                            </span>
                            <div className="flex items-center gap-2">
                              <button
                                type="button"
                                onClick={() => {
                                  setSectionQuote(pendingSelection.text);
                                  setSelectedSectionId(pendingSelection.sectionId ?? "");
                                  setPendingSelection(null);
                                  // The form renders under its section on the next paint.
                                  window.setTimeout(() => {
                                    document
                                      .getElementById("sectional-feedback-panel")
                                      ?.scrollIntoView({ behavior: "smooth", block: "center" });
                                  }, 60);
                                }}
                                className="rounded-full btn-primary px-3 py-1 text-[var(--paper)]"
                              >
                                Give feedback on this passage
                              </button>
                              <button
                                type="button"
                                onClick={() => setPendingSelection(null)}
                                className="text-[var(--muted)] underline underline-offset-2"
                              >
                                Clear
                              </button>
                            </div>
                          </div>
                        ) : null}
                        {articleEdit ? (
                          <form
                            onSubmit={(event) => {
                              event.preventDefault();
                              void saveArticleEdit();
                            }}
                            aria-label="Edit the article"
                            className="mt-4 max-w-[68ch] space-y-3"
                          >
                            <label className="block text-xs text-[var(--muted)]">
                              Title
                              <input
                                value={articleEdit.title}
                                onChange={(event) =>
                                  setArticleEdit((edit) =>
                                    edit ? { ...edit, title: event.target.value } : edit,
                                  )
                                }
                                className="serif mt-1 w-full rounded-xl border border-[var(--rule)] bg-[var(--field)] px-3 py-2 text-xl text-[var(--ink)]"
                              />
                            </label>
                            <label className="block text-xs text-[var(--muted)]">
                              Article (Markdown: sections start with <code>## </code>, figures stay
                              as <code>![alt](figure:fig-1)</code> lines)
                              <textarea
                                value={articleEdit.markdown}
                                onChange={(event) =>
                                  setArticleEdit((edit) =>
                                    edit ? { ...edit, markdown: event.target.value } : edit,
                                  )
                                }
                                rows={Math.min(40, Math.max(16, articleEdit.markdown.split("\n").length + 2))}
                                className="mt-1 w-full resize-y rounded-2xl border border-[var(--rule)] bg-[var(--field)] px-4 py-3 text-[15px] leading-7 text-[var(--ink)]"
                              />
                            </label>
                            <label className="block text-xs text-[var(--muted)]">
                              What did you change, and why? Optional; it teaches the drafter.
                              <input
                                value={articleEdit.note}
                                onChange={(event) =>
                                  setArticleEdit((edit) =>
                                    edit ? { ...edit, note: event.target.value } : edit,
                                  )
                                }
                                placeholder="Tightened the lede so it answers the question first"
                                className="mt-1 w-full rounded-xl border border-[var(--rule)] bg-[var(--field)] px-3 py-2 text-sm text-[var(--ink)]"
                              />
                            </label>
                            <div className="flex flex-wrap items-center gap-3">
                              <button
                                type="submit"
                                disabled={articleEditBusy || !articleEdit.markdown.trim()}
                                className="rounded-full btn-primary px-4 py-1.5 text-sm disabled:opacity-40"
                              >
                                {articleEditBusy ? "Saving…" : "Save as a new version"}
                              </button>
                              <button
                                type="button"
                                onClick={() => setArticleEdit(null)}
                                className="text-sm text-[var(--muted)] underline underline-offset-4 hover:text-[var(--ink)]"
                              >
                                Cancel
                              </button>
                              <span className="text-xs text-[var(--muted)]">
                                Narration, video and a live post made from the old text are marked
                                out of date.
                              </span>
                            </div>
                          </form>
                        ) : !activeVersion && articleSections.some((sec) => sec.markdown) ? (
                          <div className="mt-4 max-w-[68ch] space-y-2">
                            {articleSections.map((sec) => {
                              const isSelected = selectedSectionId === sec.id;
                              const secMarkdown = sec.markdown.replace(/^\s*#\s+.*\n+/, "");
                              return (
                                <div
                                  key={sec.id}
                                  onMouseUp={(event) =>
                                    handleDraftTextSelection(sec.id, event)
                                  }
                                  className={`group rounded-2xl border px-4 py-2 transition-colors ${
                                    isSelected
                                      ? "border-[var(--blue)] bg-[var(--field)]"
                                      : "border-transparent hover:border-[var(--rule)]"
                                  }`}
                                >
                                  <div className="flex justify-end">
                                    <button
                                      type="button"
                                      aria-expanded={isSelected}
                                      aria-label={
                                        isSelected
                                          ? `Close feedback on ${sec.heading}`
                                          : `Feedback on section ${sec.heading}`
                                      }
                                      onClick={() => setSelectedSectionId(isSelected ? "" : sec.id)}
                                      className={`rounded-full border px-2.5 py-0.5 text-[11px] transition-opacity ${
                                        isSelected
                                          ? "border-[var(--blue)] bg-[var(--blue)] text-[var(--on-accent)]"
                                          : "border-[var(--rule)] text-[var(--muted)] opacity-75 group-hover:opacity-100 hover:border-[var(--ink)] hover:text-[var(--ink)]"
                                      }`}
                                    >
                                      {isSelected ? "Close feedback" : "Feedback on section"}
                                    </button>
                                  </div>
                                  <div className="text-[17px] leading-8 text-[var(--body)] [&_a]:text-[var(--blue)] [&_a]:underline [&_blockquote]:border-l-2 [&_blockquote]:border-[var(--blue)] [&_blockquote]:pl-4 [&_code]:font-mono [&_code]:text-sm [&_h1]:serif [&_h1]:mt-4 [&_h1]:text-3xl [&_h2]:serif [&_h2]:mt-3 [&_h2]:text-2xl [&_h3]:mt-4 [&_h3]:text-lg [&_li]:my-1 [&_ol]:my-3 [&_ol]:list-decimal [&_ol]:pl-6 [&_p]:my-3 [&_ul]:my-3 [&_ul]:list-disc [&_ul]:pl-6">
                                    <ArticleMarkdown
                                      markdown={secMarkdown}
                                      runId={detail.id}
                                      figures={detail.figures ?? []}
                                      onRemake={(key) => void remakeFigure(key)}
                                    />
                                  </div>
                                  {isSelected ? (
                                    <div
                                      id="sectional-feedback-panel"
                                      className="mt-2 border-t border-[var(--rule)] pb-2 pt-3"
                                    >
                                      {sectionFeedbackForm}
                                    </div>
                                  ) : null}
                                </div>
                              );
                            })}
                          </div>
                        ) : (
                          <div
                            onMouseUp={(event) =>
                              handleDraftTextSelection(undefined, event)
                            }
                            className="mt-4 max-w-[68ch] text-[17px] leading-8 text-[var(--body)] [&_a]:text-[var(--blue)] [&_a]:underline [&_blockquote]:border-l-2 [&_blockquote]:border-[var(--blue)] [&_blockquote]:pl-4 [&_code]:font-mono [&_code]:text-sm [&_h1]:serif [&_h1]:mt-8 [&_h1]:text-3xl [&_h2]:serif [&_h2]:mt-8 [&_h2]:text-2xl [&_h3]:mt-6 [&_h3]:text-lg [&_li]:my-1 [&_ol]:my-4 [&_ol]:list-decimal [&_ol]:pl-6 [&_p]:my-4 [&_ul]:my-4 [&_ul]:list-disc [&_ul]:pl-6"
                          >
                            <ArticleMarkdown
                              markdown={draftMarkdown}
                              runId={detail.id}
                              figures={detail.figures ?? []}
                              onRemake={(key) => void remakeFigure(key)}
                            />
                          </div>
                        )}
                        {detail.article.summary ? (
                          <p className="mt-6 max-w-[62ch] border-t border-[var(--rule)] pt-4 text-sm text-[var(--muted)]">
                            {detail.article.summary}
                          </p>
                        ) : null}
                        {(detail.figures ?? []).length ? (
                          <section
                            aria-label="Figures"
                            className="mt-4 max-w-[68ch] border-t border-[var(--rule)] pt-4"
                          >
                            <h2 className="text-sm text-[var(--muted)]">Figures</h2>
                            <p className="mt-1 text-xs text-[var(--muted)]">
                              The drafter asked for these. Pictures come from the image model;
                              anything with numbers or maths is drawn with Manim.
                            </p>
                            <ul className="mt-3 space-y-3">
                              {(detail.figures ?? []).map((figure) => {
                                const working =
                                  figure.status === "generating" || figureBusy === figure.key;
                                return (
                                  <li
                                    key={figure.key}
                                    className="rounded-2xl border border-[var(--rule)] bg-[var(--field)] px-4 py-3"
                                  >
                                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                                      <span className="text-sm text-[var(--ink)]">
                                        {figure.alt || figure.key}
                                      </span>
                                      <span className="text-xs text-[var(--muted)]">
                                        {figure.engine === "manim"
                                          ? "Drawn with Manim"
                                          : `Image model ${figure.model || "pending"}`}
                                        {figure.status === "ready"
                                          ? ""
                                          : figure.status === "failed"
                                            ? ", failed"
                                            : figure.status === "generating"
                                              ? ", being made"
                                              : ", waiting"}
                                      </span>
                                    </div>
                                    {figure.status === "failed" && figure.error ? (
                                      <InlineError className="mt-2" message={figure.error} />
                                    ) : null}
                                    {figure.engine === "image" ? (
                                      <label className="mt-2 block text-xs text-[var(--muted)]">
                                        Prompt for {figure.key}
                                        <textarea
                                          rows={2}
                                          value={figurePrompts[figure.key] ?? figure.prompt}
                                          onChange={(event) =>
                                            setFigurePrompts((prompts) => ({
                                              ...prompts,
                                              [figure.key]: event.target.value,
                                            }))
                                          }
                                          className="mt-1 w-full resize-y rounded-xl border border-[var(--rule)] bg-[var(--paper)] px-3 py-2 text-sm leading-6 text-[var(--ink)]"
                                        />
                                      </label>
                                    ) : null}
                                    <div className="mt-2 flex flex-wrap items-center gap-3 text-xs">
                                      <button
                                        type="button"
                                        onClick={() => void remakeFigure(figure.key)}
                                        disabled={working}
                                        className="rounded-full border border-[var(--rule)] bg-[var(--paper)] px-3 py-1 text-[var(--ink)] disabled:opacity-40"
                                      >
                                        {working
                                          ? "Making…"
                                          : figure.engine === "manim"
                                            ? `Draw ${figure.key} again`
                                            : `Make ${figure.key} again`}
                                      </button>
                                      {figure.status === "ready" && figure.has_file ? (
                                        <a
                                          href={figureUrl(detail.id, figure, true)}
                                          download
                                          className="text-[var(--blue)] underline underline-offset-4"
                                        >
                                          Download {figure.key}
                                        </a>
                                      ) : null}
                                      {figure.cost_usd ? (
                                        <span className="text-[var(--muted)]">
                                          ${figure.cost_usd.toFixed(3)}
                                        </span>
                                      ) : null}
                                    </div>
                                    {/* Notes teach the drafter which figures to ask for and how. */}
                                    <ul className="mt-2">
                                      <SectionNote
                                        runId={detail.id}
                                        block={{ id: figure.key, heading: `figure ${figure.key}` }}
                                        targetType="figure"
                                        categories={draftCategoryOptions}
                                        onSent={() => loadDetail(detail.id)}
                                      />
                                    </ul>
                                  </li>
                                );
                              })}
                            </ul>
                          </section>
                        ) : null}
                        {detail.brief ? (
                          <div className="mt-4 border-t border-[var(--rule)] pt-4">
                            <h2 className="text-sm text-[var(--muted)]">Category and tags</h2>
                            <BriefScopeForm
                              category={briefScopes.category}
                              tags={briefScopes.tags}
                              busy={busy}
                              onChange={setBriefScopes}
                              onSave={saveBriefScopes}
                            />
                          </div>
                        ) : null}
                      </section>
                    ) : null}

                    {detail.article && showMedia ? (
                      <section>
                        <h2 className="text-sm text-[var(--muted)]">How this post goes out</h2>
                        <div className="mt-3">
                          <PostFormatPicker
                            value={postFormat}
                            chosen={postFormatChosen}
                            busy={postFormatBusy}
                            states={formatStates}
                            onChange={(next) => void choosePostFormat(next)}
                            reason={detail.post_format_reason}
                          />
                        </div>
                        <p className="mt-3 text-xs text-[var(--body)]">
                          {audio?.has_audio || videoVoiceoverReady ? (
                            <>
                              Whatever the format, {audioDownload} as an MP3 tagged for a
                              podcast host.
                            </>
                          ) : (
                            "Once there is narration or a voiced video, its audio can be downloaded as a tagged MP3 for a podcast host."
                          )}
                        </p>
                      </section>
                    ) : null}

                    {detail.article && showMedia ? (
                      <section
                        id="audio-narration"
                        className="scroll-mt-6 border-t border-[var(--rule)] pt-6"
                      >
                        <div className="flex items-baseline justify-between gap-4">
                          <h2 className="text-sm text-[var(--muted)]">Audio narration</h2>
                          {audio ? (
                            <span className="text-xs text-[var(--muted)]">
                              {audio.status} {audio.chars} chars
                            </span>
                          ) : null}
                        </div>
                        <div className="mt-3 flex flex-wrap items-end gap-3">
                          <span className="flex items-center gap-2 rounded-xl border border-[var(--rule)] bg-[var(--field)] px-3 py-2 text-sm text-[var(--ink)]">
                            {!ttsVoices?.provider || ttsVoices.provider === "elevenlabs" ? (
                              <ElevenLabsIcon size={18} />
                            ) : null}
                            {ttsProviderName}
                          </span>
                          {voiceOptions.length ? (
                            <label className="flex flex-col gap-1 text-xs text-[var(--muted)]">
                              Voice
                              <select
                                value={audioVoice}
                                onChange={(event) => {
                                  const next = event.target.value;
                                  setAudioVoice(next);
                                  // Voice and video go together: the voice-over follows.
                                  if (voiceOptions.some((v) => v.id === next)) setVideoVoiceId(next);
                                }}
                                className="rounded-xl border border-[var(--rule)] bg-[var(--field)] px-3 py-2 text-sm text-[var(--ink)]"
                              >
                                {audioVoice && !voiceOptions.some((v) => v.id === audioVoice) ? (
                                  <option value={audioVoice}>{audioVoice}</option>
                                ) : null}
                                {!audioVoice ? <option value="">Choose a voice</option> : null}
                                {voiceOptions.map((v) => (
                                  <option key={v.id} value={v.id}>
                                    {v.name || v.id}
                                  </option>
                                ))}
                              </select>
                            </label>
                          ) : (
                            <label className="flex flex-col gap-1 text-xs text-[var(--muted)]">
                              Voice id
                              <input
                                value={audioVoice}
                                onChange={(event) => setAudioVoice(event.target.value)}
                                placeholder="voice id"
                                className="rounded-xl border border-[var(--rule)] bg-[var(--field)] px-3 py-2 text-sm text-[var(--ink)]"
                              />
                            </label>
                          )}
                          <button
                            onClick={() => setTab("connectors")}
                            className="pb-2 text-xs text-[var(--blue)] underline underline-offset-4"
                          >
                            Manage in Connectors
                          </button>
                          {audioVoice ? (
                            <button
                              type="button"
                              onClick={() => void previewVoice()}
                              disabled={voicePreviewBusy}
                              title="Play a short sample in this voice"
                              className="pb-2 text-xs text-[var(--blue)] underline underline-offset-4 disabled:opacity-40"
                            >
                              {voicePreviewBusy ? "Playing…" : "Hear this voice"}
                            </button>
                          ) : null}
                          {audioVoice && audioVoice !== defaultVoice ? (
                            <button
                              type="button"
                              onClick={() => void saveDefaultVoice()}
                              disabled={voiceDefaultBusy}
                              title="Narration and video voice-overs start with this voice"
                              className="pb-2 text-xs text-[var(--blue)] underline underline-offset-4 disabled:opacity-40"
                            >
                              {voiceDefaultBusy ? "Saving…" : "Use this voice by default"}
                            </button>
                          ) : null}
                          {voiceDefaultNotice ? (
                            <span role="status" className="pb-2 text-xs text-[var(--live)]">
                              {voiceDefaultNotice}
                            </span>
                          ) : null}
                        </div>
                        {voicePreviewUrl ? (
                          <audio controls src={voicePreviewUrl} className="mt-2 w-full rounded-xl" />
                        ) : null}
                        <label className="mt-3 block text-xs text-[var(--muted)]">
                          Narration script
                          <textarea
                            rows={6}
                            value={audioScript}
                            onChange={(event) => setAudioScript(event.target.value)}
                            placeholder="Generate a script from the article, then edit it before synthesis."
                            className="mt-1 w-full resize-y rounded-2xl border border-[var(--rule)] bg-[var(--field)] px-4 py-3 text-sm leading-6 text-[var(--ink)]"
                          />
                        </label>
                        <div className="mt-2 flex flex-wrap items-center gap-2">
                          <button
                            onClick={generateAudioScript}
                            disabled={busy}
                            className="rounded-full border border-[var(--rule)] px-4 py-1.5 text-sm text-[var(--body)] disabled:opacity-40"
                          >
                            Generate script
                          </button>
                          <button
                            onClick={saveAudioScript}
                            disabled={busy || !audioScript.trim()}
                            className="rounded-full border border-[var(--rule)] px-4 py-1.5 text-sm text-[var(--body)] disabled:opacity-40"
                          >
                            Save script
                          </button>
                          <button
                            onClick={synthesizeAudio}
                            disabled={busy || audioActive}
                            className="rounded-full btn-primary px-4 py-1.5 text-sm disabled:opacity-40"
                          >
                            {audioActive ? "Synthesizing…" : "Synthesize audio"}
                          </button>
                        </div>
                        {audio?.error ? <InlineError message={audio.error} /> : null}
                        {audio?.has_audio ? (
                          <div className="mt-3">
                            <audio
                              key={audio.ready_id ?? audio.id}
                              controls
                              className="w-full"
                              src={`/api/v1/runs/${detail.id}/audio/file?v=${audio.ready_id ?? audio.id}`}
                            />
                            <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-[var(--muted)]">
                              <span>
                                {[
                                  audio.duration_s ? `${Math.round(audio.duration_s)} seconds` : "",
                                  audio.cost_usd ? `cost $${audio.cost_usd.toFixed(4)}` : "",
                                ]
                                  .filter(Boolean)
                                  .join(", ")}
                              </span>
                              <a
                                href={`/api/v1/runs/${detail.id}/audio/file?v=${audio.ready_id ?? audio.id}&download=1`}
                                title={AUDIO_DOWNLOAD_HINT}
                                download
                                className="text-[var(--blue)] underline underline-offset-4"
                              >
                                Download audio
                              </a>
                              {video?.has_audio ? (
                                <span className="text-[var(--live)]">
                                  Also the video’s voice-over
                                </span>
                              ) : null}
                            </p>
                          </div>
                        ) : null}
                        {audio && (audio.script || audio.has_audio) ? (
                          <ul className="mt-3">
                            <SectionNote
                              runId={detail.id}
                              block={{ id: String(audio.id), heading: "Narration script" }}
                              targetType="audio"
                              categories={draftCategoryOptions}
                              onSent={() => loadDetail(detail.id)}
                            />
                          </ul>
                        ) : null}
                      </section>
                    ) : null}

                    {detail.article && showMedia ? (
                      <section className="border-t border-[var(--rule)] pt-6">
                        <div className="flex items-baseline justify-between gap-4">
                          <h2 className="text-sm text-[var(--muted)]">Storyboard and video</h2>
                          {video ? (
                            <span className="text-xs text-[var(--muted)]">
                              {video.status} {video.progress}%
                            </span>
                          ) : null}
                        </div>

                        {storyboardScenes.length ? (
                          <ol className="mt-3 space-y-3">
                            {storyboardScenes.map((scene, index) => (
                              <li
                                key={scene.id || index}
                                className="rounded-2xl border border-[var(--rule)] bg-[var(--field)] px-4 py-3"
                              >
                                <div className="flex items-baseline justify-between gap-3">
                                  <div className="flex flex-wrap items-center gap-2">
                                    <p className="text-[15px] font-medium">
                                      {index + 1}. {scene.heading}
                                    </p>
                                    {scene.kind ? (
                                      <span className="rounded-full bg-[var(--band)] px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide text-[var(--muted)]">
                                        {scene.kind}
                                      </span>
                                    ) : null}
                                  </div>
                                  <span className="shrink-0 text-xs text-[var(--muted)]">
                                    {Math.round(scene.duration)}s
                                  </span>
                                </div>
                                {scene.narration ? (
                                  <p className="mt-1 text-sm leading-6 text-[var(--body)]">
                                    {scene.narration}
                                  </p>
                                ) : null}
                                {scene.visual ? (
                                  <p className="mt-1 text-xs leading-5 text-[var(--muted)]">
                                    Visual: {scene.visual}
                                  </p>
                                ) : null}
                                {scene.kind === "quiz" && scene.question ? (
                                  <div className="mt-2 rounded-xl border border-[var(--rule)] bg-[var(--paper)] px-3 py-2 text-xs">
                                    <p className="font-medium text-[var(--ink)]">
                                      Pause &amp; predict: {scene.question}
                                    </p>
                                    {scene.items?.length ? (
                                      <div className="mt-1.5 flex flex-wrap gap-1.5">
                                        {scene.items.map((opt, optIdx) => (
                                          <span
                                            key={`${opt}-${optIdx}`}
                                            className={`rounded-full px-2.5 py-0.5 ${
                                              scene.answer_index === optIdx
                                                ? "bg-[var(--live)]/15 font-medium text-[var(--live)]"
                                                : "bg-[var(--band)] text-[var(--body)]"
                                            }`}
                                          >
                                            {String.fromCharCode(65 + optIdx)}. {opt}
                                            {scene.answer_index === optIdx ? " ✓" : ""}
                                          </span>
                                        ))}
                                      </div>
                                    ) : null}
                                  </div>
                                ) : null}
                                {scene.kind === "graph" && scene.series?.length ? (
                                  <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-[var(--muted)]">
                                    <span>
                                      Axes: {scene.x_label || "x"} vs {scene.y_label || "y"}
                                    </span>
                                    {scene.series.map((s, sIdx) => (
                                      <span
                                        key={`${s.label || sIdx}-${sIdx}`}
                                        className="rounded bg-[var(--band)] px-2 py-0.5 text-[var(--body)]"
                                      >
                                        {s.label || `Series ${sIdx + 1}`} (
                                        {s.points?.length ?? 0} pts)
                                      </span>
                                    ))}
                                  </div>
                                ) : null}
                                {scene.kind === "numberline" && scene.values?.length ? (
                                  <p className="mt-1.5 text-xs text-[var(--muted)]">
                                    Values: [{scene.values.join(", ")}]
                                    {scene.marker != null ? `, marker at ${scene.marker}` : ""}
                                    {scene.marker_after != null
                                      ? ` → ${scene.marker_after}`
                                      : ""}
                                  </p>
                                ) : null}
                                {scene.kind === "flow" && scene.items?.length ? (
                                  <p className="mt-1.5 text-xs text-[var(--muted)]">
                                    Flow: {scene.items.join(" → ")}
                                  </p>
                                ) : null}
                                {scene.equations.length ? (
                                  <div className="mt-2 flex flex-wrap gap-2">
                                    {scene.equations.map((equation) => (
                                      <code
                                        key={equation}
                                        className="rounded bg-[var(--band)] px-2 py-0.5 text-xs"
                                      >
                                        {equation}
                                      </code>
                                    ))}
                                  </div>
                                ) : null}
                                {scene.takeaway || scene.source ? (
                                  <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs">
                                    {scene.takeaway ? (
                                      <span className="font-medium text-[var(--blue)]">
                                        Takeaway: {scene.takeaway}
                                      </span>
                                    ) : (
                                      <span />
                                    )}
                                    {scene.source ? (
                                      <span className="italic text-[var(--muted)]">
                                        Source: {scene.source}
                                      </span>
                                    ) : null}
                                  </div>
                                ) : null}
                                <ul className="mt-2">
                                  <SectionNote
                                    runId={detail.id}
                                    block={{
                                      id: scene.id || String(index),
                                      heading: scene.heading,
                                    }}
                                    targetType="scene"
                                    categories={draftCategoryOptions}
                                    onSent={() => loadDetail(detail.id)}
                                  />
                                </ul>
                              </li>
                            ))}
                          </ol>
                        ) : (
                          <p className="mt-2 text-sm text-[var(--body)]">
                            No storyboard yet. Re-draft the article to get one.
                          </p>
                        )}

                        <div
                          id="video-render"
                          className="mt-5 scroll-mt-6 rounded-2xl border border-[var(--rule)] px-4 py-3"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-3">
                            <div>
                              <p className="text-sm text-[var(--body)]">
                                {video
                                  ? `Video ${video.id} is ${video.status.replace(/_/g, " ")}.`
                                  : "No video rendered yet."}
                              </p>
                              {video?.duration_s ? (
                                <p className="text-xs text-[var(--muted)]">
                                  {Math.round(video.duration_s)} seconds, {plural(video.scene_count, "scene")}
                                </p>
                              ) : null}
                            </div>
                            <div className="flex gap-2">
                              {videoActive ? (
                                <button
                                  onClick={cancelVideo}
                                  className="rounded-full btn-danger rounded-full px-4 py-1.5 text-sm"
                                >
                                  Cancel render
                                </button>
                              ) : (
                                <button
                                  onClick={() => renderVideo("final")}
                                  disabled={
                                    busy ||
                                    !storyboardScenes.length ||
                                    (videoIncludeAudio &&
                                      (!ttsVoices?.connected || !videoVoiceId))
                                  }
                                  className="rounded-full btn-primary px-4 py-1.5 text-sm disabled:opacity-40"
                                >
                                  {video?.status === "ready" ? "Re-render video" : "Render video"}
                                </button>
                              )}
                            </div>
                          </div>

                          <div className="mt-3 flex flex-wrap items-center gap-3 border-t border-[var(--rule)] pt-3 text-xs">
                            <label className="flex cursor-pointer items-center gap-2 text-[var(--body)]">
                              <input
                                type="checkbox"
                                checked={videoIncludeAudio}
                                onChange={(event) => {
                                  const checked = event.target.checked;
                                  setVideoIncludeAudio(checked);
                                  if (
                                    checked &&
                                    (!ttsVoices ||
                                      !ttsVoices.connected ||
                                      !ttsVoices.voices.length)
                                  ) {
                                    void loadTtsVoices();
                                  }
                                }}
                              />
                              <span>Voice-over in sync with the video</span>
                            </label>
                            {postFormat === "video" && !videoIncludeAudio ? (
                              <span className="text-[var(--red)]">
                                This is a video post; without the voice-over it goes out silent.
                              </span>
                            ) : null}
                            {videoIncludeAudio ? (
                              ttsVoicesLoading ? (
                                <span className="text-[var(--muted)]">
                                  Loading voices from connected provider…
                                </span>
                              ) : ttsVoices?.connected && ttsVoices.voices.length ? (
                                <div className="flex flex-wrap items-center gap-2">
                                  <select
                                    value={videoVoiceId}
                                    onChange={(event) => setVideoVoiceId(event.target.value)}
                                    className="rounded-full border border-[var(--rule)] bg-[var(--field)] px-3 py-1 text-xs text-[var(--ink)]"
                                  >
                                    {ttsVoices.voices.map((v) => (
                                      <option key={v.id} value={v.id}>
                                        {v.name || v.id}
                                      </option>
                                    ))}
                                  </select>
                                  <button
                                    type="button"
                                    onClick={() => void loadTtsVoices()}
                                    className="text-[var(--muted)] underline underline-offset-4"
                                  >
                                    Refresh voices
                                  </button>
                                  {narrationVoiceDiffers && audio ? (
                                    <span className="flex flex-wrap items-center gap-2 text-[var(--muted)]">
                                      The narration uses {voiceName(audio.voice)}.
                                      <button
                                        type="button"
                                        onClick={() => setVideoVoiceId(audio.voice)}
                                        className="text-[var(--blue)] underline underline-offset-4"
                                      >
                                        Use the same voice
                                      </button>
                                    </span>
                                  ) : null}
                                </div>
                              ) : (
                                <div className="flex w-full flex-wrap items-center gap-2">
                                  <InlineError
                                    className="min-w-0 flex-1"
                                    message={
                                      ttsVoices?.error ||
                                      "Connect a TTS provider with an available voice id in Connectors first."
                                    }
                                  />
                                  <button
                                    type="button"
                                    onClick={() => void loadTtsVoices()}
                                    disabled={ttsVoicesLoading}
                                    className="shrink-0 text-[var(--muted)] underline underline-offset-4 disabled:opacity-40"
                                  >
                                    Refresh voices
                                  </button>
                                </div>
                              )
                            ) : null}
                          </div>

                          {videoActive ? (
                            <div className="mt-3 h-1.5 rounded-full bg-[var(--band)]">
                              <div
                                className="h-1.5 rounded-full bg-[var(--blue)]"
                                style={{ width: `${Math.max(2, video?.progress ?? 0)}%` }}
                              />
                            </div>
                          ) : null}

                          {video?.error ? <InlineError message={video.error} /> : null}

                          {video?.has_audio ? (
                            <p className="mt-2 text-xs text-[var(--live)]">
                              This render includes the synced voice-over narration.
                            </p>
                          ) : video?.has_final && !videoActive ? (
                            <p className="mt-2 text-xs text-[var(--muted)]">
                              This render is silent. Turn on the voice-over and render again so
                              the voice and the video go out together
                              {audio?.has_audio ? ", in the narration’s voice" : ""}.
                            </p>
                          ) : null}

                          {video?.has_preview && !video?.has_final ? (
                            <video
                              key={`preview-${video.id}`}
                              controls
                              className="mt-3 w-full rounded-xl"
                              src={`/api/v1/runs/${detail.id}/video/file?kind=preview&v=${video.id}`}
                            />
                          ) : null}

                          {video?.has_final ? (
                            <video
                              key={`final-${video.id}`}
                              controls
                              className="mt-3 w-full rounded-xl"
                              poster={
                                video.has_thumbnail
                                  ? `/api/v1/runs/${detail.id}/video/file?kind=thumbnail&v=${video.id}`
                                  : undefined
                              }
                              src={`/api/v1/runs/${detail.id}/video/file?kind=final&v=${video.id}`}
                            />
                          ) : null}

                          {video?.has_final || storyboardScenes.length ? (
                            <div className="mt-2 flex flex-wrap items-center gap-4">
                              {video?.has_final ? (
                                <a
                                  href={`/api/v1/runs/${detail.id}/video/file?kind=final&v=${video.id}&download=1`}
                                  download
                                  className="inline-block text-xs text-[var(--blue)] underline underline-offset-4"
                                >
                                  Download MP4
                                </a>
                              ) : null}
                              {storyboardScenes.length ? (
                                <a
                                  href={`/api/v1/runs/${detail.id}/video/file?kind=subtitles`}
                                  download
                                  className="inline-block text-xs text-[var(--blue)] underline underline-offset-4"
                                >
                                  Download SRT subtitles
                                </a>
                              ) : null}
                            </div>
                          ) : null}
                        </div>
                      </section>
                    ) : null}

                    {detail.article && showPublish ? (
                      <section>
                        <div className="flex flex-wrap items-baseline justify-between gap-3">
                          <h2 className="text-sm text-[var(--muted)]">Publish to WordPress</h2>
                          <span className="flex flex-wrap items-center gap-3 text-xs">
                            <a
                              href={`/api/v1/runs/${detail.id}/export`}
                              download
                              className="text-[var(--blue)] underline underline-offset-4"
                            >
                              Download Markdown
                            </a>
                            <a
                              href={`/api/v1/runs/${detail.id}/export/bundle`}
                              download
                              title={[
                                "Article, storyboard and metadata",
                                audio?.has_audio ? "narration audio and script" : "",
                                video?.has_final
                                  ? `video${video.has_audio ? " with voice-over" : ""}`
                                  : "",
                              ]
                                .filter(Boolean)
                                .join(", ")}
                              className="text-[var(--blue)] underline underline-offset-4"
                            >
                              Download bundle (.zip)
                            </a>
                          </span>
                        </div>
                        <div className="mt-3 rounded-2xl border border-[var(--rule)] bg-[var(--field)] px-4 py-3">
                          <div className="flex flex-wrap items-center justify-between gap-3">
                            <span className="flex min-w-0 items-center gap-2 text-sm text-[var(--body)]">
                              <WordPressIcon size={20} />
                              {wpStatus?.connected ? (
                                <span className="truncate">
                                  {wpStatus.url || wpStatus.path || "WordPress"}{" "}
                                  <span className="text-[var(--muted)]">
                                    via {wpCliMode ? "WP-CLI" : "REST"}
                                  </span>
                                </span>
                              ) : (
                                "WordPress is not connected."
                              )}
                            </span>
                            <button
                              onClick={() => setTab("connectors")}
                              className="text-xs text-[var(--blue)] underline underline-offset-4"
                            >
                              {wpStatus?.connected ? "Manage in Connectors" : "Connect WordPress"}
                            </button>
                          </div>
                          {wpReadiness ? <div className="mt-2">{wpReadiness}</div> : null}
                          <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-[var(--rule)] pt-3">
                            <button
                              onClick={() => publishArticle("wordpress", "publish")}
                              disabled={busy || Boolean(formatBlocked) || wpLiveBlocked}
                              title={formatBlocked || (wpLiveBlocked ? (wpCheck?.problem ?? undefined) : undefined)}
                              className="btn-approve flex items-center gap-2 rounded-full px-4 py-1.5 text-sm disabled:opacity-40"
                            >
                              <WordPressIcon size={16} />
                              {wpLive ? "Update live post" : wpScheduled ? "Publish now instead" : "Publish live"}
                            </button>
                            {!wpLive ? (
                              <button
                                onClick={() => publishArticle("wordpress", "draft")}
                                disabled={busy || Boolean(formatBlocked) || wpDraftBlocked}
                                title={formatBlocked || (wpDraftBlocked ? (wpCheck?.problem ?? undefined) : undefined)}
                                className="rounded-full border border-[var(--rule)] px-4 py-1.5 text-sm text-[var(--body)] disabled:opacity-40"
                              >
                                {wpScheduled ? "Update the scheduled post" : "Save as WordPress draft"}
                              </button>
                            ) : null}
                            {!wpLive ? (
                              <span className="flex flex-wrap items-center gap-2">
                                <label className="flex items-center gap-2 text-xs text-[var(--muted)]">
                                  {wpScheduled ? "Move to" : "Or schedule for"}
                                  <input
                                    type="datetime-local"
                                    value={publishAt}
                                    onChange={(event) => setPublishAt(event.target.value)}
                                    className="rounded-xl border border-[var(--rule)] bg-[var(--paper)] px-2 py-1 text-sm text-[var(--body)]"
                                  />
                                </label>
                                <button
                                  onClick={() => publishArticle("wordpress", "schedule")}
                                  disabled={busy || Boolean(formatBlocked) || wpLiveBlocked || !publishAt}
                                  title={formatBlocked || (wpLiveBlocked ? (wpCheck?.problem ?? undefined) : undefined)}
                                  className="btn-primary rounded-full px-4 py-1.5 text-sm disabled:opacity-40"
                                >
                                  Schedule
                                </button>
                              </span>
                            ) : null}
                            {detail.publication?.url ? (
                              <a
                                href={detail.publication.url}
                                target="_blank"
                                rel="noreferrer"
                                className="text-sm text-[var(--blue)] underline underline-offset-4"
                              >
                                {detail.publication.status === "published"
                                  ? "View published post"
                                  : detail.publication.status === "scheduled"
                                    ? "Preview the scheduled post"
                                    : "Open WordPress draft"}
                              </a>
                            ) : null}
                          </div>
                          <div className="mt-3 border-t border-[var(--rule)] pt-3">
                            <PostFormatPicker
                              compact
                              value={postFormat}
                              chosen={postFormatChosen}
                              busy={postFormatBusy}
                              states={formatStates}
                              onChange={(next) => void choosePostFormat(next)}
                              reason={detail.post_format_reason}
                            />
                            {audioDownload ? (
                              <p className="mt-1 text-xs text-[var(--body)]">
                                Or {audioDownload} as a tagged MP3 for a podcast host.
                              </p>
                            ) : null}
                          </div>
                          <p className="mt-3 text-sm text-[var(--body)]">{publicationLine}</p>
                          {publication && stalePublicationHint(publication) ? (
                            <p className="mt-1 text-xs text-[var(--muted)]">
                              {stalePublicationHint(publication)}
                            </p>
                          ) : null}
                          {showPublicationError ? (
                            <InlineError message={detail.publication?.error} />
                          ) : null}
                          {publishNotice ? (
                            <p className="mt-2 text-xs text-[var(--live)]">
                              {publishNotice.text}
                              {publishNotice.url ? (
                                <>
                                  {" "}
                                  <a
                                    href={publishNotice.url}
                                    target="_blank"
                                    rel="noreferrer"
                                    className="underline underline-offset-2"
                                  >
                                    Open the post
                                  </a>
                                </>
                              ) : null}
                            </p>
                          ) : null}
                          <p
                            className={`mt-2 text-xs ${
                              formatBlocked ? "text-[var(--red)]" : "text-[var(--muted)]"
                            }`}
                          >
                            {publishPackageLine}
                          </p>
                          {featuredFigureLine ? (
                            <p className="mt-1 text-xs text-[var(--muted)]">{featuredFigureLine}</p>
                          ) : null}
                          {behindDraftLine ? (
                            <p role="status" className="mt-1 text-xs text-[var(--red)]">
                              {behindDraftLine}
                            </p>
                          ) : null}
                        </div>
                        <div className="mt-4 flex flex-wrap items-end gap-2">
                          <label className="flex flex-col gap-1 text-xs text-[var(--muted)]">
                            Published it somewhere else? Paste the link
                            <input
                              value={publishUrl}
                              onChange={(event) => setPublishUrl(event.target.value)}
                              placeholder="https://..."
                              className="w-72 rounded-xl border border-[var(--rule)] bg-[var(--field)] px-3 py-1.5 text-sm"
                            />
                          </label>
                          <button
                            onClick={() => publishArticle("manual", "manual")}
                            disabled={busy || !publishUrl.trim()}
                            className="rounded-full border border-[var(--rule)] px-3 py-1.5 text-xs text-[var(--body)] disabled:opacity-40"
                          >
                            Mark as published
                          </button>
                        </div>
                      </section>
                    ) : null}

                    {detail.article && showPublish ? (
                      <section className="border-t border-[var(--rule)] pt-6">
                        <h2 className="text-sm text-[var(--muted)]">Performance</h2>
                        <div className="mt-3 grid gap-3 sm:grid-cols-4">
                          <label className="flex flex-col gap-1 text-xs text-[var(--muted)]">
                            Views
                            <input
                              inputMode="numeric"
                              value={metricForm.views}
                              onChange={(event) =>
                                setMetricForm((form) => ({ ...form, views: event.target.value }))
                              }
                              className="rounded-xl border border-[var(--rule)] bg-[var(--field)] px-3 py-1.5 text-sm"
                            />
                          </label>
                          <label className="flex flex-col gap-1 text-xs text-[var(--muted)]">
                            Clicks
                            <input
                              inputMode="numeric"
                              value={metricForm.clicks}
                              onChange={(event) =>
                                setMetricForm((form) => ({ ...form, clicks: event.target.value }))
                              }
                              className="rounded-xl border border-[var(--rule)] bg-[var(--field)] px-3 py-1.5 text-sm"
                            />
                          </label>
                          <label className="flex flex-col gap-1 text-xs text-[var(--muted)]">
                            Impressions
                            <input
                              inputMode="numeric"
                              value={metricForm.impressions}
                              onChange={(event) =>
                                setMetricForm((form) => ({
                                  ...form,
                                  impressions: event.target.value,
                                }))
                              }
                              className="rounded-xl border border-[var(--rule)] bg-[var(--field)] px-3 py-1.5 text-sm"
                            />
                          </label>
                          <div className="flex items-end gap-2">
                            <button
                              onClick={() => recordMetrics(false)}
                              disabled={busy}
                              className="rounded-full border border-[var(--rule)] px-3 py-1.5 text-xs text-[var(--body)]"
                            >
                              Save metrics
                            </button>
                            <button
                              onClick={() => recordMetrics(true)}
                              disabled={busy}
                              className="rounded-full border border-[var(--rule)] px-3 py-1.5 text-xs text-[var(--body)]"
                            >
                              Refresh
                            </button>
                          </div>
                        </div>
                        {detail.metrics ? (
                          <p className="mt-2 text-xs text-[var(--muted)]">
                            Latest ({detail.metrics.source}): {detail.metrics.views} views,{" "}
                            {detail.metrics.clicks} clicks, {detail.metrics.impressions}{" "}
                            impressions
                            {detail.metrics.ctr ? `, CTR ${(detail.metrics.ctr * 100).toFixed(2)}%` : ""}
                            {detail.metrics.likes ? `, ${detail.metrics.likes} likes` : ""}
                            {detail.metrics.comments ? `, ${detail.metrics.comments} comments` : ""}
                          </p>
                        ) : null}
                        {metricsNotice ? (
                          <p className="mt-1 text-xs text-[var(--live)]">{metricsNotice}</p>
                        ) : null}

                      </section>
                    ) : null}

                    {detail.article && showPublish ? (
                      <section className="border-t border-[var(--rule)] pt-6">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <h2 className="text-sm text-[var(--muted)]">Edit proposals</h2>
                          <button
                            onClick={generateProposals}
                            disabled={busy}
                            className="rounded-full border border-[var(--rule)] px-4 py-1.5 text-sm text-[var(--body)] disabled:opacity-40"
                          >
                            Ask managing editor
                          </button>
                        </div>
                        <ul className="mt-3 space-y-3">
                          {(detail.proposals ?? []).map((proposal) => (
                            <li
                              key={proposal.id}
                              className="rounded-2xl border border-[var(--rule)] bg-[var(--field)] px-4 py-3"
                            >
                              <div className="flex items-baseline justify-between gap-3">
                                <p className="text-sm font-medium">{proposal.headline}</p>
                                <span className="shrink-0 text-xs text-[var(--muted)]">
                                  {proposal.status}
                                  {proposal.applied_version
                                    ? ` as version ${proposal.applied_version}`
                                    : ""}
                                </span>
                              </div>
                              <p className="mt-1 text-sm leading-6 text-[var(--body)]">
                                {proposal.rationale}
                              </p>
                              {proposal.evidence ? (
                                <p className="mt-1 text-xs text-[var(--muted)]">
                                  Evidence: {proposal.evidence}
                                </p>
                              ) : null}
                              {proposal.status === "proposed" ? (
                                <div className="mt-2 flex gap-2">
                                  <button
                                    onClick={() => applyProposal(proposal.id)}
                                    disabled={busy}
                                    className="rounded-full btn-primary px-3 py-1 text-xs disabled:opacity-40"
                                  >
                                    Apply as new version
                                  </button>
                                  <button
                                    onClick={() => dismissProposal(proposal.id)}
                                    className="rounded-full border border-[var(--rule)] px-3 py-1 text-xs text-[var(--body)]"
                                  >
                                    Dismiss
                                  </button>
                                </div>
                              ) : null}
                            </li>
                          ))}
                        </ul>
                      </section>
                    ) : null}

                    {detail.brief && showResearch ? (
                      <>
                    <section>
                      <h2 className="text-sm text-[var(--muted)]">Category and tags</h2>
                      <BriefScopeForm
                        category={briefScopes.category}
                        tags={briefScopes.tags}
                        busy={busy}
                        onChange={setBriefScopes}
                        onSave={saveBriefScopes}
                      />
                    </section>

                    <section className="border-t border-[var(--rule)] pt-6">
                      <h2 className="text-sm text-[var(--muted)]">Angle</h2>
                      <p className="serif mt-1 max-w-[62ch] text-[21px] leading-[1.55]">
                        {detail.brief.angle}
                      </p>
                      <p className="mt-4 max-w-[62ch] border-l-2 border-[var(--blue)] pl-4 text-[16px] leading-7 text-[var(--body)]">
                        {detail.brief.thesis}
                      </p>
                    </section>

                    {detail.brief.outline.length ? (
                      <section className="border-t border-[var(--rule)] pt-6">
                        <h2 className="text-sm text-[var(--muted)]">Outline</h2>
                        <ol className="mt-3 space-y-1.5">
                          {detail.brief.outline.map((item, index) => (
                            <li key={item} className="flex gap-3 text-[15px] leading-6">
                              <span className="text-[var(--muted)] tabular-nums w-5">
                                {index + 1}
                              </span>
                              <span>{item}</span>
                            </li>
                          ))}
                        </ol>
                      </section>
                    ) : null}

                    {detail.brief.key_claims.length ? (
                      <section className="border-t border-[var(--rule)] pt-6">
                        <h2 className="text-sm text-[var(--muted)]">Key claims</h2>
                        <ul className="mt-3 space-y-3">
                          {detail.brief.key_claims.map((claim) => (
                            <li key={claim.claim} className="text-[15px] leading-6">
                              {claim.claim}
                              {claim.source_urls.map((url) => (
                                <a
                                  key={url}
                                  href={url}
                                  target="_blank"
                                  rel="noreferrer"
                                  className="ml-2 text-sm text-[var(--blue)] underline underline-offset-4"
                                >
                                  source
                                </a>
                              ))}
                            </li>
                          ))}
                        </ul>
                      </section>
                    ) : null}

                    {detail.brief.uncertainties.length ? (
                      <section className="border-t border-[var(--rule)] pt-6">
                        <h2 className="text-sm text-[var(--muted)]">Open questions</h2>
                        <ul className="mt-3 space-y-1.5">
                          {[...detail.brief.open_questions, ...detail.brief.uncertainties].map(
                            (item) => (
                              <li key={item} className="text-[15px] leading-6 text-[var(--body)]">
                                {item}
                              </li>
                            ),
                          )}
                        </ul>
                      </section>
                    ) : null}
                      </>
                    ) : null}

                    {showSources ? (
                    <section className="border-t border-[var(--rule)] pt-6">
                      <h2 className="text-sm text-[var(--muted)]">Sources</h2>
                      <ul className="mt-3 space-y-4">
                        {detail.sources.map((source) => (
                          <li key={source.id} className="flex gap-3">
                            <div className="min-w-0 flex-1">
                              <a
                                href={source.url}
                                target="_blank"
                                rel="noreferrer"
                                className="text-[15px] leading-6 underline underline-offset-4"
                              >
                                {source.title || source.url}
                              </a>
                              <p className="text-xs text-[var(--muted)] break-all">{source.url}</p>
                              {source.snippet ? (
                                <p className="mt-1 text-sm leading-6 text-[var(--body)]">
                                  {source.snippet}
                                </p>
                              ) : null}
                            </div>
                            <div className="flex shrink-0 flex-wrap items-start gap-1.5 pt-0.5">
                              <button
                                onClick={() => toggleSource(source, "accepted")}
                                className={`rounded-full text-xs px-2.5 py-1 border ${
                                  source.status === "accepted"
                                    ? "bg-[var(--live)] text-[var(--on-accent)] border-[var(--live)]"
                                    : "border-[var(--rule)] text-[var(--body)]"
                                }`}
                              >
                                keep
                              </button>
                              <button
                                onClick={() => toggleSource(source, "rejected")}
                                className={`rounded-full text-xs px-2.5 py-1 border ${
                                  source.status === "rejected"
                                    ? "bg-[var(--red)] text-[var(--on-accent)] border-[var(--red)]"
                                    : "border-[var(--rule)] text-[var(--body)]"
                                }`}
                              >
                                drop
                              </button>
                              <button
                                title="Drop and flag this source as inaccurate or unreliable"
                                onClick={() =>
                                  toggleSource(
                                    source,
                                    "rejected",
                                    ["source_unreliable"],
                                    "Source inaccurate or unreliable",
                                  )
                                }
                                className="rounded-full border border-[var(--rule)] px-2.5 py-1 text-xs text-[var(--muted)] hover:border-[var(--red)] hover:text-[var(--red)]"
                              >
                                unreliable
                              </button>
                            </div>
                          </li>
                        ))}
                      </ul>
                    </section>
                    ) : null}

                    {detail.article && showDraft && !inlineSections ? (
                      <section
                        id="sectional-feedback-panel"
                        className="border-t border-[var(--rule)] pt-6"
                      >
                        <h2 className="text-sm text-[var(--muted)]">Feedback on a section</h2>
                        <p className="mt-1 text-[15px] text-[var(--body)]">
                          Pick a section, or highlight a passage in the draft, and say what should
                          change.
                        </p>
                        {articleSections.length ? (
                          <div className="mt-3 flex flex-wrap gap-2">
                            {articleSections.map((sec, index) => (
                              <button
                                key={sec.id}
                                type="button"
                                onClick={() =>
                                  setSelectedSectionId(selectedSectionId === sec.id ? "" : sec.id)
                                }
                                className={`rounded-full border px-3 py-1 text-xs ${
                                  selectedSectionId === sec.id
                                    ? "border-[var(--blue)] bg-[var(--blue)] text-[var(--on-accent)]"
                                    : "border-[var(--rule)] bg-[var(--field)] text-[var(--body)] hover:border-[var(--blue)]"
                                }`}
                              >
                                {index + 1}. {sec.heading}
                              </button>
                            ))}
                          </div>
                        ) : null}
                        {sectionFeedbackForm}
                      </section>
                    ) : null}

                    {detail.article && showDraft && detail.instructions ? (
                      <section className="border-t border-[var(--rule)] pt-6">
                        <details>
                          <summary className="cursor-pointer select-none text-sm text-[var(--muted)]">
                            What the agents were told for this run
                          </summary>
                          <div className="mt-3 grid gap-4 md:grid-cols-4">
                            {(["researcher", "drafter", "seo", "narrator"] as const).map((role) => (
                              <div key={role}>
                                <h3 className="text-xs text-[var(--muted)]">
                                  {ROLE_LABEL[role] ?? role}
                                </h3>
                                {detail.instructions?.[role]?.length ? (
                                  <ul className="mt-1 space-y-1">
                                    {detail.instructions[role].map((instruction) => (
                                      <li
                                        key={instruction.id}
                                        className="text-xs leading-5 text-[var(--body)]"
                                      >
                                        {instruction.text}
                                        {instruction.by_editor ? (
                                          <span className="text-[var(--muted)]">
                                            {" "}
                                            (written by you)
                                          </span>
                                        ) : null}
                                      </li>
                                    ))}
                                  </ul>
                                ) : (
                                  <p className="mt-1 text-xs text-[var(--muted)]">Nothing yet.</p>
                                )}
                              </div>
                            ))}
                          </div>
                        </details>
                      </section>
                    ) : null}

                    {detail.article && showDraft ? (
                      <section id="verdict" className="scroll-mt-6 border-t border-[var(--rule)] pt-6">
                        <div className="flex flex-wrap items-baseline justify-between gap-2">
                          <h2 className="text-sm text-[var(--muted)]">Verdict and feedback</h2>
                          {detail.draft_verdict ? (
                            <span className="text-xs text-[var(--muted)]">
                              Verdict: {detail.draft_verdict.verdict} (weight{" "}
                              {Number(detail.draft_verdict.weight).toFixed(2)})
                            </span>
                          ) : null}
                        </div>
                        <p className="mt-1 text-[15px] text-[var(--body)]">
                          {articleReviewable
                            ? "Accept the draft, or reject it and say why. Notes saved here teach the drafter."
                            : "Add notes on the draft at any time. They teach the drafter."}
                          {seoReview?.summary ? ` ${seoReview.summary}` : ""}
                        </p>

                        <CategoryPicker
                          options={draftCategoryOptions}
                          selected={draftCategories}
                          onToggle={(key) => toggleListItem(setDraftCategories, key)}
                        />

                        {seoSuggestions.length ? (
                          <div className="mt-3 flex flex-wrap gap-2">
                            {seoSuggestions.map((item) => (
                              <button
                                key={item.label}
                                onClick={() => toggleDraftReason(item.label)}
                                title={item.rationale}
                                className={`rounded-full border px-3.5 py-1.5 text-sm ${
                                  draftReasons.includes(item.label)
                                    ? "border-[var(--blue)] bg-[var(--blue)] text-[var(--on-accent)]"
                                    : "border-[var(--rule)] text-[var(--body)] hover:border-[var(--blue)]"
                                }`}
                              >
                                {item.label}
                              </button>
                            ))}
                          </div>
                        ) : null}

                        <textarea
                          rows={2}
                          value={draftComment}
                          onChange={(event) => setDraftComment(event.target.value)}
                          aria-label="Draft feedback"
                          placeholder="What should the drafter change? (optional)"
                          className="mt-3 w-full resize-none rounded-2xl border border-[var(--rule)] bg-[var(--field)] px-4 py-3 text-sm leading-6"
                        />

                        <div className="mt-3 flex flex-wrap gap-3">
                          {articleReviewable ? (
                            <>
                              <button
                                onClick={() => decideArticle("accept")}
                                disabled={busy}
                                className="btn-approve rounded-full px-5 py-2 text-sm disabled:opacity-40"
                              >
                                Accept article
                              </button>
                              <button
                                onClick={() => decideArticle("reject")}
                                disabled={busy}
                                className="btn-danger rounded-full px-5 py-2 text-sm disabled:opacity-40"
                              >
                                Reject article
                              </button>
                            </>
                          ) : null}
                          <button
                            onClick={() => saveStageFeedback("draft")}
                            disabled={
                              busy ||
                              (!draftCategories.length &&
                                !draftReasons.length &&
                                !draftComment.trim())
                            }
                            className="btn-primary rounded-full px-4 py-2 text-sm disabled:opacity-40"
                          >
                            Save draft feedback
                          </button>
                          {detail.status === "article_accepted" ? (
                            <button
                              onClick={() =>
                                void redraftArticle({
                                  note: draftComment,
                                  categories: draftCategories,
                                })
                              }
                              disabled={busy || (!draftComment.trim() && !draftCategories.length)}
                              title="The drafter adds what you wrote and keeps the rest as it is"
                              className="btn-primary rounded-full px-4 py-2 text-sm disabled:opacity-40"
                            >
                              Redraft with this addition
                            </button>
                          ) : null}
                        </div>
                        {detail.status === "article_accepted" ? (
                          <p className="mt-2 text-xs text-[var(--muted)]">
                            Remembered something? Write it above and redraft: the drafter adds it
                            and keeps the rest. The new version comes back for your verdict
                            {detail.publication?.status === "published"
                              ? ", and the Publish tab will say the post needs an update"
                              : ""}
                            .
                          </p>
                        ) : null}

                        <FeedbackHistory
                          items={draftFeedbackList}
                          emptyLabel="No draft-stage feedback recorded yet."
                          onSelectRun={(id) => setSelectedId(id)}
                        />
                      </section>
                    ) : null}

                    {detail.brief && showResearch ? (
                      <section id="verdict" className="scroll-mt-6 border-t border-[var(--rule)] pt-6">
                        <div className="flex flex-wrap items-baseline justify-between gap-2">
                          <h2 className="text-sm text-[var(--muted)]">Verdict and feedback</h2>
                          {detail.research_verdict ? (
                            <span className="text-xs text-[var(--muted)]">
                              Verdict: {detail.research_verdict.verdict} (weight{" "}
                              {Number(detail.research_verdict.weight).toFixed(2)})
                            </span>
                          ) : null}
                        </div>
                        <p className="mt-1 text-[15px] text-[var(--body)]">
                          {reviewable
                            ? "Accept the brief to start the draft, or reject it and say why."
                            : researchRejectable
                              ? "Add notes on the research, or reject the brief to research it again."
                              : "Add notes on the research at any time. They teach the researcher."}
                        </p>

                        <CategoryPicker
                          options={researchCategoryOptions}
                          selected={researchCategories}
                          onToggle={(key) => toggleListItem(setResearchCategories, key)}
                        />

                        {detail.brief.suggested_feedback.length ? (
                          <div className="mt-3 flex flex-wrap gap-2">
                            {detail.brief.suggested_feedback.map((item) => (
                              <button
                                key={item.label}
                                onClick={() => toggleResearchReason(item.label)}
                                title={item.rationale}
                                className={`rounded-full border px-3.5 py-1.5 text-sm ${
                                  researchReasons.includes(item.label)
                                    ? "border-[var(--blue)] bg-[var(--blue)] text-[var(--on-accent)]"
                                    : "border-[var(--rule)] text-[var(--body)] hover:border-[var(--blue)]"
                                }`}
                              >
                                {item.label}
                              </button>
                            ))}
                          </div>
                        ) : null}

                        <textarea
                          rows={2}
                          value={researchComment}
                          onChange={(event) => setResearchComment(event.target.value)}
                          aria-label="Research feedback"
                          placeholder="What should the researcher change? (angle, sources, depth)"
                          className="mt-3 w-full resize-none rounded-2xl border border-[var(--rule)] bg-[var(--field)] px-4 py-3 text-sm leading-6"
                        />

                        <div className="mt-3 flex flex-wrap gap-3">
                          {reviewable ? (
                            <button
                              onClick={() => decide("accept")}
                              disabled={busy}
                              className="rounded-full btn-primary px-5 py-2 text-sm disabled:opacity-40"
                            >
                              Accept research
                            </button>
                          ) : null}
                          {reviewable || researchRejectable ? (
                            <button
                              onClick={() => decide("reject")}
                              disabled={busy}
                              className="btn-danger rounded-full px-5 py-2 text-sm disabled:opacity-40"
                            >
                              Reject research
                            </button>
                          ) : null}
                          <button
                            onClick={() => saveStageFeedback("research")}
                            disabled={
                              busy ||
                              (!researchCategories.length &&
                                !researchReasons.length &&
                                !researchComment.trim())
                            }
                            className="btn-primary rounded-full px-4 py-2 text-sm disabled:opacity-40"
                          >
                            Save research feedback
                          </button>
                        </div>

                        <FeedbackHistory
                          items={researchFeedbackList}
                          emptyLabel="No research-stage feedback recorded yet."
                          onSelectRun={(id) => setSelectedId(id)}
                        />
                      </section>
                    ) : null}
                  </div>
                ) : null}
              </article>
            )}
          </main>
        </div>
      ) : null}

      {tab === "activity" ? (
        <main className="mx-auto w-full max-w-6xl px-6 py-8 flex-1">
          <h1 className="serif text-4xl leading-tight tracking-tight">The wire</h1>
          <p className="mt-2 text-[15px] text-[var(--body)]">
            Everything the newsroom does, one line at a time, newest first.
          </p>
          {events.length === 0 ? (
            <p className="mt-8 text-[15px] text-[var(--body)]">
              Nothing on the wire yet. Start a topic from Write.
            </p>
          ) : (
            <ol className="mt-6 rounded-2xl bg-[var(--field)] px-5 py-3 font-mono text-[12px] leading-6">
              {[...events].reverse().map((event) => (
                <li key={event.id} className="flex gap-4">
                  <span className="w-8 shrink-0 text-right text-[var(--muted)] tabular-nums">
                    {event.id}
                  </span>
                  <span className="w-40 shrink-0 text-[var(--blue)]">{event.type}</span>
                  <span className="truncate text-[var(--body)]">
                    {describeEvent(event, cleanErrorText)}
                  </span>
                </li>
              ))}
            </ol>
          )}
          {health ? (
            <p className="mt-10 text-xs text-[var(--muted)]">
              Ship SLOP. Self-Learning Orchestrated Publishing. Bloggy {health.version}, running
              locally on {health.database}.
            </p>
          ) : null}
        </main>
      ) : null}

      {tab === "costs" ? (
        <main className="mx-auto w-full max-w-6xl px-6 py-8 flex-1">
          <h1 className="serif text-4xl leading-tight tracking-tight">Costs</h1>
          <p className="mt-2 text-[15px] text-[var(--body)]">
            Spend by agent across every run, including deleted ones.
          </p>

          <div className="mt-6 grid gap-4 sm:grid-cols-3">
            <div className="rounded-2xl bg-[var(--field)] p-4">
              <p className="text-xs text-[var(--muted)]">Total spend</p>
              <p className="serif mt-1 text-3xl">{money(costsReport?.totals.cost_usd)}</p>
            </div>
            <div className="rounded-2xl bg-[var(--field)] p-4">
              <p className="text-xs text-[var(--muted)]">Tokens</p>
              <p className="serif mt-1 text-3xl">
                {(costsReport?.totals.total_tokens ?? 0).toLocaleString()}
              </p>
            </div>
            <div className="rounded-2xl bg-[var(--field)] p-4">
              <p className="text-xs text-[var(--muted)]">Runs</p>
              <p className="serif mt-1 text-3xl">{costsReport?.runs.length ?? 0}</p>
            </div>
          </div>

          <h2 className="mt-8 text-sm text-[var(--muted)]">By agent</h2>
          <div className="mt-3 space-y-3">
            {agentCosts.length === 0 ? (
              <p className="text-[15px] text-[var(--body)]">No spend recorded yet.</p>
            ) : (
              agentCosts.map(([agent, usage]) => (
                <div key={agent}>
                  <div className="flex items-baseline justify-between text-sm">
                    <span>{agent}</span>
                    <span className="text-[var(--muted)]">
                      {money(usage.cost_usd)} for {(usage.total_tokens ?? 0).toLocaleString()} tokens
                    </span>
                  </div>
                  <div className="mt-1 h-1.5 rounded-full bg-[var(--band)]">
                    <div
                      className="h-1.5 rounded-full bg-[var(--blue)]"
                      style={{
                        width: `${Math.max(2, ((usage.cost_usd ?? 0) / maxAgentCost) * 100)}%`,
                      }}
                    />
                  </div>
                </div>
              ))
            )}
          </div>

          <h2 className="mt-8 text-sm text-[var(--muted)]">Runs</h2>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="text-xs text-[var(--muted)]">
                <tr className="border-b border-[var(--rule)]">
                  <th className="py-2 pr-4 font-normal">Run</th>
                  <th className="py-2 pr-4 font-normal">Topic</th>
                  <th className="py-2 pr-4 font-normal">Agents</th>
                  <th className="py-2 pr-4 text-right font-normal">Tokens</th>
                  <th className="py-2 text-right font-normal">Cost</th>
                </tr>
              </thead>
              <tbody>
                {(costsReport?.runs ?? []).map((run) => (
                  <tr key={run.id} className="border-b border-[var(--rule)]">
                    <td className="py-2 pr-4 text-[var(--muted)] tabular-nums">#{run.id}</td>
                    <td className="max-w-[32ch] truncate py-2 pr-4">{run.topic}</td>
                    <td className="py-2 pr-4 text-xs text-[var(--muted)]">
                      {Object.keys(run.agents).join(", ")}
                    </td>
                    <td className="py-2 pr-4 text-right tabular-nums">
                      {run.tokens.toLocaleString()}
                    </td>
                    <td className="py-2 text-right tabular-nums">{money(run.cost_usd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </main>
      ) : null}

      {tab === "prompts" ? (
        <main className="mx-auto w-full max-w-6xl px-6 py-8 flex-1">
          <h1 className="serif text-4xl leading-tight tracking-tight">Prompts</h1>
          <p className="mt-2 max-w-[60ch] text-[15px] text-[var(--body)]">
            The instructions Bloggy has learned. Every change is a commit, and checking out an
            earlier one is itself a commit, so nothing is lost.
          </p>
          {learning ? (
            <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
              {learningBusy ? (
                <span className="text-[var(--body)]">Reading your recent decisions…</span>
              ) : learning.waiting > 0 && learning.run_id !== null ? (
                <>
                  <span className="text-[var(--body)]">
                    {plural(learning.waiting, "decision")} since the last update
                    {learning.last?.at ? ` on ${formatWhen(learning.last.at)}` : ""}.
                    {learning.last?.type === "failed"
                      ? ` The last update failed${learning.last.error ? `: ${learning.last.error}` : "."}`
                      : ""}
                  </span>
                  {refinePreview ? null : (
                    <>
                      <button
                        type="button"
                        onClick={() => void updateInstructions()}
                        className="rounded-full btn-primary px-4 py-1.5 text-sm disabled:opacity-40"
                      >
                        {learning.last?.type === "failed"
                          ? "Try the update again"
                          : "Update instructions now"}
                      </button>
                      <button
                        type="button"
                        onClick={() => void previewInstructions()}
                        disabled={refinePreviewBusy}
                        className="rounded-full border border-[var(--rule)] px-4 py-1.5 text-sm text-[var(--body)] disabled:opacity-40"
                      >
                        {refinePreviewBusy
                          ? "Reading your decisions…"
                          : "See what it would change"}
                      </button>
                    </>
                  )}
                </>
              ) : learning.last?.type === "failed" ? (
                <>
                  <span className="text-[var(--red)]">
                    The last update failed{learning.last.error ? `: ${learning.last.error}` : "."}
                  </span>
                  {learning.run_id !== null ? (
                    <button
                      type="button"
                      onClick={() => void updateInstructions()}
                      className="rounded-full btn-primary px-4 py-1.5 text-sm disabled:opacity-40"
                    >
                      Try the update again
                    </button>
                  ) : null}
                </>
              ) : learning.last ? (
                <span className="text-xs text-[var(--muted)]">
                  Up to date with your decisions. Last update {formatWhen(learning.last.at)}
                  {learning.last.type === "refined"
                    ? `: ${learningChangeSummary(learning.last) || "no instructions changed"}`
                    : ""}
                  .
                </span>
              ) : null}
              {learningNotice ? (
                <span role="status" className="text-[var(--live)]">
                  {learningNotice}
                </span>
              ) : null}
            </div>
          ) : null}

          {learning && learning.waiting > 0 && (learning.waiting_decisions ?? []).length ? (
            <details className="mt-2">
              <summary className="cursor-pointer text-xs text-[var(--muted)]">
                Which decisions are waiting
              </summary>
              <ul className="mt-2 space-y-1.5">
                {(learning.waiting_decisions ?? []).map((decision) => (
                  <li
                    key={decision.id}
                    className="flex flex-wrap items-center gap-2 text-sm text-[var(--body)]"
                  >
                    <span className="rounded-full bg-[var(--band)] px-2 py-0.5 text-xs text-[var(--ink)]">
                      {decisionLabel(decision.target_type, decision.verdict)}
                    </span>
                    {decision.comment ? (
                      <span className="min-w-0 flex-1 truncate" title={decision.comment}>
                        {decision.comment}
                      </span>
                    ) : null}
                    <button
                      type="button"
                      onClick={() =>
                        openRun(
                          decision.run_id,
                          decision.stage === "research" ? "research" : "draft",
                        )
                      }
                      title="Open the run this decision was made on"
                      className="text-xs text-[var(--blue)] underline underline-offset-4"
                    >
                      Run {decision.run_id}
                    </button>
                  </li>
                ))}
              </ul>
            </details>
          ) : null}

          {refinePreview ? (
            <div className="mt-4 rounded-2xl border border-[var(--rule)] bg-[var(--field)] px-4 py-3">
              <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                <p className="text-sm text-[var(--ink)]">
                  {refinePreview.operations.length
                    ? "What the next update would do"
                    : "Nothing to change yet"}
                </p>
                <span className="text-xs text-[var(--muted)]">{refinePreview.message}</span>
              </div>
              {refinePreview.operations.length ? (
                <ul className="mt-2 space-y-2">
                  {refinePreview.operations.map((item, index) => (
                    <li key={index} className="text-sm leading-6">
                      <p className="text-xs text-[var(--muted)]">
                        {item.op === "add"
                          ? `New instruction ${instructionAudience(
                              item.agent_role,
                              item.scope_type,
                              item.scope_value,
                            ).replace(/^For/, "for")}`
                          : item.op === "revise"
                            ? `Revise instruction ${item.fragment_id}`
                            : `Retire instruction ${item.fragment_id}`}
                      </p>
                      <p>{item.text || item.current_text}</p>
                      {item.op === "revise" && item.current_text ? (
                        <p className="text-xs text-[var(--muted)]">
                          was: {shorten(item.current_text, 160)}
                        </p>
                      ) : null}
                      {item.rationale ? (
                        <p className="text-xs text-[var(--body)]">why: {item.rationale}</p>
                      ) : null}
                    </li>
                  ))}
                </ul>
              ) : null}
              <div className="mt-3 flex flex-wrap items-center gap-2">
                {refinePreview.operations.length ? (
                  <button
                    type="button"
                    onClick={() => void updateInstructions()}
                    className="rounded-full btn-primary px-4 py-1.5 text-sm disabled:opacity-40"
                  >
                    Update instructions now
                  </button>
                ) : null}
                <button
                  type="button"
                  onClick={() => setRefinePreview(null)}
                  className="rounded-full border border-[var(--rule)] px-4 py-1.5 text-sm text-[var(--body)]"
                >
                  Discard
                </button>
              </div>
            </div>
          ) : null}

          <div className="mt-8 grid gap-10 md:grid-cols-[1fr_1.1fr]">
            <section>
              <h2 className="text-sm text-[var(--muted)]">Active instructions</h2>
              {fragments.length === 0 ? (
                <p className="mt-3 text-[15px] text-[var(--body)]">
                  Nothing learned yet. Reject a brief or comment on a section and it will appear
                  here, or write an instruction yourself below.
                </p>
              ) : (
                <ul className="mt-3 space-y-3">
                  {fragments.map((fragment) => {
                    const editing = editingInstruction?.id === fragment.id;
                    return (
                      <li
                        key={fragment.id}
                        className="rounded-2xl border border-[var(--rule)] bg-[var(--field)] px-4 py-3"
                      >
                        <p className="text-xs text-[var(--muted)]">
                          {instructionAudience(
                            fragment.agent_role,
                            fragment.scope_type,
                            fragment.scope_value,
                          )}
                          {fragment.by_editor ? ", written by you" : ""}
                          {!fragment.by_editor &&
                          lastUpdateChange(learning?.last ?? null, fragment.id) ? (
                            <span className="ml-2 rounded-full bg-[var(--band)] px-2 py-0.5 text-[11px] text-[var(--body)]">
                              {lastUpdateChange(learning?.last ?? null, fragment.id) === "added"
                                ? "added in the last update"
                                : "revised in the last update"}
                            </span>
                          ) : null}
                        </p>
                        {editing ? (
                          <textarea
                            rows={4}
                            value={editingInstruction.text}
                            onChange={(event) =>
                              setEditingInstruction({ id: fragment.id, text: event.target.value })
                            }
                            aria-label={`Instruction ${fragment.id}`}
                            className="mt-2 w-full resize-y rounded-2xl border border-[var(--rule)] bg-[var(--paper)] px-3 py-2 text-[15px] leading-6"
                          />
                        ) : (
                          <p className="mt-1 text-[15px] leading-6">{fragment.text}</p>
                        )}
                        <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
                          {editing ? (
                            <>
                              <button
                                type="button"
                                onClick={() =>
                                  void changeInstruction(
                                    `/api/v1/prompts/fragments/${fragment.id}`,
                                    "PATCH",
                                    { text: editingInstruction.text },
                                  )
                                }
                                disabled={
                                  instructionBusy ||
                                  !editingInstruction.text.trim() ||
                                  editingInstruction.text.trim() === fragment.text.trim()
                                }
                                className="rounded-full btn-primary px-3 py-1 disabled:opacity-40"
                              >
                                Save wording
                              </button>
                              <button
                                type="button"
                                onClick={() => setEditingInstruction(null)}
                                className="rounded-full border border-[var(--rule)] px-3 py-1 text-[var(--body)]"
                              >
                                Cancel
                              </button>
                            </>
                          ) : retiringInstruction === fragment.id ? (
                            <>
                              <span className="text-[var(--muted)]">
                                Agents stop following this. History keeps it.
                              </span>
                              <button
                                type="button"
                                onClick={() =>
                                  void changeInstruction(
                                    `/api/v1/prompts/fragments/${fragment.id}`,
                                    "DELETE",
                                  )
                                }
                                disabled={instructionBusy}
                                className="btn-danger rounded-full px-3 py-1 disabled:opacity-40"
                              >
                                Retire instruction
                              </button>
                              <button
                                type="button"
                                onClick={() => setRetiringInstruction(null)}
                                className="rounded-full border border-[var(--rule)] px-3 py-1 text-[var(--body)]"
                              >
                                Keep it
                              </button>
                            </>
                          ) : (
                            <>
                              <button
                                type="button"
                                onClick={() => void toggleInstructionWhy(fragment.id)}
                                aria-expanded={instructionWhy?.id === fragment.id}
                                aria-label={`Why instruction ${fragment.id} exists`}
                                className="rounded-full border border-[var(--rule)] px-3 py-1 text-[var(--body)] hover:border-[var(--blue)]"
                              >
                                {instructionWhy?.id === fragment.id ? "Hide why" : "Why?"}
                              </button>
                              <button
                                type="button"
                                onClick={() => {
                                  setRetiringInstruction(null);
                                  setEditingInstruction({ id: fragment.id, text: fragment.text });
                                }}
                                aria-label={`Edit instruction ${fragment.id}`}
                                className="rounded-full border border-[var(--rule)] px-3 py-1 text-[var(--body)] hover:border-[var(--blue)]"
                              >
                                Edit
                              </button>
                              <button
                                type="button"
                                onClick={() => {
                                  setEditingInstruction(null);
                                  setRetiringInstruction(fragment.id);
                                }}
                                aria-label={`Retire instruction ${fragment.id}`}
                                className="rounded-full border border-[var(--rule)] px-3 py-1 text-[var(--body)] hover:border-[var(--red)] hover:text-[var(--red)]"
                              >
                                Retire
                              </button>
                            </>
                          )}
                        </div>
                        {instructionWhy?.id === fragment.id ? (
                          <div className="mt-3 border-t border-[var(--rule)] pt-3">
                            {instructionWhy.data === null ? (
                              <p className="text-xs text-[var(--muted)]">Loading its history…</p>
                            ) : (
                              <ol className="space-y-3">
                                {instructionWhy.data.versions.map((version, index) => (
                                  <li key={version.version} className="text-sm leading-6">
                                    <p className="text-xs text-[var(--muted)]">
                                      {version.by_editor
                                        ? version.version === 1
                                          ? "Written by you"
                                          : "Reworded by you"
                                        : version.version === 1
                                          ? "Learned"
                                          : "Revised"}{" "}
                                      on {formatWhen(version.created_at)}
                                    </p>
                                    {version.rationale ? (
                                      <p className="text-[var(--body)]">{version.rationale}</p>
                                    ) : null}
                                    {version.decisions.length ? (
                                      <ul className="mt-1 space-y-1">
                                        {version.decisions.map((decision) => {
                                          const note = (
                                            decision.comment || decision.reasons.join("; ")
                                          ).trim();
                                          return (
                                            <li key={decision.id} className="text-xs leading-5">
                                              <button
                                                type="button"
                                                onClick={() =>
                                                  openRun(
                                                    decision.run_id,
                                                    decision.stage === "research"
                                                      ? "research"
                                                      : "draft",
                                                  )
                                                }
                                                title={decision.run_title || undefined}
                                                className="text-left text-[var(--blue)] underline underline-offset-2 hover:text-[var(--ink)]"
                                              >
                                                {decisionLabel(decision.target_type, decision.verdict)}
                                                {decision.source
                                                  ? `: ${shorten(decision.source.title || decision.source.url, 90)} (${decision.source.domain})`
                                                  : ` on ${shorten(decision.run_title || `run ${decision.run_id}`, 90)}`}
                                              </button>
                                              {note ? (
                                                <span className="block text-[var(--body)]">
                                                  “{shorten(note, 160)}”
                                                </span>
                                              ) : null}
                                            </li>
                                          );
                                        })}
                                      </ul>
                                    ) : null}
                                    {index > 0 ? (
                                      <details className="mt-1 text-xs text-[var(--muted)]">
                                        <summary className="cursor-pointer select-none">
                                          Wording at this revision
                                        </summary>
                                        <p className="mt-1 leading-5">{version.text}</p>
                                      </details>
                                    ) : null}
                                  </li>
                                ))}
                              </ol>
                            )}
                          </div>
                        ) : null}
                      </li>
                    );
                  })}
                </ul>
              )}

              <div className="mt-6 border-t border-[var(--rule)] pt-4">
                <h2 className="text-sm text-[var(--muted)]">Write an instruction</h2>
                <p className="mt-1 text-sm leading-6 text-[var(--body)]">
                  A standing order in your own words. Bloggy follows it on every run and does
                  not reword or retire it while learning.
                </p>
                <div className="mt-3 flex flex-wrap items-center gap-2 text-sm">
                  <label htmlFor="instruction-role" className="text-xs text-[var(--muted)]">
                    For
                  </label>
                  <select
                    id="instruction-role"
                    value={instructionDraft.role}
                    onChange={(event) =>
                      setInstructionDraft((draft) => ({ ...draft, role: event.target.value }))
                    }
                    className="rounded-full border border-[var(--rule)] bg-[var(--field)] px-3 py-1 text-sm"
                  >
                    <option value="researcher">the researcher</option>
                    <option value="drafter">the drafter</option>
                    <option value="seo">the SEO specialist</option>
                    <option value="narrator">the narrator</option>
                  </select>
                </div>
                <textarea
                  rows={3}
                  value={instructionDraft.text}
                  onChange={(event) =>
                    setInstructionDraft((draft) => ({ ...draft, text: event.target.value }))
                  }
                  aria-label="New instruction"
                  placeholder="One idea, written to the agent. For example: open every article with a worked example."
                  className="mt-2 w-full resize-y rounded-2xl border border-[var(--rule)] bg-[var(--field)] px-4 py-2.5 text-sm leading-6"
                />
                <button
                  type="button"
                  onClick={() => void addInstruction()}
                  disabled={instructionBusy || !instructionDraft.text.trim()}
                  className="mt-2 rounded-full btn-primary px-4 py-1.5 text-sm disabled:opacity-40"
                >
                  Add instruction
                </button>
              </div>
            </section>

            <section>
              <h2 className="text-sm text-[var(--muted)]">History</h2>
              <ol className="mt-3 space-y-2">
                {commits.map((commit) => {
                  const changes = commit.changes ?? [];
                  const expanded = expandedCommit === commit.id;
                  return (
                    <li
                      key={commit.id}
                      className="rounded-2xl border border-[var(--rule)] px-4 py-2.5"
                    >
                      <div className="flex items-start justify-between gap-3">
                        <div className="min-w-0">
                          <p className="text-sm">
                            <span className="text-[var(--muted)] tabular-nums">
                              #{commit.id}{" "}
                            </span>
                            {commit.message}
                            {commit.tag ? (
                              <span className="ml-2 rounded-full bg-[var(--band)] px-2 py-0.5 text-xs">
                                {commit.tag}
                              </span>
                            ) : null}
                          </p>
                          <p className="text-xs text-[var(--muted)]">
                            {[
                              plural(commit.fragments, "instruction"),
                              commit.added ? `${commit.added} added` : "",
                              commit.revised ? `${commit.revised} revised` : "",
                              commit.retired ? `${commit.retired} retired` : "",
                              formatWhen(commit.created_at),
                            ]
                              .filter(Boolean)
                              .join(", ")}
                          </p>
                        </div>
                        <div className="flex shrink-0 items-center gap-1.5">
                          {changes.length ? (
                            <button
                              onClick={() =>
                                setExpandedCommit(expanded ? null : commit.id)
                              }
                              className="rounded-full border border-[var(--rule)] px-3 py-1 text-xs text-[var(--body)] hover:border-[var(--blue)]"
                            >
                              {expanded ? "Hide changes" : "Changes"}
                            </button>
                          ) : null}
                          <button
                            onClick={() => checkoutCommit(commit.id)}
                            className="rounded-full border border-[var(--rule)] px-3 py-1 text-xs text-[var(--body)] hover:border-[var(--blue)]"
                          >
                            Checkout
                          </button>
                        </div>
                      </div>
                      {expanded && changes.length ? (
                        <ul className="mt-2.5 space-y-1.5 border-t border-[var(--rule)] pt-2.5">
                          {changes.map((change) => (
                            <li key={`${change.op}-${change.id}`} className="text-xs leading-5">
                              <span
                                className={
                                  change.op === "added"
                                    ? "text-[var(--blue)]"
                                    : change.op === "retired"
                                      ? "text-[var(--muted)] line-through"
                                      : "text-[var(--ink)]"
                                }
                              >
                                {change.op === "added"
                                  ? "+"
                                  : change.op === "retired"
                                    ? "−"
                                    : "~"}{" "}
                                #{change.id}{" "}
                                {instructionAudience(
                                  change.agent_role,
                                  change.scope_type,
                                  change.scope_value,
                                )}
                              </span>
                              <p className="text-[var(--body)]">{change.text}</p>
                              {change.op === "revised" && change.previous ? (
                                <p className="text-[var(--muted)]">
                                  was: {change.previous}
                                </p>
                              ) : null}
                            </li>
                          ))}
                        </ul>
                      ) : null}
                    </li>
                  );
                })}
              </ol>
            </section>
          </div>
        </main>
      ) : null}

      {tab === "desk" ? (
        <main className="mx-auto w-full max-w-6xl px-6 py-8 flex-1">
          <h1 className="serif text-4xl leading-tight tracking-tight">The desk</h1>
          <p className="mt-2 text-[15px] text-[var(--body)]">
            How published articles are doing, what your decisions are teaching the agents, and
            what the managing editor suggests next.
          </p>
          <div
            role="tablist"
            aria-label="Desk sections"
            className="mt-6 flex gap-6 border-b border-[var(--rule)]"
          >
            {(
              [
                ["performance", "Performance", digest?.totals.articles ?? 0],
                [
                  "learning",
                  "Learning",
                  digest?.learning?.fragment_count ?? digest?.learning?.fragments?.length ?? 0,
                ],
                ["proposals", "Edit proposals", digest?.pending_proposals.length ?? 0],
              ] as const
            ).map(([value, label, count]) => {
              const selected = deskView === value;
              return (
                <button
                  key={value}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  onClick={() => setDeskView(value)}
                  className={`-mb-px border-b-2 pb-2 text-sm ${
                    selected
                      ? "border-[var(--ink)] text-[var(--ink)]"
                      : "border-transparent text-[var(--muted)] hover:text-[var(--ink)]"
                  }`}
                >
                  {label}
                  {count ? (
                    <span className="ml-1.5 rounded-full bg-[var(--band)] px-1.5 py-px text-[11px] tabular-nums text-[var(--body)]">
                      {count}
                    </span>
                  ) : null}
                </button>
              );
            })}
          </div>

          {deskView === "performance" ? (
            <section role="tabpanel" aria-label="Performance" className="mt-6">
              <div className="flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  onClick={() => void refreshAllMetrics()}
                  disabled={metricsSweepBusy || !wpStatus?.connected}
                  className="rounded-full border border-[var(--rule)] px-4 py-1.5 text-sm text-[var(--body)] hover:border-[var(--blue)] disabled:opacity-40"
                >
                  {metricsSweepBusy ? "Refreshing WordPress stats…" : "Refresh all WordPress stats"}
                </button>
                {!wpStatus?.connected ? (
                  <span className="text-xs text-[var(--muted)]">
                    Connect WordPress to pull views automatically.
                  </span>
                ) : metricsSweep ? (
                  <span className="text-xs text-[var(--muted)]">
                    {metricsSweep.posts
                      ? `Refreshed ${metricsSweep.refreshed} of ${plural(metricsSweep.posts, "live post")}, with ${plural(metricsSweep.learned, "new learning signal")}${metricsSweep.failed ? ` and ${metricsSweep.failed} failed` : ""}.`
                      : "No live WordPress posts yet."}
                  </span>
                ) : (
                  <span className="text-xs text-[var(--muted)]">
                    Changed numbers become performance learning signals; unchanged readings are
                    skipped.
                  </span>
                )}
              </div>
              {wpStatus?.connected && digest?.metrics_schedule ? (
                <p className="mt-2 text-xs text-[var(--muted)]">
                  {digest.metrics_schedule.enabled
                    ? `Stats refresh by themselves every ${digest.metrics_schedule.every_hours} hours.`
                    : "Automatic stats refresh is off."}
                  {digest.metrics_schedule.last_at
                    ? ` Last refresh ${formatWhen(digest.metrics_schedule.last_at)}${
                        digest.metrics_schedule.last_auto ? " (automatic)" : ""
                      }.`
                    : ""}
                  {digest.metrics_schedule.enabled && digest.metrics_schedule.next_at
                    ? ` Next around ${formatWhen(digest.metrics_schedule.next_at)}.`
                    : ""}
                </p>
              ) : null}
              {metricsSweep?.results.some((row) => !row.ok) ? (
                <ul className="mt-2 space-y-1">
                  {metricsSweep.results
                    .filter((row) => !row.ok)
                    .map((row) => (
                      <li key={row.run_id} className="text-xs text-[var(--red)]">
                        #{row.run_id} {row.topic}: {row.error}
                      </li>
                    ))}
                </ul>
              ) : null}
              <div className="mt-6 grid gap-4 sm:grid-cols-4">
                <div className="rounded-2xl bg-[var(--field)] p-4">
                  <p className="text-xs text-[var(--muted)]">Articles tracked</p>
                  <p className="serif mt-1 text-3xl">{digest?.totals.articles ?? 0}</p>
                </div>
                <div className="rounded-2xl bg-[var(--field)] p-4">
                  <p className="text-xs text-[var(--muted)]">Views</p>
                  <p className="serif mt-1 text-3xl">{digest?.totals.views ?? 0}</p>
                </div>
                <div className="rounded-2xl bg-[var(--field)] p-4">
                  <p className="text-xs text-[var(--muted)]">Clicks</p>
                  <p className="serif mt-1 text-3xl">{digest?.totals.clicks ?? 0}</p>
                </div>
                <div className="rounded-2xl bg-[var(--field)] p-4">
                  <p className="text-xs text-[var(--muted)]">Impressions</p>
                  <p className="serif mt-1 text-3xl">{digest?.totals.impressions ?? 0}</p>
                </div>
              </div>
              {digest?.formats?.length ? (
                <>
                  <div className="mt-8 flex flex-wrap items-baseline justify-between gap-2">
                    <h2 className="text-sm text-[var(--muted)]">How each format does</h2>
                    <p className="text-xs text-[var(--muted)]">
                      Live WordPress posts, latest readings. The agents learn from this too.
                    </p>
                  </div>
                  <div className="mt-3 grid gap-4 sm:grid-cols-3">
                    {POST_FORMAT_OPTIONS.map((option) => {
                      const row = digest.formats?.find((item) => item.format === option.key);
                      const best =
                        row &&
                        (digest.formats ?? []).length > 1 &&
                        row.avg_views ===
                          Math.max(...(digest.formats ?? []).map((item) => item.avg_views));
                      return (
                        <div
                          key={option.key}
                          className={`rounded-2xl p-4 ${
                            row ? "bg-[var(--field)]" : "border border-dashed border-[var(--rule)]"
                          }`}
                        >
                          <p className="flex items-center justify-between text-xs text-[var(--muted)]">
                            <span>{option.title} posts</span>
                            {best ? <span className="text-[var(--live)]">Most read</span> : null}
                          </p>
                          {row ? (
                            <>
                              <p className="serif mt-1 text-3xl tabular-nums">
                                {Math.round(row.avg_views).toLocaleString()}
                              </p>
                              <p className="mt-1 text-xs text-[var(--body)]">
                                views on average across {plural(row.posts, "post")}
                                {row.ctr != null ? `, ${(row.ctr * 100).toFixed(1)}% CTR` : ""}
                              </p>
                            </>
                          ) : (
                            <p className="mt-2 text-xs text-[var(--muted)]">
                              None live yet. Publish one to compare.
                            </p>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </>
              ) : null}
              <h2 className="mt-8 text-sm text-[var(--muted)]">Top articles</h2>
              {digest?.top.length ? (
                <div className="mt-3 overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="text-xs text-[var(--muted)]">
                      <tr className="border-b border-[var(--rule)]">
                        <th className="py-2 pr-4 font-normal">Run</th>
                        <th className="py-2 pr-4 font-normal">Article</th>
                        <th className="py-2 pr-4 font-normal">Format</th>
                        <th className="py-2 pr-4 text-right font-normal">Views</th>
                        <th className="py-2 pr-4 text-right font-normal">Clicks</th>
                        <th className="py-2 text-right font-normal">CTR</th>
                      </tr>
                    </thead>
                    <tbody>
                      {digest.top.map((row) => (
                        <tr
                          key={row.run_id}
                          onClick={() => openRun(row.run_id, "publish")}
                          onKeyDown={(event) => {
                            if (event.key === "Enter") openRun(row.run_id, "publish");
                          }}
                          tabIndex={0}
                          className="cursor-pointer border-b border-[var(--rule)] hover:bg-[var(--field)]"
                          title="Open this run on the Publish tab"
                        >
                          <td className="py-2 pr-4 tabular-nums text-[var(--muted)]">
                            #{row.run_id}
                          </td>
                          <td className="max-w-[42ch] truncate py-2 pr-4">
                            {row.title || row.topic}
                          </td>
                          <td className="py-2 pr-4 text-xs text-[var(--muted)]">
                            {row.format
                              ? POST_FORMAT_OPTIONS.find((option) => option.key === row.format)
                                  ?.title
                              : "Not on WordPress"}
                          </td>
                          <td className="py-2 pr-4 text-right tabular-nums">{row.views}</td>
                          <td className="py-2 pr-4 text-right tabular-nums">{row.clicks}</td>
                          <td className="py-2 text-right tabular-nums">
                            {row.ctr ? `${(row.ctr * 100).toFixed(2)}%` : "—"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="mt-3 text-[15px] text-[var(--body)]">
                  No metrics recorded yet. Open a run and add performance numbers.
                </p>
              )}
            </section>
          ) : null}

          {deskView === "learning" ? (
            <section role="tabpanel" aria-label="Learning" className="mt-8">
              <DeskLearning
                lesson={digest?.learning}
                status={learning}
                busy={learningBusy}
                notice={learningNotice}
                onUpdate={() => void updateInstructions()}
                onOpenRun={openRun}
                onOpenPrompts={() => setTab("prompts")}
              />
            </section>
          ) : null}

          {deskView === "proposals" ? (
            <section role="tabpanel" aria-label="Edit proposals" className="mt-6">
              <h2 className="text-sm text-[var(--muted)]">Pending edit proposals</h2>
              {digest?.pending_proposals.length ? (
                <ul className="mt-3 space-y-3">
                  {digest.pending_proposals.map((proposal) => (
                    <li key={proposal.id}>
                      <button
                        type="button"
                        onClick={() => openRun(proposal.run_id, "publish")}
                        title="Open this run on the Publish tab to apply or dismiss it"
                        className="block w-full rounded-2xl border border-[var(--rule)] bg-[var(--field)] px-4 py-3 text-left hover:border-[var(--blue)]"
                      >
                        <span className="block text-sm font-medium">
                          #{proposal.run_id} {proposal.headline}
                        </span>
                        <span className="mt-1 block text-sm text-[var(--body)]">
                          {proposal.rationale}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-3 text-[15px] text-[var(--body)]">
                  No pending proposals. Ask the managing editor from a published run's Publish tab.
                </p>
              )}
            </section>
          ) : null}
        </main>
      ) : null}

      {tab === "connectors" ? (
        <main className="mx-auto w-full max-w-6xl px-6 py-8 flex-1">
          <h1 className="serif text-4xl leading-tight tracking-tight">Connectors</h1>
          <p className="mt-2 max-w-[60ch] text-[15px] text-[var(--body)]">
            Sign in to the services Bloggy uses. Keys are stored in your OS keychain (or
            ~/.bloggy/secrets.json as a 0600 fallback) and never leave this machine.
          </p>

          <div className="mt-8 grid gap-6 md:grid-cols-2">
            <section className="rounded-2xl border border-[var(--rule)] bg-[var(--field)] p-5">
              <div className="flex items-center gap-2">
                <ElevenLabsIcon size={24} />
                <h2 className="serif text-xl">ElevenLabs</h2>
              </div>
              {elevenlabsStatus?.configured ? (
                <>
                  <p className="mt-3 text-sm text-[var(--body)]">
                    Connected. Voice{" "}
                    <code className="rounded bg-[var(--band)] px-1.5 py-0.5 text-xs">
                      {elevenlabsStatus.voice || "not set"}
                    </code>
                    {elevenlabsStatus.voice_source === "ELEVENLABS_VOICE_ID" ? (
                      <span className="text-[var(--muted)]"> (from ELEVENLABS_VOICE_ID in .env)</span>
                    ) : null}
                  </p>
                  <p className="mt-1 text-xs text-[var(--muted)]">
                    {elevenlabsStatus.source === "dotenv" ? (
                      <>
                        Key read from <code>{elevenlabsStatus.env_var}</code> in{" "}
                        <code>{elevenlabsStatus.dotenv_path}</code>.
                      </>
                    ) : (
                      <>
                        Key found via <code>{elevenlabsStatus.env_var}</code> or the keychain.
                      </>
                    )}
                  </p>
                  <div className="mt-4 flex items-center gap-3">
                    <button
                      onClick={disconnectElevenLabs}
                      disabled={busy}
                      className="rounded-full btn-danger rounded-full px-4 py-1.5 text-sm disabled:opacity-40"
                    >
                      Disconnect
                    </button>
                  </div>
                </>
              ) : null}
              <label className="mt-4 flex items-start gap-2 text-xs text-[var(--body)]">
                <input
                  type="checkbox"
                  checked={elevenlabsStatus?.voice_consent ?? false}
                  onChange={toggleVoiceConsent}
                  className="mt-0.5 h-3.5 w-3.5 accent-[var(--ink)]"
                />
                I confirm the voice used for narration is mine or licensed. Synthesis is
                blocked until this is ticked.
              </label>
              {elevenlabsStatus?.configured ? null : (
                <>
                  <p className="mt-2 text-sm leading-6 text-[var(--body)]">
                    Paste your <code>ELEVENLABS_API_KEY</code> (the name ElevenLabs uses in its
                    CLI and docs), or run <code>bloggy tts setup</code> to use the official
                    ElevenLabs CLI login.
                  </p>
                  <div className="mt-3 grid gap-3">
                    <label className="flex flex-col gap-1 text-xs text-[var(--muted)]">
                      ELEVENLABS_API_KEY
                      <input
                        type="password"
                        value={elevenlabsForm.api_key}
                        onChange={(event) =>
                          setElevenlabsForm((form) => ({
                            ...form,
                            api_key: event.target.value,
                          }))
                        }
                        placeholder="xi-..."
                        className="rounded-xl border border-[var(--rule)] bg-[var(--paper)] px-3 py-2 text-sm text-[var(--ink)]"
                      />
                    </label>
                    <label className="flex flex-col gap-1 text-xs text-[var(--muted)]">
                      Default voice id (optional)
                      <input
                        value={elevenlabsForm.voice}
                        onChange={(event) =>
                          setElevenlabsForm((form) => ({
                            ...form,
                            voice: event.target.value,
                          }))
                        }
                        placeholder="voice id"
                        className="rounded-xl border border-[var(--rule)] bg-[var(--paper)] px-3 py-2 text-sm text-[var(--ink)]"
                      />
                    </label>
                  </div>
                  <div className="mt-4 flex flex-wrap items-center gap-2">
                    <button
                      onClick={() => connectElevenLabs()}
                      disabled={busy || !elevenlabsForm.api_key.trim()}
                      className="flex items-center gap-2 rounded-full btn-primary px-4 py-1.5 text-sm disabled:opacity-40"
                    >
                      <ElevenLabsIcon size={16} />
                      Connect ElevenLabs
                    </button>
                    <button
                      onClick={() => connectElevenLabs(true)}
                      disabled={busy}
                      title="Read ELEVENLABS_API_KEY from .env in this folder or ~/.bloggy/.env; nothing is copied into the keychain"
                      className="rounded-full border border-[var(--rule)] px-4 py-1.5 text-sm text-[var(--body)] disabled:opacity-40"
                    >
                      Use ELEVENLABS_API_KEY from .env
                    </button>
                  </div>
                </>
              )}
            </section>

            <section className="rounded-2xl border border-[var(--rule)] bg-[var(--field)] p-5">
              <div className="flex items-center gap-2">
                <WordPressIcon size={24} />
                <h2 className="serif text-xl">WordPress</h2>
              </div>
              {wpStatus?.connected ? (
                <>
                  <p className="mt-3 text-sm text-[var(--body)]">
                    {wpCheck?.reason === "auth" ? "Saved sign-in for" : "Connected to"}{" "}
                    {wpStatus.url || wpStatus.path || "WordPress"} via{" "}
                    {wpCliMode ? "WP-CLI" : "REST"}
                    {!wpCliMode && wpStatus.username ? ` as ${wpStatus.username}` : ""}.
                  </p>
                  {/* The same check the Publish view uses, so the two never disagree. */}
                  {wpCheck && wpBlocked ? (
                    <p role="status" className="mt-2 text-xs text-[var(--red)]">
                      {wpProblem}
                    </p>
                  ) : wpCheck?.ok ? (
                    <p role="status" className="mt-2 text-xs text-[var(--live)]">
                      The sign-in works and can publish.
                    </p>
                  ) : wpCheck ? (
                    <p role="status" className="mt-2 text-xs text-[var(--muted)]">
                      {wpCheck.problem}
                    </p>
                  ) : wpChecking ? (
                    <p className="mt-2 text-xs text-[var(--muted)]">Checking the sign-in…</p>
                  ) : null}
                  {wpNotice ? (
                    <p
                      className={`mt-2 text-xs ${
                        wpNotice.warning ? "text-[var(--red)]" : "text-[var(--live)]"
                      }`}
                    >
                      {wpNotice.text}
                    </p>
                  ) : null}
                  <div className="mt-4 flex items-center gap-3">
                    {wpReauth || !wpCliMode ? (
                      <button
                        onClick={() => {
                          if (wpReauth) {
                            setWpReauth(false);
                          } else {
                            openWpReauth();
                          }
                        }}
                        disabled={busy}
                        className="rounded-full border border-[var(--rule)] px-4 py-1.5 text-sm text-[var(--body)] hover:text-[var(--ink)] disabled:opacity-40"
                      >
                        {wpReauth
                          ? "Cancel"
                          : wpCliMode
                            ? "Change connection"
                            : "Sign in again"}
                      </button>
                    ) : null}
                    <button
                      onClick={disconnectWordPress}
                      disabled={busy}
                      className="rounded-full btn-danger rounded-full px-4 py-1.5 text-sm disabled:opacity-40"
                    >
                      Disconnect
                    </button>
                  </div>
                </>
              ) : null}
              {!wpStatus?.connected || wpReauth ? (
                <>
                  <p className="mt-2 text-sm leading-6 text-[var(--body)]">
                    Sign in through your site: approve Bloggy on WordPress, then paste the
                    Application Password it shows. Works on WordPress.com and self-hosted sites.
                    You can also publish through WP-CLI (<code>wp post create</code>) or connect
                    during <code>bloggy init</code>.
                  </p>
                  <div className="mt-3 grid gap-3">
                    <label className="flex flex-col gap-1 text-xs text-[var(--muted)]">
                      Method
                      <select
                        value={wpForm.mode}
                        onChange={(event) =>
                          setWpForm((form) => ({ ...form, mode: event.target.value }))
                        }
                        className="rounded-xl border border-[var(--rule)] bg-[var(--paper)] px-3 py-2 text-sm text-[var(--ink)]"
                      >
                        <option value="rest">REST (application password)</option>
                        <option value="cli">WP-CLI (local or SSH)</option>
                      </select>
                    </label>
                    {wpForm.mode === "rest" ? (
                      <>
                        <label className="flex flex-col gap-1 text-xs text-[var(--muted)]">
                          Site URL
                          <input
                            value={wpForm.url}
                            onChange={(event) =>
                              setWpForm((form) => ({ ...form, url: event.target.value }))
                            }
                            placeholder="https://site.example"
                            className="rounded-xl border border-[var(--rule)] bg-[var(--paper)] px-3 py-2 text-sm text-[var(--ink)]"
                          />
                        </label>
                        <div className="flex flex-wrap items-center gap-3">
                          <button
                            type="button"
                            onClick={approveOnWordPress}
                            disabled={busy || !(wpForm.url.trim() || wpStatus?.url)}
                            className="flex items-center gap-2 rounded-full border border-[var(--rule)] bg-[var(--paper)] px-4 py-1.5 text-sm text-[var(--ink)] hover:border-[var(--ink)] disabled:opacity-40"
                          >
                            <WordPressIcon size={16} />
                            Approve Bloggy on WordPress
                          </button>
                          <span className="text-xs text-[var(--muted)]">
                            Opens your site; sign in, click “Yes, I approve of this
                            connection”, then copy the new password.
                          </span>
                        </div>
                        {wpAuthorizeUrl ? (
                          <p className="text-xs text-[var(--red)]">
                            Your browser blocked the new tab —{" "}
                            <a
                              href={wpAuthorizeUrl}
                              target="_blank"
                              rel="noreferrer"
                              className="text-[var(--blue)] underline underline-offset-2"
                            >
                              open the WordPress approval page
                            </a>{" "}
                            yourself.
                          </p>
                        ) : null}
                        <label className="flex flex-col gap-1 text-xs text-[var(--muted)]">
                          WordPress username or email
                          <input
                            value={wpForm.username}
                            onChange={(event) =>
                              setWpForm((form) => ({ ...form, username: event.target.value }))
                            }
                            placeholder="editor"
                            className="rounded-xl border border-[var(--rule)] bg-[var(--paper)] px-3 py-2 text-sm text-[var(--ink)]"
                          />
                        </label>
                        <label className="flex flex-col gap-1 text-xs text-[var(--muted)]">
                          Application Password (from the approval page)
                          <input
                            type="password"
                            autoComplete="off"
                            value={wpForm.app_password}
                            onChange={(event) =>
                              setWpForm((form) => ({
                                ...form,
                                app_password: event.target.value,
                              }))
                            }
                            placeholder="xxxx xxxx xxxx xxxx"
                            className="rounded-xl border border-[var(--rule)] bg-[var(--paper)] px-3 py-2 text-sm text-[var(--ink)]"
                          />
                        </label>
                      </>
                    ) : (
                      <>
                        <label className="flex flex-col gap-1 text-xs text-[var(--muted)]">
                          WordPress files path (optional)
                          <input
                            value={wpForm.path}
                            onChange={(event) =>
                              setWpForm((form) => ({ ...form, path: event.target.value }))
                            }
                            placeholder="/var/www/wordpress"
                            className="rounded-xl border border-[var(--rule)] bg-[var(--paper)] px-3 py-2 text-sm text-[var(--ink)]"
                          />
                        </label>
                        <label className="flex flex-col gap-1 text-xs text-[var(--muted)]">
                          SSH target (optional)
                          <input
                            value={wpForm.ssh}
                            onChange={(event) =>
                              setWpForm((form) => ({ ...form, ssh: event.target.value }))
                            }
                            placeholder="user@host:/var/www/wordpress"
                            className="rounded-xl border border-[var(--rule)] bg-[var(--paper)] px-3 py-2 text-sm text-[var(--ink)]"
                          />
                        </label>
                      </>
                    )}
                  </div>
                  <button
                    onClick={connectWordPress}
                    disabled={busy}
                    className="mt-4 flex items-center gap-2 rounded-full btn-primary px-4 py-1.5 text-sm disabled:opacity-40"
                  >
                    <WordPressIcon size={16} />
                    {wpForm.mode === "rest" ? "Verify and connect" : "Connect WP-CLI"}
                  </button>
                </>
              ) : null}
            </section>
          </div>
        </main>
      ) : null}

      <Newsroom
        status={tab === "research" ? detail?.status : null}
        videoStatus={tab === "research" ? detail?.video?.status : null}
        events={tab === "research" ? wireEvents : events}
        showWire={tab === "research"}
        failed={
          tab === "research" &&
          detail?.status === "research_accepted" &&
          Boolean(detail?.error)
        }
        action={deskAction}
      />
    </div>
  );
}
