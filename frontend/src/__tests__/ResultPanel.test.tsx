import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { MathResponse } from "../api/client";
import { ResultPanel } from "../components/ResultPanel";
import { withDegreePresentation } from "../components/degreePresentation";

const baseResult: MathResponse = {
  success: true,
  operation: "evaluate",
  request_id: "id",
  result_type: "scalar",
  result_text: "3.14159",
  result_latex: null,
  result_approx: 3.14159,
  steps: [],
  has_detailed_steps: false,
  warnings: [],
  duration_ms: 2.1,
};

describe("ResultPanel", () => {
  it("muestra 'Calculando…' mientras isLoading es true", () => {
    render(<ResultPanel result={null} isLoading />);
    expect(screen.getByRole("status")).toHaveTextContent("Calculando");
  });

  it("muestra el mensaje inicial cuando no hay resultado ni carga", () => {
    render(<ResultPanel result={null} isLoading={false} />);
    expect(screen.getByText(/Introduce una expresión/)).toBeInTheDocument();
  });

  it("has_detailed_steps: false y result_latex: null — caso explícito del Módulo 11B", () => {
    render(<ResultPanel result={baseResult} isLoading={false} />);

    // Se muestra "procedimiento resumido", no un error ni un vacío.
    expect(screen.getByText(/Procedimiento resumido/)).toBeInTheDocument();
    // Sin result_latex, cae a texto plano (result_text/result_approx).
    expect(screen.getByText("3.14159")).toBeInTheDocument();
    // "Copiar como LaTeX" debe estar deshabilitado porque result_latex es null.
    expect(screen.getByRole("button", { name: "Copiar como LaTeX" })).toBeDisabled();
    // "Copiar resultado" sigue habilitado (hay result_text/result_approx).
    expect(screen.getByRole("button", { name: "Copiar resultado" })).toBeEnabled();
    // Sin pasos detallados, StepList no debe renderizar nada.
    expect(screen.queryByLabelText("Procedimiento paso a paso")).not.toBeInTheDocument();
  });



  it("muestra restricciones de dominio preservadas desde la expresión original", () => {
    render(
      <ResultPanel
        result={{
          ...baseResult,
          operation: "simplify",
          result_text: "x + 1",
          result_latex: "x + 1",
          domain_conditions: [
            {
              text: "Ne(x, 1)",
              latex: "x \\neq 1",
              variable: "x",
              kind: "denominator",
            },
          ],
        }}
        isLoading={false}
      />,
    );

    expect(screen.getByText("Restricciones del dominio")).toBeInTheDocument();
    const text = screen.getByText("Restricciones del dominio").parentElement?.textContent ?? "";
    expect(text.replace(/\s+/g, "")).toContain("x");
    expect(text).toContain("1");
  });

  it("muestra los warnings cuando existen", () => {
    render(
      <ResultPanel
        result={{ ...baseResult, warnings: ["Variable inferida automáticamente: 'x'."] }}
        isLoading={false}
      />,
    );
    expect(screen.getByText(/Variable inferida automáticamente/)).toBeInTheDocument();
  });

  it("muestra error_code y error_message cuando success es false", () => {
    render(
      <ResultPanel
        result={{
          success: false,
          operation: "evaluate",
          request_id: "id",
          steps: [],
          has_detailed_steps: false,
          warnings: [],
          error_code: "PARSE_ERROR",
          error_message: "No se pudo interpretar la expresión.",
          duration_ms: 1,
        }}
        isLoading={false}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("PARSE_ERROR");
    expect(screen.getByRole("alert")).toHaveTextContent("No se pudo interpretar la expresión.");
  });

  it("renderiza los steps con StepList cuando has_detailed_steps es true", () => {
    render(
      <ResultPanel
        result={{
          ...baseResult,
          has_detailed_steps: true,
          result_latex: "2x",
          steps: [
            {
              index: 0,
              title: "Regla de la potencia",
              description: "d/dx[x^2] = 2x",
              rule: "PowerRule",
              latex_before: "x^2",
              latex_after: "2x",
            },
          ],
        }}
        isLoading={false}
      />,
    );
    // Contrato S26: los pasos detallados existen, pero permanecen
    // colapsados hasta que el usuario los solicite.
    expect(screen.queryByLabelText("Procedimiento paso a paso")).not.toBeInTheDocument();
    const toggle = screen.getByRole("button", { name: "Mostrar pasos detallados" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");

    fireEvent.click(toggle);
    expect(screen.getByLabelText("Procedimiento paso a paso")).toBeInTheDocument();
    expect(screen.getByText("Regla de la potencia")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ocultar pasos detallados" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(screen.getByRole("button", { name: "Copiar como LaTeX" })).toBeEnabled();
  });

  it("renderiza una matriz (result_type: matrix, result_data: string[][])", () => {
    render(
      <ResultPanel
        result={{
          ...baseResult,
          operation: "matrix_transpose",
          result_type: "matrix",
          result_text: null,
          result_latex: null,
          result_approx: null,
          result_data: [
            ["1", "4"],
            ["2", "5"],
          ],
        }}
        isLoading={false}
      />,
    );
    expect(screen.getByText("1")).toBeInTheDocument();
    expect(screen.getByText("4")).toBeInTheDocument();
    expect(screen.getByText("2")).toBeInTheDocument();
    expect(screen.getByText("5")).toBeInTheDocument();
  });

  it("renderiza una lista de soluciones (result_type: equation_solutions)", () => {
    render(
      <ResultPanel
        result={{
          ...baseResult,
          operation: "solve_system",
          result_type: "equation_solutions",
          result_text: null,
          result_latex: null,
          result_approx: null,
          result_data: [
            { text: "x=3, y=2", latex: "x = 3,\\ y = 2", is_complex: false },
          ],
        }}
        isLoading={false}
      />,
    );
    // KaTeX descompone el LaTeX en múltiples <span>, así que se compara el
    // texto renderizado sin espacios en vez de buscar la cadena literal.
    const item = screen.getByRole("listitem");
    expect(item.textContent?.replace(/\s+/g, "")).toContain("x=3,y=2");
  });

  it("sistema sin solución muestra el mensaje correspondiente, no un vacío", () => {
    render(
      <ResultPanel
        result={{
          ...baseResult,
          operation: "solve_system",
          result_type: "equation_solutions",
          result_text: null,
          result_latex: null,
          result_approx: null,
          result_data: [],
          warnings: ["El sistema no tiene solución (inconsistente)."],
        }}
        isLoading={false}
      />,
    );
    expect(screen.getByText("El sistema no tiene solución.")).toBeInTheDocument();
  });

  it("muestra la fracción exacta y el decimal juntos, sin que uno oculte al otro", () => {
    render(
      <ResultPanel
        result={{ ...baseResult, result_text: "63/4", result_approx: 15.75 }}
        isLoading={false}
      />,
    );
    expect(screen.getByText("63/4")).toBeInTheDocument();
    expect(screen.getByText("≈ 15.75")).toBeInTheDocument();
  });

  // Fase 2.5 (pedido explícito del usuario): selector de formato
  // dec/frac/scn/exacto, antes inexistente en este proyecto (Lite ya lo
  // tenía). "frac" nunca fabrica una fracción a partir de un decimal —
  // solo la muestra cuando SymPy ya la dio exacta.
  describe("Fase 2.5 — selector de formato dec/frac/scn/exacto", () => {
    const fractionResult: MathResponse = {
      ...baseResult,
      result_latex: "\\frac{8}{9}",
      result_text: "8/9",
      result_approx: 0.8888888888888888,
    };

    it("formato 'dec' muestra la aproximación decimal", () => {
      render(<ResultPanel result={fractionResult} isLoading={false} />);
      fireEvent.click(screen.getByRole("button", { name: "dec" }));
      expect(screen.getByText(/0\.888/)).toBeInTheDocument();
    });

    it("formato 'scn' muestra notación científica", () => {
      render(<ResultPanel result={fractionResult} isLoading={false} />);
      fireEvent.click(screen.getByRole("button", { name: "scn" }));
      expect(document.querySelector(".katex")?.textContent).toContain("8.888888889");
    });

    it("SY-N-31: seleccionar scn muestra la notación científica real y conserva el resultado exacto", () => {
      const exact = String.raw`\frac{1}{3000000}`;
      const { container } = render(
        <ResultPanel
          result={{ ...baseResult, result_text: "1/3000000", result_latex: exact, result_approx: 1 / 3000000 }}
          isLoading={false}
        />,
      );
      const findFormat = (name: string) => Array.from(container.querySelectorAll("button")).find(button => button.textContent?.trim() === name);
      const scientificButton = findFormat("scn");
      expect(scientificButton).toBeDefined();
      fireEvent.click(scientificButton!);
      expect(scientificButton).toHaveAttribute("aria-pressed", "true");
      const rendered = container.querySelector(".katex");
      expect(rendered).not.toBeNull();
      expect(rendered?.textContent).toContain("3.333333333");
      expect(rendered?.textContent).toContain("10");
      fireEvent.click(findFormat("exacto")!);
      expect(findFormat("exacto")).toHaveAttribute("aria-pressed", "true");
      expect(container.querySelector(".katex")?.textContent).toContain("3000000");
      expect(Array.from(container.querySelectorAll("button")).find(button => button.textContent?.trim() === "Copiar resultado")).toBeEnabled();
    });

    it("formato 'frac' muestra la fracción cuando result_latex ya es \\frac{}{}", () => {
      const { container } = render(<ResultPanel result={fractionResult} isLoading={false} />);
      fireEvent.click(screen.getByRole("button", { name: "frac" }));
      // KaTeX descompone el LaTeX en spans (y duplica texto en su capa de
      // accesibilidad) — se compara el texto renderizado del contenedor
      // en vez de buscar nodos de texto exactos.
      const text = container.textContent?.replace(/\s+/g, "") ?? "";
      expect(text).toContain("8");
      expect(text).toContain("9");
    });

    it("formato 'frac' NO fabrica una fracción cuando el resultado no es exacto (ej. sqrt(7))", () => {
      render(
        <ResultPanel
          result={{ ...baseResult, result_latex: "\\sqrt{7}", result_text: "sqrt(7)", result_approx: 2.6457513 }}
          isLoading={false}
        />,
      );
      fireEvent.click(screen.getByRole("button", { name: "frac" }));
      expect(screen.getByText(/no es una fracción exacta/)).toBeInTheDocument();
    });

    it("volver a 'exacto' muestra de nuevo el resultado original con el aproximado debajo", () => {
      render(<ResultPanel result={fractionResult} isLoading={false} />);
      fireEvent.click(screen.getByRole("button", { name: "dec" }));
      fireEvent.click(screen.getByRole("button", { name: "exacto" }));
      expect(screen.getByText(/≈ 0\.888/)).toBeInTheDocument();
    });
  });

  // Modo fracción propia/impropia (pedido explícito del usuario) — el
  // toggle solo debe aparecer cuando la fracción es realmente impropia
  // (|numerador| >= denominador); 8/9 (arriba) es propia y no lo
  // dispara, por eso estos tests usan una fracción impropia aparte.
  describe("modo fracción propia/impropia", () => {
    const improperFractionResult: MathResponse = {
      ...baseResult,
      result_latex: "\\frac{57}{2}",
      result_text: "57/2",
      result_approx: 28.5,
    };

    it("no muestra el toggle para una fracción propia (8/9)", () => {
      const fractionResult: MathResponse = {
        ...baseResult,
        result_latex: "\\frac{8}{9}",
        result_text: "8/9",
        result_approx: 0.888,
      };
      render(<ResultPanel result={fractionResult} isLoading={false} />);
      fireEvent.click(screen.getByRole("button", { name: "frac" }));
      expect(screen.queryByText(/ver como/)).not.toBeInTheDocument();
    });

    it("una fracción impropia (57/2) se muestra mixta por defecto (28 y 1/2)", () => {
      const { container } = render(<ResultPanel result={improperFractionResult} isLoading={false} />);
      fireEvent.click(screen.getByRole("button", { name: "frac" }));
      const text = container.textContent?.replace(/\s+/g, "") ?? "";
      expect(text).toContain("28");
      expect(text).toContain("1");
      expect(text).toContain("2");
      expect(screen.getByText("ver como impropia")).toBeInTheDocument();
    });

    it("el toggle cambia a la forma impropia (57/2) y de vuelta a mixta", () => {
      const { container } = render(<ResultPanel result={improperFractionResult} isLoading={false} />);
      fireEvent.click(screen.getByRole("button", { name: "frac" }));

      fireEvent.click(screen.getByText("ver como impropia"));
      expect(screen.getByText("ver como mixta")).toBeInTheDocument();
      let text = container.textContent?.replace(/\s+/g, "") ?? "";
      expect(text).toContain("57");
      expect(text).toContain("2");

      fireEvent.click(screen.getByText("ver como mixta"));
      expect(screen.getByText("ver como impropia")).toBeInTheDocument();
      text = container.textContent?.replace(/\s+/g, "") ?? "";
      expect(text).toContain("28");
    });

    it("una fracción negativa impropia (-57/2) da forma mixta con signo (-28 y 1/2)", () => {
      const { container } = render(
        <ResultPanel
          result={{ ...baseResult, result_latex: "- \\frac{57}{2}", result_text: "-57/2", result_approx: -28.5 }}
          isLoading={false}
        />,
      );
      fireEvent.click(screen.getByRole("button", { name: "frac" }));
      const text = container.textContent?.replace(/\s+/g, "") ?? "";
      expect(text).toContain("-28");
    });
  });
});


describe("TR324 GR-05..07 display degrees without changing the native result",()=>{
  it.each([["asin(1/2)",Math.PI/6,30],["atan(1)",Math.PI/4,45],["acot(-1)",3*Math.PI/4,135]] as const)(
    "%s displays the principal angle", (expression,radians,expected)=>{
      const native={...baseResult,result_approx:radians,result_text:String(radians)};
      const presented=withDegreePresentation(native,expression,true);
      expect(presented.result_approx).toBe(radians);
      expect(presented.result_text).toBe(native.result_text);
      render(<ResultPanel result={presented} isLoading={false}/>);
      expect(screen.getByLabelText("Ángulo en grados")).toHaveTextContent(expected+"°");
      expect(withDegreePresentation(native,expression,false).degreeDisplay).toBeUndefined();
    });
  it.each(["sinh(1)","sin(30)","asin(1/2)+1","pi/2-atan(-1)"])("does not label %s as an angle",expression=>{
    expect(withDegreePresentation(baseResult,expression,true).degreeDisplay).toBeUndefined();
  });
});
