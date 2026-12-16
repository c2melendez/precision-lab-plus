import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { gunzipSync } from "node:zlib";
import { expect, test } from "@playwright/test";

// The workflow stages this spec in frontend/e2e to reuse the native servers.
const matrix = gunzipSync(readFileSync(new URL(
  "../../qa/certification/legacy_sources/ejercicios_trigonometria.md.gz", import.meta.url,
)));
const digest = (data: Buffer | string) => createHash("sha256").update(data).digest("hex");
const revision = "8d3904fd1c53f8af694caf66171b99caf821ca5d94dfbef8677d73b7a76054f7";
const sourceRows = matrix.toString("utf8").split("\n");
const cases = [
  ["EV-D-01", String.raw`\frac{1}{2}`, "1/2"],
  ["EV-D-02", String.raw`\frac{1}{2}`, "1/2"],
  ["EV-D-03", "1", "1"],
  ["EV-D-04", "2", "2"],
  ["EV-D-05", "2", "2"],
  ["EV-D-06", "1", "1"],
  ["EV-D-07", String.raw`-\frac{\sqrt{2}}{2}`, "-sqrt(2)/2"],
  ["EV-D-08", String.raw`\approx 0.841470985`, "sin(1)", "0.841470985"],
  ["EV-D-09", String.raw`\approx -0.416146837`, "cos(2)", "-0.416146837"],
  ["EV-D-10", "0", "0"],
  ["EV-D-11", "1", "1"],
  ["EV-D-12", "indefinida (error claro)", null],
] as const;

for (const [id, expectedSource, expectedExact, expectedDecimal] of cases) {
  test(`${id} evaluates its frozen literal through MathLive and the native backend`, async ({ page }, testInfo) => {
    expect(digest(matrix)).toBe(revision);
    const rows = sourceRows.filter((line) => line.startsWith(`| ${id} |`));
    expect(rows).toHaveLength(1);
    const fields = rows[0].split("|");
    const literalCell = fields[2].trim();
    expect(literalCell).toMatch(/^`[^`]+`$/);
    const literal = literalCell.slice(1, -1);
    expect(fields[3].trim().replace(/^`|`$/g, "")).toBe(expectedSource);

    await page.goto("/");
    const field = page.locator("math-field").first();
    await expect(field).toBeVisible();
    await field.evaluate((node, value) => {
      const input = node as HTMLElement & { setValue(v: string): void };
      input.setValue(value);
      input.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: value }));
    }, literal);
    const serialized = await field.evaluate((node) => (node as HTMLElement & { value: string }).value);
    expect(serialized.trim()).not.toBe("");
    const pending = page.waitForResponse((response) =>
      response.url() === "http://127.0.0.1:8000/api/v1/evaluate" && response.request().method() === "POST");
    await page.getByRole("button", { name: "Evaluar", exact: true }).click();
    const response = await pending;
    const request = response.request().postDataJSON();
    const result = await response.json();
    expect(response.status()).toBe(200);
    expect(response.fromServiceWorker()).toBe(false);
    expect(request.expression).toMatch(/\S/);
    expect(result.request_id).toMatch(/\S/);

    let presentation: string | null;
    const alert = page.locator('form[aria-labelledby="basic-mode-heading"]').getByRole("alert");
    if (expectedExact === null) {
      expect(result.success).toBe(false);
      expect(result.error_code).toBe("DOMAIN_ERROR");
      expect(result.result_text).toBeNull();
      await expect(alert).toContainText("DOMAIN_ERROR");
      presentation = await alert.innerText();
    } else {
      expect(result.success).toBe(true);
      expect(result.result_text.replace(/\s+/g, "")).toBe(expectedExact);
      if (expectedDecimal !== undefined) {
        expect(typeof result.result_approx).toBe("number");
        expect(result.result_approx.toFixed(9)).toBe(expectedDecimal);
      }
      const renderer = page.locator('[aria-live="polite"] .a11y-scale-result-lg .katex').last();
      await expect(renderer).toBeVisible();
      const latex = renderer.locator('annotation[encoding="application/x-tex"]');
      await expect(latex).toHaveText(result.result_latex);
      await expect(alert).toHaveCount(0);
      presentation = await latex.textContent();
    }

    const receipt = {
      schema: "sci-literal-ui-observation-v1", authority: "REVIEW_ONLY",
      repository: process.env.GITHUB_REPOSITORY, checkout: process.env.GITHUB_SHA,
      runId: process.env.GITHUB_RUN_ID, runAttempt: process.env.GITHUB_RUN_ATTEMPT,
      matrix: "TR324", channel: "mathlive-ui-http", id,
      sourceSha256: revision, rowSha256: digest(rows[0]),
      literal, serialized, request, result, presentation,
      project: testInfo.project.name, retry: testInfo.retry,
    };
    mkdirSync(testInfo.outputDir, { recursive: true });
    const path = testInfo.outputPath("sci-tr324-evd-ui-receipt.json");
    writeFileSync(path, JSON.stringify(receipt, null, 2) + "\n", { flag: "wx" });
    await testInfo.attach(`${id}-native-ui-http`, { path, contentType: "application/json" });
  });
}
