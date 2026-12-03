export interface ConstrainedEquationIntent {
  equationLatex: string;
  constraintLatex: string;
  variable: string;
  operator: "<" | "<=" | ">" | ">=";
  bound: number;
}

export function detectConstrainedEquationIntent(latex: string): ConstrainedEquationIntent | null {
  const text = latex.trim();
  if (!text) return null;

  let depth = 0;
  let comma = -1;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (ch === "(" || ch === "[" || ch === "{") depth++;
    else if (ch === ")" || ch === "]" || ch === "}") depth = Math.max(0, depth - 1);
    else if (ch === "," && depth === 0) {
      comma = i;
      break;
    }
  }
  if (comma < 0) return null;

  const equationLatex = text.slice(0, comma).trim();
  const constraintLatex = text.slice(comma + 1).trim();
  if (!equationLatex.includes("=") || /[<>]/.test(equationLatex)) return null;

  const m = constraintLatex
    .replace(/\\leq/g, "<=")
    .replace(/\\geq/g, ">=")
    .replace(/\s+/g, "")
    .match(/^([a-zA-Z])(<|<=|>|>=)(-?\d+(?:\.\d+)?)$/);
  if (!m) return null;

  return {
    equationLatex,
    constraintLatex,
    variable: m[1],
    operator: m[2] as "<" | "<=" | ">" | ">=",
    bound: Number(m[3]),
  };
}

export function satisfiesConstraint(
  value: number,
  intent: ConstrainedEquationIntent,
): boolean {
  if (intent.operator === ">") return value > intent.bound;
  if (intent.operator === ">=") return value >= intent.bound;
  if (intent.operator === "<") return value < intent.bound;
  return value <= intent.bound;
}


export interface LiteralIntervalIntent {
  equationLatex: string;
  variable: string;
  suffix: string;
}

/** Detect explicit interval suffix before system/relation routing.
 * Endpoints are translated by a closed grammar, never evaluated. */
export function hasLiteralIntervalSuffix(latex: string): boolean {
  return /,\s*(?:\\quad\s*|\\,\s*|\\ \s*)*[A-Za-z]\s*(?:\\in(?![A-Za-z])|∈)/.test(latex);
}

export function detectLiteralIntervalIntent(latex: string): LiteralIntervalIntent | null {
  if (latex.length > 500) return null;
  const m = /^(.+?),\s*(?:\\quad\s*|\\,\s*|\\ \s*)*([A-Za-z])\s*(?:\\in(?![A-Za-z])|∈)\s*(?:\\left\s*)?([\[(])\s*([^,]+),\s*(.*?)\s*(?:\\right\s*)?([\])])\s*$/.exec(latex.trim());
  if (!m || !/(?:[=<>≤≥]|\\(?:leq?|geq?)\b)/.test(m[1]) || m[2] === "z") return null;
  function endpoint(raw: string): string | null {
    const s = raw.replace(/\\left|\\right|\\quad|\\,|\s/g, "").replace(/\\pi|π/g, "pi")
      .replace(/\\frac\{([+-]?\d{0,2}pi)\}\{([1-9]\d?)\}/g, "$1/$2");
    if (/^[+-]?\d{1,2}$/.test(s)) return String(Number(s));
    const e = /^e\^\{?([+-]?\d{0,2})pi\}?$/.exec(s);
    const coefficient = (x: string) => x === "-" ? -1 : x === "" || x === "+" ? 1 : Number(x);
    if (e && Math.abs(coefficient(e[1])) <= 4) return "exp(" + coefficient(e[1]) + "*pi)";
    const p = /^([+-]?\d{0,2})pi(?:\/([1-9]\d?))?$/.exec(s);
    if (p && Math.abs(coefficient(p[1])) <= 16) return coefficient(p[1]) + "*pi" + (p[2] ? "/" + p[2] : "");
    return null;
  }
  const lo = endpoint(m[4]), hi = endpoint(m[5]);
  if (lo === null || hi === null) return null;
  return { equationLatex: m[1].trim(), variable: m[2], suffix: ", " + m[2] + " in " + m[3] + lo + "," + hi + m[6] };
}
