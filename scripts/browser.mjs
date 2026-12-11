import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import { spawn } from "node:child_process";
import { mkdir, readFile } from "node:fs/promises";
import { once } from "node:events";
import path from "node:path";
import readline from "node:readline";
import { chromium } from "playwright";

const password = randomBytes(20).toString("base64url");
const chrome = process.env.RELAYSILL_CHROME;
const output = process.env.RELAYSILL_BROWSER_OUTPUT ?? "artifacts/browser";
const fixture = spawn("uv", ["run", "--locked", "--no-sync", "python", "-m", "scripts.browser_fixture"], {
  env: { ...process.env, RELAYSILL_BROWSER_PASSWORD: password },
  stdio: ["ignore", "pipe", "inherit"],
});
let browser;
try {
  const lines = readline.createInterface({ input: fixture.stdout });
  const [line] = await Promise.race([
    once(lines, "line"),
    once(fixture, "exit").then(() => { throw new Error("The local fixture exited"); }),
    new Promise((_, reject) => {
      const timer = setTimeout(() => reject(new Error("The local fixture did not start")), 20000);
      timer.unref();
    }),
  ]);
  const { url } = JSON.parse(line);
  const axe = await readFile(new URL("../node_modules/axe-core/axe.min.js", import.meta.url), "utf8");
  await mkdir(output, { recursive: true });
  browser = await chromium.launch(chrome ? { executablePath: chrome } : {});
  const desktop = await browser.newContext({ baseURL: url, viewport: { width: 1420, height: 1020 } });
  const audit = await browser.newContext({ baseURL: url, bypassCSP: true });
  const errors = [];
  function track(page) { page.on("pageerror", (error) => errors.push(error.message)); }

  async function signIn(page, login) {
    await page.goto("/signin");
    await page.getByLabel("Username").fill(login);
    await page.getByLabel("Password").fill(password);
    await page.getByRole("button", { name: "Sign in" }).click();
    await page.getByRole("heading", { name: "Exception queue" }).waitFor();
  }

  async function checkA11y(page, name) {
    await page.addScriptTag({ content: axe });
    const result = await page.evaluate(async () => window.axe.run({
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
    }));
    assert.deepEqual(result.violations.map((violation) => violation.id), [], name);
  }

  const page = await desktop.newPage();
  track(page);
  const first = await page.goto("/");
  assert.match(first.headers()["content-security-policy"], /frame-ancestors 'none'/u);
  await page.keyboard.press("Tab");
  assert.equal(await page.evaluate(() => document.activeElement.textContent.trim()), "Skip to content");
  await signIn(page, "lin");
  assert.equal(await page.getByRole("row").count(), 8);
  await page.screenshot({ path: path.join(output, "exceptions-desktop.png"), fullPage: true });
  await page.getByRole("link", { name: "Hazel Toolworks" }).click();
  await page.getByRole("heading", { name: "Hazel Toolworks" }).waitFor();
  await page.getByRole("link", { name: "SO-4817", exact: true }).click();
  await page.getByText("30 of 50 units", { exact: false }).waitFor();
  const orderURL = page.url();
  const evidence = page.getByRole("region", { name: "Source evidence" });
  await evidence.getByRole("link", { name: "SO-4817" }).click();
  await page.getByText("Canonical fields").waitFor();
  await page.getByText("Original event").click();
  await page.getByText('"event_id": "order-SO-4817"', { exact: false }).waitFor();
  await page.goto(orderURL);
  await page.getByLabel("Opening note").fill("Confirm whether the dock can hold the installation slot.");
  await page.getByRole("button", { name: "Open investigation" }).click();
  const caseURL = page.url();
  await page.getByLabel("Action").selectOption("submit");
  await page.getByLabel("Decision note").fill("Request a revised commitment after confirming inbound status.");
  await page.getByRole("button", { name: "Record decision" }).click();
  await page.getByText("Awaiting review from a separate approver.").waitFor();
  const unauthorized = await page.request.get("/context?order=SO-4817");
  assert.equal(unauthorized.status(), 403);

  const review = await browser.newContext({ baseURL: url, viewport: { width: 1420, height: 1020 } });
  const reviewer = await review.newPage();
  track(reviewer);
  await signIn(reviewer, "devon");
  await reviewer.goto(orderURL);
  await reviewer.getByRole("link", { name: "View financial and support context" }).click();
  await reviewer.getByRole("link", { name: /INV-58313/u }).waitFor();
  await reviewer.goto(caseURL);
  await reviewer.getByLabel("Action").selectOption("approve");
  await reviewer.getByLabel("Decision note").fill("Approved after confirming revised supplier timing.");
  await reviewer.getByRole("button", { name: "Record decision" }).click();
  await reviewer.getByText("Case #1 · Approved", { exact: true }).waitFor();
  await page.reload();
  await page.getByLabel("Action").selectOption("resolve");
  await page.getByLabel("Decision note").fill("Recorded the response in the account handoff.");
  await page.getByRole("button", { name: "Record decision" }).click();
  await page.getByText("Case #1 · Resolved", { exact: true }).waitFor();
  await page.screenshot({ path: path.join(output, "case-desktop.png"), fullPage: true });

  const auditPage = await audit.newPage();
  await auditPage.goto("/signin");
  await checkA11y(auditPage, "sign in");
  await signIn(auditPage, "morgan");
  await checkA11y(auditPage, "queue");
  await auditPage.getByRole("link", { name: "Sources" }).click();
  await auditPage.getByText(/source unavailable/u).waitFor();
  await checkA11y(auditPage, "degraded source health");
  await auditPage.goto(caseURL);
  await checkA11y(auditPage, "resolved case");
  await auditPage.setViewportSize({ width: 390, height: 844 });
  await auditPage.goto(orderURL);
  assert.equal(await auditPage.evaluate(() => document.documentElement.scrollWidth), 390);
  await checkA11y(auditPage, "mobile investigation");
  await auditPage.screenshot({ path: path.join(output, "investigation-mobile.png"), fullPage: true });

  await auditPage.goto("/");
  await auditPage.getByLabel("Find by entity").fill("missing-synthetic-order");
  await auditPage.getByRole("button", { name: "Apply filters" }).click();
  await auditPage.getByRole("heading", { name: "No matching exceptions" }).waitFor();
  await auditPage.getByText("Replay a snapshot").click();
  await auditPage.getByLabel("Receipt cutoff").fill("0");
  await auditPage.getByRole("button", { name: "Replay", exact: true }).click();
  await auditPage.getByText("Historical snapshot", { exact: true }).waitFor();
  await auditPage.getByRole("heading", { name: "No matching exceptions" }).waitFor();
  assert.deepEqual(errors, []);
  console.log("Chromium workflow passed. Five axe WCAG checks passed. Three screenshots captured.");
} finally {
  if (browser) await browser.close();
  fixture.kill("SIGTERM");
  if (fixture.exitCode === null && fixture.signalCode === null) await once(fixture, "exit");
}
