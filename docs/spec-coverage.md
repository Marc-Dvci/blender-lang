# OpenUI Lang 1.1 in Blender Lang, section by section

The language spec ([`spec/language.md`](https://github.com/thesysdev/openui/blob/main/spec/language.md), version 1.1)
ends each normative section with the conformance fixtures that check it. This page takes every section, and the client
checklist of section 10, and gives the code that implements it in Blender Lang and the tests that check it.

Four kinds of check stand behind the table:

| Check | What it compares | Size | Run it |
|---|---|---|---|
| **Official fixtures** | Every case of `spec/fixtures/1.0`, unchanged, against its expected result ([`test_conformance.py`](../tests/core/test_conformance.py), [`test_conformance_interactions.py`](../tests/core/test_conformance_interactions.py)) | 59 program cases, 12 interaction cases | `pytest tests/core` |
| **Against lang-core, frame by frame** | The same programs through openui_lang and `@openuidev/lang-core` 1.3.1: the tree, errors, unresolved names, orphans, the incomplete flag, state and the program's data sources, after every streamed chunk ([`test_reference_parity.py`](../tests/differential/test_reference_parity.py)) | 163 programs from the fixtures, the docs and the spec, 978 cases, 6,536 frames, with two libraries; 300 generated programs with 2,400 built-in calls; 428 MCP tool results | `npm ci --prefix tools/reference && pytest tests/differential` |
| **Against JavaScript itself** | The ECMA-262 rules the spec takes as given, the `url` and `pattern` rules, and `localeCompare`, in openui_lang and in Node 24.13.1 ([`test_js_semantics.py`](../tests/differential/test_js_semantics.py), [report](../tests/differential/report-js-semantics.json)) | 59,183 generated values over 14 rules; 24,100 string pairs | `pytest tests/differential/test_js_semantics.py` |
| **In Blender** | The installed extension on Blender 4.2.23 LTS and 5.2.1 LTS ([`test_extension.py`](../tests/blender/test_extension.py)) | 63 tests on each version | `python scripts/blender_tests.py --blender <path>` |

Every count on this page is 0 mismatches. The Python suite has 471 tests: 430 in `tests/core`, 28 in `tests/extension` and
13 in `tests/differential`. Its coverage of the language core is measured in CI, with lines and branches, and printed per
module on the run page.

## Sections 1 to 9

| Section | Implemented in | Checked by |
|---|---|---|
| **1.2** Source text: fences, comments | [`parser/parser.py`](../src/openui_lang/parser/parser.py) | `grammar/003-fence-*`, `grammar/004-comment-*`, `streaming/005-fence-arrives-late`; frame by frame |
| **1.3** Lexical elements: names, keywords, reserved names, operators, strings, numbers, whitespace | [`parser/lexer.py`](../src/openui_lang/parser/lexer.py), [`parser/tokens.py`](../src/openui_lang/parser/tokens.py) | `grammar/005-lex-escapes`, `grammar/006-lex-minus-and-skip`, `streaming/006-truncated-string-escape`; frame by frame |
| **1.4** Statements and their boundaries, multi-line ternaries | [`parser/statements.py`](../src/openui_lang/parser/statements.py) | `entry/006-ternary-root-multiline`, `streaming/003-multiline-ternary-across-chunks`; frame by frame |
| **1.5** Expressions: operands, calls, member access, precedence | [`parser/expressions.py`](../src/openui_lang/parser/expressions.py) | `grammar/008-expr-precedence-and-keys`, `grammar/009-member-digits-field`; frame by frame |
| **1.6** The complete grammar | [`parser/`](../src/openui_lang/parser) | all 7 `grammar` cases; the 163 programs of the docs and spec, frame by frame |
| **2.1** Statement kinds | [`parser/materialize.py`](../src/openui_lang/parser/materialize.py) | `evaluation/001-kind-classify` |
| **2.2** Entry | [`parser/parser.py`](../src/openui_lang/parser/parser.py) | all 7 `entry` cases; [`test_entry.py`](../tests/core/test_entry.py) |
| **2.3** References and hoisting | [`parser/materialize.py`](../src/openui_lang/parser/materialize.py) | `evaluation/003-ref-cycle`; frame by frame, where a name is used before its statement has arrived |
| **2.4** Duplicate names | [`parser/parser.py`](../src/openui_lang/parser/parser.py): the statement map of `parse` and `StreamParser` keeps the last statement of each name | `evaluation/004-duplicate-later-wins`; frame by frame, where a name is written again in a later chunk |
| **3.1** Values and coercion: ECMA-262 ToNumber, IsLooselyEqual, Number::toString | [`_js.py`](../src/openui_lang/_js.py) | `evaluation/005-op-coerce-values`; against Node: 3,000 numbers printed, 3,000 strings read as numbers and by `parseFloat`, 4,000 pairs each for `==`, `===` and `Object.is`, 4,000 values for truthiness and `String()`, 1,000 for `JSON.stringify`, 2,000 for `Math.round` and 1,663 for `toFixed`; [`test_js_rules.py`](../tests/core/test_js_rules.py) |
| **3.2** Operators | [`runtime/evaluator.py`](../src/openui_lang/runtime/evaluator.py) | `evaluation/005-op-coerce-values`; frame by frame |
| **3.3** Member access and pluck | [`runtime/evaluator.py`](../src/openui_lang/runtime/evaluator.py) | `evaluation/006-member-pluck-and-null`; generated programs pluck `$d.n`, `$d.o.v` and fields of a result |
| **3.4** Built-in functions: `@Count`, `@First`, `@Last`, `@Sum`, `@Avg`, `@Min`, `@Max`, `@Filter`, `@Sort`, `@Round`, `@Abs`, `@Floor`, `@Ceil` | [`parser/builtins.py`](../src/openui_lang/parser/builtins.py) | `evaluation/008-builtin-sort-locale`; against lang-core: 300 generated programs, 2,400 calls on numbers, numeric strings, booleans, nulls, nested objects and dotted fields, every `@Filter` operator, both sort directions, rounding to any number of places; `@Sort`'s `localeCompare` against Node on 24,100 string pairs |
| **3.5** Iteration with `@Each` (no fixture in the official suite) | [`parser/builtins.py`](../src/openui_lang/parser/builtins.py), [`runtime/evaluator.py`](../src/openui_lang/runtime/evaluator.py) | against lang-core: 842 `@Each` calls among the 2,400, over lists and non-lists, shadowing a statement of the same name, nested with the same and with different names; the docs' programs that render lists with it, frame by frame; [`test_tool_references.py`](../tests/core/test_tool_references.py) (each scope), [`test_actions.py`](../tests/core/test_actions.py) |
| **3.6** Custom functions | [`functions.py`](../src/openui_lang/functions.py), [`runtime/evaluator.py`](../src/openui_lang/runtime/evaluator.py) | `evaluation/010-function-registered`, `evaluation/011-function-null-required-arg`, `errors/002-unknown-function-null`, `errors/014-function-literal-args`; [`test_functions.py`](../tests/core/test_functions.py) |
| **4** Streaming: completion, reconciliation, interactive features wait, streaming equals parsing | [`parser/parser.py`](../src/openui_lang/parser/parser.py); in Blender, [`render/draw.py`](../extension/blender_lang/render/draw.py) and [`loop.py`](../extension/blender_lang/loop.py) | all 4 `streaming` cases, including the spec's worked example; frame by frame on 6,536 frames; in Blender, `test_gallery_streams_frame_by_frame` (all 88 components drawn at every 23-character step) and `test_a_field_works_while_the_answer_streams_and_keeps_its_value` |
| **5.1** The state store | [`runtime/store.py`](../src/openui_lang/runtime/store.py) | `state/001-store-auto-declare`; [`test_store.py`](../tests/core/test_store.py) |
| **5.2** Two-way binding | [`runtime/state_field.py`](../src/openui_lang/runtime/state_field.py); in Blender, [`render/fields.py`](../extension/blender_lang/render/fields.py) | `state/002-binding-two-way` with its typing; in Blender, `test_binding_and_set_action_update_each_other`, `test_typed_value_reaches_openui_state` |
| **5.3** Form state | [`runtime/renderer/state.py`](../src/openui_lang/runtime/renderer/state.py) | `state/003-form-scope`, `state/004-form-page-level` with their interactions |
| **5.4** Validation rules | [`utils/validation.py`](../src/openui_lang/utils/validation.py), `url_valid` and `js_regex_test` in [`_js.py`](../src/openui_lang/_js.py); in Blender, [`session.py`](../extension/blender_lang/session.py) | `state/005-validation-rules`; against Node: `url` on 20,000 generated URLs (as `new URL()`, the rule of lang-core) and `pattern` on 2,520 matches of 42 expressions; in Blender, `test_validation_stops_a_submit_and_shows_the_rule`, `test_a_range_slider_is_checked_number_by_number`, `test_a_date_field_accepts_only_real_calendar_days` |
| **6.1** Query lifecycle | [`runtime/query_manager.py`](../src/openui_lang/runtime/query_manager.py); in Blender, [`scene/tools.py`](../extension/blender_lang/scene/tools.py) | `actions/006-query-rerun-on-state`; [`test_query_manager.py`](../tests/core/test_query_manager.py); in Blender, `test_query_result_fills_a_table` |
| **6.2** Mutation lifecycle | [`runtime/query_manager.py`](../src/openui_lang/runtime/query_manager.py) | `actions/007-mutation-run`; in Blender, `test_mutation_button_changes_the_scene` |
| **6.3** Actions | [`runtime/renderer/actions.py`](../src/openui_lang/runtime/renderer/actions.py); in Blender, [`session.py`](../extension/blender_lang/session.py) and [`ui/operators.py`](../extension/blender_lang/ui/operators.py) | `actions/001` to `004`, `009` to `011`; the 12 interaction cases replayed through Blender's own field properties and the action operator |
| **6.4** Tool resolution, MCP results | [`runtime/renderer/tools.py`](../src/openui_lang/runtime/renderer/tools.py), [`runtime/mcp.py`](../src/openui_lang/runtime/mcp.py) | `actions/008-tool-not-found-stops-plan`; [`test_tool_names.py`](../tests/core/test_tool_names.py); against lang-core's `extractToolResult` on 428 tool results |
| **7** Incremental editing | [`parser/merge.py`](../src/openui_lang/parser/merge.py); in Blender, [`engine.py`](../extension/blender_lang/engine.py) | all 5 `editing` cases; in Blender, `test_edit_mode_patch_replaces_only_the_named_statements`, `test_a_field_an_edit_removes_stops_blocking_the_form` |
| **8.1** to **8.4** Errors and recovery, codes, the error object, component validation | [`runtime/renderer/errors.py`](../src/openui_lang/runtime/renderer/errors.py), [`parser/validation.py`](../src/openui_lang/parser/validation.py) | all 12 `errors` cases; the error codes of every frame, frame by frame; [`test_materialize_validation.py`](../tests/core/test_materialize_validation.py) |
| **9** The program tree and serialization | [`parser/serialize.py`](../src/openui_lang/parser/serialize.py) | `grammar/010-roundtrip-tree`; [`test_serialize.py`](../tests/core/test_serialize.py) |
| Data sources (lang-core's `dataSources`) | [`parser/data_sources.py`](../src/openui_lang/parser/data_sources.py) | frame by frame on 6,536 frames |
| The prompt ([`prompt.md`](https://github.com/thesysdev/openui/blob/main/spec/prompt.md)) | [`parser/prompt.py`](../src/openui_lang/parser/prompt.py) | byte for byte on lang-core's 7 prompt files ([`test_prompt_parity.py`](../tests/core/test_prompt_parity.py)) and on OpenUI's default library ([`test_default_library.py`](../tests/extension/test_default_library.py)) |

## Section 10, the client checklist

| The spec asks | Blender Lang | Checked by |
|---|---|---|
| MUST parse the complete grammar, even parts it does not run, and drop only the statements that need a missing part | The whole grammar is parsed; an unknown component drops its statement | all `grammar` cases, `errors/001-unknown-component-dropped`; frame by frame |
| MUST follow sections 2.2, 4, 7 and 8 exactly | | the `entry`, `streaming`, `editing` and `errors` cases; frame by frame, after every chunk and on answers cut off mid-statement |
| MUST NOT let generated content crash the host, including renderers that throw | A component that throws is drawn as its error, in place; the rest of the panel draws ([`render/draw.py`](../extension/blender_lang/render/draw.py)) | `test_a_component_that_throws_shows_its_error_and_the_rest_still_draws`; 489 answers cut off at random points, frame by frame |
| MUST resolve tools case-sensitively and keep user-entered state across parses and edits | A tool is found only under its exact name; fields keep what the user set through every re-parse and edit | [`test_tool_names.py`](../tests/core/test_tool_names.py), `actions/008-tool-not-found-stops-plan`; `test_a_field_works_while_the_answer_streams_and_keeps_its_value`, `test_pinned_controls_are_an_openui_program_that_follows_the_selection` |
| SHOULD give hosts a hook for unknown components | A component with no draw function is named in the panel with a question mark | `test_a_component_with_no_draw_function_is_named_not_left_blank` |
| MAY pace the visual reveal | Every chunk is drawn as it arrives | |

## The component library

All 82 components of OpenUI's default library (`openuiLibrary` of `@openuidev/react-ui` 0.20.7, the release of 19 December
2026) draw with Blender's own widgets, and 6 Blender components join them. The library and its prompt are shipped as
the reference exports them ([`data/`](../extension/blender_lang/data)), and
`test_every_library_component_has_a_native_draw_function` checks that each has a draw function. `BarChart` takes the
`stackGroups` of 0.20.4: series with the same stack ID share a bar, positive values stacked above zero and negative ones
below, as OpenUI's own chart utilities place them ([`render/bars.py`](../extension/blender_lang/render/bars.py),
[`test_bars.py`](../tests/extension/test_bars.py) with OpenUI's own cases). `Slider` checks its rules on each number of a
range, as 0.20.4 does.
