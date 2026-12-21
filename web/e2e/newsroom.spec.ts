import { expect, test } from "@playwright/test";

test("init → research accept → draft → feedback → refine → video", async ({ page }) => {
  await page.goto("/");

  // First-run profile card.
  await expect(page.getByText("First, a little about you")).toBeVisible();
  await page.getByLabel("Your name").fill("Editor");
  await page.getByLabel("Blog website").fill("https://blog.example");
  await page.getByLabel("Blog publisher").selectOption("wordpress");
  await page.getByLabel("What do you write about?").fill("ML systems");
  await page.getByRole("button", { name: "Save and start writing" }).click();
  await expect(page.getByText("First, a little about you")).toBeHidden();

  // Start a topic.
  await page.locator("#topic").fill("prompt caching for agents");
  await page.getByRole("button", { name: "Start research" }).click();

  // Research gate.
  await expect(page.getByRole("button", { name: "Accept research" })).toBeVisible({
    timeout: 15_000,
  });
  await page.getByRole("button", { name: "Accept research" }).click();

  // Article gate and rendered draft.
  await expect(page.getByRole("button", { name: "Accept article" })).toBeVisible({
    timeout: 15_000,
  });
  await expect(
    page.getByRole("heading", { name: "Cache-safe prompt layouts" }),
  ).toBeVisible();
  await expect(page.locator(".panda")).toBeVisible();
  const desk = page.getByRole("contentinfo", { name: "Newsroom desk" });
  await expect(desk).toBeVisible();

  // The figures the drafter asked for show in place: one from the image model, one drawn
  // with Manim, each with its caption, and each can be made again from the Figures list.
  const figures = page.getByRole("region", { name: "Figures" });
  await expect(page.locator('img[src*="/figures/fig-1/file"]')).toBeVisible({ timeout: 15_000 });
  await expect(page.locator('img[src*="/figures/fig-2/file"]')).toBeVisible();
  await expect(page.getByText("Stable blocks first, volatile last.")).toBeVisible();
  await expect(figures.getByText("Image model meta/muse-image-2")).toBeVisible();
  await expect(figures.getByText("Drawn with Manim", { exact: true })).toBeVisible();
  await figures.getByLabel("Prompt for fig-1").fill("A calmer stack of blocks, no text.");
  await figures.getByRole("button", { name: "Make fig-1 again" }).click();
  await expect(page.locator('img[src*="/figures/fig-1/file?v=2"]')).toBeVisible({
    timeout: 15_000,
  });
  // A note on a figure, with the same pre-set buttons, teaches the drafter for next time.
  const figureNote = figures.getByLabel("Note on figure fig-1");
  await figureNote.fill("Show the cache as a shelf, not a stack.");
  await figures.getByRole("button", { name: "Too long or repetitive" }).first().click();
  await figures.getByRole("button", { name: "Send" }).first().click();
  await expect(figureNote).toHaveValue("");

  // The draft view holds the article and its verdict only: media and publishing have
  // their own views, so nothing is duplicated on one long page.
  await expect(page.getByRole("heading", { name: "Storyboard and video" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Publish live" })).toHaveCount(0);

  // The desk bar takes the editor straight to the verdict.
  await desk.getByRole("button", { name: "Give your verdict" }).click();
  await expect(page.locator("#verdict")).toBeInViewport();

  // Section feedback opens in place, under the section it is about.
  await page.getByRole("button", { name: "Feedback on section Why order matters" }).click();
  await page.getByLabel("Section feedback").fill("Name the query in the heading.");
  await page.getByRole("button", { name: "Send section feedback" }).click();
  await expect(page.getByText("Saved. The next draft learns from it.")).toBeVisible();
  await expect(page.getByLabel("Section feedback")).toHaveValue("");

  // Scene feedback from the storyboard, in the Voice and video view.
  await page.getByRole("tab", { name: "Voice and video" }).click();
  // The view opens on one choice: how this post goes out (video, audio or text).
  await expect(page.getByRole("radiogroup", { name: "Post format" })).toBeVisible();
  const storyboard = page.locator("section").filter({
    has: page.getByRole("heading", { name: "Storyboard and video" }),
  });
  await storyboard.locator("input").first().fill("Make the equation bigger.");
  // Scene notes carry the same pre-set buttons as section notes.
  await storyboard.getByRole("button", { name: "Too long or repetitive" }).click();
  await storyboard.getByRole("button", { name: "Send" }).first().click();
  await expect(storyboard.locator("input").first()).toHaveValue("");

  const runId = Number(new URL(page.url()).hash.split("/").pop());
  expect(runId).toBeGreaterThan(0);

  // The Prompts page says how many decisions are waiting and learns from them on demand.
  await page.getByRole("button", { name: "Prompts" }).click();
  await expect(page.getByText(/^\d+ decisions? since the last update/)).toBeVisible();
  // Which decisions are waiting is spelled out, and each opens the run it was made on.
  await page.getByText("Which decisions are waiting").click();
  await expect(page.getByText("Name the query in the heading.")).toBeVisible();
  await expect(page.getByText("Make the equation bigger.")).toBeVisible();
  await page.getByTitle("Open the run this decision was made on").first().click();
  await expect(page).toHaveURL(new RegExp(`#/research/${runId}$`));
  await expect(page.getByRole("tab", { name: /^Draft/ })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await page.getByRole("button", { name: "Prompts" }).click();
  await expect(page.getByText(/^\d+ decisions? since the last update/)).toBeVisible();
  // The editor can see what the refiner would change before applying it.
  await page.getByRole("button", { name: "See what it would change" }).click();
  await expect(page.getByText("What the next update would do")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText("Open with a direct answer.", { exact: true })).toBeVisible();
  await expect(page.getByText("why: Test feedback.")).toBeVisible();
  await page.getByRole("button", { name: "Discard" }).click();
  await expect(page.getByText("What the next update would do")).toHaveCount(0);
  // The Write tab says when decisions are waiting, so nothing is learned late by surprise.
  await page.getByRole("button", { name: "Write", exact: true }).click();
  await expect(
    page.getByText(/\d+ decisions? from your latest runs (is|are) waiting to be learned from\./),
  ).toBeVisible();
  await page.getByRole("button", { name: "Update instructions now" }).click();
  await page.getByRole("button", { name: "Prompts" }).click();
  await expect(page.getByRole("status")).toHaveText(
    "Instructions updated: Learn from recent decisions (1 added)",
    { timeout: 20_000 },
  );
  await expect(page.getByText("Up to date with your decisions.", { exact: false })).toBeVisible();
  await expect(
    page.locator("li").filter({ hasText: "Learn from recent decisions" }),
  ).toBeVisible();
  await expect(page.getByText("Open with a direct answer.")).toBeVisible();
  await expect(page.getByText("added in the last update")).toBeVisible();

  // Every learned instruction can explain itself: its reason and the decisions behind it.
  const learned = page.locator("li").filter({ hasText: "Open with a direct answer." });
  await learned.getByRole("button", { name: /^Why instruction \d+ exists$/ }).click();
  await expect(learned.getByText(/^Learned on /)).toBeVisible();
  await expect(learned.getByText("Test feedback.")).toBeVisible();
  await expect(learned.getByText("“Name the query in the heading.”", { exact: false })).toBeVisible();
  // A decision opens its run on the view it was made in: research decisions on Research.
  await learned
    .getByRole("button", { name: "Research accepted on Cache-safe prompt layouts" })
    .click();
  await expect(page).toHaveURL(new RegExp(`#/research/${runId}$`));
  await expect(page.getByRole("tab", { name: /^Research/ })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await page.getByRole("button", { name: "Prompts" }).click();
  await learned
    .getByRole("button", { name: "Section note on Cache-safe prompt layouts" })
    .click();
  await expect(page.getByRole("tab", { name: /^Draft/ })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await page.getByRole("button", { name: "Prompts" }).click();

  // The editor can write, reword and retire instructions by hand.
  await page.getByLabel("New instruction").fill("Always include one worked example.");
  await page.getByRole("button", { name: "Add instruction" }).click();
  const mine = page.locator("li").filter({ hasText: "Always include one worked example." });
  await expect(mine.getByText("written by you")).toBeVisible();
  await expect(page.getByLabel("New instruction")).toHaveValue("");
  await mine.getByRole("button", { name: /^Edit instruction/ }).click();
  await page
    .getByRole("textbox", { name: /^Instruction \d+$/ })
    .fill("Include one worked example readers can check.");
  await page.getByRole("button", { name: "Save wording" }).click();
  const reworded = page
    .locator("li")
    .filter({ hasText: "Include one worked example readers can check." });
  await expect(reworded).toBeVisible();
  await expect(page.getByText("Editor edited instruction", { exact: false })).toBeVisible();
  await reworded.getByRole("button", { name: /^Retire instruction \d+$/ }).click();
  await reworded.getByRole("button", { name: "Retire instruction", exact: true }).click();
  await expect(reworded).toHaveCount(0);
  await expect(page.getByText("Open with a direct answer.")).toBeVisible();

  // The logo is the way back to the Write tab from anywhere.
  await page.getByRole("button", { name: "Bloggy", exact: true }).click();
  await expect(page).toHaveURL(/#\/write$/);
  await expect(page.getByRole("button", { name: "Write" })).toHaveAttribute(
    "aria-current",
    "page",
  );

  // Back to the run and render the video.
  await page.getByRole("button", { name: "Research", exact: true }).click();
  // The draft says which learned instructions shaped it.
  await page.getByRole("tab", { name: "Draft" }).click();
  await page.getByText("What the agents were told for this run").click();
  await expect(page.getByText("Open with a direct answer.", { exact: true })).toBeVisible();
  // One voice list serves narration and the video voice-over (the fake daemon has no TTS key).
  await page.route("**/api/v1/connectors/tts/voices*", (route) =>
    route.fulfill({
      json: {
        connected: true,
        provider: "elevenlabs",
        default_voice: "ada",
        voices: [
          { id: "ada", name: "Ada", description: "" },
          { id: "ben", name: "Ben", description: "" },
        ],
        error: null,
      },
    }),
  );
  await page.getByRole("tab", { name: "Voice and video" }).click();
  const narrationVoice = page.getByRole("combobox", { name: "Voice", exact: true });
  await expect(narrationVoice.locator("option", { hasText: "Ben" })).toHaveCount(1);
  await narrationVoice.selectOption("ben");
  // The picked voice can become the default every new run starts with.
  const saveVoice = page.getByRole("button", { name: "Use this voice by default" });
  await expect(saveVoice).toBeVisible();
  await saveVoice.click();
  await expect(page.getByText("New runs will start with Ben.")).toBeVisible();
  await expect(saveVoice).toHaveCount(0);
  // The picked voice can be heard before committing to a full narration.
  await page.getByRole("button", { name: "Hear this voice" }).click();
  await expect(page.locator('audio[src^="blob:"]')).toBeVisible({ timeout: 15_000 });
  const sync = page.getByRole("checkbox", { name: "Voice-over in sync with the video" });
  await sync.check();
  // The voice-over follows the narration voice and shows names, not ids.
  await expect(page.locator("select").filter({ hasText: "Ada" }).last()).toHaveValue("ben");
  await sync.uncheck();
  // Render with the voice-over muxed in, so the post can carry it.
  await sync.check();
  await page.unroute("**/api/v1/connectors/tts/voices*");
  await expect(page.getByRole("button", { name: "Render video" })).toBeVisible();
  await page.getByRole("button", { name: "Render video" }).click();
  await expect(page.locator('video[src*="kind=final"]')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/Video \d+ is ready\./)).toBeVisible();
  // Downloads are saved under the article's name, not "file".
  const mp4 = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download MP4" }).click();
  expect((await mp4).suggestedFilename()).toBe("cache-safe-prompt-layouts.mp4");

  // Narration alone gives the article an audio player on top, or a plain audio download.
  await page.getByRole("button", { name: "Generate script" }).click();
  await expect(
    page.getByRole("textbox", { name: "Narration script", exact: true }),
  ).not.toHaveValue("");
  await page.getByRole("button", { name: "Synthesize audio" }).click();
  await expect(page.locator('audio[src*="/audio/file"]')).toBeVisible({ timeout: 15_000 });
  // The narration takes a note, which the learning loop keeps for the narrator.
  const narrationNote = page.getByLabel("Note on Narration script");
  await narrationNote.fill("Open with the puzzle, drop the welcome.");
  await narrationNote.press("Enter");
  await expect(narrationNote).toHaveValue("");
  // The run list says at a glance which drafts have narration, video or are published.
  const runItem = page
    .locator("aside")
    .getByRole("button", { name: /Cache-safe prompt layouts/ });
  await expect(runItem.getByText("Narration", { exact: true })).toBeVisible();
  await expect(runItem.getByText("Video", { exact: true })).toBeVisible();
  await expect(runItem.getByText("Published", { exact: true })).toHaveCount(0);

  // Publishing lives in one place and is honest about what it can do right now.
  await page.getByRole("tab", { name: "Publish", exact: true }).click();
  await expect(page.getByText("WordPress is not connected.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Publish live" })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Save as WordPress draft" })).toBeDisabled();
  // A post can also be scheduled; the button waits for a time to be picked.
  await expect(page.getByLabel("Or schedule for")).toBeVisible();
  await expect(page.getByRole("button", { name: "Schedule", exact: true })).toBeDisabled();
  await expect(page.getByRole("link", { name: "Download bundle (.zip)" })).toBeVisible();
  const md = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download Markdown" }).click();
  expect((await md).suggestedFilename()).toBe("cache-safe-prompt-layouts.md");
  const bundle = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download bundle (.zip)" }).click();
  expect((await bundle).suggestedFilename()).toBe("cache-safe-prompt-layouts-bundle.zip");
  // Whatever the format, the narration downloads as a tagged MP3 for a podcast host.
  const narrationMp3 = page.waitForEvent("download");
  await page.getByRole("link", { name: "download the narration", exact: true }).click();
  expect((await narrationMp3).suggestedFilename()).toBe(
    "cache-safe-prompt-layouts-narration.mp3",
  );
  // One choice for how the post goes out. With a voiced video ready, video is suggested, and
  // a video post speaks with its own voice-over: no narration player on top as well.
  const formats = page.getByRole("radiogroup", { name: "Post format" });
  const asVideo = formats.getByRole("radio", { name: /^Video/ });
  const asAudio = formats.getByRole("radio", { name: /^Audio/ });
  const asText = formats.getByRole("radio", { name: /^Text/ });
  await expect(asVideo).toHaveAttribute("aria-checked", "true");
  // With nothing published yet, the suggestion comes from what is ready, and says so.
  await expect(
    page.getByText("Suggested: A voiced video is ready. Pick one to keep it."),
  ).toBeVisible();
  await expect(
    page.getByText(
      "WordPress gets the article with the video on top, speaking with its voice-over.",
    ),
  ).toBeVisible();
  // The first figure in the article doubles as the post's featured image.
  await expect(
    page.getByText("fig-1, the first figure in the article, becomes the featured image."),
  ).toBeVisible();
  // Audio puts the narration player on top instead; the choice is kept on the run.
  await asAudio.click();
  await expect(asAudio).toHaveAttribute("aria-checked", "true");
  await expect(page.getByText(/^Your choice for this post\./)).toBeVisible();
  await expect(
    page.getByText("WordPress gets the article with the narration player on top."),
  ).toBeVisible();
  // Text sends the article alone; the narration stays a download.
  await asText.click();
  await expect(
    page.getByText("WordPress gets the article alone. The narration stays here to download."),
  ).toBeVisible();
  const saved = await (await page.request.get(`/api/v1/runs/${runId}`)).json();
  expect(saved.post_format).toBe("text");
  // Arrow keys move through the formats like any radio group.
  await asText.press("ArrowLeft");
  await expect(asAudio).toHaveAttribute("aria-checked", "true");
  await asVideo.click();
  await expect(asVideo).toHaveAttribute("aria-checked", "true");
  await expect(page.getByText("The video stays on this machine", { exact: false })).toHaveCount(0);
  await expect(page.getByText("Not published yet.")).toBeVisible();

  // Marking it published by hand and recording numbers keeps everything in one place.
  await page.getByLabel(/Paste the link/).fill("https://example.com/manual-post");
  await page.getByRole("button", { name: "Mark as published" }).click();
  await expect(page.getByText(/Published \(marked by hand\)/)).toBeVisible();
  await expect(runItem.getByText("Published", { exact: true })).toBeVisible();
  await page.getByLabel("Views", { exact: true }).fill("42");
  await page.getByLabel("Clicks", { exact: true }).fill("3");
  await page.getByRole("button", { name: "Save metrics" }).click();
  await expect(page.getByText(/Metrics (recorded|saved)/)).toBeVisible();

  // The desk is organised in tabs: performance numbers, what the agents are learning, and
  // edit proposals; every row links back to its run.
  await page.getByRole("button", { name: "Desk" }).click();
  const deskTabs = page.getByRole("tablist", { name: "Desk sections" });
  await expect(deskTabs.getByRole("tab", { name: /^Performance/ })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(page.getByText("Top articles")).toBeVisible();
  await expect(page.getByText("Decisions carrying the most weight")).toHaveCount(0);
  await page.getByRole("row").filter({ hasText: "Cache-safe prompt layouts" }).click();
  await expect(page.getByRole("tab", { name: "Publish", exact: true })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await page.getByRole("button", { name: "Desk" }).click();
  await deskTabs.getByRole("tab", { name: /^Learning/ }).click();
  await expect(page.getByText("Decisions carrying the most weight")).toBeVisible();
  await expect(page.getByText("Top articles")).toHaveCount(0);
  await page
    .getByRole("button")
    .filter({ hasText: "Make the equation bigger." })
    .first()
    .click();
  await expect(page.getByRole("tab", { name: "Draft" })).toHaveAttribute("aria-selected", "true");

  // The wire describes events in words instead of repeating their type.
  await page.getByRole("button", { name: "Activity" }).click();
  await expect(page.getByText("Video ready").first()).toBeVisible();
  await expect(page.getByText(/^Draft ready: Cache-safe prompt layouts$/).first()).toBeVisible();

  // An accepted (here, published) draft can be redrafted when something was forgotten.
  await page.getByRole("button", { name: "Research", exact: true }).click();
  await page.getByRole("tab", { name: /^Draft/ }).click();
  // The way in is at the top, not only below a long article.
  await page.getByRole("button", { name: "Add something and redraft" }).click();
  await expect(page.getByLabel("Draft feedback")).toBeFocused();
  const addition = page.getByRole("button", { name: "Redraft with this addition" });
  await expect(addition).toBeDisabled();
  await page.getByLabel("Draft feedback").fill("Add a section on cache invalidation.");
  await addition.click();
  await expect(page.getByRole("button", { name: "Accept article" })).toBeVisible({
    timeout: 15_000,
  });
  await page.getByRole("tab", { name: "Publish", exact: true }).click();
  await expect(page.getByText(/Since the last publish, the draft changed/)).toBeVisible();
  // The video about to go on top tells the older draft; the editor hears it before publishing.
  await expect(
    page.getByText(
      "The video was made from an earlier draft; redo it on the Voice and video tab, or pick another format for this post.",
    ),
  ).toBeVisible();
  // Each format says what is out of date and offers the step that fixes it.
  await page.getByRole("tab", { name: "Voice and video" }).click();
  const staleFormats = page.getByRole("radiogroup", { name: "Post format" });
  await expect(staleFormats.getByText("Rendered from an earlier draft.")).toBeVisible();
  await expect(staleFormats.getByText("Narration is from an earlier draft.")).toBeVisible();
  await staleFormats.getByRole("button", { name: "Render it again" }).click();
  await expect(page.locator("#video-render")).toBeInViewport();

  // The editor can rewrite the draft by hand; it is saved as a new version the drafter
  // learns from.
  await page.getByRole("tab", { name: /^Draft/ }).click();
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  const editor = page.getByRole("form", { name: "Edit the article" });
  const body = editor.getByRole("textbox", { name: /^Article/ });
  await body.fill(`${await body.inputValue()}\n\nA closing line the editor wrote.\n`);
  await editor.getByRole("textbox", { name: /What did you change/ }).fill("End on the point.");
  await editor.getByRole("button", { name: "Save as a new version" }).click();
  await expect(page.getByText(/^Saved as version \d+\. The drafter learns from your edit\.$/)).toBeVisible();
  await expect(page.getByText("A closing line the editor wrote.")).toBeVisible();
  await expect(page.getByRole("form", { name: "Edit the article" })).toHaveCount(0);
});

test("rejected briefs leave the active list; the sign-in form guides the approval", async ({
  page,
}) => {
  await page.goto("/");
  const skip = page.getByRole("button", { name: "Skip for now" });
  if (await skip.isVisible().catch(() => false)) await skip.click();

  await page.locator("#topic").fill("a brief the editor will reject");
  await page.getByRole("button", { name: "Start research" }).click();
  await expect(page.getByRole("button", { name: "Reject research", exact: true })).toBeVisible({
    timeout: 15_000,
  });
  await page.getByLabel("Research feedback").fill("Sources are too thin.");
  await page.getByRole("button", { name: "Reject research", exact: true }).click();
  await expect(page.getByText("Brief rejected.", { exact: false })).toBeVisible();

  // The four run views fit on one row, and the rejected brief moves out of Active.
  const views = page.getByRole("tablist", { name: "Run views" });
  const boxes = await Promise.all(
    ["Active", "Rejected", "Published", "All"].map((name) =>
      views.getByRole("tab", { name, exact: true }).boundingBox(),
    ),
  );
  expect(new Set(boxes.map((box) => Math.round(box?.y ?? -1))).size).toBe(1);
  const runs = page.locator("aside");
  await expect(runs.getByText("a brief the editor will reject")).toHaveCount(0);
  await views.getByRole("tab", { name: "Rejected", exact: true }).click();
  await expect(runs.getByText("a brief the editor will reject")).toBeVisible();

  // Connectors: the approval step needs a site address before it can open WordPress.
  await page.getByRole("button", { name: "Connectors" }).click();
  const approve = page.getByRole("button", { name: "Approve Bloggy on WordPress" });
  await expect(approve).toBeDisabled();
  await page.getByPlaceholder("https://site.example").fill("https://blog.example");
  await expect(approve).toBeEnabled();
});

test("a run fits a phone screen in all four views", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  const skip = page.getByRole("button", { name: "Skip for now" });
  if (await skip.isVisible().catch(() => false)) await skip.click();

  // The docs are one click away from the app.
  await expect(page.getByRole("link", { name: "Docs" })).toHaveAttribute(
    "href",
    "https://kizmiz.github.io/bloggy/",
  );

  await page.getByLabel("Draft directly").check();
  await page.locator("#topic").fill("a draft read on a phone");
  await page.getByRole("button", { name: "Start research" }).click();
  await expect(page.getByRole("button", { name: "Accept article" })).toBeVisible({
    timeout: 15_000,
  });

  // Names the elements that stick out past the right edge, so a failure says what to fix.
  const overflowing = () =>
    page.evaluate(() => {
      const limit = document.documentElement.clientWidth + 1;
      if (document.documentElement.scrollWidth <= limit) return [];
      return [...document.querySelectorAll("body *")]
        .filter((el) => el.getBoundingClientRect().right > limit)
        .slice(0, 6)
        .map((el) => {
          const text = (el.textContent ?? "").trim().replace(/\s+/g, " ").slice(0, 50);
          return `${el.tagName.toLowerCase()}.${String(el.className).slice(0, 60)} "${text}"`;
        });
    });
  for (const view of ["Draft", "Voice and video", "Publish", "Research"]) {
    await page.getByRole("tab", { name: view, exact: true }).click();
    expect(await overflowing(), `${view} view overflows sideways`).toEqual([]);
  }
  // The verdict stays one tap away on a small screen too.
  await page
    .getByRole("contentinfo", { name: "Newsroom desk" })
    .getByRole("button", { name: "Give your verdict" })
    .click();
  await expect(page.locator("#verdict")).toBeInViewport();
});

test("structured data the drafter embeds never shows, even on an older version", async ({
  page,
}) => {
  await page.goto("/");
  const skip = page.getByRole("button", { name: "Skip for now" });
  if (await skip.isVisible().catch(() => false)) await skip.click();

  await page.getByLabel("Draft directly").check();
  await page.locator("#topic").fill("a draft with embedded schema");
  await page.getByRole("button", { name: "Start research" }).click();
  await expect(page.getByRole("button", { name: "Reject article" })).toBeVisible({
    timeout: 15_000,
  });
  // The fake drafter appends a JSON-LD <script>; readers must never see it.
  await expect(page.getByText("Why order matters").first()).toBeVisible();
  await expect(page.getByText("FAQPage")).toHaveCount(0);

  // Reject and redraft to get a second version, then look at the first one.
  await page.getByLabel("Draft feedback").fill("Tighten the opening.");
  await page.getByRole("button", { name: "Reject article" }).click();
  await page.getByRole("button", { name: "Redraft with these notes" }).click();
  await expect(page.getByRole("button", { name: "Accept article" })).toBeVisible({
    timeout: 15_000,
  });
  const versions = page.getByLabel("Draft version");
  await expect(versions).toBeVisible();
  await versions.selectOption({ index: 0 });
  await expect(page.getByText(/^Version 1 by /)).toBeVisible();
  await expect(page.getByText("Why order matters").first()).toBeVisible();
  await expect(page.getByText("FAQPage")).toHaveCount(0);

  // An older version is one block of text, so section feedback gets its own panel.
  await expect(page.getByRole("heading", { name: "Feedback on a section" })).toBeVisible();
  await page.getByRole("button", { name: /Why order matters$/ }).click();
  await page.getByLabel("Section feedback").fill("Say what breaks the cache.");
  await page.getByRole("button", { name: "Send section feedback" }).click();
  await expect(page.getByText("Saved. The next draft learns from it.")).toBeVisible();
});
