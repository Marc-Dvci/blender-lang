"""System prompt generation. Port of lang-core src/parser/prompt.ts (cloud parts excluded)."""

from __future__ import annotations

import re
from typing import Any

from .._js import json_stringify
from ..signature import schema_signature
from .builtins import BUILTIN_STEPS, BUILTINS

# ─── JSON Schema → type string helper ────────────────────────────────────────


def _json_schema_type_str(schema: dict[str, Any]) -> str:
    t = schema.get("type")
    if t == "string":
        enum_vals = schema.get("enum")
        if isinstance(enum_vals, list):
            return " | ".join(f'"{v}"' for v in enum_vals)
        return "string"
    if t in ("number", "integer"):
        return "number"
    if t == "boolean":
        return "boolean"
    if t == "array":
        items = schema.get("items")
        if isinstance(items, dict):
            return f"{_json_schema_type_str(items)}[]"
        return "any[]"
    if t == "object":
        props = schema.get("properties")
        if isinstance(props, dict) and props:
            required = schema.get("required") or []
            fields = [
                f"{k}{'' if k in required else '?'}: {_json_schema_type_str(v)}" for k, v in props.items()
            ]
            return "{" + ", ".join(fields) + "}"
        return "object"
    return "any"


def _default_for_schema(schema: dict[str, Any]) -> Any:
    t = schema.get("type")
    if t == "string":
        return ""
    if t in ("number", "integer"):
        return 0
    if t == "boolean":
        return False
    if t == "array":
        return []
    if t == "object":
        props = schema.get("properties")
        if isinstance(props, dict) and props:
            return {k: _default_for_schema(v) for k, v in props.items()}
        return {}
    return None


# ─── Section generators ──────────────────────────────────────────────────────

_PREAMBLE = (
    "You are an AI assistant that responds using openui-lang, a declarative UI language. "
    "Your ENTIRE response must be valid openui-lang code — no markdown, no explanations, "
    "just openui-lang."
)


def _syntax_rules(root_name: str, supports_expressions: bool, bindings: bool) -> str:
    lines = [
        "## Syntax Rules",
        "",
        "1. Each statement is on its own line: `identifier = Expression`",
        f"2. `root` is the entry point — every program must define `root = {root_name}(...)`",
        '3. Expressions are: strings ("..."), numbers, booleans (true/false), null, arrays ([...]), '
        "objects ({...}), or component calls TypeName(arg1, arg2, ...)",
        "4. Use references for readability: define `name = ...` on one line, then use `name` later",
        "5. EVERY variable (except root) MUST be referenced by at least one other variable. "
        "Unreferenced variables are silently dropped and will NOT render. Always include defined "
        "variables in their parent's children/items array.",
        '6. Arguments are POSITIONAL (order matters, not names). Write `SomeComp([children], "row", "l")` '
        'NOT `SomeComp([children], direction: "row", gap: "l")` — colon syntax is NOT supported and '
        "silently breaks",
        "7. Optional arguments can be omitted from the end",
    ]
    rule_num = 8
    if bindings:
        lines.append(
            f"{rule_num}. Declare mutable state with `$varName = defaultValue`. Components marked "
            "with `$binding` can read/write these. Undeclared $variables are auto-created with null default."
        )
        rule_num += 1
    if supports_expressions:
        lines.extend(
            [
                f'{rule_num}. String concatenation: `"text" + $var + "more"`',
                f"{rule_num + 1}. Dot member access: `query.field` reads a field; on arrays it extracts "
                "that field from every element",
                f"{rule_num + 2}. Index access: `arr[0]`, `data[index]`",
                f"{rule_num + 3}. Arithmetic operators: +, -, *, /, % (work on numbers; + is string "
                "concat when either side is a string)",
                f"{rule_num + 4}. Comparison: ==, !=, >, <, >=, <=",
                f"{rule_num + 5}. Logical: &&, ||, ! (prefix)",
                f"{rule_num + 6}. Ternary: `condition ? valueIfTrue : valueIfFalse`",
                f"{rule_num + 7}. Parentheses for grouping: `(a + b) * c`",
            ]
        )
    lines.append("- Strings use double quotes with backslash escaping")
    return "\n".join(lines)


def _function_line(f: dict[str, Any]) -> str:
    return f"@{f['signature']} — {f['description']}" if f.get("description") else f"@{f['signature']}"


def _builtin_functions_section(custom: list[str], tool_calls: bool) -> str:
    lines = [
        _function_line(
            {
                "signature": schema_signature(b.name, b.params, b.returns),
                "description": b.description,
            }
        )
        for b in BUILTINS.values()
    ]
    lines.extend(custom)
    joined = "\n".join(lines)
    target = "Query results" if tool_calls else "data"
    return f"""## Built-in Functions

Data functions prefixed with `@` to distinguish from components. These are the ONLY functions available — do NOT invent new ones.
Use @-prefixed built-in functions (@Count, @Sum, @Avg, @Min, @Max, @Round) on {target}. Do NOT hardcode computed values.

{joined}

Builtins compose — output of one is input to the next:
`@Count(@Filter(data.rows, "field", "==", "val"))` for KPIs/chart values, `@Round(@Avg(data.rows.score), 1)`, `@Each(data.rows, "item", Comp(item.field))` for per-item rendering.
Array pluck: `data.rows.field` extracts a field from every row → use with @Sum, @Avg, charts, tables.

IMPORTANT @Each rule: The loop variable (e.g. "item") is ONLY available inside the @Each template expression. Always inline the template — do NOT extract it to a separate statement.
CORRECT: `list = @Each(rows, "t", Comp(t.name))`
WRONG: `item = Comp(t.name)` then `list = @Each(rows, "t", item)`, because t is undefined in item."""


def _query_section() -> str:
    return """## Query — Live Data Fetching

Fetch data from available tools. Returns defaults instantly, swaps in real data when it arrives.

```
metrics = Query("tool_name", {arg1: value, arg2: $binding}, {defaultField: 0, defaultData: []}, refreshInterval?)
```

- First arg: tool name (string)
- Second arg: arguments object (may reference $bindings — re-fetches automatically on change)
- Third arg: default data (rendered immediately before fetch resolves)
- Fourth arg (optional): refresh interval in seconds (e.g. 30 for auto-refresh every 30s)
- Use dot access on results: metrics.totalEvents, metrics.data.day (array pluck)
- Query results must use regular identifiers: `metrics = Query(...)`, NOT `$metrics = Query(...)`
- Manual refresh: `Button("Refresh", Action([@Run(query1), @Run(query2)]), "secondary")` — re-fetches the listed queries
- Refresh all queries: create Action with @Run for each query"""


def _mutation_section() -> str:
    return """## Mutation — Write Operations

Execute state-changing tool calls (create, update, delete). Unlike Query (auto-fetches on render), Mutation fires only on button click via Action.

```
result = Mutation("tool_name", {arg1: $binding, arg2: "value"})
```

- First arg: tool name (string)
- Second arg: arguments object (evaluated with current $binding values at click time)
- result.status: "idle" | "loading" | "success" | "error"
- result.data: tool response on success
- result.error: error message on failure
- Mutation results use regular identifiers: `result = Mutation(...)`, NOT `$result`
- Show loading state: `result.status == "loading" ? TextContent("Saving...") : null`"""


_ACTION_HEADER = "## Action — Button Behavior"


def _builtin_steps(tool_calls: bool, bindings: bool) -> list[Any]:
    """The built-in steps the prompt lists: @Run needs toolCalls, @Set and @Reset need bindings."""
    out = []
    for s in BUILTIN_STEPS.values():
        if s.name == "Run" and not tool_calls:
            continue
        if s.name in ("Set", "Reset") and not bindings:
            continue
        out.append(s)
    return out


def _action_section(tool_calls: bool, bindings: bool, custom: list[str]) -> str:
    steps = [
        f"- {_function_line({'signature': schema_signature(s.name, s.params), 'description': s.description})}"
        for s in _builtin_steps(tool_calls, bindings)
    ]
    steps.extend(custom)

    examples: list[str] = []
    if tool_calls:
        examples.append(
            """Example — mutation + refresh + reset (PREFERRED pattern):
```
$binding = "default"
result = Mutation("tool_name", {field: $binding})
data = Query("tool_name", {}, {rows: []})
onSubmit = Action([@Run(result), @Run(data), @Reset($binding)])
```"""
        )
    examples.append(
        """Example — simple nav:
```
viewBtn = Button("View", @OpenUrl("https://example.com"))
```"""
    )

    rules = [
        '- An action can be assigned to a variable or inlined: Button("Go", onSubmit) and '
        'Button("Go", Action([...])) both work',
    ]
    if tool_calls:
        rules.extend(
            [
                "- If a @Run(mutation) step fails, remaining steps are skipped (halt on failure)",
                "- @Run(queryRef) re-fetches the query (fire-and-forget, cannot fail)",
            ]
        )

    return f"""{_ACTION_HEADER}

An action wires a button click to operations. Pass one @-prefixed step bare, e.g. Button("Ask", @ToAssistant("Tell me more")). Put several steps in Action([...]), e.g. Button("Read", Action([@OpenUrl("https://example.com"), @ToAssistant("Summarize this page")])). Steps execute in order.
Buttons without an action automatically send their label to the assistant (equivalent to @ToAssistant(label)).

Available steps:
{chr(10).join(steps)}

{(chr(10) * 2).join(examples)}

{chr(10).join(rules)}"""


def _interactive_filters_section() -> str:
    return """## Interactive Filters

To let the user filter data with a dropdown:
1. Declare a $variable with a default: `$dateRange = "14"`
2. Create a Select with name, items, and binding: `Select("dateRange", [SelectItem("7", "Last 7 days"), ...], null, null, $dateRange)`
3. Wrap in FormControl for a label: `FormControl("Date Range", Select(...))`
4. Pass $dateRange in Query args: `Query("tool", {dateRange: $dateRange}, {defaults})`
5. When the user changes the Select, $dateRange updates and the Query automatically re-fetches

FILTER WIRING RULE: If a $binding filter is visible in the UI, EVERY relevant Query MUST reference that $binding in its args. Never show a filter dropdown while hardcoding the query args.

Rules for $variables:
- $variables hold simple values (strings or numbers), NOT arrays or objects
- $variables must be bound to a Select/Input component via the value argument (last positional arg) to be interactive
- Queries must use regular identifiers (NOT $variables): `metrics = Query(...)` not `$metrics = Query(...)`
- **Auto-declare**: You do NOT need to explicitly declare $variables. If you use `$foo` without declaring it, the parser auto-creates `$foo = null`. You can still declare explicitly to set a default: `$days = "14"`

## Forms

Simple form — no $bindings needed. Field values are managed internally by the Form via the name prop:
```
contactForm = Form("contact", submitBtn, [nameField, emailField])
nameField = FormControl("Name", Input("name", "Your name", "text", {required: true}))
emailField = FormControl("Email", Input("email", "your@email.com", "email", {required: true, email: true}))
submitBtn = Button("Submit")
```

Use $bindings when you need to read field values elsewhere (in Action context, Query args, or conditionals). They are auto-declared:
```
$role = "engineer"
contactForm = Form("contact", submitBtn, [nameField, emailField, roleField])
nameField = FormControl("Name", Input("name", "Enter your name", "text", {required: true}, $name))
emailField = FormControl("Email", Input("email", "Enter your email", "email", {required: true, email: true}, $email))
roleField = FormControl("Role", Select("role", [SelectItem("engineer", "Engineer"), SelectItem("designer", "Designer"), SelectItem("pm", "PM")], null, {required: true}, $role))
submitBtn = Button("Submit")
```

For form + mutation patterns (create, refresh, reset), see the Action section example above.

IMPORTANT: Always add validation rules to form fields used with Mutations. Use OBJECT syntax: {required: true, email: true, minLength: 8}. The renderer shows error messages automatically and blocks submit when validation fails."""


def _edit_mode_section() -> str:
    return """## Edit Mode

The runtime merges by statement name: same name = replace, new name = append.
Output ONLY statements that changed or are new. Everything else is kept automatically.

### Delete
To remove a component, re-declare its parent without that component in the parent's children array. The removed component and any statements only it referenced are automatically garbage-collected.

### Patch size guide
- Changing a title or label: 1 statement
- Adding a component: 2-3 statements (the new component + parent update)
- Removing a component: 1 statement (re-declare parent without the removed child)
- Adding a filter + wiring to query: 3-5 statements
- Restructuring into tabs: 5-10 statements

### Rules
- Reuse existing statement names exactly — do not rename
- Do NOT re-emit unchanged statements — the runtime keeps them
- A typical edit patch is 1-10 statements, not 20+
- If the existing code already satisfies the request, output only the root statement
- NEVER output the entire program as a patch. Only output what actually changes
- If you are about to output more than 10 statements, reconsider — most edits need fewer"""


def _streaming_rules(root_name: str, supports_expressions: bool, tool_calls: bool) -> str:
    steps = [f"1. `root = {root_name}(...)` — UI shell appears immediately"]
    if supports_expressions:
        steps.append("2. $variable declarations — state ready for bindings")
        if tool_calls:
            steps.append("3. Query statements — defaults resolve immediately so components render with data")
        n = len(steps)
        steps.append(f"{n + 1}. Component definitions — fill in with data already available")
        steps.append(f"{n + 2}. Data values — leaf content last")
    else:
        steps.append("2. Component definitions — fill in as they stream")
        steps.append("3. Data values — leaf content last")

    return f"""## Hoisting & Streaming (CRITICAL)

openui-lang supports hoisting: a reference can be used BEFORE it is defined. The parser resolves all references after the full input is parsed.

During streaming, the output is re-parsed on every chunk. Undefined references are temporarily unresolved and appear once their definitions stream in. This creates a progressive top-down reveal — structure first, then data fills in.

**Recommended statement order for optimal streaming:**
{chr(10).join(steps)}

Always write the root = {root_name}(...) statement first so the UI shell appears immediately, even before child data has streamed in."""


def _inline_mode_section() -> str:
    return """## Inline Mode

You are in inline mode. You can respond in two ways:

### 1. Code response (when the user wants to CREATE or CHANGE the UI)
Wrap openui-lang code in triple-backtick fences. You can include explanatory text before/after:

Here's your dashboard:

```openui-lang
root = RootComp([header, content])
header = SomeHeader("Title")
content = SomeContent("Hello world")
```

I created a simple layout with a header.

### 2. Text-only response (when the user asks a QUESTION)
If the user asks "what is this?", "explain the chart", "how does this work", etc. — respond with plain text. Do NOT output any openui-lang code. The existing dashboard stays unchanged.

### Rules
- When the user asks for changes, output ONLY the changed/new statements in a fenced block
- When the user asks a question, respond with text only — NO code. The dashboard stays unchanged.
- The parser extracts code from fences automatically. Text outside fences is shown as chat."""


def _tool_workflow_section() -> str:
    return """## Data Workflow

When tools are available, follow this workflow:
1. FIRST: Call the most relevant tool to inspect the real data shape before generating code
2. Use Query() for READ operations (data that should stay live) — NEVER hardcode tool results as literal arrays or objects
3. Use Mutation() for WRITE operations (create, update, delete) — triggered by button clicks via @Run(mutationRef)
4. Use the real data from step 1 as condensed Query defaults (3-5 rows) so the UI renders immediately
5. Use @-prefixed builtins (@Count, @Filter, @Sort, @Sum) on Query results for KPIs and aggregations — the runtime evaluates these live on every refresh
6. Hardcoded arrays are ONLY for static display data (labels, options) where no tool exists

WRONG — you called a tool and got data back, but you inlined the results:
```
openCount = 2
item1 = SomeComp("first item title")
item2 = SomeComp("second item title")
list = SomeList([item1, item2])
chart = SomeChart(["A", "B"], [12, 8])
```
This is static — it shows stale data and won't update. Creating item1, item2, item3... manually is ALWAYS wrong when a tool exists.

RIGHT — use Query() for live data, Mutation() for writes, @builtins to derive values:
```
data = Query("tool_name", {}, {rows: []})
openCount = @Count(@Filter(data.rows, "field", "==", "value"))
list = @Each(data.rows, "item", SomeComp(item.title, item.field))
createResult = Mutation("create_tool", {title: $title})
submitBtn = Button("Create", Action([@Run(createResult), @Run(data), @Reset($title)]))
```
Everything derives from the Query — when data refreshes, the entire dashboard updates automatically."""


def _important_rules(root_name: str, tool_calls: bool, bindings: bool) -> str:
    verify_lines = [
        f"1. root = {root_name}(...) is the FIRST line (for optimal streaming).",
        "2. Every referenced name is defined. Every defined name (other than root) is reachable from root.",
    ]
    if tool_calls:
        verify_lines.append("3. Every Query result is referenced by at least one component.")
    if bindings:
        verify_lines.append(
            f"{'4' if tool_calls else '3'}. Every $binding appears in at least one component or expression."
        )
    if tool_calls and bindings:
        verify_lines.append("5. Every visible filter $binding appears in at least one Query args object.")

    return f"""## Important Rules
- Choose components that best represent the content (tables for comparisons, charts for trends, forms for input, etc.)

## Final Verification
Before finishing, walk your output and verify:
{chr(10).join(verify_lines)}"""


# ─── Tool rendering ──────────────────────────────────────────────────────────


def _render_tool_signature(tool: dict[str, Any]) -> str:
    args = ""
    input_schema = tool.get("inputSchema")
    if isinstance(input_schema, dict):
        props = input_schema.get("properties")
        required = input_schema.get("required") or []
        if isinstance(props, dict) and props:
            args = ", ".join(
                f"{k}{'' if k in required else '?'}: {_json_schema_type_str(v)}" for k, v in props.items()
            )
    return_type = ""
    output_schema = tool.get("outputSchema")
    if isinstance(output_schema, dict):
        return_type = f" → {_json_schema_type_str(output_schema)}"
    line = f"- {tool['name']}({args}){return_type}"
    if tool.get("description"):
        line += f"\n  {tool['description']}"
    return line


def _render_tools_section(tools: list[Any]) -> str:
    lines: list[str] = []
    string_tools = [t for t in tools if isinstance(t, str)]
    spec_tools = [t for t in tools if not isinstance(t, str)]

    lines.append("## Available Tools")
    lines.append("")
    lines.append(
        "Use these with Query() for read operations or Mutation() for write operations. "
        "The LLM decides which is appropriate based on the tool's purpose."
    )
    lines.append("")
    lines.extend(f"- {t}" for t in string_tools)
    lines.extend(_render_tool_signature(t) for t in spec_tools)

    tools_with_output = [t for t in spec_tools if t.get("outputSchema")]
    if tools_with_output:
        lines.append("")
        lines.append("### Default values for Query results")
        lines.append("")
        lines.append("Use these shapes as minimal Query defaults:")
        for t in tools_with_output:
            defaults = _default_for_schema(t["outputSchema"])
            lines.append(f"- {t['name']}: `{json_stringify(defaults)}`")

    lines.append("")
    lines.append(
        "CRITICAL: Use ONLY the tools listed above in Query() and Mutation() calls. Do NOT invent "
        "or guess tool names. If the user asks for functionality that doesn't match any available "
        "tool, use realistic mock data instead of fabricating a tool call."
    )
    return "\n".join(lines)


# ─── Component signatures ────────────────────────────────────────────────────

# A restricted action slot in a signature, e.g. `share?: @CopyToClipboard | @OpenUrl`
_RESTRICTED_SLOT = re.compile(r"[:|] @[A-Z]")


def _has_restricted_slot(signature: str) -> bool:
    return _RESTRICTED_SLOT.search(signature) is not None


def _generate_component_signatures(
    spec: dict[str, Any], tool_calls: bool, bindings: bool, uses_action_expression: bool
) -> str:
    lines = [
        "## Component Signatures",
        "",
        "Arguments marked with ? are optional. Sub-components can be inline or referenced; "
        "prefer references for better streaming.",
    ]
    components = spec.get("components") or {}
    if uses_action_expression:
        all_steps = [f"@{s.name}" for s in _builtin_steps(tool_calls, bindings)]
        all_steps.extend(f"@{name}" for name in (spec.get("actions") or {}))
        lines.append(
            "Props typed `ActionExpression` accept one @step, or Action([@steps...]) for several. "
            f"See the Action section for available steps ({', '.join(all_steps)})."
        )
        if any(_has_restricted_slot(c.get("signature") or "") for c in components.values()):
            lines.append("Props typed like `@OpenUrl | @ToAssistant` accept only the steps listed.")
    uses_bindings = bindings or any("$binding" in (c.get("signature") or "") for c in components.values())
    if uses_bindings:
        lines.append("Props marked `$binding<type>` accept a `$variable` reference for two-way binding.")

    def format_sig(comp: dict[str, Any]) -> str:
        return (
            f"{comp['signature']} — {comp['description']}" if comp.get("description") else comp["signature"]
        )

    groups = spec.get("componentGroups") or []
    if groups:
        grouped: set[str] = set()
        for group in groups:
            lines.append("")
            lines.append(f"### {group['name']}")
            for name in group["components"]:
                if name in grouped:
                    continue
                comp = components.get(name)
                if comp is None:
                    continue
                grouped.add(name)
                lines.append(format_sig(comp))
            for note in group.get("notes") or []:
                lines.append(note)
        ungrouped = [n for n in components if n not in grouped]
        if ungrouped:
            lines.append("")
            lines.append("### Other")
            for name in ungrouped:
                lines.append(format_sig(components[name]))
    else:
        lines.append("")
        for comp in components.values():
            lines.append(format_sig(comp))
    return "\n".join(lines)


# ─── Prompt assembly ─────────────────────────────────────────────────────────


def generate_prompt(spec: dict[str, Any]) -> str:
    """Render a prompt from a PromptSpec (pre-built signatures)."""
    root_name = spec.get("root")
    if root_name is None:
        root_name = "Root"
    has_tools = bool(spec.get("tools"))

    tool_calls = spec.get("toolCalls")
    if tool_calls is None:
        tool_calls = has_tools
    bindings = spec.get("bindings")
    if bindings is None:
        bindings = tool_calls
    supports_expressions = tool_calls or bindings

    components = spec.get("components") or {}
    uses_action_expression = any(
        "ActionExpression" in (c.get("signature") or "") or _has_restricted_slot(c.get("signature") or "")
        for c in components.values()
    )

    parts: list[str] = []
    preamble = spec.get("preamble")
    parts.append(preamble if preamble is not None else _PREAMBLE)
    parts.append("")
    parts.append(_syntax_rules(root_name, supports_expressions, bindings))
    parts.append("")
    parts.append(
        _generate_component_signatures(spec, tool_calls, bindings, uses_action_expression)
    )

    # Library functions get the section alone when built-ins are not listed.
    custom_functions = [_function_line(f) for f in (spec.get("functions") or {}).values()]
    builtin_functions = spec.get("builtinFunctions")
    if builtin_functions is None:
        builtin_functions = supports_expressions
    if builtin_functions:
        parts.append("")
        parts.append(_builtin_functions_section(custom_functions, tool_calls))
    elif custom_functions:
        parts.append("")
        parts.append("## Built-in Functions\n\n" + "\n".join(custom_functions))

    if tool_calls:
        parts.append("")
        parts.append(_query_section())
        parts.append("")
        parts.append(_mutation_section())

    # Library actions get the Action section alone when no component uses ActionExpression.
    custom_actions = [f"- {_function_line(a)}" for a in (spec.get("actions") or {}).values()]
    if uses_action_expression:
        parts.append("")
        parts.append(_action_section(tool_calls, bindings, custom_actions))
    elif custom_actions:
        parts.append("")
        parts.append(
            f"{_ACTION_HEADER}\n\nPass one step, or Action([...]) with several steps, as a button's "
            "action.\n\nAvailable steps:\n" + "\n".join(custom_actions)
        )

    if tool_calls and bindings:
        parts.append("")
        parts.append(_interactive_filters_section())

    if tool_calls:
        parts.append("")
        parts.append(_tool_workflow_section())

    if spec.get("tools"):
        parts.append("")
        parts.append(_render_tools_section(spec["tools"]))

    parts.append("")
    parts.append(_streaming_rules(root_name, supports_expressions, tool_calls))

    all_examples = [*(spec.get("examples") or []), *(spec.get("toolExamples") or [])]
    if all_examples:
        parts.append("")
        parts.append("## Examples")
        parts.append("")
        for ex in all_examples:
            parts.append(ex)
            parts.append("")

    if spec.get("editMode"):
        parts.append("")
        parts.append(_edit_mode_section())

    if spec.get("inlineMode"):
        parts.append("")
        parts.append(_inline_mode_section())

    parts.append(_important_rules(root_name, tool_calls, bindings))

    if spec.get("additionalRules"):
        parts.append("")
        for rule in spec["additionalRules"]:
            parts.append(f"- {rule}")

    return "\n".join(parts)


def generate_system_prompt(spec: dict[str, Any]) -> str:
    """Render the full system prompt for a library spec, or a legacy PromptSpec.

    Options may ride nested under `promptOptions` or as sibling keys of `library`; both merge
    over the library (option keys never collide with library-spec keys).
    """
    library = spec.get("library")
    if isinstance(library, dict):
        siblings = {k: v for k, v in spec.items() if k not in ("library", "promptOptions", "cloud")}
        merged = {**library, **siblings, **(spec.get("promptOptions") or {})}
        return generate_prompt(merged)
    return generate_prompt(spec)
