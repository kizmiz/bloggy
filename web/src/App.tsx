import { useCallback, useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import { Composer } from "./Composer";
import { ElevenLabsIcon } from "./ElevenLabsIcon";
import { Newsroom } from "./Newsroom";
import { WordPressIcon } from "./WordPressIcon";

type Health = { version: string; database: string };
type RunSummary = {
  id: number;
  topic: string;
  status: string;
  created_at: string;
  category?: string;
  tags?: string[];
  verdict?: string | null;
  published?: boolean;
  redone_as?: number | null;
  redo_of?: number | null;
};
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
  score?: number;
  summary?: string;
  issues?: SeoIssue[];
  suggested_feedback?: Feedback[];
};
type Scene = {
  id: string;
  heading: string;
  narration: string;
  visual: string;
  equations: string[];
  duration: number;
};
type Storyboard = { title?: string; scenes?: Scene[] };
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
};
type Publication = {
  id: number;
  target: string;
  mode: string;
  status: string;
  wp_post_id: number | null;
  url: string | null;
  error: string | null;
};
type Metric = {
  id: number;
  source: string;
  views: number;
  clicks: number;
  impressions: number;
  ctr: number | null;
  avg_position: number | null;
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
type ElevenLabsStatus = {
  configured: boolean;
  has_key: boolean;
  provider: string;
  voice: string;
  env_var: string;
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
  }[];
  pending_proposals: Proposal[];
};
type Article = {
  id: number;
  title: string;
  markdown: string;
  summary: string;
  category: string;
  tags: string[];
  storyboard: Storyboard;
  seo_review: { reviews?: SeoReview[] };
  blocks: { id: string; heading: string }[];
  status: string;
};
type Version = {
  version: number;
  author: string;
  note: string;
  title: string;
  markdown?: string;
  created_at: string;
};
type AgentUsage = Record<string, { cost_usd?: number | null; total_tokens?: number | null }>;
type RunDetail = RunSummary & {
  brief: Brief | null;
  article: Article | null;
  video: Video | null;
  audio: AudioTrack | null;
  publication: Publication | null;
  metrics: Metric | null;
  proposals: Proposal[];
  versions: Version[];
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
type Commit = {
  id: number;
  message: string;
  tag: string | null;
  parent_id: number | null;
  fragments: number;
  created_at: string;
};
type Fragment = {
  id: number;
  scope_type: string;
  scope_value: string;
  agent_role: string;
  text: string;
};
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

function cleanErrorText(value: string): string {
  const message = value.match(/['"]message['"]:\s*['"]([^'"]+)['"]/);
  if (!message) return value;
  const status = value.match(/status_code:\s*(\d{3})/);
  return status
    ? `Provider rejected the request (${status[1]}): ${message[1]}`
    : message[1];
}

function money(value: number | null | undefined): string {
  return `$${(value ?? 0).toFixed(4)}`;
}

function SectionNote({
  runId,
  block,
  onSent,
  targetType = "section",
}: {
  runId: number;
  block: { id: string; heading: string };
  onSent: () => void;
  targetType?: string;
}) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  async function send() {
    if (!note.trim() || busy) return;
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
        }),
      });
      setNote("");
      onSent();
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="flex flex-col gap-2 rounded-2xl border border-[var(--rule)] bg-[var(--field)] px-3 py-2 sm:flex-row sm:items-center">
      <span className="min-w-0 flex-1 truncate text-sm text-[var(--body)]">{block.heading}</span>
      <input
        value={note}
        onChange={(event) => setNote(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter") send();
        }}
        placeholder="Note on this section"
        className="min-w-0 flex-1 rounded-full border border-[var(--rule)] bg-[var(--paper)] px-3 py-1.5 text-sm placeholder:text-[var(--muted)]"
      />
      <button
        onClick={send}
        disabled={busy || !note.trim()}
        className="rounded-full border border-[var(--rule)] px-3 py-1.5 text-sm text-[var(--body)] disabled:opacity-40"
      >
        Send
      </button>
    </li>
  );
}

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      detail = (await response.json()).detail ?? detail;
    } catch {
      /* keep status text */
    }
    throw new Error(detail);
  }
  return response.json() as Promise<T>;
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

function eventLabel(event: EventItem): string {
  const message = event.payload?.message;
  if (typeof message === "string" && message) return message;
  if (event.type === "run.created") return "Run started";
  if (event.type === "research.started") return "Researching";
  if (event.type === "research.ready") return "Brief ready";
  if (event.type === "research.accepted") return "Research accepted";
  if (event.type === "research.rejected") return "Research rejected";
  if (event.type === "source.updated") return "Source updated";
  if (event.type === "run.failed") return "Run failed";
  if (event.type === "video.queued") return "Video queued";
  if (event.type === "video.started") return "Rendering video";
  if (event.type === "video.progress") return "Rendering video";
  if (event.type === "video.preview_ready") return "Preview ready";
  if (event.type === "video.ready") return "Video ready";
  if (event.type === "video.failed") return "Video failed";
  if (event.type === "video.cancelled") return "Video cancelled";
  return event.type;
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
        className="rounded-full border border-[var(--rule)] px-3 py-1.5 text-xs text-[var(--body)] disabled:opacity-40"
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
  const [reasons, setReasons] = useState<string[]>([]);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [costsReport, setCostsReport] = useState<CostReport | null>(null);
  const [commits, setCommits] = useState<Commit[]>([]);
  const [fragments, setFragments] = useState<Fragment[]>([]);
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
  const [publishUrl, setPublishUrl] = useState("");
  const [metricForm, setMetricForm] = useState({ views: "", clicks: "", impressions: "" });
  const [digest, setDigest] = useState<Digest | null>(null);
  const [runFilter, setRunFilter] = useState({ category: "", tag: "", verdict: "" });
  const [taxonomy, setTaxonomy] = useState<{
    categories: { name: string; count: number; tags: string[] }[];
    tags: { name: string; count: number }[];
  } | null>(null);
  const [briefScopes, setBriefScopes] = useState({ category: "", tags: "" });
  const [reviewTab, setReviewTab] = useState<"research" | "draft">("research");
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
  const selectedRef = useRef<number | null>(null);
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
      loadDetail(selectedId).catch((exc) => setError(String(exc)));
    }
  }, [selectedId, loadDetail]);

  useEffect(() => {
    setVersionIndex(null);
    setError(null);
    setReasons([]);
    setComment("");
  }, [selectedId]);

  useEffect(() => {
    if (detail?.id) setReviewTab(detail.article ? "draft" : "research");
  }, [detail?.id, detail?.article?.id]);

  useEffect(() => {
    setReasons([]);
    setComment("");
  }, [reviewTab]);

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
      api<Digest>("/api/v1/digest")
        .then(setDigest)
        .catch((exc) => setError(String(exc)));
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
        .catch((exc) => setError(String(exc)));
    }
  }, [tab]);

  useEffect(() => {
    if (tab === "costs") {
      api<CostReport>("/api/v1/costs?days=3650")
        .then(setCostsReport)
        .catch((exc) => setError(String(exc)));
    }
  }, [tab]);

  useEffect(() => {
    if (tab === "prompts") {
      Promise.all([
        api<{ commits: Commit[] }>("/api/v1/prompts/timeline"),
        api<{ fragments: Fragment[] }>("/api/v1/prompts"),
      ])
        .then(([timeline, active]) => {
          setCommits(timeline.commits);
          setFragments(active.fragments);
        })
        .catch((exc) => setError(String(exc)));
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
    if (!runActive && !videoActive && !audioActive) return;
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
        if (!response.ok) {
          let detail = `Could not upload ${file.name}.`;
          try {
            detail = (await response.json()).detail ?? detail;
          } catch {
            /* keep default */
          }
          throw new Error(detail);
        }
        references.push((await response.json()).path);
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
    setBusy(true);
    setError(null);
    try {
      await api(`/api/v1/runs/${selectedId}/research/${verdict}`, {
        method: "POST",
        body: JSON.stringify({ reasons, comment }),
      });
      setReasons([]);
      setComment("");
      await loadDetail(selectedId);
      await loadRuns();
    } catch (exc) {
      setError(String(exc));
    } finally {
      setBusy(false);
    }
  }

  async function toggleSource(source: Source, status: string) {
    if (selectedId === null) return;
    const next = source.status === status ? "proposed" : status;
    try {
      await api(`/api/v1/runs/${selectedId}/sources/${source.id}`, {
        method: "PATCH",
        body: JSON.stringify({ status: next }),
      });
      await loadDetail(selectedId);
    } catch (exc) {
      setError(String(exc));
    }
  }

  async function decideArticle(verdict: "accept" | "reject") {
    if (selectedId === null) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/api/v1/runs/${selectedId}/article/${verdict}`, {
        method: "POST",
        body: JSON.stringify({ reasons, comment }),
      });
      setReasons([]);
      setComment("");
      await loadDetail(selectedId);
      await loadRuns();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  async function refreshPrompts() {
    const [timeline, active] = await Promise.all([
      api<{ commits: Commit[] }>("/api/v1/prompts/timeline"),
      api<{ fragments: Fragment[] }>("/api/v1/prompts"),
    ]);
    setCommits(timeline.commits);
    setFragments(active.fragments);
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

  async function redraftArticle() {
    if (selectedId === null) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/api/v1/runs/${selectedId}/article/redo`, { method: "POST" });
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

  async function renderVideo(quality: "draft" | "final" = "final") {
    if (selectedId === null) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/api/v1/runs/${selectedId}/video`, {
        method: "POST",
        body: JSON.stringify({ quality }),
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
        }),
      });
      await loadDetail(selectedId);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  async function publishArticle(
    target: "wordpress" | "manual",
    mode: "draft" | "publish" | "manual",
  ) {
    if (selectedId === null) return;
    setBusy(true);
    setError(null);
    try {
      const result = await api<Publication>(`/api/v1/runs/${selectedId}/publish`, {
        method: "POST",
        body: JSON.stringify({
          target,
          mode,
          url: target === "manual" ? publishUrl : null,
        }),
      });
      if (result?.status === "failed") {
        setError(result.error || "Publishing to WordPress failed.");
      }
      await loadDetail(selectedId);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  }

  async function recordMetrics(refresh = false) {
    if (selectedId === null) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/api/v1/runs/${selectedId}/metrics`, {
        method: "POST",
        body: JSON.stringify({
          views: Number(metricForm.views || 0),
          clicks: Number(metricForm.clicks || 0),
          impressions: Number(metricForm.impressions || 0),
          refresh,
        }),
      });
      await loadDetail(selectedId);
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
    try {
      const status = await api<WordPressStatus>("/api/v1/wordpress/connect", {
        method: "POST",
        body: JSON.stringify({ ...wpForm, verify: true }),
      });
      setWpStatus(status);
      setWpForm((form) => ({ ...form, app_password: "" }));
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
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

  async function connectElevenLabs() {
    setBusy(true);
    setError(null);
    try {
      const status = await api<ElevenLabsStatus>("/api/v1/connectors/elevenlabs", {
        method: "POST",
        body: JSON.stringify(elevenlabsForm),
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

  function toggleReason(label: string) {
    setReasons((previous) =>
      previous.includes(label) ? previous.filter((item) => item !== label) : [...previous, label],
    );
  }

  const reviewable = detail?.status === "research_ready";
  const articleReviewable = detail?.status === "article_ready";
  const hasBothTabs = Boolean(detail?.brief && detail?.article);
  const showResearchTab = Boolean(hasBothTabs && reviewTab === "research");
  const researchRejectable = Boolean(
    detail?.brief &&
      ["research_ready", "article_ready", "article_rejected"].includes(detail?.status ?? ""),
  );
  const running = ["queued", "researching", "drafting", "seo_review"].includes(
    detail?.status ?? "",
  );
  const activeVersion =
    detail && versionIndex !== null ? (detail.versions[versionIndex] ?? null) : null;
  const draftTitle = activeVersion?.title || detail?.article?.title || "";
  const draftMarkdown = (activeVersion?.markdown || detail?.article?.markdown || "")
    .replace(/^\s*#\s+.*\n+/, "")
    .replace(/<!--\s*\/?bloggy:block(?:=[a-f0-9]+)?\s*-->\s*/g, "")
    .replace(/\n*```bloggy-storyboard\s*\n[\s\S]*?\n```\s*/g, "");
  const seoReview = detail?.article?.seo_review?.reviews?.slice(-1)[0];
  const seoSuggestions = seoReview?.suggested_feedback ?? [];
  const storyboardScenes = detail?.article?.storyboard?.scenes ?? [];
  const video = detail?.video ?? null;
  const videoActive = ["queued", "rendering", "preview_ready"].includes(video?.status ?? "");
  const audio = detail?.audio ?? null;
  const audioActive = ["queued", "synthesizing", "scripting"].includes(audio?.status ?? "");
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
        <div className="mx-auto w-full max-w-6xl px-6 py-4 flex items-center justify-between gap-6">
          <div className="flex items-baseline gap-8">
            <span className="serif text-2xl font-semibold tracking-tight">Bloggy</span>
            <nav aria-label="Sections" className="flex gap-6 text-sm">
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
            </nav>
          </div>
          <div className="flex items-center gap-2 text-sm text-[var(--muted)]">
            <span
              className="inline-block h-2 w-2 rounded-full"
              style={{ background: live ? "var(--live)" : "var(--red)" }}
            />
            <span>{live ? "Live" : "Reconnecting"}</span>
          </div>
        </div>
      </header>

      {error ? (
        <div className="mx-auto w-full max-w-6xl px-6 pt-4">
          <div className="flex items-start justify-between gap-3 rounded-xl bg-[#f6e7e5] px-4 py-2.5 text-sm leading-6 text-[var(--red)]">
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
                    className="rounded-full bg-[var(--ink)] px-4 py-1.5 text-sm text-[var(--paper)] disabled:opacity-40"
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
          </div>
        </main>
      ) : null}

      {tab === "research" ? (
        <div className="mx-auto w-full max-w-6xl flex-1 grid md:grid-cols-[260px_1fr]">
          <aside className="border-r border-[var(--rule)] px-6 py-8">
            <div className="flex items-center justify-between">
              <h2 className="text-sm text-[var(--muted)]">Runs</h2>
              <button
                onClick={() => setTab("write")}
                className="text-sm text-[var(--blue)] underline underline-offset-4"
              >
                New topic
              </button>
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
              <select
                aria-label="Filter by verdict"
                value={runFilter.verdict}
                onChange={(event) =>
                  setRunFilter((filter) => ({ ...filter, verdict: event.target.value }))
                }
                className="rounded-xl border border-[var(--rule)] bg-[var(--field)] px-2.5 py-1.5 text-xs text-[var(--body)]"
              >
                <option value="">All verdicts</option>
                <option value="accept">Accepted</option>
                <option value="reject">Rejected</option>
                <option value="published">Published</option>
              </select>
            </div>
            <ul className="mt-4 space-y-2">
              {filteredRuns.length === 0 ? (
                <li className="text-sm text-[var(--body)]">No runs match.</li>
              ) : (
                filteredRuns.map((run) => (
                  <li key={run.id}>
                    <button
                      onClick={() => {
                        setSelectedId(run.id);
                        setConfirmDelete(false);
                      }}
                      className={`w-full rounded-xl text-left px-3 py-2 ${
                        selectedId === run.id
                          ? "bg-[var(--band)]"
                          : "hover:bg-[var(--band)]/60"
                      }`}
                    >
                      <span className="block text-sm leading-5">{run.topic}</span>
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
                    </button>
                  </li>
                ))
              )}
            </ul>
          </aside>

          <main className="px-6 md:px-10 py-8 min-w-0">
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
                        className="rounded-full bg-[var(--red)] px-3 py-1 text-white"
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
                      className="text-xs text-[var(--muted)] hover:text-[var(--red)]"
                    >
                      Delete
                    </button>
                  )}
                </div>
                <h1 className="serif mt-2 max-w-[30ch] text-4xl leading-tight tracking-tight first-letter:uppercase">
                  {detail.topic}
                </h1>
                {Object.keys(detail.agent_usage ?? {}).length ? (
                  <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-[var(--muted)]">
                    {Object.entries(detail.agent_usage).map(([agent, usage]) => (
                      <span key={agent}>
                        {agent} {money(usage.cost_usd)} · {usage.total_tokens ?? 0} tokens
                      </span>
                    ))}
                  </div>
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
                      className="mt-2 rounded-full bg-[var(--ink)] px-4 py-1.5 text-sm text-[var(--paper)] disabled:opacity-40"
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
                      onClick={redraftArticle}
                      disabled={busy}
                      className="mt-2 rounded-full bg-[var(--ink)] px-4 py-1.5 text-sm text-[var(--paper)] disabled:opacity-40"
                    >
                      Redraft with these notes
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
                        className="mt-2 rounded-full bg-[var(--ink)] px-4 py-1.5 text-sm text-[var(--paper)] disabled:opacity-40"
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
                        className="mt-2 rounded-full bg-[var(--ink)] px-4 py-1.5 text-sm text-[var(--paper)] disabled:opacity-40"
                      >
                        Retry research
                      </button>
                    ) : null}
                  </div>
                ) : null}

                {detail.brief || detail.article ? (
                  <div className="mt-8 space-y-8">
                    {hasBothTabs ? (
                      <div
                        role="tablist"
                        aria-label="Research and draft"
                        className="flex gap-2 border-b border-[var(--rule)] pb-2"
                      >
                        <button
                          role="tab"
                          aria-selected={reviewTab === "research"}
                          onClick={() => setReviewTab("research")}
                          className={`rounded-full px-3.5 py-1 text-sm ${
                            reviewTab === "research"
                              ? "bg-[var(--ink)] text-[var(--paper)]"
                              : "text-[var(--body)] hover:bg-[var(--band)]"
                          }`}
                        >
                          Research
                        </button>
                        <button
                          role="tab"
                          aria-selected={reviewTab === "draft"}
                          onClick={() => setReviewTab("draft")}
                          className={`rounded-full px-3.5 py-1 text-sm ${
                            reviewTab === "draft"
                              ? "bg-[var(--ink)] text-[var(--paper)]"
                              : "text-[var(--body)] hover:bg-[var(--band)]"
                          }`}
                        >
                          Draft
                        </button>
                      </div>
                    ) : null}
                    {detail.article && !showResearchTab ? (
                      <section>
                        <div className="flex items-baseline justify-between gap-4">
                          <h2 className="text-sm text-[var(--muted)]">Draft</h2>
                          <span className="text-xs text-[var(--muted)]">
                            {activeVersion
                              ? `v${activeVersion.version} · ${activeVersion.author}`
                              : "Written from the research brief"}
                          </span>
                        </div>
                        <h2 className="serif mt-2 max-w-[30ch] text-3xl leading-tight">
                          {draftTitle}
                        </h2>
                        <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-[var(--muted)]">
                          {detail.article.category ? (
                            <span>Category {detail.article.category}</span>
                          ) : null}
                          {detail.article.tags.map((tag) => (
                            <span key={tag} className="rounded-full bg-[var(--band)] px-2 py-0.5">
                              {tag}
                            </span>
                          ))}
                          {seoReview?.score ? <span>SEO {seoReview.score}/10</span> : null}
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
                        <div className="mt-4 max-w-[68ch] text-[17px] leading-8 text-[var(--body)] [&_a]:text-[var(--blue)] [&_a]:underline [&_blockquote]:border-l-2 [&_blockquote]:border-[var(--blue)] [&_blockquote]:pl-4 [&_code]:font-mono [&_code]:text-sm [&_h1]:serif [&_h1]:mt-8 [&_h1]:text-3xl [&_h2]:serif [&_h2]:mt-8 [&_h2]:text-2xl [&_h3]:mt-6 [&_h3]:text-lg [&_li]:my-1 [&_ol]:my-4 [&_ol]:list-decimal [&_ol]:pl-6 [&_p]:my-4 [&_ul]:my-4 [&_ul]:list-disc [&_ul]:pl-6">
                          <ReactMarkdown>{draftMarkdown}</ReactMarkdown>
                        </div>
                        {detail.article.summary ? (
                          <p className="mt-6 max-w-[62ch] border-t border-[var(--rule)] pt-4 text-sm text-[var(--muted)]">
                            {detail.article.summary}
                          </p>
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
                        <div className="mt-4 flex flex-wrap items-center gap-3 border-t border-[var(--rule)] pt-4">
                          <button
                            onClick={() => publishArticle("wordpress", "publish")}
                            disabled={busy}
                            className="flex items-center gap-2 rounded-full bg-[var(--ink)] px-4 py-1.5 text-sm text-[var(--paper)] disabled:opacity-40"
                          >
                            <WordPressIcon size={16} />
                            Publish to WordPress
                          </button>
                          <button
                            onClick={() => publishArticle("wordpress", "draft")}
                            disabled={busy}
                            className="rounded-full border border-[var(--rule)] px-4 py-1.5 text-sm text-[var(--body)] disabled:opacity-40"
                          >
                            Save as WordPress draft
                          </button>
                          {detail.publication?.url ? (
                            <a
                              href={detail.publication.url}
                              target="_blank"
                              rel="noreferrer"
                              className="text-xs text-[var(--blue)] underline underline-offset-4"
                            >
                              {detail.publication?.status === "published"
                                ? "View published post"
                                : "Open WordPress draft"}
                            </a>
                          ) : null}
                          {!wpStatus?.connected ? (
                            <button
                              onClick={() => setTab("connectors")}
                              className="text-xs text-[var(--muted)] underline underline-offset-4"
                            >
                              Connect WordPress first
                            </button>
                          ) : null}
                        </div>
                      </section>
                    ) : null}

                    {detail.article && !showResearchTab ? (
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
                                  <p className="text-[15px] font-medium">
                                    {index + 1}. {scene.heading}
                                  </p>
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
                                <ul className="mt-2">
                                  <SectionNote
                                    runId={detail.id}
                                    block={{
                                      id: scene.id || String(index),
                                      heading: scene.heading,
                                    }}
                                    targetType="scene"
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

                        <div className="mt-5 rounded-2xl border border-[var(--rule)] px-4 py-3">
                          <div className="flex flex-wrap items-center justify-between gap-3">
                            <div>
                              <p className="text-sm text-[var(--body)]">
                                {video
                                  ? `Video #${video.id} · ${video.status}`
                                  : "No video rendered yet."}
                              </p>
                              {video?.duration_s ? (
                                <p className="text-xs text-[var(--muted)]">
                                  {Math.round(video.duration_s)}s · {video.scene_count} scenes
                                </p>
                              ) : null}
                            </div>
                            <div className="flex gap-2">
                              {videoActive ? (
                                <button
                                  onClick={cancelVideo}
                                  className="rounded-full border border-[var(--rule)] px-4 py-1.5 text-sm text-[var(--body)] hover:border-[var(--red)] hover:text-[var(--red)]"
                                >
                                  Cancel render
                                </button>
                              ) : (
                                <button
                                  onClick={() => renderVideo("final")}
                                  disabled={busy || !storyboardScenes.length}
                                  className="rounded-full bg-[var(--ink)] px-4 py-1.5 text-sm text-[var(--paper)] disabled:opacity-40"
                                >
                                  {video?.status === "ready" ? "Re-render video" : "Render video"}
                                </button>
                              )}
                            </div>
                          </div>

                          {videoActive ? (
                            <div className="mt-3 h-1.5 rounded-full bg-[var(--band)]">
                              <div
                                className="h-1.5 rounded-full bg-[var(--blue)]"
                                style={{ width: `${Math.max(2, video?.progress ?? 0)}%` }}
                              />
                            </div>
                          ) : null}

                          {video?.error ? (
                            <p className="mt-2 text-sm text-[var(--red)]">{video.error}</p>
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

                          {video?.has_final ? (
                            <a
                              href={`/api/v1/runs/${detail.id}/video/file?kind=final`}
                              download
                              className="mt-2 inline-block text-xs text-[var(--blue)] underline underline-offset-4"
                            >
                              Download MP4
                            </a>
                          ) : null}
                        </div>
                      </section>
                    ) : null}

                    {detail.article && !showResearchTab ? (
                      <section className="border-t border-[var(--rule)] pt-6">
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
                            <ElevenLabsIcon size={18} />
                            ElevenLabs
                          </span>
                          <label className="flex flex-col gap-1 text-xs text-[var(--muted)]">
                            Voice id
                            <input
                              value={audioVoice}
                              onChange={(event) => setAudioVoice(event.target.value)}
                              placeholder="voice id"
                              className="rounded-xl border border-[var(--rule)] bg-[var(--field)] px-3 py-2 text-sm text-[var(--ink)]"
                            />
                          </label>
                          <button
                            onClick={() => setTab("connectors")}
                            className="pb-2 text-xs text-[var(--blue)] underline underline-offset-4"
                          >
                            Manage in Connectors
                          </button>
                        </div>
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
                            className="rounded-full bg-[var(--ink)] px-4 py-1.5 text-sm text-[var(--paper)] disabled:opacity-40"
                          >
                            {audioActive ? "Synthesizing…" : "Synthesize audio"}
                          </button>
                        </div>
                        {audio?.error ? (
                          <p className="mt-2 text-sm text-[var(--red)]">{audio.error}</p>
                        ) : null}
                        {audio?.has_audio ? (
                          <div className="mt-3">
                            <audio
                              key={audio.ready_id ?? audio.id}
                              controls
                              className="w-full"
                              src={`/api/v1/runs/${detail.id}/audio/file?v=${audio.ready_id ?? audio.id}`}
                            />
                            <p className="mt-1 text-xs text-[var(--muted)]">
                              {audio.duration_s ? `${Math.round(audio.duration_s)}s` : ""}
                              {audio.cost_usd ? ` · $${audio.cost_usd.toFixed(4)}` : ""}
                            </p>
                          </div>
                        ) : null}
                      </section>
                    ) : null}

                    {detail.article && !showResearchTab ? (
                      <section className="border-t border-[var(--rule)] pt-6">
                        <h2 className="text-sm text-[var(--muted)]">Publish and performance</h2>
                        <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[var(--rule)] bg-[var(--field)] px-4 py-2.5">
                          <span className="flex items-center gap-2 text-sm text-[var(--body)]">
                            <WordPressIcon size={20} />
                            {wpStatus?.connected ? (
                              <>
                                WordPress connected
                                <span className="text-[var(--muted)]">
                                  ({wpStatus.mode === "cli" ? "WP-CLI" : "REST"})
                                  {wpStatus.url
                                    ? ` ${wpStatus.url}`
                                    : wpStatus.path
                                      ? ` ${wpStatus.path}`
                                      : ""}
                                </span>
                              </>
                            ) : (
                              "WordPress not connected"
                            )}
                          </span>
                          <button
                            onClick={() => setTab("connectors")}
                            className="text-xs text-[var(--blue)] underline underline-offset-4"
                          >
                            Manage in Connectors
                          </button>
                        </div>
                        <div className="mt-3 rounded-2xl border border-[var(--rule)] bg-[var(--field)] px-4 py-3">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <p className="text-sm text-[var(--body)]">
                              {detail.publication
                                ? `Publication: ${detail.publication.status} (${detail.publication.target})`
                                : "Not published yet."}
                            </p>
                            <div className="flex flex-wrap gap-2">
                              <button
                                onClick={() => publishArticle("wordpress", "draft")}
                                disabled={busy}
                                className="rounded-full border border-[var(--rule)] px-3 py-1.5 text-xs text-[var(--body)] disabled:opacity-40"
                              >
                                Save WordPress draft
                              </button>
                              <button
                                onClick={() => publishArticle("wordpress", "publish")}
                                disabled={busy}
                                className="rounded-full bg-[var(--ink)] px-3 py-1.5 text-xs text-[var(--paper)] disabled:opacity-40"
                              >
                                Publish live
                              </button>
                            </div>
                          </div>
                          {detail.publication?.url ? (
                            <a
                              href={detail.publication.url}
                              target="_blank"
                              rel="noreferrer"
                              className="mt-2 inline-block text-sm text-[var(--blue)] underline underline-offset-4"
                            >
                              {detail.publication.status === "published"
                                ? "View published post"
                                : "Open WordPress draft"}
                            </a>
                          ) : null}
                          {detail.publication?.error ? (
                            <p className="mt-2 text-sm text-[var(--red)]">
                              {detail.publication.error}
                            </p>
                          ) : null}
                          <div className="mt-3 flex flex-wrap items-end gap-2">
                            <label className="flex flex-col gap-1 text-xs text-[var(--muted)]">
                              Or mark published manually
                              <input
                                value={publishUrl}
                                onChange={(event) => setPublishUrl(event.target.value)}
                                placeholder="https://..."
                                className="w-64 rounded-xl border border-[var(--rule)] bg-[var(--paper)] px-3 py-1.5 text-sm"
                              />
                            </label>
                            <button
                              onClick={() => publishArticle("manual", "manual")}
                              disabled={busy || !publishUrl.trim()}
                              className="rounded-full border border-[var(--rule)] px-3 py-1.5 text-xs text-[var(--body)] disabled:opacity-40"
                            >
                              Mark published
                            </button>
                          </div>
                        </div>

                        <div className="mt-4 grid gap-3 sm:grid-cols-4">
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
                          </p>
                        ) : null}

                        <div className="mt-5 flex flex-wrap items-center justify-between gap-2">
                          <p className="text-sm text-[var(--body)]">Edit proposals</p>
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
                                    ? ` · v${proposal.applied_version}`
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
                                    className="rounded-full bg-[var(--ink)] px-3 py-1 text-xs text-[var(--paper)] disabled:opacity-40"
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

                    {detail.brief && (!detail.article || showResearchTab) ? (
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
                            <div className="flex shrink-0 items-start gap-2 pt-0.5">
                              <button
                                onClick={() => toggleSource(source, "accepted")}
                                className={`rounded-full text-xs px-2.5 py-1 border ${
                                  source.status === "accepted"
                                    ? "bg-[var(--live)] text-white border-[var(--live)]"
                                    : "border-[var(--rule)] text-[var(--body)]"
                                }`}
                              >
                                keep
                              </button>
                              <button
                                onClick={() => toggleSource(source, "rejected")}
                                className={`rounded-full text-xs px-2.5 py-1 border ${
                                  source.status === "rejected"
                                    ? "bg-[var(--red)] text-white border-[var(--red)]"
                                    : "border-[var(--rule)] text-[var(--body)]"
                                }`}
                              >
                                drop
                              </button>
                            </div>
                          </li>
                        ))}
                      </ul>
                    </section>

                    {detail.article && !showResearchTab ? (
                      <section className="border-t border-[var(--rule)] pt-6">
                        <h2 className="text-sm text-[var(--muted)]">Section notes</h2>
                        <p className="mt-1 text-[15px] text-[var(--body)]">
                          Comment on one section. The next draft learns from it.
                        </p>
                        <ul className="mt-3 space-y-2">
                          {detail.article.blocks.map((block) => (
                            <SectionNote
                              key={block.id}
                              runId={detail.id}
                              block={block}
                              onSent={() => loadDetail(detail.id)}
                            />
                          ))}
                        </ul>
                      </section>
                    ) : null}

                    {articleReviewable && !showResearchTab ? (
                      <section className="border-t border-[var(--rule)] pt-6">
                        <h2 className="text-sm text-[var(--muted)]">Your call</h2>
                        <p className="mt-1 text-[15px] text-[var(--body)]">
                          Accept the draft, or reject it with a reason so the next one is better.
                          {seoReview?.summary ? ` ${seoReview.summary}` : ""}
                        </p>

                        {seoSuggestions.length ? (
                          <div className="mt-4 flex flex-wrap gap-2">
                            {seoSuggestions.map((item) => (
                              <button
                                key={item.label}
                                onClick={() => toggleReason(item.label)}
                                title={item.rationale}
                                className={`rounded-full border px-3.5 py-1.5 text-sm ${
                                  reasons.includes(item.label)
                                    ? "border-[var(--blue)] bg-[var(--blue)] text-white"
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
                          value={comment}
                          onChange={(event) => setComment(event.target.value)}
                          placeholder="Add a note for the drafter (optional)"
                          className="mt-3 w-full resize-none rounded-2xl border border-[var(--rule)] bg-[var(--field)] px-4 py-3 text-sm leading-6"
                        />

                        <div className="mt-3 flex gap-3">
                          <button
                            onClick={() => decideArticle("accept")}
                            disabled={busy}
                            className="rounded-full bg-[var(--ink)] px-5 py-2 text-sm text-[var(--paper)] disabled:opacity-40"
                          >
                            Accept article
                          </button>
                          <button
                            onClick={() => decideArticle("reject")}
                            disabled={busy}
                            className="rounded-full border border-[var(--rule)] px-5 py-2 text-sm text-[var(--body)] hover:border-[var(--red)] hover:text-[var(--red)] disabled:opacity-40"
                          >
                            Reject article
                          </button>
                        </div>
                      </section>
                    ) : null}

                    {reviewable || (showResearchTab && researchRejectable) ? (
                      <section className="border-t border-[var(--rule)] pt-6">
                        <h2 className="text-sm text-[var(--muted)]">Your call</h2>
                        <p className="mt-1 text-[15px] text-[var(--body)]">
                          {reviewable
                            ? "Accept the brief to draft from it, or reject it with a reason so the next brief is better."
                            : "Reject the research brief with a reason so the next one is better."}
                        </p>

                        {detail.brief?.suggested_feedback.length ? (
                          <div className="mt-4 flex flex-wrap gap-2">
                            {detail.brief.suggested_feedback.map((item) => (
                              <button
                                key={item.label}
                                onClick={() => toggleReason(item.label)}
                                title={item.rationale}
                                className={`rounded-full border px-3.5 py-1.5 text-sm ${
                                  reasons.includes(item.label)
                                    ? "border-[var(--blue)] bg-[var(--blue)] text-white"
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
                          value={comment}
                          onChange={(event) => setComment(event.target.value)}
                          placeholder="Note for the drafter, or why you're rejecting (optional)"
                          className="mt-3 w-full resize-none rounded-2xl border border-[var(--rule)] bg-[var(--field)] px-4 py-3 text-sm leading-6"
                        />

                        <div className="mt-3 flex gap-3">
                          {reviewable ? (
                            <button
                              onClick={() => decide("accept")}
                              disabled={busy}
                              className="rounded-full bg-[var(--ink)] px-5 py-2 text-sm text-[var(--paper)] disabled:opacity-40"
                            >
                              Accept research
                            </button>
                          ) : null}
                          <button
                            onClick={() => decide("reject")}
                            disabled={busy}
                            className="rounded-full border border-[var(--rule)] px-5 py-2 text-sm text-[var(--body)] hover:border-[var(--red)] hover:text-[var(--red)] disabled:opacity-40"
                          >
                            Reject research
                          </button>
                        </div>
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
                  <span className="truncate text-[var(--body)]">{eventLabel(event)}</span>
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
                      {money(usage.cost_usd)} · {(usage.total_tokens ?? 0).toLocaleString()} tokens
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

          <div className="mt-8 grid gap-10 md:grid-cols-[1fr_1.1fr]">
            <section>
              <h2 className="text-sm text-[var(--muted)]">Active instructions</h2>
              {fragments.length === 0 ? (
                <p className="mt-3 text-[15px] text-[var(--body)]">
                  Nothing learned yet. Reject a brief or comment on a section and it will appear
                  here.
                </p>
              ) : (
                <ul className="mt-3 space-y-3">
                  {fragments.map((fragment) => (
                    <li
                      key={fragment.id}
                      className="rounded-2xl border border-[var(--rule)] bg-[var(--field)] px-4 py-3"
                    >
                      <p className="text-xs text-[var(--muted)]">
                        {fragment.agent_role} · {fragment.scope_type}
                        {fragment.scope_value ? `:${fragment.scope_value}` : ""}
                      </p>
                      <p className="mt-1 text-[15px] leading-6">{fragment.text}</p>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section>
              <h2 className="text-sm text-[var(--muted)]">History</h2>
              <ol className="mt-3 space-y-2">
                {commits.map((commit) => (
                  <li
                    key={commit.id}
                    className="flex items-start justify-between gap-3 rounded-2xl border border-[var(--rule)] px-4 py-2.5"
                  >
                    <div className="min-w-0">
                      <p className="text-sm">
                        <span className="text-[var(--muted)] tabular-nums">#{commit.id} </span>
                        {commit.message}
                        {commit.tag ? (
                          <span className="ml-2 rounded-full bg-[var(--band)] px-2 py-0.5 text-xs">
                            {commit.tag}
                          </span>
                        ) : null}
                      </p>
                      <p className="text-xs text-[var(--muted)]">
                        {commit.fragments} fragments · {commit.created_at?.slice(0, 16)}
                      </p>
                    </div>
                    <button
                      onClick={() => checkoutCommit(commit.id)}
                      className="shrink-0 rounded-full border border-[var(--rule)] px-3 py-1 text-xs text-[var(--body)] hover:border-[var(--blue)]"
                    >
                      Checkout
                    </button>
                  </li>
                ))}
              </ol>
            </section>
          </div>
        </main>
      ) : null}

      {tab === "desk" ? (
        <main className="mx-auto w-full max-w-6xl px-6 py-8 flex-1">
          <h1 className="serif text-4xl leading-tight tracking-tight">The desk</h1>
          <p className="mt-2 text-[15px] text-[var(--body)]">
            How published articles are doing and what the managing editor suggests next.
          </p>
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

          <h2 className="mt-8 text-sm text-[var(--muted)]">Top articles</h2>
          {digest?.top.length ? (
            <div className="mt-3 overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="text-xs text-[var(--muted)]">
                  <tr className="border-b border-[var(--rule)]">
                    <th className="py-2 pr-4 font-normal">Run</th>
                    <th className="py-2 pr-4 font-normal">Article</th>
                    <th className="py-2 pr-4 text-right font-normal">Views</th>
                    <th className="py-2 pr-4 text-right font-normal">Clicks</th>
                    <th className="py-2 text-right font-normal">CTR</th>
                  </tr>
                </thead>
                <tbody>
                  {digest.top.map((row) => (
                    <tr key={row.run_id} className="border-b border-[var(--rule)]">
                      <td className="py-2 pr-4 tabular-nums text-[var(--muted)]">
                        #{row.run_id}
                      </td>
                      <td className="max-w-[42ch] truncate py-2 pr-4">
                        {row.title || row.topic}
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

          <h2 className="mt-8 text-sm text-[var(--muted)]">Pending edit proposals</h2>
          {digest?.pending_proposals.length ? (
            <ul className="mt-3 space-y-3">
              {digest.pending_proposals.map((proposal) => (
                <li
                  key={proposal.id}
                  className="rounded-2xl border border-[var(--rule)] bg-[var(--field)] px-4 py-3"
                >
                  <p className="text-sm font-medium">
                    #{proposal.run_id} {proposal.headline}
                  </p>
                  <p className="mt-1 text-sm text-[var(--body)]">{proposal.rationale}</p>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-3 text-[15px] text-[var(--body)]">No pending proposals.</p>
          )}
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
                  </p>
                  <p className="mt-1 text-xs text-[var(--muted)]">
                    Key found via <code>{elevenlabsStatus.env_var}</code> or the keychain.
                  </p>
                  <div className="mt-4 flex items-center gap-3">
                    <button
                      onClick={disconnectElevenLabs}
                      disabled={busy}
                      className="rounded-full border border-[var(--rule)] px-4 py-1.5 text-sm text-[var(--body)] hover:border-[var(--red)] hover:text-[var(--red)] disabled:opacity-40"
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
                  <button
                    onClick={connectElevenLabs}
                    disabled={busy || !elevenlabsForm.api_key.trim()}
                    className="mt-4 flex items-center gap-2 rounded-full bg-[var(--ink)] px-4 py-1.5 text-sm text-[var(--paper)] disabled:opacity-40"
                  >
                    <ElevenLabsIcon size={16} />
                    Connect ElevenLabs
                  </button>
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
                    Connected via {wpStatus.mode === "cli" ? "WP-CLI" : "REST"}
                    {wpStatus.url ? ` at ${wpStatus.url}` : wpStatus.path ? ` at ${wpStatus.path}` : ""}
                  </p>
                  <div className="mt-4 flex items-center gap-3">
                    <button
                      onClick={disconnectWordPress}
                      disabled={busy}
                      className="rounded-full border border-[var(--rule)] px-4 py-1.5 text-sm text-[var(--body)] hover:border-[var(--red)] hover:text-[var(--red)] disabled:opacity-40"
                    >
                      Disconnect
                    </button>
                  </div>
                </>
              ) : (
                <>
                  <p className="mt-2 text-sm leading-6 text-[var(--body)]">
                    Use the REST API with an application password, or publish through WP-CLI
                    (<code>wp post create</code>). You can also connect during{" "}
                    <code>bloggy init</code>.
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
                        <label className="flex flex-col gap-1 text-xs text-[var(--muted)]">
                          Username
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
                          Application password
                          <input
                            type="password"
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
                    className="mt-4 flex items-center gap-2 rounded-full bg-[var(--ink)] px-4 py-1.5 text-sm text-[var(--paper)] disabled:opacity-40"
                  >
                    <WordPressIcon size={16} />
                    Sign in to WordPress
                  </button>
                </>
              )}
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
      />
    </div>
  );
}
