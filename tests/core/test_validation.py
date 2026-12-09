"""Port of lang-core src/utils/__tests__/validation.test.ts."""

from __future__ import annotations

from openui_lang._js import UNDEFINED
from openui_lang.utils.validation import built_in_validators, parse_rules, parse_structured_rules, validate


def test_has_all_expected_validators():
    expected = ["required", "email", "url", "numeric", "min", "max", "minLength", "maxLength", "pattern"]
    for name in expected:
        assert name in built_in_validators
        assert callable(built_in_validators[name])


def test_parses_simple_rule_strings():
    assert parse_rules(["required", "email"]) == [{"type": "required"}, {"type": "email"}]


def test_parses_rules_with_numeric_arguments():
    assert parse_rules(["min:8", "maxLength:100"]) == [
        {"type": "min", "arg": 8},
        {"type": "maxLength", "arg": 100},
    ]


def test_parses_rules_with_string_arguments():
    assert parse_rules(["pattern:^[a-z]+"]) == [{"type": "pattern", "arg": "^[a-z]+"}]


def test_returns_empty_array_for_non_array_input():
    assert parse_rules(None) == []
    assert parse_rules(UNDEFINED) == []
    assert parse_rules("required") == []


def test_filters_out_non_string_entries():
    assert parse_rules(["required", 42, None, "email"]) == [{"type": "required"}, {"type": "email"}]


def test_required_on_empty_value():
    assert validate("", [{"type": "required"}]) == "This field is required"


def test_valid_value_passes_required():
    assert validate("hello", [{"type": "required"}]) is None


def test_validates_email_format():
    rules = [{"type": "email"}]
    assert validate("bad-email", rules) == "Please enter a valid email"
    assert validate("test@email.com", rules) is None


def test_validates_min_max_with_numeric_arguments():
    assert validate(3, [{"type": "min", "arg": 5}]) == "Must be at least 5"
    assert validate(10, [{"type": "min", "arg": 5}]) is None
    assert validate(20, [{"type": "max", "arg": 10}]) == "Must be no more than 10"
    assert validate(5, [{"type": "max", "arg": 10}]) is None


def test_stops_on_first_error_with_multiple_rules():
    assert validate("", [{"type": "required"}, {"type": "email"}]) == "This field is required"


def test_returns_none_when_no_rules_match():
    assert validate("anything", [{"type": "nonExistentRule"}]) is None


def test_parses_object_of_rules():
    result = parse_structured_rules({"required": True, "minLength": 5})
    assert {"type": "required"} in result
    assert {"type": "minLength", "arg": 5} in result


def test_skips_false_undefined_null_values():
    result = parse_structured_rules({"required": True, "email": False, "max": UNDEFINED, "min": None})
    assert result == [{"type": "required"}]


def test_returns_empty_array_for_non_object_input():
    assert parse_structured_rules(None) == []
    assert parse_structured_rules(UNDEFINED) == []
    assert parse_structured_rules([]) == []
    assert parse_structured_rules("string") == []
