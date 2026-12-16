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
  await expect(page.getByRole("contentinfo", { name: "Newsroom desk" })).toBeVisible();

  // Section feedback.
  const notes = page.locator("section").filter({
    has: page.getByRole("heading", { name: "Section notes" }),
  });
  await notes.locator("input").first().fill("Name the query in the heading.");
  await notes.getByRole("button", { name: "Send" }).first().click();
  await expect(notes.locator("input").first()).toHaveValue("");

  // Scene feedback from the storyboard.
  const storyboard = page.locator("section").filter({
    has: page.getByRole("heading", { name: "Storyboard and video" }),
  });
  await storyboard.locator("input").first().fill("Make the equation bigger.");
  await storyboard.getByRole("button", { name: "Send" }).first().click();
  await expect(storyboard.locator("input").first()).toHaveValue("");

  // Trigger refinement through the same authenticated API the UI uses.
  const runId = Number(new URL(page.url()).hash.split("/").pop());
  expect(runId).toBeGreaterThan(0);
  const status = await page.evaluate(async (id) => {
    const response = await fetch("/api/v1/prompts/refine", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ run_id: id }),
    });
    return response.status;
  }, runId);
  expect(status).toBe(200);

  await expect
    .poll(async () => {
      return page.evaluate(async () => {
        const response = await fetch("/api/v1/prompts/timeline");
        const body = await response.json();
        return body.commits.length;
      });
    })
    .toBeGreaterThanOrEqual(2);

  // Prompts tab shows the learned instruction and commit.
  await page.getByRole("button", { name: "Prompts" }).click();
  await expect(page.getByText("Learn from recent decisions")).toBeVisible();
  await expect(page.getByText("Open with a direct answer.")).toBeVisible();

  // Back to the run and render the video.
  await page.getByRole("button", { name: "Research" }).click();
  await expect(page.getByRole("button", { name: "Render video" })).toBeVisible();
  await page.getByRole("button", { name: "Render video" }).click();
  await expect(page.locator('video[src*="kind=final"]')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/Video #\d+ · ready/)).toBeVisible();
});
