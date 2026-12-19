import type { WireEvent } from "./events";
import { Mascot, type MascotState } from "./Mascot";

type StageState = "todo" | "working" | "done" | "failed";

type Stage = {
  key: string;
  label: string;
  state: StageState;
};

/** The one thing the editor is being asked to do next, shown on the desk bar. */
export type DeskAction = { label: string; onClick: () => void };

const RESEARCH_DONE = new Set([
  "research_ready",
  "research_accepted",
  "research_rejected",
  "drafting",
  "seo_review",
  "article_ready",
  "article_accepted",
  "article_rejected",
]);
const DRAFT_DONE = new Set([
  "seo_review",
  "article_ready",
  "article_accepted",
  "article_rejected",
]);
const ARTICLE_DONE = new Set(["article_ready", "article_accepted", "article_rejected"]);

function stagesFor(
  status: string | null | undefined,
  videoStatus: string | null | undefined,
  failed = false,
) {
  const s = status ?? "";
  const v = videoStatus ?? "";
  const videoWorking = ["queued", "rendering", "preview_ready"].includes(v);
  return [
    {
      key: "research",
      label: "Research",
      state:
        s === "queued" || s === "researching"
          ? "working"
          : s === "failed"
            ? "failed"
            : RESEARCH_DONE.has(s)
              ? "done"
              : "todo",
    },
    {
      key: "draft",
      label: "Draft",
      state:
        failed && s === "research_accepted"
          ? "failed"
          : s === "research_accepted" || s === "drafting"
            ? "working"
            : DRAFT_DONE.has(s)
              ? "done"
              : "todo",
    },
    {
      key: "seo",
      label: "SEO and AEO",
      state: s === "seo_review" ? "working" : ARTICLE_DONE.has(s) ? "done" : "todo",
    },
    {
      key: "video",
      label: "Video",
      state: videoWorking
        ? "working"
        : v === "ready"
          ? "done"
          : v === "failed"
            ? "failed"
            : "todo",
    },
  ] satisfies Stage[];
}

function currentLine(
  status: string | null | undefined,
  videoStatus: string | null | undefined,
  failed = false,
): string {
  const s = status ?? "";
  const v = videoStatus ?? "";
  if (failed && s === "research_accepted") return "Drafting stopped, check the error";
  if (["queued", "rendering", "preview_ready"].includes(v)) {
    return v === "preview_ready" ? "Preview ready, finishing the video" : "Rendering the explainer video";
  }
  if (s === "queued" || s === "researching") return "Researching the web";
  if (s === "research_ready") return "Brief ready for your review";
  if (s === "research_accepted") return "Picking up the pen";
  if (s === "drafting") return "Drafting the article";
  if (s === "seo_review") return "Checking SEO and AEO";
  if (s === "article_ready") return "Draft ready for your review";
  if (s === "article_accepted") return "Article accepted";
  if (s === "article_rejected") return "Article rejected, notes saved";
  if (s === "research_rejected") return "Brief rejected, notes saved";
  if (s === "failed") return "Something went wrong";
  return "Ready when you are";
}

function pandaStateFor(
  status: string | null | undefined,
  videoStatus: string | null | undefined,
  stages: Stage[],
  failed = false,
): MascotState {
  if (failed || status === "failed" || videoStatus === "failed") return "error";
  if (stages.some((stage) => stage.state === "working")) return "working";
  if (status === "article_accepted" || videoStatus === "ready") return "done";
  return "idle";
}

function wireLine(event: WireEvent | undefined): [string, string] {
  if (!event) return ["", "The desk is quiet"];
  const message = event.payload?.message;
  if (typeof message === "string" && message) return [event.type, message];
  if (event.type === "research.ready") {
    const sources = event.payload?.sources;
    return [event.type, sources ? `Brief written from ${sources} sources` : "Brief written"];
  }
  if (event.type === "research.started") return [event.type, "Gathering sources"];
  if (event.type === "run.created") return [event.type, "The desk takes the assignment"];
  if (event.type === "research.accepted") return [event.type, "Pen picked up"];
  if (event.type === "research.rejected") return [event.type, "Back to the sources"];
  if (event.type === "article.redraft") return [event.type, "Redrafting with notes"];
  if (event.type === "source.updated") return [event.type, "Source marked"];
  if (event.type === "draft.started") return [event.type, "Pen to paper"];
  if (event.type === "seo.started") return [event.type, "Checking reach"];
  if (event.type === "seo.reviewed") {
    const score = event.payload?.score;
    return [event.type, score ? `Scored ${score}/10` : "Review done"];
  }
  if (event.type === "seo.failed") return [event.type, "SEO review failed"];
  if (event.type === "article.ready") return [event.type, "Draft written"];
  if (event.type === "article.accepted") return [event.type, "Article accepted"];
  if (event.type === "article.rejected") return [event.type, "Article rejected"];
  if (event.type === "draft.failed") return [event.type, "Draft failed"];
  if (event.type === "draft.blocked") return [event.type, "Cost cap reached"];
  if (event.type === "feedback.recorded") return [event.type, "Feedback recorded"];
  if (event.type === "prompt.refined") return [event.type, "Instructions updated"];
  if (event.type === "prompt.unchanged") return [event.type, "No instruction change"];
  if (event.type === "prompt.failed") return [event.type, "Refinement failed"];
  if (event.type === "video.queued") return [event.type, "Video queued"];
  if (event.type === "video.started") return [event.type, "Rendering video"];
  if (event.type === "video.preview_ready") return [event.type, "Preview ready"];
  if (event.type === "video.ready") return [event.type, "Video ready"];
  if (event.type === "video.failed") return [event.type, "Video failed"];
  if (event.type === "video.cancelled") return [event.type, "Video cancelled"];
  if (event.type === "run.deleted") return [event.type, "Run removed, memory kept"];
  if (event.type === "run.failed") return [event.type, "Run failed"];
  // Other events stay off the desk bar: the last event lingers there, and an old failure
  // next to the current status would mislead. The wire page describes every event.
  return [event.type, ""];
}

const STAGE_MARK: Record<StageState, string> = {
  todo: "○",
  working: "●",
  done: "✓",
  failed: "×",
};

const STAGE_CLASS: Record<StageState, string> = {
  todo: "text-[var(--muted)]",
  working: "text-[var(--ink)]",
  done: "text-[var(--live)]",
  failed: "text-[var(--red)]",
};

export function Newsroom({
  status,
  videoStatus = null,
  events,
  showWire = true,
  failed = false,
  action = null,
}: {
  status: string | null | undefined;
  videoStatus?: string | null;
  events: WireEvent[];
  showWire?: boolean;
  failed?: boolean;
  action?: DeskAction | null;
}) {
  const stages = stagesFor(status, videoStatus, failed);
  const current = currentLine(status, videoStatus, failed);
  const latest = events[events.length - 1];
  const [type, text] = wireLine(latest);
  const pandaState = pandaStateFor(status, videoStatus, stages, failed);

  return (
    <footer
      aria-label="Newsroom desk"
      className="fixed inset-x-0 bottom-0 z-30 border-t border-[var(--rule)] bg-[var(--paper)]/95 backdrop-blur"
    >
      <div className="mx-auto flex w-full max-w-6xl items-center gap-4 px-6 py-2">
        <Mascot state={pandaState} size={40} label={`Bloggy panda, ${current}`} />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
            <span aria-live="polite" className="text-[13px] text-[var(--ink)]">
              {current}
            </span>
            {showWire && text ? (
              <span className="min-w-0 truncate font-mono text-[11px] text-[var(--muted)]">
                {type ? <span className="mr-2 text-[var(--blue)]">{type}</span> : null}
                {text}
                <span className="ml-1 inline-block h-3 w-1.5 translate-y-[2px] bg-[var(--ink)] wire-cursor" />
              </span>
            ) : null}
          </div>
          <ol className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px]">
            {stages.map((stage) => (
              <li key={stage.key} className={STAGE_CLASS[stage.state]}>
                <span aria-hidden="true" className="mr-1">
                  {STAGE_MARK[stage.state]}
                </span>
                {stage.label}
                <span className="sr-only">: {stage.state}</span>
              </li>
            ))}
          </ol>
        </div>
        {action ? (
          <button
            type="button"
            onClick={action.onClick}
            className="shrink-0 rounded-full bg-[var(--ink)] px-4 py-1.5 text-sm text-[var(--paper)]"
          >
            {action.label}
          </button>
        ) : null}
      </div>
    </footer>
  );
}
