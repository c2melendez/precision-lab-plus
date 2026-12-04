import { test, expect } from "@playwright/test";
import { readFileSync, mkdirSync, writeFileSync } from "node:fs";
import { gunzipSync } from "node:zlib";
import { createHash } from "node:crypto";
const raw = gunzipSync(readFileSync(new URL("../../qa/certification/legacy_sources/matriz_log_exp_radicales.md.gz", import.meta.url)));
if(createHash("sha256").update(raw).digest("hex")!=="bb7030e28f11b2bfb61b6c7d64e3d4e1c758702cc15d2d0cffc0304433fd4912")throw Error("source digest mismatch");
const source = raw.toString("utf8");
const cases = [
  ["EV-L-01",3],["EV-L-02",3],["EV-L-03",-3],["EV-L-04",-3],
  ["EV-L-06",1.5],["EV-L-07",1/3],["EV-L-09",2],["EV-L-10",0.5],
  ["EV-L-12",null],["EV-L-14",null],
] as const;
function frozen(id:string) {
  const rows=source.split(/\r?\n/).filter(s=>s.trim().startsWith("| "+id+" |"));
  expect(rows).toHaveLength(1);
  const match=rows[0].match(/^\|\s*[^|]+\|\s*[^|]+\|\s*\x60([^\x60]+)\x60\s*\|/);
  expect(match,rows[0]).not.toBeNull();
  return {row:rows[0],literal:match![1],rowSha256:createHash("sha256").update(rows[0]).digest("hex")};
}
function numericLatex(value:string):number {
  const text=value.replace(/\\left|\\right|\s+/g,"").replace(/−/g,"-");
  if(/^-?\d+(?:\.\d+)?$/.test(text))return Number(text);
  const m=text.match(/^(-?)\\(?:d|t)?frac\{(-?\d+)\}\{(-?\d+)\}$/);
  if(m)return (m[1]?-1:1)*Number(m[2])/Number(m[3]);
  const r=text.match(/^(-?\d+)\/(-?\d+)$/);
  if(r)return Number(r[1])/Number(r[2]);
  throw Error("Nonconstant or unsupported exact rendering: "+value);
}

for (const [id,expected] of cases) {
  test(id+" frozen literal MathLive HTTP evaluation and visible result",async({page},testInfo)=>{
    test.setTimeout(60000);
    const f=frozen(id),errors:string[]=[];
    page.on("pageerror",e=>errors.push(e.message));
    await page.goto("/");
    const field=page.locator("math-field").first();
    await expect(field).toBeVisible();
    await field.evaluate((node,value)=>{
      const mf=node as HTMLElement & {setValue(v:string):void};
      mf.setValue(value);
      node.dispatchEvent(new InputEvent("input",{bubbles:true,inputType:"insertText",data:value}));
    },f.literal);
    const serialized=await field.evaluate(n=>(n as HTMLElement & {value:string}).value);
    expect(serialized.trim()).not.toBe("");
    const pending=page.waitForResponse(r=>r.url().endsWith("/api/v1/evaluate")&&r.request().method()==="POST");
    await page.getByRole("button",{name:"Evaluar",exact:true}).click();
    const response=await pending,body=await response.json();
    expect(response.status()).toBe(200);
    expect(body.request_id).toBeTruthy();
    const request=response.request().postDataJSON();
    expect(typeof request.expression).toBe("string");
    expect(request.expression.trim()).not.toBe("");
    let presentationText:string|null=null, domainNotice:string|null=null, fractionPair:string[]|null=null;
    if(expected===null){
      expect(body.success).toBe(false);
      expect(body.error_code).toBe("DOMAIN_ERROR");
      const alert=page.locator('form[aria-labelledby="basic-mode-heading"]').getByRole("alert");
      await expect(alert).toBeVisible();
      await expect(alert).toContainText("DOMAIN_ERROR");
      domainNotice=await alert.innerText();
    }else{
      expect(body.success,JSON.stringify({f,serialized,request,body})).toBe(true);
      expect(numericLatex(body.result_latex)).toBeCloseTo(expected,12);
      expect(body.result_approx).toBeCloseTo(expected,12);
      if(!Number.isInteger(expected))expect(body.result_latex).toMatch(/frac|\//);
      const math=page.locator('[aria-live="polite"] .a11y-scale-result-lg .katex-html').last();
      await expect(math).toBeVisible();
      const text=(await math.textContent())?.replace(/−/g,"-")??"";
      presentationText=text;
      if(Number.isInteger(expected))expect(text).toBe(String(expected));
      else {
        // The HTML layout lists denominator before numerator. Read semantic
        // MathML, preserving numerator/denominator order and exact rationals.
        const fraction=page.locator('[aria-live="polite"] .a11y-scale-result-lg .katex-mathml mfrac').last();
        await expect(fraction).toHaveCount(1);
        const children=await fraction.locator(":scope > *").allTextContents();
        expect(children).toHaveLength(2);
        const pair=children.map(x=>x.replace(/\s|\u200b/g,""));
        expect(pair.every(x=>/^-?\d+$/.test(x))).toBe(true);
        expect(Number(pair[0])/Number(pair[1])).toBeCloseTo(expected,12);
        fractionPair=pair;
      }
      await expect(page.getByRole("alert")).toHaveCount(0);
    }
    expect(errors).toEqual([]);
    // JUnit reports the test verdict but drops in-memory attachment bodies.
    // Persist the actual witness under the uploaded test-results directory.
    const receipt = {
      schema: "sci-literal-ui-observation-v1", authority: "REVIEW_ONLY",
      repository: process.env.GITHUB_REPOSITORY ?? null,
      checkout: process.env.GITHUB_SHA ?? null,
      runId: process.env.GITHUB_RUN_ID ?? null,
      runAttempt: process.env.GITHUB_RUN_ATTEMPT ?? null,
      retry: testInfo.retry,
      sourceSha256: createHash("sha256").update(raw).digest("hex"),
      id, ...f, serialized, request, body, expected,
      presentationText, domainNotice, fractionPair,
      project: testInfo.project.name, errors,
    };
    mkdirSync(testInfo.outputDir, { recursive: true });
    const receiptPath = testInfo.outputPath("sci-literal-ui-receipt.json");
    writeFileSync(receiptPath, JSON.stringify(receipt, null, 2) + "\n", { flag: "wx" });
    await testInfo.attach(id+"-literal-ui-http",{path:receiptPath,contentType:"application/json"});
  });
}
