# Blender Lang

[![CI](https://github.com/Marc-Dvci/blender-lang/actions/workflows/ci.yml/badge.svg)](https://github.com/Marc-Dvci/blender-lang/actions/workflows/ci.yml)
![OpenUI conformance](https://img.shields.io/badge/OpenUI_conformance-59%2F59_%2B_12%2F12-2ea44f)
![Blender](https://img.shields.io/badge/Blender-4.2_LTS_to_5.2-e87d0d)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

<p align="center">
  <img src="docs/glaze.gif" width="860" alt="In Blender, the question 'Make the mug glossy blue ceramic' streams into the sidebar as a native panel: a material preview, a colour wheel and roughness, clear coat and IOR sliders bound to the mug's material. Apply turns the mug blue, the roughness slider changes its gloss, and Ctrl+Z puts it back.">
</p>

**Blender Lang is an OpenUI renderer for Blender: a model's answer, written in OpenUI Lang, streams into the 3D
Viewport's sidebar as native Blender panels whose sliders, fields and buttons act on the open scene.**

[Run it](#run-it) · [For judges](#for-judges) · [How it works](#how-it-works) · [Evidence](#evidence) ·
[Components](#every-component-native) · [Safety](#what-an-answer-can-and-cannot-do)

| | |
|---|---|
| Track | Renderer (Firestarter): a stack with no OpenUI renderer until now |
| Built with | OpenUI Lang 1.1, a Python port of `@openuidev/lang-core` 1.3.0, Blender's Python API (`bpy`) |
| Spec coverage | 59/59 program and 12/12 interaction conformance cases; all 82 components of OpenUI's default library, plus 6 Blender ones |
| Streaming | the whole answer re-parsed, evaluated and laid out after every chunk: 3.9 ms median per frame |
| Runs on | Blender 4.2 LTS to 5.2; pure Python, nothing to install beyond Blender |

> [!TIP]
> No key needed to try it: install the extension, open the sidebar's **OpenUI** tab and pick **Replay a recorded
> answer**. Recorded answers stream at the timing the model produced them.

## For judges

| Criterion | Where to look |
|---|---|
| **Spec coverage** | [`src/openui_lang`](src/openui_lang): the language core, ported module by module, passes the official fixtures unchanged ([`test_conformance.py`](tests/core/test_conformance.py), [`test_conformance_interactions.py`](tests/core/test_conformance_interactions.py)) and matches the TypeScript reference after every chunk of 978 streamed cases ([`tests/differential`](tests/differential/test_reference_parity.py)). All 88 components draw natively: [`render/components`](extension/blender_lang/render/components), checked by [`test_every_library_component_has_a_native_draw_function`](tests/blender/test_extension.py#L94) |
| **Streaming quality** | Immediate mode on both sides: [`render/draw.py`](extension/blender_lang/render/draw.py) draws the latest partial tree on every redraw, so nothing is diffed and no widget goes stale. The network runs on a thread ([`llm.py`](extension/blender_lang/llm.py#L104)), OpenUI's async runtime on an asyncio loop stepped from `bpy.app.timers` ([`loop.py`](extension/blender_lang/loop.py#L55-L75)). Controls stay disabled until the answer ends; typed values survive every re-parse ([`render/fields.py`](extension/blender_lang/render/fields.py#L72)) |
| **The code** | A standard Blender extension ([`blender_manifest.toml`](extension/blender_lang/blender_manifest.toml)) built from Blender's own idioms: `Panel`, `Operator`, `PropertyGroup`, `AddonPreferences`, `UILayout`. One adapter, [`engine.py`](extension/blender_lang/engine.py), is the only module that talks to the language core. The core is typed (`mypy --strict`), everything is linted and formatted with ruff, and CI runs 378 core tests and 22 in-Blender tests on Blender 4.2 and 5.2 ([`ci.yml`](.github/workflows/ci.yml)) |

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
   may bind to. The system prompt comes from the same function as OpenUI's own (`generate_system_prompt`), applied
   to OpenUI's default library spec plus a Blender group ([`library/blender.py`](extension/blender_lang/library/blender.py)).
2. **The answer streams in.** Each chunk goes into the answer's OpenUI runtime (the core's headless renderer
   driver) and the panel redraws its latest tree. A statement that is still arriving draws what it has.
3. **Controls act on the scene.** `Prop` and `ColorWheel` draw the same field Blender's own editors draw for that
   property. Forms, sliders and `$bindings` are native properties whose getters and setters read and write OpenUI's
   state store, so the store stays the single source of truth. Buttons run OpenUI action plans; `@Run` calls the
   scene tools in [`scene/tools.py`](extension/blender_lang/scene/tools.py), each one an undo step.
4. **A finished answer is checked, then repaired.** [`engine.problems`](extension/blender_lang/engine.py#L191)
   collects OpenUI's parse and runtime errors and what only Blender can check: a bound path that does not resolve,
   a material or object that does not exist, an operator outside the allowlist, a `Query` or `Mutation` naming a tool
   the scene does not have, and state read as a list (`$frames[0]`) but declared as one value (`$frames = 120`),
   which a slider shows as "null" until it first moves. If there are any, the session asks the model for only the broken statements in OpenUI's
   edit mode and merges them into the answer in place ([`session.py`](extension/blender_lang/session.py#L224-L254)).

### How OpenUI is used

| OpenUI piece | Where it does the work |
|---|---|
| OpenUI Lang 1.1 grammar, streaming parser, evaluator | [`src/openui_lang/parser`](src/openui_lang/parser), [`src/openui_lang/runtime`](src/openui_lang/runtime) |
| Default component library (82 components) and its prompt | shipped unchanged as [`data/openui-library.spec.json`](extension/blender_lang/data/openui-library.spec.json); prompt from `generate_system_prompt` |
| State, `$bindings`, `@Set`, `@Reset`, forms and validation | OpenUI's store behind native Blender properties ([`render/fields.py`](extension/blender_lang/render/fields.py)) |
| `Query`, `Mutation`, `@Run` | scene tools ([`scene/tools.py`](extension/blender_lang/scene/tools.py)): 5 queries, 8 mutations |
| `@ToAssistant`, `@OpenUrl`, library actions | [`session.on_action`](extension/blender_lang/session.py) |
| Edit mode and `mergeStatements` | self-repair and refinements ([`engine.merge`](extension/blender_lang/engine.py)) |

## Every component, native

<img src="docs/gallery.png" width="860" alt="Eight sidebar captures from Blender: tabs, steps and a carousel; markdown, callouts, a code block and images; tables; bar, line, area and radar charts; a form with inputs, a slider, checkboxes, radio buttons and chips; tags and lists; card blocks with metrics; and the Blender group with a material preview, a colour wheel and material inputs.">

| Group | Components | Drawn with |
|---|---|---|
| Layout (10) | Stack, Tabs, Accordion, Steps, Carousel, Separator, Modal… | `column`/`row`, expanded enums, `layout.panel()` sub-panels, boxes |
| Content (11) | Card, TextContent, MarkDownRenderer, Callout, Image, CodeBlock… | collapsible sub-panels, wrapped labels, `bpy.utils.previews` images |
| Tables (3) | Table, Col, EditableTable | aligned grid rows; editable cells are native properties |
| Charts (13) | Bar, Line, Area, Radar, Pie, Scatter, Radial… | horizontal bars and radial charts as native progress widgets; the rest drawn with numpy in the theme's palette, legends native |
| Forms (19) | Form, Input, Select, DatePicker, Slider, CheckBoxGroup, RadioGroup, Chips… | `PropertyGroup` properties bound to OpenUI state, validation on submit |
| Buttons (3), Data (6), Cards (17) | Button, IconButton, TagBlock, EntityList, Snippet, Overview, Composite cards… | operators carrying the action plan, icons mapped to Blender's icon set |
| **Blender (6)** | Prop, ColorWheel, MaterialPreview, MaterialInputs, SceneObject, OperatorButton | the real property, Blender's material preview, an allowlist of 19 operators |

The full program is [`examples/gallery.oui`](extension/blender_lang/examples/gallery.oui); the test
[`test_gallery_of_all_components_draws_natively`](tests/blender/test_extension.py#L109) draws it in Blender.

## What an answer can and cannot do

- **No code runs from an answer.** Paths are resolved by Blender's own RNA path resolver from named roots
  (`object`, `material`, `scene`, `render`, `world`, `camera`, and collections such as `objects['Name']`), never by
  `eval` ([`scene/paths.py`](extension/blender_lang/scene/paths.py#L134)). Only RNA properties are reachable, so a
  binding can do exactly what the same field in Blender's own UI could do.
- **Operators come from an allowlist** of 19 (shading, origins, apply modifier, view, camera, render)
  ([`render/components/blender.py`](extension/blender_lang/render/components/blender.py)).
- **Every change is one undo step.** Buttons run inside an operator with `UNDO`, and each tool pushes its own step.
- **Nothing is sent without a key.** With no key set, a question shows where to add one instead of calling the
  service ([`test_asking_without_a_key_says_what_to_do_and_sends_nothing`](tests/blender/test_extension.py#L299)).

## Evidence

| Measure | Result | Reproduce |
|---|---|---|
| Official conformance fixtures, copied unchanged | 59/59 program cases, 12/12 interaction cases | `pytest tests/core/test_conformance.py tests/core/test_conformance_interactions.py` |
| lang-core's own tests, ported | 376 tests in `tests/core` pass: the conformance cases, 7/7 prompt-parity files and every lang-core unit test in scope | `pytest tests/core` |
| Differential test against `@openuidev/lang-core` (Node) | 163 programs from the fixtures, docs and spec; 978 cases (whole, streamed in random chunks, cut off); 6,536 frames compared after every chunk; 0 mismatches, with both the fixture library and the default library | `npm ci --prefix tools/reference && pytest tests/differential` ([report](tests/differential/report-default.json)) |
| In-Blender tests | 22 pass on Blender 4.2.23 LTS and 5.2.1 | `python scripts/blender_tests.py --blender <path to blender>` |
| Streaming cost | the 8,653-character gallery program streamed in 23-character chunks: 377 frames, each re-parsed, evaluated and laid out; median 3.9 ms, p95 8.1 ms on Blender 5.2.1 | same command ([report](tests/blender/streaming-report.json)) |

The four recorded answers in [`examples`](extension/blender_lang/examples) were produced by `qwen3.8-flash` through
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
| Self-repair names what is wrong: paths, objects, operators, tools, state shapes | `test_problems_name_the_statements_a_repair_must_fix`, `test_problems_catch_tools_and_properties_the_scene_does_not_have`, `test_problems_catch_state_read_as_a_list_but_declared_as_one_value` |
| The recorded answers, repairs merged, leave nothing to repair | `test_the_recorded_answers_have_no_problem_left_to_repair` |
| No key: nothing is sent and the panel says what to do | `test_asking_without_a_key_says_what_to_do_and_sends_nothing`, `test_a_refused_key_reads_as_one_sentence_not_json` |
| A recording replays with its chunks | `test_recorded_answer_replays_with_its_chunks` |

</details>

## Run it

**Install** (Blender 4.2 or later): download `blender_lang-1.0.0.zip` from the
[latest release](https://github.com/Marc-Dvci/blender-lang/releases/latest), then in Blender **Edit › Preferences ›
Get Extensions › ▾ › Install from Disk**. Press <kbd>N</kbd> in the 3D Viewport and open the **OpenUI** tab.

**Try it with no key:** open [`examples/studio.blend`](examples/studio.blend) (saved with Blender 5.2; for 4.2, build
it with `blender -b --factory-startup -P scripts/build_demo_scene.py -- studio.blend`), select the mug and pick
**Replay a recorded answer**.

**Connect a model** in the extension's preferences:

| Provider | Setting |
|---|---|
| OpenUI Gateway | a key from [console.thesys.dev/keys](https://console.thesys.dev/keys) (free models included), or `THESYS_API_KEY` |
| Ollama, LM Studio | runs on your machine, no key |
| Any OpenAI-compatible service | base URL, model and key |

**Develop** (Python 3.11 or later; Node 22 for the differential test):

```bash
python -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest                          # core, conformance and (with Node) differential tests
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
