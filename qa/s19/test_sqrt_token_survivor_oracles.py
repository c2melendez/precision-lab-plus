"""Literal token oracles for S19, separate from algebraic simplification.

Append to the native selected test_parsing.py in a disposable diagnostic checkout.
No production changes, no expected results derived from the implementation.
"""
import pytest
from app.services import parsing


@pytest.mark.parametrize("source,expected", [
    ("", ""),
    ("2+3", "2+3"),
    ("√0", "sqrt(0)"),
    ("√123", "sqrt(123)"),
    ("√2.5+1", "sqrt(2.5)+1"),
    ("√0.125", "sqrt(0.125)"),
    ("√1.02", "sqrt(1.02)"),
    ("√x2", "sqrt(x2)"),
    ("√alpha", "sqrt(alpha)"),
    ("√a_b", "sqrt(a_b)"),
    ("√(1+(2))", "sqrt(1+(2))"),
    ("√((x+1)*2)+3", "sqrt((x+1)*2)+3"),
    ("√(4)+√9", "sqrt(4)+sqrt(9)"),
    ("2*√x+√3.5", "2*sqrt(x)+sqrt(3.5)"),
    ("a+√(x+1)*b", "a+sqrt(x+1)*b"),
], ids=[
    "empty", "ordinary", "zero", "multidigit", "decimal-suffix", "fractional",
    "decimal-zero", "alphanumeric", "multiletter", "underscore-inside",
    "nested", "nested-suffix", "two-radicals", "mixed", "prefix-suffix",
])
def test_s19_sqrt_literal_token_oracles(source, expected):
    assert parsing._expand_sqrt_tokens(source) == expected


@pytest.mark.parametrize("source", ["√", "√(", "√(1+(2)", "√+", "√-", "√.", "√)", "√*"],
                         ids=["bare", "unclosed", "nested-unclosed", "plus", "minus", "dot", "close", "times"])
def test_s19_sqrt_literal_invalid_token_oracles(source):
    with pytest.raises(parsing.ParseSecurityError):
        parsing._expand_sqrt_tokens(source)
