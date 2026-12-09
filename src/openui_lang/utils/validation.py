"""Validation rules for input components. Port of lang-core src/utils/validation.ts."""

from __future__ import annotations

import math
import sys
from collections.abc import Callable
from typing import Any

from .._js import UNDEFINED, is_nullish, js_regex_test, js_trim, parse_float, string_to_number, url_valid

ValidatorFn = Callable[..., "str | None"]

_NUMERIC_RULES = frozenset(["min", "max", "minLength", "maxLength"])


def parse_rule(rule: str) -> dict[str, Any]:
    """'min:8' -> {type: 'min', arg: 8}; 'pattern:^[a-z]' -> {type: 'pattern', arg: '^[a-z]'}."""
    colon = rule.find(":")
    if colon == -1:
        return {"type": rule}
    rule_type = rule[:colon]
    raw_arg = rule[colon + 1 :]
    if rule_type in _NUMERIC_RULES:
        n = string_to_number(raw_arg)
        if not math.isnan(n):
            return {"type": rule_type, "arg": n}
    return {"type": rule_type, "arg": raw_arg}


def parse_rules(rules: Any) -> list[dict[str, Any]]:
    if not isinstance(rules, list):
        return []
    return [parse_rule(r) for r in rules if isinstance(r, str)]


def _is_empty(value: Any) -> bool:
    if is_nullish(value) or value == "":
        return True
    if isinstance(value, list) and not value:
        return True
    if isinstance(value, dict):
        # Form state stores {value, componentType}: extract the actual value.
        if "value" in value:
            return _is_empty(value["value"])
        if not value:
            return True
    return False


def _required(value: Any, arg: Any = None) -> str | None:
    if _is_empty(value):
        return "This field is required"
    if isinstance(value, dict):
        vals = list(value.values())
        if vals and all(isinstance(v, bool) for v in vals) and not any(vals):
            return "At least one option is required"
    return None


def _email(value: Any, arg: Any = None) -> str | None:
    if _is_empty(value):
        return None
    if not isinstance(value, str):
        return "Please enter a valid email"
    ok = js_regex_test(r"^[^\s@]+@[^\s@]+\.[^\s@]+$", value)
    return None if ok else "Please enter a valid email"


def _url(value: Any, arg: Any = None) -> str | None:
    if _is_empty(value):
        return None
    if not isinstance(value, str):
        return "Please enter a valid URL"
    return None if url_valid(value) else "Please enter a valid URL"


def _numeric(value: Any, arg: Any = None) -> str | None:
    if _is_empty(value):
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool) and not math.isnan(value):
        return None
    if isinstance(value, str) and js_trim(value) != "" and not math.isnan(parse_float(value)):
        return None
    return "Must be a number"


def _min(value: Any, arg: Any = None) -> str | None:
    if _is_empty(value):
        return None
    n = (
        float(value)
        if isinstance(value, (int, float)) and not isinstance(value, bool)
        else parse_float(str(value))
    )
    if math.isnan(n):
        return None
    minimum = string_to_number(str(arg))
    return None if n >= minimum else f"Must be at least {_num_str(minimum)}"


def _max(value: Any, arg: Any = None) -> str | None:
    if _is_empty(value):
        return None
    n = (
        float(value)
        if isinstance(value, (int, float)) and not isinstance(value, bool)
        else parse_float(str(value))
    )
    if math.isnan(n):
        return None
    maximum = string_to_number(str(arg))
    return None if n <= maximum else f"Must be no more than {_num_str(maximum)}"


def _num_str(n: float) -> str:
    from .._js import number_to_string

    return number_to_string(n)


def _min_length(value: Any, arg: Any = None) -> str | None:
    if _is_empty(value) or not isinstance(value, str):
        return None
    minimum = string_to_number(str(arg))
    return None if len(value) >= minimum else f"Must be at least {_num_str(minimum)} characters"


def _max_length(value: Any, arg: Any = None) -> str | None:
    if _is_empty(value) or not isinstance(value, str):
        return None
    maximum = string_to_number(str(arg))
    return None if len(value) <= maximum else f"Must be no more than {_num_str(maximum)} characters"


def _pattern(value: Any, arg: Any = None) -> str | None:
    if _is_empty(value):
        return None
    if not isinstance(value, str) or not isinstance(arg, str):
        return None
    ok = js_regex_test(arg, value)
    if ok is None:
        return None  # JS would throw on the pattern: the rule passes
    return None if ok else "Invalid format"


built_in_validators: dict[str, ValidatorFn] = {
    "required": _required,
    "email": _email,
    "url": _url,
    "numeric": _numeric,
    "min": _min,
    "max": _max,
    "minLength": _min_length,
    "maxLength": _max_length,
    "pattern": _pattern,
}


def validate(
    value: Any,
    rules: list[dict[str, Any]],
    custom_validators: dict[str, ValidatorFn] | None = None,
) -> str | None:
    """Run all rules against a value, stopping on the first error. Custom validators first."""
    for rule in rules:
        validator = (custom_validators or {}).get(rule["type"]) or built_in_validators.get(rule["type"])
        if validator is None:
            print(f'[openui] Unknown validation rule type: "{rule["type"]}"', file=sys.stderr)
            continue
        error = validator(value, rule.get("arg", UNDEFINED))
        if error:
            return error
    return None


def parse_structured_rules(rules: Any) -> list[dict[str, Any]]:
    """{required: true, minLength: 5} -> [{type: 'required'}, {type: 'minLength', arg: 5}]."""
    if not isinstance(rules, dict):
        return []
    result: list[dict[str, Any]] = []
    for key, val in rules.items():
        if val is False or is_nullish(val):
            continue
        if val is True:
            result.append({"type": key})
        else:
            result.append({"type": key, "arg": val})
    return result
