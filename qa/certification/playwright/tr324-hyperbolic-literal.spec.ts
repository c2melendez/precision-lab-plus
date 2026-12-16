import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { gunzipSync } from "node:zlib";
import { expect, test } from "@playwright/test";

const matrix = gunzipSync(readFileSync(new URL(
  "../../qa/certification/legacy_sources/ejercicios_trigonometria.md.gz", import.meta.url,
)));
const digest = (data: Buffer | string) => createHash("sha256").update(data).digest("hex");
const revision = "8d3904fd1c53f8af694caf66171b99caf821ca5d94dfbef8677d73b7a76054f7";
const rows = matrix.toString("utf8").split("\n");

const exact = (value: string) => ({ kind: "exact" as const, value });
const approx = (value: number, tolerance: number) => ({ kind: "approx" as const, value, tolerance });
const domain = { kind: "domain" } as const;
const cases = [
  ["EV-H-01", "0", exact("0")],
  ["EV-H-02", "1", exact("1")],
  ["EV-H-03", "0", exact("0")],
  ["EV-H-04", String.raw`\frac{3}{4}`, approx(3 / 4, 1e-12)],
  ["EV-H-05", String.raw`\frac{5}{4}`, approx(5 / 4, 1e-12)],
  ["EV-H-06", String.raw`\frac{3}{5}`, approx(3 / 5, 1e-12)],
  ["EV-H-07", String.raw`\frac{4}{3}`, approx(4 / 3, 1e-12)],
  ["EV-H-08", String.raw`\frac{4}{5}`, approx(4 / 5, 1e-12)],
  ["EV-H-09", String.raw`\frac{5}{3}`, approx(5 / 3, 1e-12)],
  ["EV-H-10", String.raw`\approx 1.175201194`, approx(1.175201194, 5e-10)],
  ["EV-H-11", String.raw`\approx 1.543080635`, approx(1.543080635, 5e-10)],
  ["EV-H-12", "1", exact("1")],
  ["EV-HI-01", "0", exact("0")],
  ["EV-HI-02", "0", exact("0")],
  ["EV-HI-03", "0", exact("0")],
  ["EV-HI-04", String.raw`\ln\left(1+\sqrt{2}\right)\approx 0.881373587`, approx(0.881373587019543, 5e-10)],
  ["EV-HI-05", String.raw`\ln\left(2+\sqrt{3}\right)\approx 1.316957897`, approx(1.3169578969248166, 5e-10)],
  ["EV-HI-06", String.raw`\frac{1}{2}\ln 3\approx 0.549306144`, approx(0.5493061443340549, 5e-10)],
  ["EV-HI-07", String.raw`\ln\left(1+\sqrt{2}\right)`, approx(0.881373587019543, 5e-10)],
  ["EV-HI-08", String.raw`\ln\left(2+\sqrt{3}\right)`, approx(1.3169578969248166, 5e-10)],
  ["EV-HI-09", String.raw`\frac{1}{2}\ln 3`, approx(0.5493061443340549, 5e-10)],
  ["EV-HI-10", "3", exact("3")],
  ["EV-HI-11", String.raw`no definida / $+\infty$ (error claro)`, domain],
  ["EV-HI-12", "fuera del dominio real (error claro)", domain],
] as const;

// Exact source forms for the existing numeric checks. No approximation-only
// acceptance for rows whose frozen source specifies an exact result.
// The two terms of the exact sum may appear in either commutative order.
// Do not normalize subtraction, signs, radicands, decimals or functions.
const exactForms: Readonly<Record<string, readonly string[]>> = {
  "EV-H-04": ["3/4"], "EV-H-05": ["5/4"], "EV-H-06": ["3/5"],
  "EV-H-07": ["4/3"], "EV-H-08": ["4/5"], "EV-H-09": ["5/3"],
  "EV-HI-04": ["ln(1+sqrt(2))", "ln(sqrt(2)+1)"],
  "EV-HI-05": ["ln(2+sqrt(3))", "ln(sqrt(3)+2)"],
  "EV-HI-06": ["ln(3)/2"],
  "EV-HI-07": ["ln(1+sqrt(2))", "ln(sqrt(2)+1)"],
  "EV-HI-08": ["ln(2+sqrt(3))", "ln(sqrt(3)+2)"],
  "EV-HI-09": ["ln(3)/2"],
};

for (const [id, documented, oracle] of cases) {
  test(`${id} exercises the frozen literal through MathLive and native HTTP`, async ({ page }, testInfo) => {
    expect(digest(matrix)).toBe(revision);
    const matching = rows.filter(row => row.startsWith(`| ${id} |`));
    expect(matching).toHaveLength(1);
    const [,,input,output] = matching[0].split("|");
    expect(input.trim()).toMatch(/^`[^`]+`$/);
    expect(output.trim().replace(/^`|`$/g, "")).toBe(documented);
    const literal = input.trim().slice(1, -1);

    await page.goto("/");
    const field = page.locator("math-field").first();
    await expect(field).toBeVisible();
    const serialized = await field.evaluate((node, value) => {
      const control = node as HTMLElement & { setValue(v: string): void; value: string };
      control.setValue(value);
      control.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: value }));
      return control.value;
    }, literal);
    expect(serialized.trim()).not.toBe("");
    const pending = page.waitForResponse(response => response.url() ===
      "http://127.0.0.1:8000/api/v1/evaluate" && response.request().method() === "POST");
    await page.getByRole("button", { name: "Evaluar", exact: true }).click();
    const response = await pending;
    expect(response.status()).toBe(200);
    expect(response.fromServiceWorker()).toBe(false);
    const request = response.request().postDataJSON();
    const result = await response.json();
    expect(request.expression).toMatch(/\S/);
    expect(result.request_id).toMatch(/\S/);

    // Preserve the actual outcome even when the channel fails the case.
    // The separate backend suites retain their symbolic equivalence checks.
    const numericMatched = oracle.kind === "domain"
      ? result.success === false && result.error_code === "DOMAIN_ERROR" && result.result_text === null
      : result.success === true && (oracle.kind === "exact"
        ? result.result_text === oracle.value && result.result_approx === Number(oracle.value)
        : typeof result.result_approx === "number" && Math.abs(result.result_approx - oracle.value) <= oracle.tolerance);
    const exactFormMatched = !(id in exactForms) ||
      (typeof result.result_text === "string" &&
       exactForms[id].includes(result.result_text.replace(/\s+/g, "")));
    const matched = numericMatched && exactFormMatched;
    const receipt = {
      schema: "sci-literal-ui-observation-v1", authority: "REVIEW_ONLY",
      repository: process.env.GITHUB_REPOSITORY, checkout: process.env.GITHUB_SHA,
      runId: process.env.GITHUB_RUN_ID, runAttempt: process.env.GITHUB_RUN_ATTEMPT,
      matrix: "TR324", channel: "mathlive-ui-http", id, sourceSha256: revision,
      rowSha256: digest(matching[0]), literal, serialized, request, result, oracle, matched,
      numericMatched, exactFormMatched,
      project: testInfo.project.name, retry: testInfo.retry,
    };
    mkdirSync(testInfo.outputDir, { recursive: true });
    const path = testInfo.outputPath("sci-tr324-hyperbolic-ui-observation.json");
    writeFileSync(path, JSON.stringify(receipt, null, 2) + "\n", { flag: "wx" });
    await testInfo.attach(`${id}-native-ui-http`, { path, contentType: "application/json" });
    expect(matched, `${id} left its documented mathematical result or domain`).toBe(true);

    const alert = page.locator('form[aria-labelledby="basic-mode-heading"]').getByRole("alert");
    if (oracle.kind === "domain") {
      await expect(alert).toContainText("DOMAIN_ERROR");
    } else {
      const renderer = page.locator('[aria-live="polite"] .a11y-scale-result-lg .katex').last();
      await expect(renderer).toBeVisible();
      await expect(renderer.locator('annotation[encoding="application/x-tex"]')).toHaveText(result.result_latex);
      await expect(alert).toHaveCount(0);
    }
  });
}
