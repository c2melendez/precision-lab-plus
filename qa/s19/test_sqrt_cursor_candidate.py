"""Candidate regression for S19. This diagnostic cannot adjudicate campaign receipts."""

import ast
from pathlib import Path

import pytest
from app.services import parsing

from diagnose_sqrt_cursor import case_rows, function, run_probe

ROOT = Path.cwd()
CLEAN = ROOT / "app/services/parsing.py"
MUTANTS = ROOT / "mutants/app/services/parsing.py"
SOURCE_TESTS = ROOT / "tests/test_parsing.py"
CASES = case_rows(SOURCE_TESTS)
INVALID_TEST = function(SOURCE_TESTS, "test_s19_sqrt_literal_invalid_token_oracles")
INVALID_PARAMS = next(d for d in INVALID_TEST.decorator_list if isinstance(d, ast.Call))
INVALID = dict(zip(
    ast.literal_eval(next(k.value for k in INVALID_PARAMS.keywords if k.arg == "ids")),
    ast.literal_eval(INVALID_PARAMS.args[1]), strict=True,
))


@pytest.fixture(scope="module")
def clean():
    return function(CLEAN, "_expand_sqrt_tokens")


@pytest.fixture(scope="module")
def mutant15():
    return function(MUTANTS, "x__expand_sqrt_tokens__mutmut_15")


def assert_progress(node, path, source, expected):
    result = run_probe(node, str(path), vars(parsing), source)
    if result["stop"] and result["stop"]["reason"] == "cursor_not_advancing":
        previous = result["stop"]["previous"]
        current = result["stop"]["current"]
        raise AssertionError(
            f"Cursor {current['cursor']} failed to advance in the {current['loop']} loop "
            f"({previous['value']} -> {current['value']}); "
            f"output fragments {previous['result_items']} -> {current['result_items']}"
        )
    if not result["completed"]:
        raise RuntimeError("The diagnostic line budget was exhausted before a conclusion")
    assert result["output"] == expected
    return result


@pytest.mark.parametrize("case", list(CASES))
def test_candidate_preserves_valid_oracles(clean, case):
    source, expected = CASES[case]
    assert parsing._expand_sqrt_tokens(source) == expected
    assert_progress(clean, CLEAN, source, expected)


@pytest.mark.parametrize("case", list(INVALID))
def test_candidate_preserves_invalid_oracles(clean, case):
    source = INVALID[case]
    with pytest.raises(parsing.ParseSecurityError) as native:
        parsing._expand_sqrt_tokens(source)
    with pytest.raises(parsing.ParseSecurityError) as bounded:
        assert_progress(clean, CLEAN, source, None)
    assert str(native.value) == str(bounded.value)


@pytest.mark.parametrize("case", ["multiletter", "decimal-zero", "fractional"])
def test_candidate_rejects_nonprogressing_mutant(mutant15, case):
    source, expected = CASES[case]
    with pytest.raises(AssertionError, match=r"Cursor i failed to advance in the outer loop \(0 -> 0\); output fragments 0 -> 1"):
        assert_progress(mutant15, MUTANTS, source, expected)


def test_candidate_accepts_ordinary_mutant_control(mutant15):
    source, expected = CASES["ordinary"]
    assert_progress(mutant15, MUTANTS, source, expected)
