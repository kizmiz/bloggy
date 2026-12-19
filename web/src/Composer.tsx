import { useRef, useState } from "react";

export type Attachment = {
  key: string;
  file: File;
  preview?: string;
};

const ACCEPT =
  "image/*,.pdf,.txt,.md,.markdown,.csv,.json,.yaml,.yml,.rst,.doc,.docx,.html";
const MAX_BYTES = 25 * 1024 * 1024;

function PlusIcon() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
      <path d="M12 5v14M5 12h14" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
    </svg>
  );
}

function ArrowIcon() {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
      <path
        d="M12 19V5M6 11l6-6 6 6"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function Composer({
  busy,
  onSubmit,
}: {
  busy: boolean;
  onSubmit: (topic: string, files: File[], directDraft: boolean) => Promise<boolean>;
}) {
  const [topic, setTopic] = useState("");
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [dragging, setDragging] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [directDraft, setDirectDraft] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const textarea = useRef<HTMLTextAreaElement>(null);

  function addFiles(list: FileList | File[]) {
    const incoming = Array.from(list);
    const tooBig = incoming.filter((file) => file.size > MAX_BYTES);
    const ok = incoming.filter((file) => file.size <= MAX_BYTES && file.size > 0);
    setNotice(tooBig.length ? `${tooBig[0].name} is over 25 MB and was not added.` : null);
    setAttachments((previous) => [
      ...previous,
      ...ok.map((file) => ({
        key: `${file.name}-${file.size}-${file.lastModified}-${Math.random()}`,
        file,
        preview: file.type.startsWith("image/") ? URL.createObjectURL(file) : undefined,
      })),
    ]);
  }

  function remove(key: string) {
    setAttachments((previous) => {
      const item = previous.find((entry) => entry.key === key);
      if (item?.preview) URL.revokeObjectURL(item.preview);
      return previous.filter((entry) => entry.key !== key);
    });
  }

  function grow() {
    const element = textarea.current;
    if (!element) return;
    element.style.height = "auto";
    element.style.height = `${Math.min(element.scrollHeight, 220)}px`;
  }

  async function submit() {
    if (!topic.trim() || busy) return;
    const ok = await onSubmit(
      topic,
      attachments.map((item) => item.file),
      directDraft,
    );
    if (ok) {
      attachments.forEach((item) => item.preview && URL.revokeObjectURL(item.preview));
      setAttachments([]);
      setTopic("");
      setNotice(null);
      requestAnimationFrame(grow);
    }
  }

  const canSend = topic.trim().length > 0 && !busy;

  return (
    <div>
      <div
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          if (event.dataTransfer.files.length) addFiles(event.dataTransfer.files);
        }}
        className={`composer rounded-[28px] border bg-[var(--field)] transition-colors ${
          dragging ? "border-[var(--blue)] bg-[var(--blue)]/8" : "border-[var(--rule)]"
        }`}
      >
        {attachments.length ? (
          <ul className="flex flex-wrap gap-2 px-4 pt-4">
            {attachments.map((item) => (
              <li
                key={item.key}
                className="flex items-center gap-2 rounded-2xl border border-[var(--rule)] bg-[var(--paper)] py-1.5 pl-1.5 pr-2"
              >
                {item.preview ? (
                  <img src={item.preview} alt="" className="h-9 w-9 rounded-xl object-cover" />
                ) : (
                  <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-[var(--band)] text-[10px] uppercase text-[var(--muted)]">
                    {item.file.name.split(".").pop()?.slice(0, 4) || "file"}
                  </span>
                )}
                <span className="min-w-0">
                  <span className="block max-w-[16ch] truncate text-xs text-[var(--ink)]">
                    {item.file.name}
                  </span>
                  <span className="block text-[11px] text-[var(--muted)]">
                    {formatSize(item.file.size)}
                  </span>
                </span>
                <button
                  onClick={() => remove(item.key)}
                  aria-label={`Remove ${item.file.name}`}
                  className="ml-1 flex h-6 w-6 items-center justify-center rounded-full text-[var(--muted)] hover:bg-[var(--band)] hover:text-[var(--ink)]"
                >
                  <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
                    <path
                      d="M6 6l12 12M18 6L6 18"
                      stroke="currentColor"
                      strokeWidth="2"
                      strokeLinecap="round"
                    />
                  </svg>
                </button>
              </li>
            ))}
          </ul>
        ) : null}

        <div className="flex items-end gap-2 px-2.5 py-2.5">
          <button
            onClick={() => fileInput.current?.click()}
            aria-label="Add files or images"
            title="Add files or images"
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full text-[var(--body)] hover:bg-[var(--band)] hover:text-[var(--ink)]"
          >
            <PlusIcon />
          </button>
          <input
            ref={fileInput}
            type="file"
            multiple
            accept={ACCEPT}
            className="hidden"
            onChange={(event) => {
              if (event.target.files?.length) addFiles(event.target.files);
              event.target.value = "";
            }}
          />

          <label htmlFor="topic" className="sr-only">
            Topic
          </label>
          <textarea
            id="topic"
            ref={textarea}
            autoFocus
            rows={1}
            value={topic}
            onChange={(event) => {
              setTopic(event.target.value);
              grow();
            }}
            onPaste={(event) => {
              const files = Array.from(event.clipboardData.files);
              if (files.length) {
                event.preventDefault();
                addFiles(files);
              }
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                submit();
              }
            }}
            placeholder="Give the newsroom a topic"
            className="composer-field min-h-10 flex-1 resize-none border-0 bg-transparent py-2 text-[17px] leading-6 placeholder:text-[var(--muted)]"
          />

          <button
            onClick={submit}
            disabled={!canSend}
            aria-label={busy ? "Starting research" : "Start research"}
            title="Start research"
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-[var(--ink)] text-[var(--paper)] transition-colors disabled:bg-[var(--band)] disabled:text-[var(--muted)]"
          >
            {busy ? (
              <span className="h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent" />
            ) : (
              <ArrowIcon />
            )}
          </button>
        </div>
      </div>

      <div className="mt-3 flex flex-col items-center gap-2">
        <label className="flex cursor-pointer items-center gap-2 text-xs text-[var(--body)]">
          <input
            type="checkbox"
            checked={directDraft}
            onChange={(event) => setDirectDraft(event.target.checked)}
            className="h-3.5 w-3.5 accent-[var(--ink)]"
          />
          Draft directly
          <span className="text-[var(--muted)]">
            {directDraft ? "research, then straight to the draft" : "review the brief before drafting"}
          </span>
        </label>
        <p className="px-5 text-center text-xs text-[var(--muted)]">
          {notice ??
            (directDraft
              ? "Research runs, then the draft appears without a review stop."
              : "Add notes, papers or images with + or drop them in. You approve the research before anything is written.")}
        </p>
      </div>
    </div>
  );
}
