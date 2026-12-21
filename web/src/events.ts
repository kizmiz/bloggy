// One plain sentence per newsroom event, shared by the wire page and the desk bar.

export type WireEvent = {
  id: number;
  type: string;
  payload: Record<string, unknown>;
};

function str(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

function num(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function plural(count: number, noun: string): string {
  return `${count} ${noun}${count === 1 ? "" : "s"}`;
}

function clip(text: string, max = 140): string {
  const flat = text.replace(/\s+/g, " ").trim();
  return flat.length > max ? `${flat.slice(0, max - 1)}…` : flat;
}

/** "publish.failed" reads as "Publish failed" when an event has no description of its own. */
function humanize(type: string): string {
  const words = type.replace(/[._]+/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : "Event";
}

function withReason(label: string, reason: string): string {
  return reason ? `${label}: ${clip(reason)}` : label;
}

/**
 * Describe an event the way an editor would say it. `cleanError` turns raw provider
 * errors (JSON bodies, stack fragments) into a readable line.
 */
export function describeEvent(
  event: WireEvent,
  cleanError: (input: unknown) => string = (input) => String(input ?? ""),
): string {
  const payload = event.payload ?? {};
  const error = str(payload.error) ? cleanError(payload.error) : "";
  const comment = str(payload.comment);

  switch (event.type) {
    case "run.created":
      return withReason("New topic", str(payload.topic));
    case "run.deleted":
      return "Run removed, memory kept";
    case "run.failed":
      return withReason("Run failed", error);
    case "research.started":
      return "Researching the web";
    case "research.ready": {
      const sources = num(payload.sources);
      return sources ? `Brief ready from ${plural(sources, "source")}` : "Brief ready";
    }
    case "research.accepted":
      return "Research accepted";
    case "research.rejected":
      return withReason("Research rejected", comment);
    case "source.updated": {
      const status = str(payload.status);
      if (status === "accepted") return "Source kept";
      if (status === "rejected") return "Source dropped";
      return "Source decision cleared";
    }
    case "draft.started":
      return "Drafting the article";
    case "draft.failed":
      return withReason("Draft failed", error);
    case "draft.blocked":
      return "Draft stopped at the cost cap";
    case "seo.started": {
      const round = num(payload.round);
      return round && round > 1 ? `SEO review, round ${round}` : "SEO review started";
    }
    case "seo.reviewed": {
      const score = num(payload.score);
      const issues = num(payload.issues);
      if (score === null) return "SEO review done";
      if (payload.verdict === "pass") return `SEO passed the draft at ${score}/10`;
      return issues === null
        ? `SEO review scored ${score}/10`
        : `SEO review scored ${score}/10 with ${plural(issues, "issue")}`;
    }
    case "seo.sent_back": {
      const note = str(payload.note);
      return note ? `SEO sent the draft back: ${note}` : "SEO sent the draft back for a redraft";
    }
    case "seo.unresolved":
      return "SEO still wants changes; the editor gets its note";
    case "seo.failed":
      return withReason("SEO review failed", error);
    case "article.ready":
      return withReason("Draft ready", str(payload.title));
    case "article.edited": {
      const version = num(payload.version);
      return version ? `You edited the draft (version ${version})` : "You edited the draft";
    }
    case "article.accepted":
      return "Article accepted";
    case "article.rejected":
      return withReason("Article rejected", comment);
    case "article.redraft":
      return "Redrafting with your notes";
    case "article.published":
      return str(payload.target) === "manual"
        ? "Marked as published"
        : "Published to WordPress";
    case "publish.failed":
      return withReason("Publishing failed", error);
    case "feedback.recorded":
      return "Feedback recorded";
    case "metrics.recorded": {
      const views = num(payload.views);
      return views === null ? "Metrics recorded" : `Metrics recorded, ${plural(views, "view")}`;
    }
    case "metrics.refreshed": {
      const refreshed = num(payload.refreshed);
      const posts = num(payload.posts);
      return refreshed === null || posts === null
        ? "WordPress stats refreshed"
        : `WordPress stats refreshed for ${refreshed} of ${plural(posts, "post")}`;
    }
    case "proposals.generated":
      return "Managing editor suggested edits";
    case "proposal.applied":
      return "Edit proposal applied as a new version";
    case "profile.updated":
      return "Editor profile updated";
    case "prompt.refined": {
      const counts = [
        num(payload.added) ? `${payload.added} added` : "",
        num(payload.revised) ? `${payload.revised} revised` : "",
        num(payload.retired) ? `${payload.retired} retired` : "",
      ].filter(Boolean);
      const message = str(payload.message);
      const base = message ? `Learned: ${clip(message)}` : "Instructions updated";
      return counts.length ? `${base} (${counts.join(", ")})` : base;
    }
    case "prompt.unchanged":
      return "No instruction changes needed";
    case "prompt.failed":
      return withReason("Learning failed", error);
    case "audio.script_queued":
      return "Writing the narration script";
    case "audio.script_ready":
      return "Narration script ready";
    case "audio.script_updated":
      return "Narration script edited";
    case "audio.queued":
      return "Narration queued";
    case "audio.started":
      return "Recording the narration";
    case "audio.ready":
      return "Narration ready";
    case "audio.failed":
      return withReason("Narration failed", error);
    case "video.queued":
      return "Video queued";
    case "video.started":
    case "video.progress":
      return "Rendering the video";
    case "video.preview_ready":
      return "Video preview ready";
    case "video.ready":
      return "Video ready";
    case "video.failed":
      return withReason("Video failed", error);
    case "video.cancelled":
      return "Video render cancelled";
    case "figure.ready": {
      const key = str(payload.key);
      const by = str(payload.engine) === "manim" ? "drawn with Manim" : "generated";
      return key ? `Figure ${key} ${by}` : "Figure ready";
    }
    case "figure.failed": {
      const key = str(payload.key);
      return withReason(key ? `Figure ${key} failed` : "Figure failed", error);
    }
    default: {
      const message = str(payload.message);
      return message || humanize(event.type);
    }
  }
}
