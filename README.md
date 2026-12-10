# Blender Lang

[![CI](https://github.com/Marc-Dvci/blender-lang/actions/workflows/ci.yml/badge.svg)](https://github.com/Marc-Dvci/blender-lang/actions/workflows/ci.yml)
![OpenUI conformance](https://img.shields.io/badge/OpenUI_conformance-59%2F59_%2B_12%2F12-2ea44f)
![Blender](https://img.shields.io/badge/Blender-4.2_LTS_to_5.2-e87d0d)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

<p align="center">
  <a href="https://youtu.be/mznGFhJC00s"><img src="docs/film.png" width="860" alt="The Blender Lang demo film: a question streams into Blender's sidebar as a native panel bound to the mug's material, a scene query fills a table and a chart, a turntable answer repairs itself in OpenUI's edit mode, then the conformance and streaming figures. Play button: watch it on YouTube."></a>
</p>
<p align="center"><a href="https://youtu.be/mznGFhJC00s">Watch the demo film</a> (1 min 52 s)</p>

**Blender Lang is an OpenUI renderer for Blender: a model's answer, written in OpenUI Lang, streams into the 3D
Viewport's sidebar as native Blender panels whose sliders, fields and buttons act on the open scene.**

[Film](https://youtu.be/mznGFhJC00s) · [Run it](#run-it) · [For judges](#for-judges) · [How it works](#how-it-works) · [Evidence](#evidence) ·
[Components](#every-component-drawn-in-blender) · [Safety](#what-an-answer-can-and-cannot-do)

<p align="center">
  <img src="docs/glaze.gif" width="860" alt="In Blender, the question 'Make the mug glossy blue ceramic' streams into the sidebar as a native panel: a material preview, a colour wheel and roughness, clear coat and IOR sliders bound to the mug's material. Apply turns the mug blue, the roughness slider changes its gloss, and Ctrl+Z puts it back.">
</p>

| | |
|---|---|
| Track | Renderer (Firestarter): a stack with no OpenUI renderer until now |
| Built with | OpenUI Lang 1.1, a Python port of `@openuidev/lang-core` 1.3.0, Blender's Python API (`bpy`) |
| Spec coverage | 59/59 program and 12/12 interaction conformance cases; all 82 components of OpenUI's default library, plus 6 Blender ones |
| Streaming | after every chunk: the pending statement re-parsed, the whole answer evaluated and the panel's draw code run: median 3.52 ms on Blender 5.2.1 LTS, 3.26 ms on 4.2.23 LTS |
| Runs on | Blender 4.2 LTS and later; in-Blender tests on 4.2.23 LTS and 5.2.1 LTS, in CI on Linux and in local runs on Windows; pure Python, nothing to install beyond Blender |

> [!TIP]
> No key needed to try it: install the extension, open the sidebar's **OpenUI** tab and pick **Replay a recorded
> answer**. Recorded answers stream at the timing the model produced them.

## For judges

| Criterion | Where to look |
|---|---|
| **Spec coverage** | [`src/openui_lang`](src/openui_lang): the language core, ported module by module, passes the official fixtures unchanged ([`test_conformance.py`](tests/core/test_conformance.py), [`test_conformance_interactions.py`](tests/core/test_conformance_interactions.py)) and matches the TypeScript reference after every chunk on 978 cases ([`tests/differential`](tests/differential/test_reference_parity.py)). All 88 components draw in Blender's own UI: [`render/components`](extension/blender_lang/render/components), checked by [`test_every_library_component_has_a_native_draw_function`](tests/blender/test_extension.py#L102) |
| **Streaming quality** | Immediate mode on both sides: the streaming parser keeps completed statements and re-parses only the one still arriving, and [`render/draw.py`](extension/blender_lang/render/draw.py) builds the panel from the latest tree on every redraw Blender makes, so no widget tree is diffed and no widget goes stale. The network runs on a thread ([`llm.py`](extension/blender_lang/llm.py#L72-L76)), OpenUI's async runtime on an asyncio loop stepped from `bpy.app.timers` ([`loop.py`](extension/blender_lang/loop.py#L55-L79)); the chunks that arrive within one step (1/60 s) are evaluated together, then the sidebar is redrawn. Fields, sliders and scene properties work while the answer streams, and what the user sets survives every re-parse ([`render/fields.py`](extension/blender_lang/render/fields.py#L150), [`test_a_field_works_while_the_answer_streams_and_keeps_its_value`](tests/blender/test_extension.py#L221)); buttons that run an action plan wait for the whole answer, since a plan can name statements still to come |
| **The code** | A standard Blender extension ([`blender_manifest.toml`](extension/blender_lang/blender_manifest.toml)) built from Blender's own idioms: `Panel`, `Operator`, `PropertyGroup`, `AddonPreferences`, `UILayout`. One adapter, [`engine.py`](extension/blender_lang/engine.py), runs the language core for the panel (library, prompt, runtime, state and actions); what only Blender can check about an answer is in [`checks.py`](extension/blender_lang/checks.py). The core is type-checked by mypy in strict mode ([`pyproject.toml`](pyproject.toml)), everything is linted and formatted with ruff, and CI runs 378 tests (376 core and conformance, 2 differential) and 33 in-Blender tests on Blender 4.2 and 5.2 ([`ci.yml`](.github/workflows/ci.yml)) |

## See it work

| Why is this scene slow? | Make a turntable of the mug |
|---|---|
| <img src="docs/slow-render.gif" width="300" alt="The sidebar streams KPI tiles, a table and a bar chart of the heaviest meshes, filled by a live scene query. Decimate drops the sculpt from 503,808 to 87,537 faces in the same table, and the denoise button drops the samples from 4096 to 256."> | <img src="docs/turntable.gif" width="520" alt="A turntable form streams in. The answer declared its sliders as single numbers; the panel shows Fixing 4 while edit mode rewrites those four statements. The sliders for frames, radius, height and lens move, Build turntable adds a camera on an orbit, and the viewport plays the orbit through the new camera."> |
| A [`Query`](extension/blender_lang/scene/tools.py) reads the scene into a table and a chart; each fix is a `Mutation` and one undo step | Self-repair in edit mode fixes the sliders' state; sliders write OpenUI state through native Blender properties; the button runs `make_turntable` |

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
   scene tools in [`scene/tools.py`](extension/blender_lang/scene/tools.py), each one an undo step.
4. **A finished answer is checked, then repaired.** [`checks.problems`](extension/blender_lang/checks.py)
   collects OpenUI's parse and runtime errors and what only Blender can check: a bound path that does not resolve,
   a material or object that does not exist, an operator outside the allowlist, a `Query` or `Mutation` naming a tool
   the scene does not have, and state read as a list (`$frames[0]`) but declared as one value (`$frames = 120`),
   which a slider shows as "null" until it first moves. If there are any, the session asks the model once for only the broken statements in OpenUI's
   edit mode and merges them into the answer in place ([`session.py`](extension/blender_lang/session.py)). A fresh check
   after the repair decides what the panel reports: each problem it no longer finds counts as fixed, and any it
   still finds is reported as left.

### How OpenUI is used

| OpenUI piece | Where it does the work |
|---|---|
| OpenUI Lang 1.1 grammar, streaming parser, evaluator | [`src/openui_lang/parser`](src/openui_lang/parser), [`src/openui_lang/runtime`](src/openui_lang/runtime) |
| Default component library (82 components) and its prompt | shipped unchanged as [`data/openui-library.spec.json`](extension/blender_lang/data/openui-library.spec.json); prompt from `generate_system_prompt` |
| State, `$bindings`, `@Set`, `@Reset`, forms and validation | OpenUI's store behind native Blender properties ([`render/fields.py`](extension/blender_lang/render/fields.py)) |
| `Query`, `Mutation`, `@Run` | scene tools ([`scene/tools.py`](extension/blender_lang/scene/tools.py)): 5 queries, 8 mutations |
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
[`test_gallery_of_all_components_draws_natively`](tests/blender/test_extension.py#L117) draws it in Blender.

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
- **Scene changes are undo steps.** Buttons run inside an operator with `UNDO`, each scene tool pushes its own step,
  and an allowed Blender operator keeps its own undo behaviour.
- **No action is dropped in silence.** An action the panel does not run is named in the panel.
- **Links open only on the web.** `@OpenUrl` opens `http` and `https` links; a file or app link from an answer is
  refused and the panel says so. Images load only from `http` and `https` links, into a cache in the system's temp
  folder; an image given as a file path is shown as its text.
- **Stop means stop.** Text still on its way when Stop is pressed is dropped, whether it comes from the model or from
  a recorded answer, and Clear does the same. A stopped or failed answer is not sent back to the model with the next
  question.
- **Nothing goes to a hosted model service without a key.** With no key set, a question shows where to add one
  instead of calling the service (a model on this machine, such as Ollama, needs none) ([`test_asking_without_a_key_says_what_to_do_and_sends_nothing`](tests/blender/test_extension.py#L445)).

## Evidence

| Measure | Result | Reproduce |
|---|---|---|
| Official conformance fixtures: `spec/fixtures/1.0` of thesysdev/openui at commit `ac5a1fb` (9 Dec 2026), byte-identical to upstream with its numbering gaps; the language spec (version 1.1) names this suite as the one a client passes | 59/59 program cases (58 with an expected result, 1 validation case), 12/12 interaction cases (the 12 `interactions.json` files: 9 action and 3 state fixtures) | `pytest tests/core/test_conformance.py tests/core/test_conformance_interactions.py` |
| lang-core's own tests, ported | 376 tests in `tests/core` pass: the conformance cases, 7/7 prompt-parity files and every lang-core unit test in scope | `pytest tests/core` |
| Differential test against `@openuidev/lang-core` (Node) | 163 programs from the fixtures, docs and spec, each run whole, streamed in random chunks, and cut off mid-statement: 978 cases; 6,536 frames compared after every chunk; 0 mismatches, with both the fixture library and the default library | `npm ci --prefix tools/reference && pytest tests/differential` ([report](tests/differential/report-default.json)) |
| In-Blender tests | 33 pass on Blender 4.2.23 LTS and 5.2.1 LTS | `python scripts/blender_tests.py --blender <path to blender>` |
| Streaming cost | the 8,847-character gallery program streamed in 23-character chunks: 385 frames, each with the pending statement re-parsed, the answer evaluated and the panel's draw code run; median 3.52 ms (p95 7.45) on Blender 5.2.1 LTS, median 3.26 ms (p95 13.39) on 4.2.23 LTS, run headless (`blender -b`, which has no window, so the panel draws into a recorded layout) on Windows | same command ([report](tests/blender/streaming-report.json)) |

The four recorded answers in [`examples`](extension/blender_lang/examples) were produced by Alibaba Model Studio's
`qwen3.8-flash` through
the extension on the demo scene, with their chunk timings; replay plays them back through the same code path. The
turntable answer declared its sliders as single numbers; it carries the edit-mode repair that rewrote those four
statements, and replay streams that repair too.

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
| A recording replays with its chunks | `test_recorded_answer_replays_with_its_chunks` |
| Fields work while the answer streams and keep their values; buttons wait | `test_a_field_works_while_the_answer_streams_and_keeps_its_value` |
| Answers never reach file paths or file-writing operator options, and open and load only web links | `test_answers_cannot_reach_file_paths`, `test_an_answer_opens_only_web_links`, `test_images_load_only_from_web_links` |
| Stop drops the text still on its way and keeps the stopped answer out of the conversation; Stop and Clear end a recorded answer too; a failed answer stays out of the conversation | `test_stop_drops_the_text_still_on_its_way_and_keeps_the_answer_out_of_the_history`, `test_stop_and_clear_also_end_a_recorded_answer`, `test_a_failed_answer_stays_out_of_the_conversation` |
| A date field flags any value that is not a real calendar day | `test_a_date_field_accepts_only_real_calendar_days` |
| An action the panel does not run is named in the panel | `test_an_action_blender_lang_does_not_run_is_shown_not_dropped` |
| A problem counts as fixed only when the fresh check no longer finds it | `test_the_panel_counts_a_problem_as_fixed_only_when_the_fresh_check_no_longer_finds_it` |
| The loop wakes at once for ready work and on time for a timer | `test_the_loop_wakes_at_once_for_ready_work_and_on_time_for_a_timer` |

</details>

## Run it

**Install** (Blender 4.2 or later): download `blender_lang-1.0.0.zip` from the
[latest release](https://github.com/Marc-Dvci/blender-lang/releases/latest), then in Blender **Edit › Preferences ›
Get Extensions › ▾ › Install from Disk**. Press <kbd>N</kbd> in the 3D Viewport and open the **OpenUI** tab.

**Try it with no key:** open [`examples/studio.blend`](examples/studio.blend) (saved with Blender 5.2; for 4.2, build
it with `blender -b --factory-startup -P scripts/build_demo_scene.py -- studio.blend`), select the mug and pick
**Replay a recorded answer**. The menu lists the four recorded questions: *Make the mug glossy blue ceramic* and
*Make a turntable of the mug* act on the mug; *Why is this scene slow to render? Help me fix it* and *Help me light
this product shot* act on the whole scene.

To build the zip yourself instead of downloading it (Python 3.11 or later): `python scripts/build_extension.py --blender <path to blender>`
writes `dist/blender_lang-1.0.0.zip`.

**Connect a model** in **Edit › Preferences › Add-ons › Blender Lang** (Blender lists extensions with the add-ons).
The extension asks for network access (to reach the model), files (to save and replay recordings) and the clipboard:

| Provider | Setting |
|---|---|
| OpenUI Gateway (the default) | base URL `https://api.thesys.dev/v1`, model `google/gemini-3.6-flash-free`, a key from [console.thesys.dev/keys](https://console.thesys.dev/keys) or the `THESYS_API_KEY` environment variable |
| Ollama | base URL `http://localhost:11434/v1`, model `qwen3:8b` or any model you pulled, no key |
| Any OpenAI-compatible service | its base URL, model and key (LM Studio: `http://localhost:1234/v1`, no key) |

**Develop** (Python 3.11 or later; Node 22 for the differential test):

```bash
python -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
npm ci --prefix tools/reference   # the TypeScript reference, for the differential test
pytest                          # core, conformance and differential tests
python scripts/build_extension.py --blender /path/to/blender   # dist/blender_lang-1.0.0.zip
python scripts/blender_tests.py --blender /path/to/blender
```

## Layout

```
src/openui_lang/        the language core: parser, evaluator, runtime, prompt (no Blender, no dependency)
extension/blender_lang/ the Blender extension: engine adapter, render/, scene/, ui/, recorded examples
tests/core/             ported lang-core tests and the official conformance suites
tests/differential/     the same programs through Python and the TypeScript reference, frame by frame
tests/blender/          tests that run inside Blender on the installed extension
tools/reference/        Node scripts that produce the reference results
```

## License

MIT, see [LICENSE](LICENSE). `src/openui_lang` is a port of `@openuidev/lang-core` and `tests/fixtures/openui-1.0`
is copied from the OpenUI repository, both under Thesys's MIT license
([`LICENSE-THESYS`](src/openui_lang/LICENSE-THESYS)). The gallery's pictures are CC0 models from Poly Haven.
