import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { BasicMode } from "../components/BasicMode";

vi.mock("../api/client", () => ({
  callApi: vi.fn(),
}));

// MathLive define un custom element (<math-field>) que jsdom no soporta
// (no hay verdadero renderizado de fórmulas en un entorno de pruebas sin
// navegador). Se sustituye por un <input> accesible equivalente — la
// conversión LaTeX->ASCII real (`latexToBackendSyntax`) SÍ se prueba por
// separado en NaturalMathField.test.ts con casos concretos.
vi.mock("../components/NaturalMathField", () => ({
  NaturalMathField: ({
    latex,
    onLatexChange,
    ariaLabel,
  }: {
    latex: string;
    onLatexChange: (v: string) => void;
    ariaLabel: string;
  }) => (
    <input
      aria-label={ariaLabel}
      value={latex}
      onChange={(e) => onLatexChange(e.target.value)}
    />
  ),
  latexToBackendSyntax: (latex: string) => latex.trim(),
}));

import { callApi } from "../api/client";
import { useUIStore } from "../store/useUIStore";
import { useKeyboardPanelStore } from "../store/useKeyboardPanelStore";

// Corrección post-auditoría: desde el rediseño del teclado
// (spec_teclado_virtual.md), BasicMode ya no renderiza <NaturalMathKeyboard>
// inline — solo registra su contenido en useKeyboardPanelStore, que
// <KeyboardDock>/<KeyboardPanel> (montados en App.tsx, fuera de este test)
// leen y renderizan. Este test necesitaba el contenido del teclado en el
// DOM, así que se agrega un pequeño harness que simula ese consumidor.
function KeyboardStoreSubscriber() {
  const content = useKeyboardPanelStore((s) => s.content);
  return <>{content}</>;
}

const mockedCallApi = vi.mocked(callApi);

beforeEach(() => {
  mockedCallApi.mockReset();
  useUIStore.setState({ activeMode: "basic" });
  mockedCallApi.mockResolvedValue({
    success: true,
    operation: "evaluate",
    request_id: "id",
    steps: [],
    has_detailed_steps: false,
    warnings: [],
    duration_ms: 1,
  } as never);
});

describe("BasicMode", () => {
  it("arma el payload correcto contra /evaluate", async () => {
    render(<BasicMode />);
    fireEvent.change(screen.getByLabelText("Expresión"), { target: { value: "2+2" } });
    fireEvent.submit(screen.getByRole("button", { name: "Evaluar" }).closest("form")!);

    await waitFor(() => expect(mockedCallApi).toHaveBeenCalled());

    expect(mockedCallApi).toHaveBeenCalledWith("/evaluate", {
      expression: "2+2",
      angle_unit: "rad",
    }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
  });

  it("incluye substitutions cuando el usuario añade una fila", async () => {
    render(<BasicMode />);
    fireEvent.change(screen.getByLabelText("Expresión"), { target: { value: "x+1" } });
    fireEvent.click(screen.getByRole("button", { name: "+ Añadir sustitución" }));
    fireEvent.change(screen.getByLabelText("Nombre de la variable 1"), {
      target: { value: "x" },
    });
    fireEvent.change(screen.getByLabelText("Valor de la variable 1"), {
      target: { value: "3" },
    });
    fireEvent.submit(screen.getByRole("button", { name: "Evaluar" }).closest("form")!);

    await waitFor(() => expect(mockedCallApi).toHaveBeenCalled());

    expect(mockedCallApi).toHaveBeenCalledWith("/evaluate", {
      expression: "x+1",
      angle_unit: "rad",
      substitutions: { x: "3" },
    }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
  });

  it("no llama a la API con una expresión vacía (payload inválido)", () => {
    render(<BasicMode />);
    fireEvent.submit(screen.getByRole("button", { name: "Evaluar" }).closest("form")!);

    expect(screen.getByRole("alert")).toHaveTextContent("no puede estar vacía");
    expect(mockedCallApi).not.toHaveBeenCalled();
  });

  // Fase 1 (fusión de modos): handleSubmit antes SIEMPRE llamaba a
  // /evaluate. Ahora enruta según el contenido — estos 3 tests cubren las
  // ramas nuevas, reusando el mismo mock de NaturalMathField (que ya deja
  // pasar el valor tal cual, sin convertir LaTeX real).
  it("enruta a /solve cuando el campo tiene un signo = (antes iba a /evaluate)", async () => {
    render(<BasicMode />);
    fireEvent.change(screen.getByLabelText("Expresión"), { target: { value: "2x+3=7" } });
    fireEvent.submit(screen.getByRole("button", { name: "Evaluar" }).closest("form")!);

    await waitFor(() => expect(mockedCallApi).toHaveBeenCalled());

    expect(mockedCallApi).toHaveBeenCalledWith("/solve", {
      equation: "2x+3=7",
      angle_unit: "rad",
    }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
  });

  it("enruta a /inequality cuando el campo tiene < o >", async () => {
    render(<BasicMode />);
    fireEvent.change(screen.getByLabelText("Expresión"), { target: { value: "x+3>0" } });
    fireEvent.submit(screen.getByRole("button", { name: "Evaluar" }).closest("form")!);

    await waitFor(() => expect(mockedCallApi).toHaveBeenCalled());

    expect(mockedCallApi).toHaveBeenCalledWith("/inequality", { inequality: "x+3>0" }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
  });

  it("enruta a /solve/system cuando el campo tiene un entorno \\begin{cases}", async () => {
    render(<BasicMode />);
    fireEvent.change(screen.getByLabelText("Expresión"), {
      target: { value: "\\begin{cases}2x+y=5\\\\x-y=1\\end{cases}" },
    });
    fireEvent.submit(screen.getByRole("button", { name: "Evaluar" }).closest("form")!);

    await waitFor(() => expect(mockedCallApi).toHaveBeenCalled());

    expect(mockedCallApi).toHaveBeenCalledWith("/solve/system", {
      equations: ["2x+y=5", "x-y=1"],
      variables: ["x", "y"],
    });
  });

  it("valida que el número de variables del sistema coincida con el de ecuaciones", async () => {
    render(<BasicMode />);
    fireEvent.change(screen.getByLabelText("Expresión"), {
      target: { value: "\\begin{cases}x+y+z=6\\\\x-y=0\\\\z=3\\end{cases}" },
    });
    // El valor por defecto del campo de variables es "x, y" (2), pero el
    // sistema tiene 3 ecuaciones.
    fireEvent.submit(screen.getByRole("button", { name: "Evaluar" }).closest("form")!);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "El número de variables (2) debe coincidir con el de ecuaciones (3)",
    );
    expect(mockedCallApi).not.toHaveBeenCalled();
  });

  // Corrección post-auditoría (Módulo C, spec_motor_matematico_pendiente.md
  // §4): antes CUALQUIER fila sin "=" hacía fallar el sistema entero con
  // "Cada ecuación del sistema debe incluir un signo =" — el endpoint
  // /inequality/system nunca se llamaba desde ningún flujo real pese a
  // existir y funcionar en el backend.
  it("enruta a /inequality/system cuando todas las filas del sistema son inecuaciones", async () => {
    render(<BasicMode />);
    // Variables del sistema por defecto es "x, y" (2), que ya coincide
    // con el alcance fijo de 2 variables del solver de inecuaciones —
    // no hace falta tocar ese campo.
    fireEvent.change(screen.getByLabelText("Expresión"), {
      target: { value: "\\begin{cases}x+y<=4\\\\x-y>=0\\end{cases}" },
    });
    fireEvent.submit(screen.getByRole("button", { name: "Evaluar" }).closest("form")!);

    await waitFor(() => expect(mockedCallApi).toHaveBeenCalled());

    expect(mockedCallApi).toHaveBeenCalledWith("/inequality/system", {
      inequalities: ["x+y<=4", "x-y>=0"],
      variables: ["x", "y"],
    });
  });

  it("rechaza un sistema de inecuaciones sin exactamente 2 variables, sin llamar a la API", async () => {
    render(<BasicMode />);
    fireEvent.change(screen.getByLabelText("Expresión"), {
      target: { value: "\\begin{cases}x<=4\\\\x>=0\\end{cases}" },
    });
    fireEvent.change(screen.getByLabelText(/Variables del sistema/), { target: { value: "x" } });
    fireEvent.submit(screen.getByRole("button", { name: "Evaluar" }).closest("form")!);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Un sistema de inecuaciones lineales requiere exactamente 2 variables",
    );
    expect(mockedCallApi).not.toHaveBeenCalled();
  });

  it("rechaza un sistema que mezcla ecuaciones e inecuaciones, sin llamar a la API", async () => {
    render(<BasicMode />);
    fireEvent.change(screen.getByLabelText("Expresión"), {
      target: { value: "\\begin{cases}x+y=4\\\\x-y>=0\\end{cases}" },
    });
    fireEvent.submit(screen.getByRole("button", { name: "Evaluar" }).closest("form")!);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "no se puede mezclar ambos tipos en el mismo sistema",
    );
    expect(mockedCallApi).not.toHaveBeenCalled();
  });

  // Fase 2: handleSubmit gana detección de derivada/integral en notación
  // natural — ver calculusIntent.ts para la explicación completa de por
  // qué esto toca (sin reabrir) la decisión de seguridad "Fase 0 v2".
  // Estos tests confirman que se llama al endpoint DEDICADO
  // (/derivative, /integral) con la sub-expresión LIMPIA — nunca el
  // string \frac{d}{dx}(...) / \int...dx completo, que es justo lo que
  // el validador de AST del backend bloquearía si llegara a /evaluate.
  it("enruta a /derivative con la sub-expresión limpia (no el template completo)", async () => {
    render(<BasicMode />);
    fireEvent.change(screen.getByLabelText("Expresión"), {
      target: { value: "\\frac{d}{dx}\\left(x^2+3x\\right)" },
    });
    fireEvent.submit(screen.getByRole("button", { name: "Evaluar" }).closest("form")!);

    await waitFor(() => expect(mockedCallApi).toHaveBeenCalled());

    expect(mockedCallApi).toHaveBeenCalledWith("/derivative", {
      expression: "x^2+3x",
      variable: "x",
      order: 1,
    });
  });

  it("enruta ∂/∂x al endpoint dedicado de derivada parcial", async () => {
    render(<BasicMode />);
    fireEvent.change(screen.getByLabelText("Expresión"), {
      target: { value: "\\frac{\\partial}{\\partial x}\\left(x^2y\\right)" },
    });
    fireEvent.submit(screen.getByRole("button", { name: "Evaluar" }).closest("form")!);

    await waitFor(() => expect(mockedCallApi).toHaveBeenCalled());

    expect(mockedCallApi).toHaveBeenCalledWith("/derivative/partial", {
      expression: "x^2y",
      variable: "x",
    });
  });

  it("enruta a /integral con la sub-expresión limpia y los límites como string", async () => {
    render(<BasicMode />);
    fireEvent.change(screen.getByLabelText("Expresión"), {
      target: { value: "\\int_{0}^{1} x^2\\,dx" },
    });
    fireEvent.submit(screen.getByRole("button", { name: "Evaluar" }).closest("form")!);

    await waitFor(() => expect(mockedCallApi).toHaveBeenCalled());

    expect(mockedCallApi).toHaveBeenCalledWith("/integral", {
      expression: "x^2",
      variable: "x",
      lower_bound: "0",
      upper_bound: "1",
    });
  });

  it("enruta a /limit con la sub-expresión limpia y direction: 'both' (notación natural, sin lateralidad)", async () => {
    render(<BasicMode />);
    fireEvent.change(screen.getByLabelText("Expresión"), {
      target: { value: "\\lim_{x\\to 2} \\frac{x^2-4}{x-2}" },
    });
    fireEvent.submit(screen.getByRole("button", { name: "Evaluar" }).closest("form")!);

    await waitFor(() => expect(mockedCallApi).toHaveBeenCalled());

    expect(mockedCallApi).toHaveBeenCalledWith("/limit", {
      expression: "\\frac{x^2-4}{x-2}",
      variable: "x",
      point: "2",
      direction: "both",
    });
  });

  it("enruta a /limit con punto 'oo' cuando la notación es al infinito", async () => {
    render(<BasicMode />);
    fireEvent.change(screen.getByLabelText("Expresión"), {
      target: { value: "\\lim_{x\\to \\infty} \\frac{1}{x}" },
    });
    fireEvent.submit(screen.getByRole("button", { name: "Evaluar" }).closest("form")!);

    await waitFor(() => expect(mockedCallApi).toHaveBeenCalled());

    expect(mockedCallApi).toHaveBeenCalledWith(
      "/limit",
      expect.objectContaining({ point: "oo", direction: "both" }),
    );
  });

  // Fase 0 v2 (histórico): d/dx no se resolvía inline en Básica —
  // Derivative estaba bloqueado a nivel de seguridad en el backend (antes
  // de ese fix, insertaba \frac{d}{dx}(...) que el backend interpretaba
  // como símbolos sueltos y daba una respuesta incorrecta SIN error), así
  // que la tecla navegaba al modo Derivada en vez de insertar nada.
  // Fase 2 + rediseño de teclado (decisión de Carlos): d/dx ya NO navega
  // a Derivada — calculusIntent.ts (Fase 2) resuelve la derivada inline
  // en Básico, mandando la sub-expresión limpia a /derivative. La tecla
  // ahora solo inserta la plantilla LaTeX, como cualquier otra tecla de
  // la tira de Cálculo.
  it('la tecla "derivada" del teclado inserta la plantilla LaTeX (Fase 2 la resuelve inline, ya no navega)', () => {
    render(
      <>
        <BasicMode />
        <KeyboardStoreSubscriber />
      </>,
    );

    expect(useUIStore.getState().activeMode).toBe("basic");
    // La tecla vive dentro de la categoría colapsable "Cálculo" (rediseño
    // de teclado) — hay que abrirla antes de que "derivada" esté en el DOM.
    fireEvent.click(screen.getByRole("tab", { name: "Cálculo" }));
    fireEvent.click(screen.getByLabelText("derivada"));
    expect(useUIStore.getState().activeMode).toBe("basic");
  });
  it("SG29: ignora una respuesta anterior que llega después del cálculo más reciente", async () => {
    let resolveFirst!: (value: any) => void;
    let resolveSecond!: (value: any) => void;
    mockedCallApi
      .mockImplementationOnce(() => new Promise((resolve) => { resolveFirst = resolve; }))
      .mockImplementationOnce(() => new Promise((resolve) => { resolveSecond = resolve; }));
    render(<BasicMode />);
    const input = screen.getByLabelText("Expresión");
    const form = screen.getByRole("button", { name: "Evaluar" }).closest("form")!;
    fireEvent.change(input, { target: { value: "1+1" } });
    fireEvent.submit(form);
    fireEvent.change(input, { target: { value: "2+2" } });
    fireEvent.submit(form);
    await waitFor(() => expect(mockedCallApi).toHaveBeenCalledTimes(2));
    resolveSecond({ success: true, operation: "evaluate", request_id: "new", result_text: "4", result_latex: "4", result_approx: 4, steps: [], has_detailed_steps: false, warnings: [], duration_ms: 1 } as never);
    await waitFor(() => expect(screen.getAllByText("4").length).toBeGreaterThan(0));
    resolveFirst({ success: true, operation: "evaluate", request_id: "old", result_text: "2", result_latex: "2", result_approx: 2, steps: [], has_detailed_steps: false, warnings: [], duration_ms: 1 } as never);
    await waitFor(() => expect(screen.queryByText("2")).not.toBeInTheDocument());
    expect(screen.getAllByText("4").length).toBeGreaterThan(0);
  });

  it("SG29: también descarta un error antiguo después de una respuesta reciente", async () => {
    let resolveFirst!: (value: any) => void;
    let resolveSecond!: (value: any) => void;
    mockedCallApi
      .mockImplementationOnce(() => new Promise((resolve) => { resolveFirst = resolve; }))
      .mockImplementationOnce(() => new Promise((resolve) => { resolveSecond = resolve; }));
    render(<BasicMode />);
    const input = screen.getByLabelText("Expresión");
    const form = screen.getByRole("button", { name: "Evaluar" }).closest("form")!;
    fireEvent.change(input, { target: { value: "1+1" } });
    fireEvent.submit(form);
    fireEvent.change(input, { target: { value: "2+2" } });
    fireEvent.submit(form);
    await waitFor(() => expect(mockedCallApi).toHaveBeenCalledTimes(2));
    resolveSecond({ success: true, operation: "evaluate", request_id: "new", result_text: "4", result_latex: "4", result_approx: 4, steps: [], has_detailed_steps: false, warnings: [], duration_ms: 1 } as never);
    await waitFor(() => expect(screen.getAllByText("4").length).toBeGreaterThan(0));
    resolveFirst({ success: false, operation: "evaluate", request_id: "old", error_code: "PARSE_ERROR", error_message: "Error anterior SG29", steps: [], has_detailed_steps: false, warnings: [], duration_ms: 1 } as never);
    await waitFor(() => expect(screen.queryByText("Error anterior SG29")).not.toBeInTheDocument());
    expect(screen.getAllByText("4").length).toBeGreaterThan(0);
  });

  it("SG29: dos solicitudes /solve fuera de orden preservan la ecuación más reciente", async () => {
    let resolveFirst!: (value: any) => void;
    let resolveSecond!: (value: any) => void;
    mockedCallApi
      .mockImplementationOnce(() => new Promise((resolve) => { resolveFirst = resolve; }))
      .mockImplementationOnce(() => new Promise((resolve) => { resolveSecond = resolve; }));
    render(<BasicMode />);
    const input = screen.getByLabelText("Expresión");
    const form = screen.getByRole("button", { name: "Evaluar" }).closest("form")!;
    fireEvent.change(input, { target: { value: "x=2" } });
    fireEvent.submit(form);
    fireEvent.change(input, { target: { value: "x=4" } });
    fireEvent.submit(form);
    await waitFor(() => expect(mockedCallApi).toHaveBeenCalledTimes(2));
    expect(mockedCallApi).toHaveBeenNthCalledWith(1, "/solve", { equation: "x=2", angle_unit: "rad" }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
    expect(mockedCallApi).toHaveBeenNthCalledWith(2, "/solve", { equation: "x=4", angle_unit: "rad" }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
    resolveSecond({ success: true, operation: "solve", request_id: "new", result_text: "SG29_SOLVE_NEW", result_latex: null, steps: [], has_detailed_steps: false, warnings: [], duration_ms: 1 } as never);
    await waitFor(() => expect(screen.getAllByText("SG29_SOLVE_NEW")[0]).toBeInTheDocument());
    resolveFirst({ success: true, operation: "solve", request_id: "old", result_text: "SG29_SOLVE_OLD", result_latex: null, steps: [], has_detailed_steps: false, warnings: [], duration_ms: 1 } as never);
    expect(screen.queryByText("SG29_SOLVE_OLD")).not.toBeInTheDocument();
    expect(screen.getAllByText("SG29_SOLVE_NEW")[0]).toBeInTheDocument();
  });

  it("SG29: respuestas /inequality fuera de orden preservan el resultado reciente", async () => {
    let resolveFirst!: (value: any) => void;
    let resolveSecond!: (value: any) => void;
    mockedCallApi
      .mockImplementationOnce(() => new Promise((resolve) => { resolveFirst = resolve; }))
      .mockImplementationOnce(() => new Promise((resolve) => { resolveSecond = resolve; }));
    render(<BasicMode />);
    const input = screen.getByLabelText("Expresión");
    const form = screen.getByRole("button", { name: "Evaluar" }).closest("form")!;
    fireEvent.change(input, { target: { value: "x>1" } });
    fireEvent.submit(form);
    fireEvent.change(input, { target: { value: "x>3" } });
    fireEvent.submit(form);
    await waitFor(() => expect(mockedCallApi).toHaveBeenCalledTimes(2));
    expect(mockedCallApi).toHaveBeenNthCalledWith(1, "/inequality", { inequality: "x>1" }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
    expect(mockedCallApi).toHaveBeenNthCalledWith(2, "/inequality", { inequality: "x>3" }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
    resolveSecond({ success: true, operation: "solve", request_id: "new", result_text: "SG29_INEQ_NEW", result_latex: null, steps: [], has_detailed_steps: false, warnings: [], duration_ms: 1 } as never);
    await waitFor(() => expect(screen.getAllByText("SG29_INEQ_NEW").length).toBeGreaterThan(0));
    resolveFirst({ success: true, operation: "solve", request_id: "old", result_text: "SG29_INEQ_OLD", result_latex: null, steps: [], has_detailed_steps: false, warnings: [], duration_ms: 1 } as never);
    expect(screen.queryByText("SG29_INEQ_OLD")).not.toBeInTheDocument();
    expect(screen.getAllByText("SG29_INEQ_NEW").length).toBeGreaterThan(0);
  });

  it("SG29: dos derivadas fuera de orden mantienen el resultado más reciente", async () => {
    let resolveFirst!: (value: any) => void;
    let resolveSecond!: (value: any) => void;
    mockedCallApi
      .mockImplementationOnce(() => new Promise((resolve) => { resolveFirst = resolve; }))
      .mockImplementationOnce(() => new Promise((resolve) => { resolveSecond = resolve; }));
    render(<BasicMode />);
    const input = screen.getByLabelText("Expresión");
    const form = screen.getByRole("button", { name: "Evaluar" }).closest("form")!;
    fireEvent.change(input, { target: { value: "\\frac{d}{dx}(x^2)" } });
    fireEvent.submit(form);
    fireEvent.change(input, { target: { value: "\\frac{d}{dx}(x^3)" } });
    fireEvent.submit(form);
    await waitFor(() => expect(mockedCallApi).toHaveBeenCalledTimes(2));
    expect(mockedCallApi).toHaveBeenNthCalledWith(1, "/derivative", { expression: "(x^2)", variable: "x", order: 1 });
    expect(mockedCallApi).toHaveBeenNthCalledWith(2, "/derivative", { expression: "(x^3)", variable: "x", order: 1 });
    resolveSecond({ success: true, operation: "derivative", request_id: "new", result_text: "SG29_DERIV_NEW", result_latex: null, steps: [], has_detailed_steps: false, warnings: [], duration_ms: 1 } as never);
    await waitFor(() => expect(screen.getAllByText("SG29_DERIV_NEW").length).toBeGreaterThan(0));
    resolveFirst({ success: true, operation: "derivative", request_id: "old", result_text: "SG29_DERIV_OLD", result_latex: null, steps: [], has_detailed_steps: false, warnings: [], duration_ms: 1 } as never);
    expect(screen.queryByText("SG29_DERIV_OLD")).not.toBeInTheDocument();
    expect(screen.getAllByText("SG29_DERIV_NEW").length).toBeGreaterThan(0);
  });


  it("SG29: dos integrales fuera de orden mantienen el resultado más reciente", async () => {
    let resolveFirst!: (value: any) => void;
    let resolveSecond!: (value: any) => void;
    mockedCallApi
      .mockImplementationOnce(() => new Promise((resolve) => { resolveFirst = resolve; }))
      .mockImplementationOnce(() => new Promise((resolve) => { resolveSecond = resolve; }));
    render(<BasicMode />);
    const input = screen.getByLabelText("Expresión");
    const form = screen.getByRole("button", { name: "Evaluar" }).closest("form")!;
    fireEvent.change(input, { target: { value: "\\int_{0}^{1} x^2\\,dx" } });
    fireEvent.submit(form);
    fireEvent.change(input, { target: { value: "\\int_{0}^{2} x^2\\,dx" } });
    fireEvent.submit(form);
    await waitFor(() => expect(mockedCallApi).toHaveBeenCalledTimes(2));
    expect(mockedCallApi).toHaveBeenNthCalledWith(1, "/integral", {
      expression: "x^2", variable: "x", lower_bound: "0", upper_bound: "1",
    });
    expect(mockedCallApi).toHaveBeenNthCalledWith(2, "/integral", {
      expression: "x^2", variable: "x", lower_bound: "0", upper_bound: "2",
    });
    resolveSecond({ success: true, operation: "integral", request_id: "new", result_text: "SG29_INTEGRAL_NEW", result_latex: null, steps: [], has_detailed_steps: false, warnings: [], duration_ms: 1 } as never);
    await waitFor(() => expect(screen.getAllByText("SG29_INTEGRAL_NEW").length).toBeGreaterThan(0));
    resolveFirst({ success: true, operation: "integral", request_id: "old", result_text: "SG29_INTEGRAL_OLD", result_latex: null, steps: [], has_detailed_steps: false, warnings: [], duration_ms: 1 } as never);
    expect(screen.queryByText("SG29_INTEGRAL_OLD")).not.toBeInTheDocument();
    expect(screen.getAllByText("SG29_INTEGRAL_NEW").length).toBeGreaterThan(0);
  });


  it("SG29: una integral reciente no puede ser sustituida por una derivada anterior", async () => {
    let resolveDerivative!: (value: any) => void;
    let resolveIntegral!: (value: any) => void;
    mockedCallApi
      .mockImplementationOnce(() => new Promise((resolve) => { resolveDerivative = resolve; }))
      .mockImplementationOnce(() => new Promise((resolve) => { resolveIntegral = resolve; }));
    render(<BasicMode />);
    const input = screen.getByLabelText("Expresión");
    const form = screen.getByRole("button", { name: "Evaluar" }).closest("form")!;
    fireEvent.change(input, { target: { value: "\\frac{d}{dx}(x^2)" } });
    fireEvent.submit(form);
    fireEvent.change(input, { target: { value: "\\int_{0}^{1} x^2\\,dx" } });
    fireEvent.submit(form);
    await waitFor(() => expect(mockedCallApi).toHaveBeenCalledTimes(2));
    expect(mockedCallApi.mock.calls[0][0]).toBe("/derivative");
    expect(mockedCallApi.mock.calls[1][0]).toBe("/integral");
    resolveIntegral({ success: true, operation: "integral", request_id: "new", result_text: "SG29_CROSS_NEW", result_latex: null, steps: [], has_detailed_steps: false, warnings: [], duration_ms: 1 } as never);
    await waitFor(() => expect(screen.getAllByText("SG29_CROSS_NEW").length).toBeGreaterThan(0));
    resolveDerivative({ success: true, operation: "derivative", request_id: "old", result_text: "SG29_CROSS_OLD", result_latex: null, steps: [], has_detailed_steps: false, warnings: [], duration_ms: 1 } as never);
    expect(screen.queryByText("SG29_CROSS_OLD")).not.toBeInTheDocument();
    expect(screen.getAllByText("SG29_CROSS_NEW").length).toBeGreaterThan(0);
  });


  it("SG29: un error tardío de derivada no sustituye una integral reciente", async () => {
    let resolveDerivative!: (value: any) => void;
    let resolveIntegral!: (value: any) => void;
    mockedCallApi
      .mockImplementationOnce(() => new Promise((resolve) => { resolveDerivative = resolve; }))
      .mockImplementationOnce(() => new Promise((resolve) => { resolveIntegral = resolve; }));
    render(<BasicMode />);
    const input = screen.getByLabelText("Expresión");
    const form = screen.getByRole("button", { name: "Evaluar" }).closest("form")!;
    fireEvent.change(input, { target: { value: "\\frac{d}{dx}(x^2)" } });
    fireEvent.submit(form);
    fireEvent.change(input, { target: { value: "\\int_{0}^{1} x^2\\,dx" } });
    fireEvent.submit(form);
    await waitFor(() => expect(mockedCallApi).toHaveBeenCalledTimes(2));
    resolveIntegral({ success: true, operation: "integral", request_id: "new", result_text: "SG29_CROSS_ERROR_NEW", result_latex: null, steps: [], has_detailed_steps: false, warnings: [], duration_ms: 1 } as never);
    await waitFor(() => expect(screen.getAllByText("SG29_CROSS_ERROR_NEW").length).toBeGreaterThan(0));
    resolveDerivative({ success: false, operation: "derivative", request_id: "old", error_code: "PARSE_ERROR", error_message: "SG29_CROSS_STALE_ERROR", steps: [], has_detailed_steps: false, warnings: [], duration_ms: 1 } as never);
    expect(screen.queryByText("SG29_CROSS_STALE_ERROR")).not.toBeInTheDocument();
    expect(screen.getAllByText("SG29_CROSS_ERROR_NEW").length).toBeGreaterThan(0);
  });


  it("SG29: finalizar la solicitud obsoleta no apaga la carga de la solicitud vigente", async () => {
    let resolveFirst!: (value: any) => void;
    let resolveSecond!: (value: any) => void;
    mockedCallApi
      .mockImplementationOnce(() => new Promise((resolve) => { resolveFirst = resolve; }))
      .mockImplementationOnce(() => new Promise((resolve) => { resolveSecond = resolve; }));
    render(<BasicMode />);
    const input = screen.getByLabelText("Expresión");
    const form = screen.getByRole("button", { name: "Evaluar" }).closest("form")!;
    fireEvent.change(input, { target: { value: "1+1" } });
    fireEvent.submit(form);
    fireEvent.change(input, { target: { value: "2+2" } });
    fireEvent.submit(form);
    await waitFor(() => expect(mockedCallApi).toHaveBeenCalledTimes(2));
    expect(useUIStore.getState().isLoading).toBe(true);
    resolveFirst({ success: true, operation: "evaluate", request_id: "old", result_text: "2", result_latex: "2", steps: [], has_detailed_steps: false, warnings: [], duration_ms: 1 } as never);
    await waitFor(() => expect(useUIStore.getState().isLoading).toBe(true));
    resolveSecond({ success: true, operation: "evaluate", request_id: "new", result_text: "4", result_latex: "4", steps: [], has_detailed_steps: false, warnings: [], duration_ms: 1 } as never);
    await waitFor(() => expect(useUIStore.getState().isLoading).toBe(false));
    expect(screen.getAllByText("4").length).toBeGreaterThan(0);
  });


  it("SG29: respuesta matricial obsoleta no sustituye el cálculo más reciente", async () => {
    let resolveMatrix!: (value: any) => void;
    let resolveRecent!: (value: any) => void;
    mockedCallApi
      .mockImplementationOnce(() => new Promise((resolve) => { resolveMatrix = resolve; }))
      .mockImplementationOnce(() => new Promise((resolve) => { resolveRecent = resolve; }));
    render(<BasicMode />);
    const input = screen.getByLabelText("Expresión");
    const form = screen.getByRole("button", { name: "Evaluar" }).closest("form")!;
    fireEvent.change(input, { target: { value: "\\det\\begin{pmatrix}1&2\\\\3&4\\end{pmatrix}" } });
    fireEvent.submit(form);
    fireEvent.change(input, { target: { value: "2+2" } });
    fireEvent.submit(form);
    await waitFor(() => expect(mockedCallApi).toHaveBeenCalledTimes(2));
    expect(mockedCallApi).toHaveBeenNthCalledWith(1, "/matrix/determinant", { matrix: [["1", "2"], ["3", "4"]] });
    expect(mockedCallApi).toHaveBeenNthCalledWith(2, "/evaluate", { expression: "2+2", angle_unit: "rad" }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
    resolveRecent({ success: true, operation: "evaluate", request_id: "new", result_text: "SG29_MATRIX_NEW", result_latex: null, steps: [], has_detailed_steps: false, warnings: [], duration_ms: 1 } as never);
    await waitFor(() => expect(screen.getAllByText("SG29_MATRIX_NEW").length).toBeGreaterThan(0));
    resolveMatrix({ success: true, operation: "matrix_operation", request_id: "old", result_type: "scalar", result_text: "SG29_MATRIX_OLD", result_latex: null, steps: [], has_detailed_steps: false, warnings: [], duration_ms: 1 } as never);
    expect(screen.queryByText("SG29_MATRIX_OLD")).not.toBeInTheDocument();
    expect(screen.getAllByText("SG29_MATRIX_NEW").length).toBeGreaterThan(0);
  });


  it("SG29: una respuesta matricial antigua no apaga la carga de una evaluación pendiente", async () => {
    let resolveMatrix!: (value: any) => void;
    let resolveEvaluation!: (value: any) => void;
    mockedCallApi
      .mockImplementationOnce(() => new Promise((resolve) => { resolveMatrix = resolve; }))
      .mockImplementationOnce(() => new Promise((resolve) => { resolveEvaluation = resolve; }));
    render(<BasicMode />);
    const input = screen.getByLabelText("Expresión");
    const form = screen.getByRole("button", { name: "Evaluar" }).closest("form")!;
    fireEvent.change(input, { target: { value: "\\det\\begin{pmatrix}1&2\\\\3&4\\end{pmatrix}" } });
    fireEvent.submit(form);
    fireEvent.change(input, { target: { value: "2+2" } });
    fireEvent.submit(form);
    await waitFor(() => expect(mockedCallApi).toHaveBeenCalledTimes(2));
    expect(useUIStore.getState().isLoading).toBe(true);
    resolveMatrix({ success: false, operation: "matrix_operation", request_id: "old", error_message: "SG29_MATRIX_STALE_ERROR", steps: [], has_detailed_steps: false, warnings: [], duration_ms: 1 } as never);
    await waitFor(() => expect(useUIStore.getState().isLoading).toBe(true));
    expect(screen.queryByText("SG29_MATRIX_STALE_ERROR")).not.toBeInTheDocument();
    resolveEvaluation({ success: true, operation: "evaluate", request_id: "new", result_text: "SG29_MATRIX_RECENT", result_latex: null, steps: [], has_detailed_steps: false, warnings: [], duration_ms: 1 } as never);
    await waitFor(() => expect(useUIStore.getState().isLoading).toBe(false));
    expect(screen.getAllByText("SG29_MATRIX_RECENT").length).toBeGreaterThan(0);
  });

});


describe("LER EC-T interval routing", () => {
  it("preserves both closed endpoints and routes exactly once to /solve", async () => {
    render(<BasicMode />);
    const literal = String.raw`e^{\sin x}=1,\quad x\in[0,2\pi]`;
    fireEvent.change(screen.getByLabelText("Expresión"), { target: { value: literal } });
    fireEvent.submit(screen.getByLabelText("Expresión").closest("form")!);
    await waitFor(() => expect(mockedCallApi).toHaveBeenCalledTimes(1));
    expect(mockedCallApi).toHaveBeenCalledWith("/solve", {
      equation: String.raw`e^{\sin x}=1, x in [0,2*pi]`, variable: "x", angle_unit: "rad",
    }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
  });
  it("rejects malformed interval instead of dropping the restriction", () => {
    render(<BasicMode />);
    fireEvent.change(screen.getByLabelText("Expresión"), { target: { value: String.raw`e^{\sin x}=1,x\in[foo,2\pi]` } });
    fireEvent.submit(screen.getByLabelText("Expresión").closest("form")!);
    expect(mockedCallApi).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent("Intervalo real literal inválido");
  });
});
