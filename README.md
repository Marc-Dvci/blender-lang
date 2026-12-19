# Blender Lang

[![CI](https://github.com/Marc-Dvci/blender-lang/actions/workflows/ci.yml/badge.svg)](https://github.com/Marc-Dvci/blender-lang/actions/workflows/ci.yml)
![OpenUI conformance](https://img.shields.io/badge/OpenUI_conformance-59%2F59_%2B_12%2F12-2ea44f)
![Blender](https://img.shields.io/badge/Blender-4.2_LTS_to_5.2-e87d0d)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

**Blender Lang is an OpenUI renderer for Blender: a model's answer, written in OpenUI Lang, streams into the 3D
Viewport's sidebar as native Blender panels whose sliders, fields and buttons act on the open scene.**

<img src="docs/pin.gif" width="860" alt="The glaze answer streams into Blender's sidebar. Roughness is dragged while the rest is still arriving. Apply turns the mug blue, the controls are pinned, and an edit adds a Metallic slider to the answer and to the pinned controls. The clay sculpt is selected, becomes shiny metal, and Undo brings the clay back. The mug stays blue.">

The first slider works while the answer is still arriving. Pin the controls and they follow the selection: the same
sliders that tuned the mug turn the clay sculpt into metal, and Ctrl+Z brings the clay back. Ask for one more slider and
the edit adds it to the answer and to the pinned controls. The [pinned panel](docs/pinned-material.png) is itself a small
OpenUI Lang program, written from the answer and drawn by the same renderer. The loop shows the installed extension in
Blender 5.2; a script moves the sliders.

[**Download the Blender extension**](https://github.com/Marc-Dvci/blender-lang/releases/download/v1.4.0/blender_lang-1.4.0.zip) · [Try the studio offline](#run-it) · [For judges](#for-judges) · [How it works](#how-it-works) · [Evidence](#evidence) ·
[Components](#every-component-drawn-in-blender) · [Safety](#what-an-answer-can-and-cannot-do) · [Developer guide](docs/adoption.md)

<p align="center">
  <a href="https://youtu.be/3rkx7V4c8mE"><img src="docs/film.png" width="860" alt="The Blender Lang demo film: the glaze answer streams into Blender's sidebar and its first slider works while the rest arrives, the controls are pinned and follow the clay sculpt, then a cactus the scene lacked is made through Monid for twenty cents and stands beside the mug. Play button: watch it on YouTube."></a>
</p>
<p align="center"><a href="https://youtu.be/3rkx7V4c8mE">Watch the demo film</a> (1 min 19 s)</p>

| | |
|---|---|
| Track | Renderer (Firestarter) for the native Blender Python API |
| Built with | OpenUI Lang 1.1, a Python port of `@openuidev/lang-core` 1.3.1, OpenUI's default library from `@openuidev/react-ui` 0.20.7, Blender's Python API (`bpy`) |
| Spec coverage | 59/59 program and 12/12 interaction conformance cases; every section of the spec mapped to its code and tests in [spec coverage](docs/spec-coverage.md); all 82 components of OpenUI's default library, plus 6 Blender ones |
| Streaming | In the recorded glaze answer, Roughness works 0.7 s after the first token, with 1.9 s of the answer still to come ([the check that sets it](tests/blender/factory.py)). Parsing, evaluating and drawing one streamed chunk takes 4.32 ms at the median on Blender 4.2 and 4.38 ms on 5.2 ([timing report](tests/blender/streaming-report.json)) |
| Runs on | Blender 4.2 LTS and later; in-Blender tests on 4.2.23 LTS and 5.2.1 LTS, in CI on Linux and in local runs on Windows; pure Python, nothing to install beyond Blender |

> [!TIP]
> Three clicks, offline, with no key: open **OpenUI** in the 3D Viewport's sidebar (<kbd>N</kbd>), choose **Try in a new
> demo scene**, then **Try the glaze controls**. Drag Roughness while the answer arrives. Choose **Pin these controls**,
> then **Add a metallic slider**, and switch between the mug and the sculpt. Then **Replay an example › Put a small
> cactus next to the mug**, and press a price.

## For judges

| Criterion | Where to look |
|---|---|
| **Spec coverage** | [**Spec coverage, section by section**](docs/spec-coverage.md): every section of OpenUI Lang 1.1 and every item of its client checklist, with the code that implements it and the tests that check it. [`src/openui_lang`](src/openui_lang), the language core ported module by module, passes the official fixtures unchanged ([`test_conformance.py`](tests/core/test_conformance.py), [`test_conformance_interactions.py`](tests/core/test_conformance_interactions.py)) and matches the TypeScript reference after every chunk on 978 cases, data sources included ([`tests/differential`](tests/differential/test_reference_parity.py)). The JavaScript rules the spec takes as given (number printing, coercion, equality, `url`, `pattern`, `localeCompare`) match Node on 59,183 values and 24,100 string pairs ([`test_js_semantics.py`](tests/differential/test_js_semantics.py)), and every built-in, `@Each` included, matches lang-core on 2,400 calls. All 88 components draw in Blender's own UI: [`render/components`](extension/blender_lang/render/components), checked by [`test_every_library_component_has_a_native_draw_function`](tests/blender/test_extension.py), with `BarChart` stack groups and range `Slider` rules as in react-ui 0.20.7 |
| **Streaming quality** | Immediate mode on both sides: the streaming parser keeps completed statements and re-parses only the one still arriving, and [`render/draw.py`](extension/blender_lang/render/draw.py) builds the panel from the latest tree on every redraw Blender makes, so no widget tree is diffed and no widget goes stale. The network runs on a thread ([`llm.py`](extension/blender_lang/llm.py)), OpenUI's async runtime on an asyncio loop stepped from `bpy.app.timers` ([`loop.py`](extension/blender_lang/loop.py)); the chunks that arrive within one step (1/60 s) are evaluated together, then the sidebar is redrawn. Fields, sliders and scene properties work while the answer streams, and what the user sets survives every re-parse ([`render/fields.py`](extension/blender_lang/render/fields.py), [`test_a_field_works_while_the_answer_streams_and_keeps_its_value`](tests/blender/test_extension.py)); buttons that run an action plan wait for the whole answer, since a plan can name statements still to come |
| **The code** | A standard Blender extension ([`blender_manifest.toml`](extension/blender_lang/blender_manifest.toml)) built from Blender's own idioms: `Panel`, `Operator`, `PropertyGroup`, `AddonPreferences`, `UILayout`. One adapter, [`engine.py`](extension/blender_lang/engine.py), runs the language core for the panel (library, prompt, runtime, state and actions); what only Blender can check about an answer is in [`checks.py`](extension/blender_lang/checks.py). The core is type-checked by mypy in strict mode ([`pyproject.toml`](pyproject.toml)), everything is linted and formatted with ruff, and CI runs 471 tests (430 core and conformance, 28 for the extension's Python modules, 13 differential) with 91 % line and branch coverage of the language core, and 63 in-Blender tests on Blender 4.2 and 5.2 ([`ci.yml`](.github/workflows/ci.yml)) |

## Ask for something the scene does not have

<img src="docs/cactus.gif" width="860" alt="The answer to a request for a cactus streams in: three makers with their prices, and sliders that say they wait for Cactus. The twenty cent button is pressed, the panel says Tripo is making it, then a cactus in a pot stands beside the mug, in view, and its Move X slider slides it along the table.">

Ask for a cactus next to the mug. The answer lists the services that can make one, with the price on each button, and
puts the controls for the new object underneath: they say **waits for Cactus**. Press a price. The service builds the
model, it arrives beside the mug at a real size, standing on the table, and the controls start working.

The services come from [Monid](https://monid.ai), which gives an agent one key and one balance for thousands of paid
tools. Blender Lang names none of them in its code:

1. **Find.** [`Query("find_makers")`](extension/blender_lang/scene/makers.py) searches Monid's catalogue while the panel
   is open and reads what each service needs and charges. Both calls are free.
2. **Price.** [`monid.py`](extension/blender_lang/monid.py) fills each request from the schema the service publishes,
   with the options that cost least, and works out the price of that exact request. A service that needs more than words
   is not offered.
3. **Make.** A button runs `Mutation("make_object")` with the service you pressed. OpenUI's own mutation state covers the
   wait, so Blender stays responsive, and the file comes in as one object that Ctrl+Z removes. `make_pattern` does the
   same with image services and wraps the picture around a material.

Only a button can spend. A run above your limit ($0.50 unless you change it in the preferences) is refused before it
starts, **Stop** ends it at the service too, and every file you paid for is kept in the extension's folder. The model
hears about these tools only when a Monid key is set.

**Try it with no key:** in the demo studio, choose **Replay an example › Put a small cactus next to the mug**.
It plays the real answer and the real run of 15 December 2026: Tripo made the model in 112 seconds for $0.20. The replay
shortens that wait to five seconds and says so in the panel.

## See it work

| Why is this scene slow? | Make a turntable of the mug |
|---|---|
| <img src="docs/slow-render.gif" width="300" alt="The sidebar streams KPI tiles, a table and a bar chart of the heaviest meshes, filled by a live scene query. Decimate drops the sculpt from 503,808 to 87,537 faces in the same table, and the denoise button drops the samples from 4096 to 256."> | <img src="docs/turntable.gif" width="520" alt="A turntable form for the mug, with its glaze preview and orbit settings. The sliders for frames, radius, height and lens move, Build turntable adds a camera on an orbit, and the viewport plays the orbit through the new camera."> |
| A [`Query`](extension/blender_lang/scene/tools.py) reads the scene into a table and a chart; each fix is a `Mutation` with undo support | Self-repair in edit mode fixes the sliders' state; sliders write OpenUI state through native Blender properties; the button runs `make_turntable` |

## Why Blender

Blender hides much of its power several panels deep, and today an assistant answers a Blender question with
text that says where to click. Blender Lang answers with the panel itself: the slider for the material you asked
about, bound to that material, so dragging it changes the viewport at once and Ctrl+Z undoes it.

Two properties of Blender make it a natural OpenUI target. Its panels are immediate mode: `Panel.draw()` builds
the whole UI on every redraw, and OpenUI re-renders the whole program on every chunk, so each chunk is simply one
redraw. And its design system is its own widget set, so an answer looks like a built-in panel because it is made
of the same calls.

## How it works

<img src="docs/architecture.png" width="760" alt="The model streams OpenUI Lang. In Blender, llm.py reads the stream on a worker thread, loop.py steps an asyncio loop from bpy.app.timers, openui_lang parses and evaluates, engine.py adapts it, render draws 88 components with UILayout, scene holds the tools and property paths, and a self-repair step sends parse errors, unknown tools and unresolvable paths back to the model in edit mode.">

1. **The question goes out with the scene.** [`scene/context.py`](extension/blender_lang/scene/context.py)
   summarises the selection, materials, lights, camera and render settings with the exact property paths an answer
   may bind to. The system prompt comes from the port of OpenUI's `generateSystemPrompt`, byte-identical to the
   reference on 7 prompt files, applied to OpenUI's default library spec plus a Blender group ([`library/blender.py`](extension/blender_lang/library/blender.py)).
2. **The answer streams in.** Each chunk goes into the answer's OpenUI runtime (the core's headless renderer
   driver) and the panel redraws its latest tree. A statement that is still arriving draws what it has.
3. **Controls act on the scene.** `Prop` and `ColorWheel` draw the same field Blender's own editors draw for that
   property. Forms, sliders and `$bindings` are native properties whose getters and setters read and write OpenUI's
   state store, so the store stays the single source of truth. Buttons run OpenUI action plans; `@Run` calls the
   scene tools in [`scene/tools.py`](extension/blender_lang/scene/tools.py), with Blender undo support.
4. **Controls follow the selection.** [`ui/pins.py`](extension/blender_lang/ui/pins.py) writes the controls of an answer as a
   new OpenUI Lang program whose paths start at the active object or material, saves it in the preferences and draws it
   like any answer. A control bound to something a button is about to add, such as a bevel's width, waits for it in the
   panel (`Width: waits for Bevel`) and wakes up when the button has run.
5. **A finished answer is checked, then repaired.** [`checks.problems`](extension/blender_lang/checks.py)
   collects OpenUI's parse and runtime errors and what only Blender can check: a bound path that does not resolve,
   a material or object that does not exist, an operator outside the allowlist, a `Query` or `Mutation` naming a tool
   the scene does not have, and state read as a list (`$frames[0]`) but declared as one value (`$frames = 120`),
   which a slider shows as "null" until it first moves. If there are any, the session asks the model for only the broken statements in OpenUI's
   edit mode, up to two rounds, and merges them into the answer in place ([`session.py`](extension/blender_lang/session.py)). A fresh check
   after each repair decides what the panel reports: each problem it no longer finds counts as fixed, and any it
   still finds is reported as left.

### How OpenUI is used

| OpenUI piece | Where it does the work |
|---|---|
| OpenUI Lang 1.1 grammar, streaming parser, evaluator | [`src/openui_lang/parser`](src/openui_lang/parser), [`src/openui_lang/runtime`](src/openui_lang/runtime) |
| Default component library (82 components) and its prompt | shipped unchanged as [`data/openui-library.spec.json`](extension/blender_lang/data/openui-library.spec.json); prompt from `generate_system_prompt` |
| State, `$bindings`, `@Set`, `@Reset`, forms and validation | OpenUI's store behind native Blender properties ([`render/fields.py`](extension/blender_lang/render/fields.py)) |
| `Query`, `Mutation`, `@Run` | scene tools ([`scene/tools.py`](extension/blender_lang/scene/tools.py), [`scene/makers.py`](extension/blender_lang/scene/makers.py)): 6 queries, 10 mutations |
| `@ToAssistant`, `@OpenUrl`, library actions | [`session.on_action`](extension/blender_lang/session.py) |
| Edit mode and `mergeStatements` | self-repair and refinements ([`engine.merge`](extension/blender_lang/engine.py)) |

## Every component, drawn in Blender

<img src="docs/gallery.png" width="860" alt="Eight sidebar captures from Blender: tabs, steps and a carousel; markdown, callouts, a code block and images; tables; bar, line, area and radar charts; a form with inputs, a slider, checkboxes, radio buttons and chips; tags and lists; card blocks with metrics; and the Blender group with a material preview, a colour wheel and material inputs.">

| Group | Components | Drawn with |
|---|---|---|
| Layout (10) | Stack, Tabs, Accordion, Steps, Carousel, Separator, Modal… | `column`/`row`, expanded enums, `layout.panel()` sub-panels, boxes |
| Content (11) | Card, TextContent, MarkDownRenderer, Callout, Image, CodeBlock… | collapsible sub-panels, wrapped labels, `bpy.utils.previews` images |
| Tables (3) | Table, Col, EditableTable | aligned grid rows; editable cells are native properties |
| Charts (13) | Bar, Line, Area, Radar, Pie, Scatter, Radial… | horizontal bars and radial charts as native progress widgets; the rest drawn as images with numpy in the theme's palette, legends native |
| Forms (19) | Form, Input, Select, DatePicker, Slider, CheckBoxGroup, RadioGroup, Chips… | `PropertyGroup` properties bound to OpenUI state, validation on submit |
| Buttons (3), Data (6), Cards (17) | Button, IconButton, TagBlock, EntityList, Snippet, Overview, Composite cards… | operators carrying the action plan, icons mapped to Blender's icon set |
| **Blender (6)** | Prop, ColorWheel, MaterialPreview, MaterialInputs, SceneObject, OperatorButton | the real property, Blender's material preview, an allowlist of 24 operators |

Three components take the nearest form Blender's widget set offers: `DatePicker` is a text field checked as a
real YYYY-MM-DD day, `SwitchGroup` draws as check boxes, and `Modal` as a box in the panel. The full program is
[`examples/gallery.oui`](extension/blender_lang/examples/gallery.oui); the test
[`test_gallery_of_all_components_draws_natively`](tests/blender/test_extension.py) draws it in Blender.

## What an answer can and cannot do

- **No code runs from an answer.** Paths are resolved by Blender's own RNA path resolver from named roots
  (`object`, `material`, `scene`, `render`, `world`, `camera`, and collections such as `objects['Name']`), never by
  `eval` ([`scene/paths.py`](extension/blender_lang/scene/paths.py)). Only RNA properties are reachable, and never a
  file or folder path. A path written one level off, like `objects['Key'].energy` for a light's energy, resolves to the
  data it names (`objects['Key'].data.energy`).
- **Operators come from an allowlist** of 24: shading, origins and transforms, modifiers, selection and visibility,
  the view and the camera, playback, rendering into Blender's own image window, and new primitives, lights and
  cameras. Options that would write files (`filepath`, `write_still`, `animation`...) are refused
  ([`render/components/blender.py`](extension/blender_lang/render/components/blender.py)).
- **Editing the scene.** Automatic queries have access only to read tools. Changes use a separate mutation dispatcher. Buttons run inside an operator with `UNDO`. Scene tools can push undo steps,
  and an allowed Blender operator keeps its own undo behaviour.
- **No action is dropped in silence.** An action the panel does not run is named in the panel.
- **Links open only on the web.** `@OpenUrl` opens `http` and `https` links; a file or app link from an answer is
  refused and the panel says so. Images load only from `http` and `https` links, into a cache in the system's temp
  folder; an image given as a file path is shown as its text.
- **Stop means stop.** Text still on its way when Stop is pressed is dropped, whether it comes from the model or from
  a recorded answer, and Clear does the same. A stopped or failed answer is not sent back to the model with the next
  question.
- **Only a button spends money.** A maker runs when its price is pressed, never from a query. The price of the exact
  request is checked again before the run, and a run above your limit is refused
  ([`test_a_run_above_the_limit_is_refused_before_anything_is_spent`](tests/blender/test_extension.py)).
- **Nothing goes to a hosted model service without a key.** With no key set, a question shows where to add one
  instead of calling the service (a model on this machine, such as Ollama, needs none) ([`test_asking_without_a_key_says_what_to_do_and_sends_nothing`](tests/blender/test_extension.py)).

## Evidence

| Measure | Result | Reproduce |
|---|---|---|
| Official conformance fixtures: `spec/fixtures/1.0` of thesysdev/openui at commit `ac5a1fb` (9 Dec 2026), byte-identical to upstream with its numbering gaps; the language spec (version 1.1) names this suite as the one a client passes | 59/59 program cases (58 with an expected result, 1 validation case), 12/12 interaction cases (the 12 `interactions.json` files: 9 action and 3 state fixtures) | `pytest tests/core/test_conformance.py tests/core/test_conformance_interactions.py` |
| lang-core's own tests, ported | 430 tests in `tests/core` pass: the conformance cases, 7/7 prompt-parity files, every lang-core unit test in scope, the JavaScript rules ([`test_js_rules.py`](tests/core/test_js_rules.py)) and exact tool names ([`test_tool_names.py`](tests/core/test_tool_names.py)) | `pytest tests/core` |
| Differential test against `@openuidev/lang-core` (Node) | 163 programs from the fixtures, docs and spec, each run whole, streamed in random chunks, and cut off mid-statement: 978 cases; 6,536 frames compared after every chunk, with the program's data sources; 0 mismatches, with both the fixture library and the default library. 428 MCP tool results read as lang-core reads them | `npm ci --prefix tools/reference && pytest tests/differential` ([report](tests/differential/report-default.json)) |
| Built-in functions against lang-core | 300 generated programs, 2,400 calls of every built-in, 842 of them `@Each`; 0 mismatches | `pytest tests/differential/test_reference_parity.py` ([report](tests/differential/report-builtins.json)) |
| JavaScript rules against Node 24.13.1 | 59,183 generated values over 14 rules (number printing and parsing, `==`, `===`, `Object.is`, truthiness, `String()`, `JSON.stringify`, `Math.round`, `toFixed`, trim, `url` as the WHATWG URL parser, `pattern` as JavaScript regular expressions) and 24,100 string pairs for `localeCompare`; 0 mismatches | `pytest tests/differential/test_js_semantics.py` ([report](tests/differential/report-js-semantics.json)) |
| In-Blender tests | 63 pass on Blender 4.2.23 LTS and 5.2.1 LTS | `python scripts/blender_tests.py --blender <path to blender>` |
| Monid client | 14 tests against a local server that answers with the schemas and prices of real makers: the cheapest valid request, its exact price, a run followed to its file, Stop, a refused key | `pytest tests/extension/test_monid.py` |
| OpenUI's default library, react-ui 0.20.7 | The system prompt the port writes for it is byte-identical to the one the reference writes; `BarChart` stack groups pass OpenUI's own cases | `pytest tests/extension/test_default_library.py tests/extension/test_bars.py` |
| Coverage of the language core | 91 % of lines and branches; CI fails below 88 % and prints the table per module | `pytest --cov` |
| Native interactions | All 12 official cases run through Blender field properties and the action operator with the fixture library. Tests record layout calls and intercept outgoing events and tools | [Interaction test](tests/blender/test_extension.py) |
| Streaming cost | 385 updates of 23 characters each, including the final shorter chunk. Background Blender on Windows measures parsing, evaluation and recorded layout calls | [Median and p95 for each build](tests/blender/streaming-report.json) |

A [factory startup check](tests/blender/factory.py) opens the studio from Blender's default file, with only the installed
extension, and replays the five examples at their recorded speed on both Blender versions; in the cactus answer it presses the maker and finds the cactus in the scene. It sets Roughness on the real material at the
moment the slider exists, 2.7 s into a 4.6 s answer, and finds the same value after the stream and after the edit. Run it
with `blender -b --factory-startup --python-exit-code 1 -P tests/blender/factory.py`.

The examples are [recorded answers](extension/blender_lang/examples) of qwen3.8-flash on Alibaba Model Studio, with their
timing. The glaze answer, the edit that follows it and the cactus answer play exactly as the model wrote them; the cactus
is the mesh that run returned, with its maps reduced to 512 pixels. In the other three, labels,
queries and buttons were adapted so that they describe their effect and work offline. The turntable answer declared its
sliders as single numbers; its recording includes the edit-mode repair that rewrote those four statements.

<details><summary>Claims and the tests that pin them</summary>

| Claim | Test |
|---|---|
| Every library component has a native draw function | `test_every_library_component_has_a_native_draw_function` |
| The whole gallery draws while streaming, with no render error at any prefix | `test_gallery_streams_frame_by_frame` |
| A `Prop` binds the real material socket | `test_prop_binds_the_real_material_socket` |
| Paths reach RNA properties only | `test_prop_paths_only_reach_rna_properties` |
| Typed and dragged values reach OpenUI state exactly | `test_typed_value_reaches_openui_state`, `test_a_slider_drag_writes_the_number_the_user_set` |
| Bindings and `@Set` update each other | `test_binding_and_set_action_update_each_other` |
| A mutation button changes the scene; a query fills a table | `test_mutation_button_changes_the_scene`, `test_query_result_fills_a_table` |
| Validation stops a submit and shows the rule | `test_validation_stops_a_submit_and_shows_the_rule` |
| Edit mode replaces only the named statements | `test_edit_mode_patch_replaces_only_the_named_statements` |
| Self-repair names what is wrong: paths, objects, operators, tools, state shapes; text in a string or a comment is not code | `test_problems_name_the_statements_a_repair_must_fix`, `test_problems_catch_tools_and_properties_the_scene_does_not_have`, `test_problems_catch_state_read_as_a_list_but_declared_as_one_value` |
| The recorded answers, repairs merged, leave nothing to repair | `test_the_recorded_answers_have_no_problem_left_to_repair` |
| No key: nothing is sent and the panel says what to do | `test_asking_without_a_key_says_what_to_do_and_sends_nothing`, `test_a_refused_key_reads_as_one_sentence_not_json` |
| Pinned controls are an OpenUI program that follows the selection, takes in a later edit and leaves the first material alone | `test_pinned_controls_are_an_openui_program_that_follows_the_selection` |
| Pinned controls stay locked in another file until they are enabled | `test_pinned_controls_wait_for_a_click_after_another_file_opens` |
| A control waits for what a button of its answer adds | `test_a_control_waits_for_what_a_button_of_its_answer_adds` |
| A made object arrives beside its neighbour, at its real height, and the controls that waited for it work | `test_a_made_object_arrives_beside_its_neighbour_and_its_controls_wake_up` |
| Stop ends a run and leaves the scene alone | `test_stop_ends_a_run_and_leaves_the_scene_alone` |
| The model hears about makers only with a key | `test_the_model_hears_about_makers_only_with_a_key` |
| A recording replays with its chunks | `test_recorded_answer_replays_with_its_chunks` |
| Fields work while the answer streams and keep their values; buttons wait | `test_a_field_works_while_the_answer_streams_and_keeps_its_value` |
| Answers never reach file paths or file-writing operator options, and open and load only web links | `test_answers_cannot_reach_file_paths`, `test_an_answer_opens_only_web_links`, `test_images_load_only_from_web_links` |
| Stop drops the text still on its way and keeps the stopped answer out of the conversation; Stop and Clear end a recorded answer too; a failed answer stays out of the conversation | `test_stop_drops_the_text_still_on_its_way_and_keeps_the_answer_out_of_the_history`, `test_stop_and_clear_also_end_a_recorded_answer`, `test_a_failed_answer_stays_out_of_the_conversation` |
| A date field flags any value that is not a real calendar day | `test_a_date_field_accepts_only_real_calendar_days` |
| A range slider checks its rules on each of its numbers | `test_a_range_slider_is_checked_number_by_number` |
| Bar chart series with one stack ID share a bar | `test_series_with_one_stack_id_share_a_bar` |
| A component that throws shows its error in place and the rest of the panel draws | `test_a_component_that_throws_shows_its_error_and_the_rest_still_draws` |
| A component with no draw function is named in the panel | `test_a_component_with_no_draw_function_is_named_not_left_blank` |
| An action the panel does not run is named in the panel | `test_an_action_blender_lang_does_not_run_is_shown_not_dropped` |
| A problem counts as fixed only when the fresh check no longer finds it | `test_the_panel_counts_a_problem_as_fixed_only_when_the_fresh_check_no_longer_finds_it` |
| The loop wakes at once for ready work and on time for a timer | `test_the_loop_wakes_at_once_for_ready_work_and_on_time_for_a_timer` |

</details>

## Run it

**Install** the [1.4.0 extension zip](https://github.com/Marc-Dvci/blender-lang/releases/download/v1.4.0/blender_lang-1.4.0.zip)
with **Edit › Preferences › Get Extensions › ▾ › Install from Disk**, in Blender 4.2 or later.
Press <kbd>N</kbd> in the 3D Viewport and open **OpenUI**.

1. Choose **Try in a new demo scene** in Object Mode. This clears the conversation and adds a scene to the
   current file. **Back to my scene** returns to the original. The studio remains available from Blender's scene
   menu and is saved with the file.
2. Choose **Try the glaze controls** and drag Roughness while the answer arrives. **Apply glossy blue glaze** sets the whole
   look, and Ctrl+Z takes it back. **Pin these controls** keeps the sliders at the top of the sidebar, and **Add a metallic
   slider** plays the edit that follows. Pick **Clay Sculpt** and edit its surface, then switch back to **Mug**. Opening
   another file locks the pinned controls until you enable them there.
3. **Replay an example** loads a different panel. Try **Simplify and denoise** and compare the largest mesh,
   samples and denoising with Blender. Use **Re-scan scene** after other edits. Undo refreshes the queries.
   In the turntable example, wait for the slider repair and choose **Build turntable**.

[Developer guide and component map](docs/adoption.md)

To build the zip yourself instead of downloading it, create the environment first (Python 3.11 or later):

```bash
python -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python scripts/build_extension.py --blender /path/to/blender   # writes dist/blender_lang-1.4.0.zip
```

On Windows, put the Blender path in quotes, for example `--blender "C:\Program Files\Blender Foundation\Blender 4.2\blender.exe"`.

**Connect a model** in **Edit › Preferences › Add-ons › Blender Lang** (Blender lists extensions with the add-ons).
The extension asks for network access (to reach the model), files (to save and replay recordings) and the clipboard:

| Provider | Setting |
|---|---|
| OpenUI Gateway (the default) | base URL `https://api.thesys.dev/v1`, model `google/gemini-3.6-flash-free`, a key from [console.thesys.dev/keys](https://console.thesys.dev/keys) or the `THESYS_API_KEY` environment variable |
| Ollama | base URL `http://localhost:11434/v1`, model `qwen3:8b` or any model you pulled, no key |
| Any OpenAI-compatible service | its base URL, model and key (LM Studio: `http://localhost:1234/v1`, no key) |

**Connect makers** in the same preferences, under **Make new things**: a key from
[app.monid.ai](https://app.monid.ai) (or the `MONID_API_KEY` environment variable) and the most one run may cost. Then ask
for something the scene does not have.

**Develop** (Python 3.11 or later; Node 24 for the differential tests):

```bash
python -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
npm ci --prefix tools/reference   # the TypeScript reference, for the differential test
pytest --cov                    # core, conformance and differential tests, with coverage
python scripts/build_extension.py --blender /path/to/blender   # dist/blender_lang-1.4.0.zip
python scripts/blender_tests.py --blender /path/to/blender
```

## Layout

```
src/openui_lang/        the language core: parser, evaluator, runtime, prompt (no Blender, no dependency)
extension/blender_lang/ the Blender extension: engine adapter, render/, scene/, ui/, recorded examples
tests/core/             ported lang-core tests and the official conformance suites
tests/differential/     the same programs through Python and the TypeScript reference, frame by frame
tests/extension/        tests of the extension's Python modules: the Monid client, bar stacks, the default library
tests/blender/          tests that run inside Blender on the installed extension
tools/reference/        Node scripts that produce the reference results
```

## License

MIT, see [LICENSE](LICENSE). `src/openui_lang` is a port of `@openuidev/lang-core` and `tests/fixtures/openui-1.0`
is copied from the OpenUI repository, both under Thesys's MIT license
([`LICENSE-THESYS`](src/openui_lang/LICENSE-THESYS)). The gallery's pictures are CC0 models from Poly Haven. The
cactus was made for this project by Tripo, through Monid.
