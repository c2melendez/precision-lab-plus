import type { MathResponse } from "../api/client";

/** Presentation only; API, copy and history preserve radians. */
export type PresentedMathResponse = MathResponse & { degreeDisplay?: string };
export function withDegreePresentation(result: MathResponse, expression: string, enabled: boolean): PresentedMathResponse {
  if (!enabled || !result.success || result.operation!=="evaluate" || result.result_type!=="scalar"
      || expression.length>200 || typeof result.result_approx!=="number" || !Number.isFinite(result.result_approx)) return result;
  const raw=expression.replace(/\s/g,"");
  if (!/^(?:asin|acos|atan|acot|arcsin|arccos|arctan|arccot)\([0-9+*/().-]+\)$/.test(raw)) return result;
  let depth=0;
  for (let i=raw.indexOf("(");i<raw.length;i++){
    if(raw[i]==="(") depth++;
    if(raw[i]===")") depth--;
    if(depth===0 && i!==raw.length-1) return result;
    if(depth<0) return result;
  }
  if(depth!==0) return result;
  return {...result,degreeDisplay:Number((result.result_approx*180/Math.PI).toPrecision(12)).toString()+"°"};
}
