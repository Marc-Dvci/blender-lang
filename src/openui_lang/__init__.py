"""OpenUI Lang: a faithful Python port of @openuidev/lang-core (cloud parts excluded).

The public API mirrors lang-core's index.ts in snake_case, plus the renderer runtime and headless
driver a native host (e.g. Blender) uses, and the JSON Schema builders that stand in for Zod.
"""

from __future__ import annotations

from .functions import DefinedAction, DefinedFunction, define_action, define_function
from .library import DefinedComponent, Library, LibraryDefinition, create_library, define_component
from .message import build_message, parse_message
from .parser.ast import walk_ast
from .parser.builtins import ACTION_STEPS, action, steps
from .parser.data_sources import data_sources
from .parser.enrich_errors import enrich_errors
from .parser.expressions import parse_expression
from .parser.lexer import tokenize
from .parser.merge import merge_statements
from .parser.parser import compile_schema, create_parser, create_stream_parser, create_streaming_parser, parse
from .parser.prompt import generate_prompt, generate_system_prompt
from .parser.serialize import json_to_openui
from .parser.statements import auto_close, split
from .parser.types import BuiltinActionType, is_element_node
from .reactive import is_reactive_schema, mark_reactive, reactive
from .runtime.evaluate_tree import evaluate_element_props, evaluate_root
from .runtime.evaluator import evaluate, is_reactive_assign, strip_reactive_assign
from .runtime.field_validator import create_field_validator
from .runtime.mcp import McpToolError, extract_tool_result
from .runtime.query_manager import create_query_manager
from .runtime.renderer.headless import create_headless_renderer
from .runtime.renderer.runtime import create_renderer_runtime
from .runtime.renders_same import renders_same
from .runtime.state_field import resolve_state_field
from .runtime.store import create_store
from .runtime.tool_provider import ToolNotFoundError
from .schema import (
    any_,
    array,
    boolean,
    default_,
    describe,
    enum_,
    literal,
    nullable,
    number,
    object_,
    optional,
    record_,
    ref,
    string,
    to_json_schema,
    union,
)
from .signature import build_signature, schema_signature, tag_schema_id
from .utils.validation import built_in_validators, parse_rules, parse_structured_rules, validate

__all__ = [
    "ACTION_STEPS",
    "BuiltinActionType",
    "DefinedAction",
    "DefinedComponent",
    "DefinedFunction",
    "Library",
    "LibraryDefinition",
    "McpToolError",
    "ToolNotFoundError",
    "action",
    "any_",
    "array",
    "auto_close",
    "boolean",
    "build_message",
    "build_signature",
    "built_in_validators",
    "compile_schema",
    "create_field_validator",
    "create_headless_renderer",
    "create_library",
    "create_parser",
    "create_query_manager",
    "create_renderer_runtime",
    "create_store",
    "create_stream_parser",
    "create_streaming_parser",
    "data_sources",
    "default_",
    "define_action",
    "define_component",
    "define_function",
    "describe",
    "enrich_errors",
    "enum_",
    "evaluate",
    "evaluate_element_props",
    "evaluate_root",
    "extract_tool_result",
    "generate_prompt",
    "generate_system_prompt",
    "is_element_node",
    "is_reactive_assign",
    "is_reactive_schema",
    "json_to_openui",
    "literal",
    "mark_reactive",
    "merge_statements",
    "nullable",
    "number",
    "object_",
    "optional",
    "parse",
    "parse_expression",
    "parse_message",
    "parse_rules",
    "parse_structured_rules",
    "reactive",
    "record_",
    "ref",
    "renders_same",
    "resolve_state_field",
    "schema_signature",
    "split",
    "steps",
    "string",
    "strip_reactive_assign",
    "tag_schema_id",
    "to_json_schema",
    "tokenize",
    "union",
    "validate",
    "walk_ast",
]
