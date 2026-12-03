/**
 * src/components/BasicMode.tsx — modo Básico (spec, sección 11): campo de
 * expresión + `substitutions` (pares nombre/valor) + `angle_unit`,
 * conectado a `POST /evaluate`.
 *
 * Fase 1 (fusión de modos, plan de 3 fases — mismo patrón ya aplicado en
 * Precision Lab Lite): handleSubmit pasa de mandar SIEMPRE a /evaluate a
 * ser un router de 3 ramas, reusando tal cual la lógica de payload que ya
 * existe en EquationMode.tsx y SystemMode.tsx (esos dos componentes NO se
 * tocan ni se eliminan — siguen existiendo como pestañas aparte para
 * casos que este router no cubre, ej. sistemas de más de 6 ecuaciones).
 *   1. Si el campo tiene un entorno \begin{cases} (lo inserta el ícono de
 *      sistema del teclado) -> POST /solve/system. A diferencia de Lite,
 *      acá no hay parser propio en el cliente para inferir variables, y
 *      el backend tampoco las infiere para sistemas (`variables` es
 *      obligatorio en SystemRequest) — así que se pide en un campo chico
 *      que aparece solo cuando se detecta un sistema, en vez de adivinar
 *      con una heurística propia que podría fallar en silencio.
 *   2. Si no, y el texto convertido a sintaxis backend tiene "<"/">" ->
 *      POST /inequality (mismo criterio que EquationMode.tsx). Si tiene
 *      "=" -> POST /solve, SIN mandar `variable` (el backend infiere
 *      cuando hay una única variable libre, igual que EquationMode.tsx).
 *   3. Si no, expresión simple -> POST /evaluate, como antes.
 *
 * Fase 2 (fusión de modos): se agrega detectCalculusIntent() — derivada e
 * integral en notación natural. ESTO TOCA UNA DECISIÓN DE SEGURIDAD
 * ("Fase 0 v2", decisión de Carlos: el ícono "derivada" navega a
 * DerivativeMode en vez de insertar \frac{d}{dx} en Básico, y las teclas
 * ∫/Lim se quitaron del teclado). Ver calculusIntent.ts para la
 * explicación completa de por qué esto NO reabre esa vulnerabilidad (se
 * extrae la sub-expresión limpia en el cliente y se manda solo eso a los
 * mismos endpoints dedicados /derivative e /integral que ya usan
 * DerivativeMode.tsx/IntegralMode.tsx — nunca se le manda al backend un
 * string con \frac{d}{dx}(...) o \int...dx completo). Se implementa
 * porque se pidió explícitamente, dejando la explicación por escrito
 * para que el equipo lo revise antes de producción. Límite queda fuera a
 * propósito: no existe LimitMode.tsx para verificar el patrón contra un
 * uso real.
 */

import { useEffect, useRef, useState, type FormEvent } from "react";
import type { MathfieldElement } from "mathlive";

import type { MathResponse } from "../api/client";
import { submitAndRecord } from "../api/submitWithHistory";
import { useUIStore } from "../store/useUIStore";
import { validateExponentSource } from "./exponentSourceValidation";
import { useKeyboardPanelStore } from "../store/useKeyboardPanelStore";
import { useLayoutModeStore } from "../store/useLayoutModeStore";
import { CalculatorScreen } from "./CalculatorScreen";
import { withDegreePresentation } from "./degreePresentation";
import { detectCalculusIntent, type CalculusIntent } from "./calculusIntent";
import { latexToBackendSyntax } from "./NaturalMathField";
import { NaturalMathKeyboard } from "./NaturalMathKeyboard";
import { KeyboardBasicPanel } from "./KeyboardBasicPanel";
import { splitSystemLatex, splitFreeSystemLatex } from "./systemSplit";
import { detectPiecewiseIntent } from "./piecewiseIntent";
import { detectRelationIntent } from "./relationIntent";
import { parseInlineBinding } from "./inlineBinding";
import { detectConstrainedEquationIntent, satisfiesConstraint, hasLiteralIntervalSuffix, detectLiteralIntervalIntent } from "./constrainedEquationIntent";
import { detectMatrixIntent } from "./matrixIntent";

interface SubstitutionRow {
  name: string;
  value: string;
}

const EXAMPLES: { display: string; latex: string }[] = [
  { display: "2x + √9", latex: "2x+\\sqrt{9}" },
  { display: "sin(π/4)", latex: "\\sin\\left(\\frac{\\pi}{4}\\right)" },
  { display: "(3+4)²", latex: "(3+4)^{2}" },
  { display: "log(100)", latex: "\\log\\left(100\\right)" },
];

// Mismo patrón que EquationMode.tsx — se reusa el criterio de detección
// tal cual para que "escribo < o >, se resuelve como desigualdad" se
// comporte igual sin importar desde qué pantalla se escribió.
const INEQUALITY_OPERATOR_PATTERN = /[<>]/;

function isIntervalUnionLatex(input: string): boolean {
  const compact = input.replace(/\s+/g, "");
  const interval = String.raw`\\left\((?:-?\\infty|-?\d+(?:\.\d+)?),(?:-?\\infty|-?\d+(?:\.\d+)?)\\right\)`;
  const union = new RegExp("^" + interval + "(?:\\\\cup" + interval + ")+$");
  return union.test(compact);
}

function matrixDataToLatex(data: unknown): string | null {
  if (!Array.isArray(data) || !data.every((row) => Array.isArray(row))) return null;
  const rows = (data as unknown[][]).map((row) => row.map((cell) => String(cell)).join("&"));
  return `\\begin{pmatrix}${rows.join("\\\\")}\\end{pmatrix}`;
}

export function BasicMode() {
  const formRef = useRef<HTMLFormElement>(null);
  const [mathField, setMathField] = useState<MathfieldElement | null>(null);
  const [latex, setLatex] = useState("");
  const [partialFractionsMode, setPartialFractionsMode] = useState(false);
  const [angleUnit, setAngleUnit] = useState<"rad" | "deg">("rad");
  const [substitutions, setSubstitutions] = useState<SubstitutionRow[]>([]);
  const [systemVariables, setSystemVariables] = useState("x, y");
  const [validationError, setValidationError] = useState<string | null>(null);
  const [lastResult, setLastResult] = useState<MathResponse | null>(null);
  // SG29: prevent late responses from replacing the most recent basic request.
  const latestSubmissionRef = useRef(0);
  const activeBasicRequest = useRef<AbortController | null>(null);
  const [basicRequestActive, setBasicRequestActive] = useState(false);

  const setLoading = useUIStore((state) => state.setLoading);
  const setErrorMessage = useUIStore((state) => state.setErrorMessage);
  const isLoading = useUIStore((state) => state.isLoading);
  const setActiveMode = useUIStore((state) => state.setActiveMode);
  const setPendingGraphResult = useUIStore((state) => state.setPendingGraphResult);

  const piecewiseIntent = detectPiecewiseIntent(latex);
  const intervalSuffix = !piecewiseIntent && hasLiteralIntervalSuffix(latex);
  const constrainedIntent = piecewiseIntent ? null : detectConstrainedEquationIntent(latex);
  // Un sistema de varias filas tiene prioridad sobre la clasificación
  // de una relación aislada: "cases" con varias incógnitas no es una gráfica.
  const candidateSystemRows = piecewiseIntent || intervalSuffix ? null : (splitSystemLatex(latex) ?? splitFreeSystemLatex(latex));
  const inlineBinding = parseInlineBinding(latex);
  const relationIntent = piecewiseIntent || intervalSuffix || constrainedIntent || candidateSystemRows || inlineBinding
    ? null : detectRelationIntent(latex);
  const systemRows = piecewiseIntent || relationIntent || constrainedIntent ? null : candidateSystemRows;

  function addSubstitutionRow(): void {
    setSubstitutions((rows) => [...rows, { name: "", value: "" }]);
  }

  function updateSubstitutionRow(index: number, field: keyof SubstitutionRow, value: string): void {
    setSubstitutions((rows) =>
      rows.map((row, i) => (i === index ? { ...row, [field]: value } : row)),
    );
  }

  function removeSubstitutionRow(index: number): void {
    setSubstitutions((rows) => rows.filter((_, i) => i !== index));
  }

  // Corrección post-auditoría (Módulo C, spec_motor_matematico_pendiente.md
  // §4): antes esta función SIEMPRE rechazaba una fila que no tuviera "=",
  // así que /inequality/system (ya construido en el backend, endpoint
  // probado de forma aislada) nunca se llamaba desde ningún flujo real.
  // Ahora se decide la rama según el contenido de las filas: todas
  // ecuación -> /solve/system (sin cambios); todas inecuación ->
  // /inequality/system (nuevo); mezcla -> error explícito.
  async function submitSystem(rows: string[]): Promise<void> {
    const submissionId = ++latestSubmissionRef.current;
    const rowsBackend = rows.map((row) => latexToBackendSyntax(row));
    if (rowsBackend.some((r) => r === "")) {
      setValidationError("Todas las filas del sistema deben tener contenido.");
      return;
    }

    const allInequalities = rowsBackend.every((r) => INEQUALITY_OPERATOR_PATTERN.test(r));
    const allEquations = rowsBackend.every((r) => !INEQUALITY_OPERATOR_PATTERN.test(r) && r.includes("="));

    if (allInequalities) {
      await submitInequalitySystem(rowsBackend);
      return;
    }

    if (!allEquations) {
      setValidationError(
        'Cada fila del sistema debe ser, todas, ecuaciones (con "=") o, todas, inecuaciones (con <, >, ≤, ≥) — no se puede mezclar ambos tipos en el mismo sistema.',
      );
      return;
    }

    const equations = rowsBackend;
    const variableList = systemVariables
      .split(",")
      .map((v) => v.trim())
      .filter(Boolean);
    if (variableList.length !== equations.length) {
      setValidationError(
        `El número de variables (${variableList.length}) debe coincidir con el de ecuaciones (${equations.length}). Ajústalas en "Variables del sistema".`,
      );
      return;
    }
    setValidationError(null);

    setLoading(true);
    setErrorMessage(null);
    try {
      const result = await submitAndRecord(
        "/solve/system",
        { equations, variables: variableList },
        `Sistema: ${equations.join(" ; ")}`,
      );
      if (submissionId !== latestSubmissionRef.current) return;
      setLastResult(result);
      if (!result.success) {
        setErrorMessage(result.error_message ?? "Ocurrió un error.");
      }
    } finally {
      if (submissionId === latestSubmissionRef.current) setLoading(false);
    }
  }

  // Alcance confirmado en linear_inequality_system.py (equivalente Full de
  // linearInequalitySystem.ts en Lite): exactamente 2 variables, sin
  // importar cuántas inecuaciones haya en el sistema — a diferencia de
  // submitSystem (ecuaciones) no se exige #variables === #filas.
  async function submitInequalitySystem(inequalitiesBackend: string[]): Promise<void> {
    const submissionId = ++latestSubmissionRef.current;
    const variableList = systemVariables
      .split(",")
      .map((v) => v.trim())
      .filter(Boolean);
    if (variableList.length !== 2) {
      setValidationError(
        `Un sistema de inecuaciones lineales requiere exactamente 2 variables (hay ${variableList.length} en "Variables del sistema"). Un sistema de 1 variable se resuelve escribiéndolo directo, sin llaves.`,
      );
      return;
    }
    setValidationError(null);

    setLoading(true);
    setErrorMessage(null);
    try {
      const result = await submitAndRecord(
        "/inequality/system",
        { inequalities: inequalitiesBackend, variables: variableList },
        `Sistema: ${inequalitiesBackend.join(" ; ")}`,
      );
      if (result.success) {
        // El backend devuelve result_text = "bounded"/"unbounded"/"empty"
        // (el kind crudo, ver linear_inequality_system.py) y los vértices
        // en result_data — se arma acá un texto legible antes de mostrarlo,
        // sin tocar el contrato del backend (mismo criterio de legibilidad
        // que compute.worker.ts en Lite).
        const vertices = (result.result_data as string[][] | null) ?? [];
        const verticesText = vertices.length
          ? vertices.map(([x, y]) => `(${x}, ${y})`).join(", ")
          : "sin vértices finitos";
        result.result_text =
          result.result_text === "empty"
            ? "El sistema de inecuaciones no tiene solución (la región factible está vacía)."
            : result.result_text === "unbounded"
              ? `Región no acotada. Vértices finitos: ${verticesText}`
              : `Vértices del polígono factible: ${verticesText}`;
      }
      if (submissionId !== latestSubmissionRef.current) return;
      setLastResult(result);
      if (!result.success) {
        setErrorMessage(result.error_message ?? "Ocurrió un error.");
      }
    } finally {
      if (submissionId === latestSubmissionRef.current) setLoading(false);
    }
  }

  // Fase 2: deriva/integra la sub-expresión LIMPIA extraída por
  // calculusIntent.ts — nunca el string \frac{d}{dx}(...) / \int...dx
  // completo. Mismos endpoints y misma forma de payload que
  // DerivativeMode.tsx/IntegralMode.tsx.
  async function submitCalculus(intent: CalculusIntent): Promise<void> {
    const submissionId = ++latestSubmissionRef.current;
    // Fase E: "ode" no tiene innerLatex (no hay envoltura que
    // desenvolver, ver calculusIntent.ts) -- usa cleanedExpression.
    // NIVEL DE EVIDENCIA 2 para la conversión de la prima (') a través de
    // convertLatexToAsciiMath: sin mathlive real instalado en este
    // entorno (mismo bloqueo de red ya documentado para sinh^{-1}/° en
    // este archivo) no se pudo confirmar con ejecución real que la
    // librería preserva "'" sin alterarlo. Se asume que sí (mismo
    // criterio ya aceptado para ° y las plantillas \frac{d}{dx} etc. de
    // este mismo módulo) -- riesgo declarado, no una certeza verificada.
    const rawInner =
      intent.kind === "ode"
        ? intent.cleanedExpression
        : intent.kind === "residue" || intent.kind === "singularities"
          ? intent.expressionLatex
          : intent.innerLatex;
    const trimmedInner = latexToBackendSyntax(rawInner);
    if (!trimmedInner) {
      setValidationError("La expresión no puede estar vacía.");
      return;
    }
    setValidationError(null);

    setLoading(true);
    setErrorMessage(null);
    try {
      const result =
        intent.kind === "partialDerivative"
          ? await submitAndRecord(
              "/derivative/partial",
              { expression: trimmedInner, variable: intent.variable },
              `∂/∂${intent.variable} [${trimmedInner}]`,
            )
          : intent.kind === "derivative"
            ? await submitAndRecord(
                "/derivative",
                { expression: trimmedInner, variable: intent.variable, order: intent.order },
                `d/d${intent.variable} [${trimmedInner}]`,
              )
            : intent.kind === "integral"
            ? await submitAndRecord(
                "/integral",
                {
                  expression: trimmedInner,
                  variable: intent.variable,
                  ...(intent.lowerBound !== null
                    ? { lower_bound: intent.lowerBound, upper_bound: intent.upperBound }
                    : {}),
                },
                `∫ ${trimmedInner}`,
              )
            : intent.kind === "limit"
              ? await submitAndRecord(
                  "/limit",
                  // Corrección post-auditoría: calculusIntent.ts ahora
                  // reconoce la notación lateral con un escáner propio (ver
                  // detectLateralLimit) en vez de depender de Compute Engine
                  // — intent.direction ya trae "left"/"right" cuando aplica.
                  { expression: trimmedInner, variable: intent.variable, point: intent.point, direction: intent.direction },
                  `lim[${intent.variable}->${intent.point}] ${trimmedInner}`,
                )
              : intent.kind === "ode"
                ? await submitAndRecord("/ode", { expression: trimmedInner }, trimmedInner)
                : intent.kind === "residue"
                  ? await submitAndRecord(
                      "/complex/residue",
                      { expression: trimmedInner, point: latexToBackendSyntax(intent.pointLatex) },
                      `Res(${trimmedInner}, z=${intent.pointLatex})`,
                    )
                  : await submitAndRecord(
                      "/complex/singularities",
                      { expression: trimmedInner },
                      `Sing(${trimmedInner})`,
                    );
      if (submissionId !== latestSubmissionRef.current) return;
      setLastResult(result);
      if (!result.success) {
        setErrorMessage(result.error_message ?? "Ocurrió un error.");
      }
    } finally {
      if (submissionId === latestSubmissionRef.current) setLoading(false);
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    const submissionId = ++latestSubmissionRef.current;
    try {
      validateExponentSource(latex);
    } catch (error) {
      setValidationError(error instanceof Error ? error.message : "Exponente inválido.");
      return;
    }


    // A literal interval belongs to /solve as a single request. Do not
    // solve unbounded first and filter approximated results in the UI.
    if (intervalSuffix) {
      const intent = detectLiteralIntervalIntent(latex);
      if (!intent || angleUnit !== "rad") {
        setValidationError("Intervalo real literal inválido o fuera del alcance RAD.");
        return;
      }
      const equation = latexToBackendSyntax(intent.equationLatex) + intent.suffix;
      activeBasicRequest.current?.abort();
      const controller = new AbortController();
      activeBasicRequest.current = controller;
      setBasicRequestActive(true);
      setValidationError(null);
      setLoading(true);
      setErrorMessage(null);
      try {
        const result = /[<>]/.test(equation)
          ? await submitAndRecord("/inequality", { inequality: equation, variable: intent.variable }, latex, { signal: controller.signal })
          : await submitAndRecord("/solve", { equation, variable: intent.variable, angle_unit: angleUnit }, latex, { signal: controller.signal });
        if (submissionId !== latestSubmissionRef.current) return;
        setLastResult(result);
        if (!result.success) setErrorMessage(result.error_message ?? "Ocurrió un error.");
      } finally {
        if (activeBasicRequest.current === controller) {
          activeBasicRequest.current = null;
          setBasicRequestActive(false);
        }
        if (submissionId === latestSubmissionRef.current) setLoading(false);
      }
      return;
    }

    // H1 EN-RE-12: una unión de intervalos producida por el propio solver
    // es una salida matemática válida, aunque no sea una expresión
    // algebraica para /evaluate. Se acepta localmente para preservar
    // round-trip sin reinterpretarla como una operación distinta.
    if (isIntervalUnionLatex(latex)) {
      setValidationError(null);
      setErrorMessage(null);
      setLastResult({
        success: true,
        operation: "evaluate",
        request_id: crypto.randomUUID(),
        result_type: "scalar",
        input_text: latex,
        input_latex: latex,
        result_text: latex,
        result_latex: latex,
        result_data: null,
        steps: [],
        has_detailed_steps: false,
        warnings: ["Intervalo preservado como conjunto solución."],
        duration_ms: 0,
      });
      return;
    }

    if (piecewiseIntent) {
      setValidationError(null);
      setErrorMessage(null);
      setLastResult({
        success: true,
        operation: "evaluate",
        request_id: `local-piecewise-${Date.now()}`,
        result_type: "scalar",
        result_text: "Función a trozos",
        result_latex: latex,
        steps: [],
        has_detailed_steps: false,
        warnings: [],
        duration_ms: 0,
      });
      return;
    }

    if (systemRows) {
      await submitSystem(systemRows);
      return;
    }

    let matrixIntent: ReturnType<typeof detectMatrixIntent>;
    try {
      matrixIntent = detectMatrixIntent(latex);
    } catch (error) {
      setValidationError(error instanceof Error ? error.message : "La matriz no es válida.");
      setLastResult(null);
      setLoading(false);
      setErrorMessage(null);
      return;
    }
    if (matrixIntent) {
      setValidationError(null);
      setLoading(true);
      setErrorMessage(null);
      try {
        if (matrixIntent.kind === "absolute") {
          const result = await submitAndRecord("/evaluate",
            {expression:"abs("+latexToBackendSyntax(matrixIntent.scalar)+")",angle_unit:angleUnit},latex);
          if (submissionId !== latestSubmissionRef.current) return;
          setLastResult(result);
          if (!result.success) setErrorMessage(result.error_message ?? "Ocurrió un error.");
          return;
        }
        if (matrixIntent.kind === "literal" || matrixIntent.kind === "basis") {
          const resultLatex = matrixIntent.kind === "basis"
            ? "\\left("+matrixIntent.matrix[0].join(", ")+"\\right)" : latex.trim();
          setLastResult({
            success: true,
            operation: "matrix_operation",
            request_id: crypto.randomUUID(),
            result_type: "matrix",
            result_data: matrixIntent.matrix,
            result_latex: resultLatex,
            result_text: resultLatex,
            steps: [],
            has_detailed_steps: false,
            warnings: matrixIntent.kind === "basis" ? ["Coordenadas en la base canónica: ("+matrixIntent.matrix[0].join(", ")+")."] : [],
            duration_ms: 0,
          });
          return;
        }

        const matrixA = ((matrixIntent.kind === "multiply" || matrixIntent.kind === "dot") ? matrixIntent.left : matrixIntent.matrix)
          .map((row) => row.map((cell) => latexToBackendSyntax(cell)));
        let result: MathResponse;

        if (matrixIntent.kind === "scale") {
          const scalar = latexToBackendSyntax(matrixIntent.scalar);
          const diagonal = matrixA.map((_,r)=>matrixA.map((__,col)=>r===col ? scalar : "0"));
          result = await submitAndRecord("/matrix/operations",
            {operation:"multiply",matrix_a:diagonal,matrix_b:matrixA},latex);
        } else if (matrixIntent.kind === "inverse") {
          result = await submitAndRecord("/matrix/inverse", { matrix: matrixA }, latex);
        } else if (matrixIntent.kind === "transpose") {
          result = await submitAndRecord("/matrix/transpose", { matrix: matrixA }, latex);
        } else if (matrixIntent.kind === "determinant") {
          result = await submitAndRecord("/matrix/determinant", { matrix: matrixA }, latex);
        } else if (matrixIntent.kind === "power") {
          result = await submitAndRecord("/matrix/power", { matrix: matrixA, exponent: matrixIntent.exponent }, latex);
        } else {
          const matrixB = matrixIntent.right.map((row) => row.map((cell) => latexToBackendSyntax(cell)));
          result = await submitAndRecord(
            "/matrix/operations",
            { operation: matrixIntent.kind === "dot" ? "dot" : "multiply", matrix_a: matrixA, matrix_b: matrixB },
            latex,
          );
        }

        if (result.success && result.result_type === "matrix") {
          const matrixLatex = matrixDataToLatex(result.result_data);
          if (matrixLatex) {
            result.result_latex = matrixLatex;
            result.result_text = matrixLatex;
          }
        }

        if (submissionId !== latestSubmissionRef.current) return;
        setLastResult(result);
        if (!result.success) setErrorMessage(result.error_message ?? "Ocurrió un error.");
      } finally {
        if (submissionId === latestSubmissionRef.current) setLoading(false);
      }
      return;
    }

    const calculusIntent = detectCalculusIntent(latex);
    if (calculusIntent) {
      await submitCalculus(calculusIntent);
      return;
    }

    if (constrainedIntent) {
      const equationBackend = latexToBackendSyntax(constrainedIntent.equationLatex);
      setValidationError(null);
      setLoading(true);
      setErrorMessage(null);
      try {
        const result = await submitAndRecord(
          "/solve",
          { equation: equationBackend, variable: constrainedIntent.variable, angle_unit: angleUnit },
          latex,
        );
        if (result.success) {
          const solutions = Array.isArray(result.result_data)
            ? result.result_data.filter((item): item is { text: string; latex: string; is_complex: boolean } =>
                !Array.isArray(item) && typeof item === "object" && item !== null && "text" in item)
            : [];
          const filtered = solutions.filter((solution) => {
            if (typeof solution !== "object" || solution === null || !("text" in solution)) return false;
            const numeric = Number((solution as { text: string }).text);
            return Number.isFinite(numeric) && satisfiesConstraint(numeric, constrainedIntent);
          });
          result.result_data = filtered;
          result.result_text = filtered.length
            ? filtered.map((solution) => `${constrainedIntent.variable}=${(solution as { text: string }).text}`).join(", ")
            : "Sin solución bajo la restricción";
        }
        setLastResult(result);
        if (!result.success) {
          setErrorMessage(result.error_message ?? "Ocurrió un error.");
        }
      } finally {
        setLoading(false);
      }
      return;
    }

    if (relationIntent) {
      const label =
        relationIntent.kind === "functionDefinition"
          ? "Definición de función"
          : relationIntent.kind === "explicitRelation"
            ? "Relación explícita"
            : "Relación implícita";
      const localResult: MathResponse = {
        success: true,
        operation: "evaluate",
        request_id: crypto.randomUUID(),
        result_type: "scalar",
        input_text: latex,
        input_latex: latex,
        result_text: latex,
        result_latex: latex,
        result_data: null,
        steps: [],
        has_detailed_steps: false,
        warnings: [label],
        duration_ms: 0,
      };
      setValidationError(null);
      setLastResult(localResult);
      return;
    }

    // SY-P-23: unwrap only balanced parentheses enclosing the WHOLE input.
    // MathLive otherwise converts the defined compound name bc to b*c.
    let bcCandidate = latex.trim();
    while (bcCandidate.startsWith("(") && bcCandidate.endsWith(")")) {
      let depth = 0;
      let outerWrap = true;
      for (let i = 0; i < bcCandidate.length; i++) {
        if (bcCandidate[i] === "(") depth++;
        else if (bcCandidate[i] === ")") depth--;
        if (depth < 0 || (depth === 0 && i < bcCandidate.length - 1)) {
          outerWrap = false;
          break;
        }
      }
      if (!outerWrap || depth !== 0) break;
      bcCandidate = bcCandidate.slice(1, -1).trim();
    }
    const isBareCompoundBc =
      /^a\s*\/\s*bc$/.test(bcCandidate) ||
      /^\\frac\s*\{a\}\s*\{bc\}$/.test(bcCandidate);
    const namedBc = substitutions.some((row) => row.name.trim() === "bc" && row.value.trim() !== "");
    const compoundBcExpression = namedBc && isBareCompoundBc;
    // Ambiguous input without a defined bc requires explicit grouping.
    const ambiguousBcOccurrence = /(?:^|[^a-zA-Z])a\s*\/\s*bc(?=$|[^a-zA-Z])|\\frac\s*\{a\}\s*\{bc\}/.test(latex);
    const unresolvedBcExpression = !namedBc && (isBareCompoundBc || ambiguousBcOccurrence);
    if (unresolvedBcExpression) {
      setValidationError("SY-P-23: define la variable bc o escribe (a/b)*c o a/(b*c) antes de calcular.");
      return;
    }
    let trimmed: string;
    try {
      trimmed = compoundBcExpression ? "a/bc" : latexToBackendSyntax(latex);
    } catch (error) {
      // Conversion errors are local validation, before any HTTP request.
      setValidationError(error instanceof Error ? error.message : "La expresión no es válida.");
      return;
    }
    if (!trimmed) {
      setValidationError("La expresión no puede estar vacía.");
      return;
    }
    setValidationError(null);

    // The equals sign in "expression con x=value" binds a value; it does
    // not turn the complete source into an equation or graphical relation.
    const isInequality = !inlineBinding && INEQUALITY_OPERATOR_PATTERN.test(trimmed);
    const isEquation = !inlineBinding && !isInequality && trimmed.includes("=");

    const substitutionsPayload =
      !isInequality && !isEquation && substitutions.length > 0
        ? Object.fromEntries(
            substitutions
              .filter((row) => row.name.trim() !== "")
              .map((row) => [row.name, row.value]),
          )
        : undefined;

    activeBasicRequest.current?.abort();
    const controller = new AbortController();
    activeBasicRequest.current = controller;
    setBasicRequestActive(true);
    setLoading(true);
    setErrorMessage(null);
    try {
      const result = isInequality
        ? await submitAndRecord("/inequality", { inequality: trimmed }, trimmed, { signal: controller.signal })
        : isEquation
          ? await submitAndRecord("/solve", { equation: trimmed, angle_unit: angleUnit }, trimmed, { signal: controller.signal })
          : partialFractionsMode
            ? await submitAndRecord("/partial-fractions", { expression: trimmed }, trimmed, { signal: controller.signal })
          : await submitAndRecord(
              "/evaluate",
              {
                expression: trimmed,
                angle_unit: angleUnit,
                ...(substitutionsPayload ? { substitutions: substitutionsPayload } : {}),
              },
              trimmed,
              { signal: controller.signal },
            );
      if (submissionId !== latestSubmissionRef.current) return;
      setLastResult(withDegreePresentation(result,trimmed,angleUnit==="deg" && !substitutionsPayload && !isEquation && !isInequality && !partialFractionsMode));
      if (!result.success) {
        setErrorMessage(result.error_message ?? "Ocurrió un error.");
      }
    } finally {
      if (activeBasicRequest.current === controller) {
        activeBasicRequest.current = null;
        setBasicRequestActive(false);
      }
      if (submissionId === latestSubmissionRef.current) setLoading(false);
    }
  }

  // Íconos de resolución del teclado — antes ninguno estaba cableado acá
  // (MathKeyboard los soporta desde Fase A/1 del proyecto, pero BasicMode
  // nunca les pasaba callbacks). "f(x)=0": inserta "=0" si el campo no
  // tiene ecuación todavía; si ya la tiene, resuelve. Sistema: inserta la
  // plantilla \begin{cases} si el campo no tiene una todavía; si ya la
  // tiene, resuelve.
  function handleSolveEquation(): void {
    if (!latex.includes("=")) {
      mathField?.focus();
      mathField?.insert("=0");
      return;
    }
    formRef.current?.requestSubmit();
  }

  // Pendiente #2 (revisión post-Módulo D, pedido por el usuario): recibe
  // la cantidad de ecuaciones elegida en el selector 2-5 de
  // NaturalMathKeyboard.tsx. Solo se usa para la plantilla nueva — si el
  // campo YA tiene un sistema escrito, se ignora y se resuelve el
  // existente (mismo criterio que Lite).
  function handleSolveSystem(rows: number = 2): void {
    if (!splitSystemLatex(latex)) {
      mathField?.focus();
      const n = Math.min(5, Math.max(2, Math.round(rows)));
      const placeholders = Array.from({ length: n }, (_, i) => `#${i}`).join("\\\\");
      mathField?.insert(`\\begin{cases}${placeholders}\\end{cases}`);
      return;
    }
    formRef.current?.requestSubmit();
  }

  function handleSimplify(): void {
    formRef.current?.requestSubmit();
  }

  // Fase F (spec_edo_complejos_tooltips.md §3.4, Módulo F3): "Graficar"
  // toma el campo TAL CUAL está (se espera que el usuario ya haya
  // evaluado o escrito directamente un número complejo concreto, ej.
  // "3+4i" -- graph_service.graph_complex_point rechaza con DOMAIN_ERROR
  // si todavía tiene variables libres) y lo manda al endpoint dedicado.
  // Reutiliza el mismo "puente" (pendingGraphResult, useUIStore.ts) que
  // consume Graph2DForm en GraphMode.tsx.
  async function handleGraphComplex(): Promise<void> {
    const trimmed = latexToBackendSyntax(latex);
    if (!trimmed) {
      setValidationError("El campo no puede estar vacío.");
      return;
    }
    setLoading(true);
    setErrorMessage(null);
    try {
      const result = await submitAndRecord(
        "/graph/complex_point",
        { expression: trimmed },
        `Graficar(${trimmed})`,
      );
      if (!result.success) {
        setLastResult(result);
        setErrorMessage(result.error_message ?? "Ocurrió un error.");
        return;
      }
      setPendingGraphResult(result);
      setActiveMode("graph");
    } finally {
      setLoading(false);
    }
  }

  // GraphPlaceholder.tsx, botón "Graficar" del cuadrante de gráfica
  // (decisión de producto confirmada por Carlos: explícito, no
  // automático). A diferencia de handleGraphComplex (que manda el campo
  // TAL CUAL a /graph/complex_point, esperando un número concreto), esto
  // manda la expresión a /graph/2d como y=f(x) — el backend mismo
  // rechaza con un error claro si tiene más de una variable libre (no
  // se duplica esa validación acá, ver Graph2DRequest en requests.py).
  // Reutiliza el mismo puente pendingGraphResult que Graph2DForm ya
  // consume.
  async function handleGraphExpression(): Promise<void> {
    const trimmed = latexToBackendSyntax(latex);
    if (!trimmed) return;
    setLoading(true);
    setErrorMessage(null);
    try {
      const result = await submitAndRecord(
        "/graph/2d",
        { expressions: [trimmed], variable: "x" },
        `Graficar(${trimmed})`,
      );
      if (!result.success) {
        setLastResult(result);
        setErrorMessage(result.error_message ?? "No se pudo graficar esa expresión.");
        return;
      }
      setPendingGraphResult(result);
      setActiveMode("graph");
    } finally {
      setLoading(false);
    }
  }

  // Módulo 0 (paridad con precision-lab-lite): el teclado fijo de
  // columna 2 desaparece — NaturalMathKeyboard ya no se renderiza inline
  // aquí, se registra en el store compartido para que <KeyboardDock>
  // (montado una sola vez en App.tsx) lo muestre dentro de
  // <KeyboardPanel> cuando el usuario lo abre.
  //
  // A diferencia de Lite, handleSolveEquation/handleSolveSystem/
  // handleSimplify aquí NO están envueltos en useCallback (son funciones
  // planas, se recrean en cada render) — por eso este efecto corre SIN
  // arreglo de dependencias (después de cada render), en vez de listar
  // esas funciones como deps: listarlas sería inútil (cambian de
  // identidad igual en cada render) y NO dispara el bug de cierre
  // documentado en useKeyboardPanelStore.ts, porque este efecto nunca
  // devuelve clearContent() como cleanup — solo actualiza `content`,
  // nunca toca `isOpen`. El cleanup de desmontaje vive aparte, con
  // deps `[]`, para que se dispare una sola vez.
  const setKeyboardContent = useKeyboardPanelStore((s) => s.setContent);
  const clearKeyboardContent = useKeyboardPanelStore((s) => s.clearContent);
  const setCompactActions = useKeyboardPanelStore((s) => s.setCompactActions);
  const clearCompactActions = useKeyboardPanelStore((s) => s.clearCompactActions);
  const layoutMode = useLayoutModeStore((s) => s.layoutMode);

  // Módulo 1: hideCoreGrid evita duplicar en el panel expandido lo que
  // ahora vive en KeyboardBasicPanel/dock — ver comentario de cabecera
  // en NaturalMathKeyboard.tsx (GraphMode, que comparte este mismo
  // componente, NO pasa este prop y sigue viendo el teclado completo).
  useEffect(() => {
    setKeyboardContent(
      <NaturalMathKeyboard
        field={mathField}
        basicContent={
          <KeyboardBasicPanel
            field={mathField}
            onSubmit={() => formRef.current?.requestSubmit()}
            lastAnswerLatex={lastResult?.result_latex ?? null}
          />
        }
        onSubmit={() => formRef.current?.requestSubmit()}
        onClearField={() => setLatex("")}
        onSolveEquation={handleSolveEquation}
        onSolveSystem={handleSolveSystem}
        onSimplify={handleSimplify}
        onGraphComplex={handleGraphComplex}
        showCalculusStrip
        hideCoreGrid
      />,
    );
  });

  // SG28-E2E-08: leaving this module must cancel its pending HTTP work.
  // Invalidate its response before aborting so an already-resolving promise
  // cannot commit an obsolete result after the mode is unmounted.
  useEffect(() => {
    return () => {
      ++latestSubmissionRef.current;
      activeBasicRequest.current?.abort();
      activeBasicRequest.current = null;
    };
  }, []);

  useEffect(() => {
    return () => clearKeyboardContent();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Corrección post-Módulo 7: fila compacta del dock en móvil necesita
  // los mismos callbacks que KeyboardBasicPanel, expuestos aparte.
  useEffect(() => {
    setCompactActions({
      onEnter: () => formRef.current?.requestSubmit(),
      onBackspace: () => {
        mathField?.focus();
        mathField?.executeCommand("deleteBackward");
      },
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mathField]);

  useEffect(() => {
    return () => clearCompactActions();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <form
      ref={formRef}
      onSubmit={handleSubmit}
      aria-labelledby="basic-mode-heading"
      className="mx-auto w-full max-w-5xl space-y-6 dt:max-w-[1280px]"
    >
      <h2 id="basic-mode-heading" className="sr-only">
        Básico
      </h2>

      <div className="space-y-6">
        <CalculatorScreen
          latex={latex}
          onLatexChange={setLatex}
          ariaLabel="Expresión"
          placeholder="2x + √9"
          fieldRef={setMathField}
          angleUnit={angleUnit}
          onToggleAngleUnit={() => setAngleUnit((u) => (u === "rad" ? "deg" : "rad"))}
          result={lastResult}
          isLoading={isLoading}
          onClearField={() => setLatex("")}
          layoutMode={layoutMode}
          onGraphExpression={handleGraphExpression}
        />

        {/(?:^|[^a-zA-Z])a\s*\/\s*bc(?:$|[^a-zA-Z])|\\frac\s*\{a\}\s*\{bc\}/.test(latex) && (
          <p role="status" aria-label="Convención de división ambigua" className="rounded-lg border border-paper-line bg-paper-soft px-3 py-2 text-sm text-ink">
            Interpretación ambigua de a/bc: escribe (a/b)*c o a/(b*c) para indicar la agrupación. Si bc es una única variable, consérvala como identificador definido.
          </p>
        )}
        <label className="flex items-center gap-2 text-sm text-ink">
          <input type="checkbox" aria-label="Descomponer en fracciones parciales" checked={partialFractionsMode} onChange={(event) => setPartialFractionsMode(event.target.checked)} />
          Fracciones parciales (variable x)
        </label>
        {basicRequestActive && (
          <button type="button" onClick={() => {
            ++latestSubmissionRef.current;
            activeBasicRequest.current?.abort();
            activeBasicRequest.current = null;
            setBasicRequestActive(false);
            setLoading(false);
          }} aria-label="Detener cálculo" className="rounded-lg border px-4 py-2">
            Detener cálculo
          </button>
        )}
        {systemRows && (
          <div className="-mt-4 flex flex-wrap items-center gap-2 px-2">
            <label htmlFor="system-variables-inline" className="text-xs text-muted">
              Variables del sistema (separadas por coma, {systemRows.length} ecuaciones detectadas):
            </label>
            <input
              id="system-variables-inline"
              type="text"
              value={systemVariables}
              onChange={(e) => setSystemVariables(e.target.value)}
              className="w-32 rounded border border-paper-line bg-paper-soft px-2 py-1 text-xs text-ink"
            />
          </div>
        )}

        {validationError && (
          <p role="alert" className="-mt-4 px-2 text-sm text-red-600">
            {validationError}
          </p>
        )}
      </div>

      <div className="space-y-6 lg:col-span-2">
        <div className="flex flex-wrap gap-2">
          <span className="pt-1.5 text-xs font-medium text-muted">Ejemplos:</span>
          {EXAMPLES.map((example) => (
            <button
              key={example.display}
              type="button"
              onClick={() => setLatex(example.latex)}
              className="rounded-full border border-paper-line bg-paper-soft px-3 py-1 text-xs text-muted hover:border-marker/40 hover:text-marker"
            >
              {example.display}
            </button>
          ))}
        </div>

        <details className="group rounded-lg border border-paper-line bg-paper-soft open:pb-3">
          <summary className="cursor-pointer list-none px-4 py-2.5 text-sm font-medium text-muted marker:content-none">
            Opciones avanzadas (sustituciones)
          </summary>
          <div className="space-y-4 px-4 pt-1">
            <div className="space-y-2">
              <span className="block text-sm text-muted">Sustituciones (opcional, solo aplica a expresiones simples)</span>
              {substitutions.map((row, index) => (
                <div key={index} className="flex gap-2">
                  <input
                    aria-label={`Nombre de la variable ${index + 1}`}
                    value={row.name}
                    onChange={(e) => updateSubstitutionRow(index, "name", e.target.value)}
                    className="w-24 rounded border border-paper-line bg-paper-soft px-2 py-1 text-sm text-ink"
                  />
                  <input
                    aria-label={`Valor de la variable ${index + 1}`}
                    value={row.value}
                    onChange={(e) => updateSubstitutionRow(index, "value", e.target.value)}
                    className="w-24 rounded border border-paper-line bg-paper-soft px-2 py-1 text-sm text-ink"
                  />
                  <button
                    type="button"
                    onClick={() => removeSubstitutionRow(index)}
                    aria-label={`Eliminar sustitución ${index + 1}`}
                    className="text-sm text-muted hover:text-muted"
                  >
                    ✕
                  </button>
                </div>
              ))}
              <button
                type="button"
                onClick={addSubstitutionRow}
                className="text-sm text-marker hover:text-marker-text"
              >
                + Añadir sustitución
              </button>
            </div>
          </div>
        </details>
      </div>
    </form>
  );
}
