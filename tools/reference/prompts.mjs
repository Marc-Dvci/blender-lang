// Writes the reference system prompts that tests/core/test_prompt_parity.py compares against.
// Usage: node tools/reference/prompts.mjs <library.json> <out-dir>
import fs from "node:fs";
import path from "node:path";
import { generateSystemPrompt } from "@openuidev/lang-core";

const [libraryPath, outDir] = process.argv.slice(2);
const library = JSON.parse(fs.readFileSync(libraryPath, "utf8"));

const tools = [
  "list_objects",
  {
    name: "scene_stats",
    description: "Counts objects, vertices and faces in the scene",
    inputSchema: { type: "object", properties: { selected_only: { type: "boolean" } } },
    outputSchema: { type: "object", properties: { objects: { type: "number" } } },
  },
];

const cases = {
  "default": {},
  "bindings": { bindings: true },
  "tools": { tools },
  "tools-no-builtins": { tools, builtinFunctions: false },
  "edit-mode": { editMode: true },
  "inline-mode": { inlineMode: true },
  "everything": {
    tools,
    editMode: true,
    preamble: "You are an assistant inside a 3D app.",
    examples: ['root = Stack([t])\nt = Text("Hello")'],
    toolExamples: ['q = Query("list_objects", {}, [])'],
    additionalRules: ["Keep answers short."],
  },
};

fs.mkdirSync(outDir, { recursive: true });
for (const [name, options] of Object.entries(cases)) {
  const prompt = generateSystemPrompt({ library, promptOptions: options });
  fs.writeFileSync(path.join(outDir, `${name}.options.json`), JSON.stringify(options, null, 2) + "\n");
  fs.writeFileSync(path.join(outDir, `${name}.txt`), prompt);
}
console.log(`wrote ${Object.keys(cases).length} prompts to ${outDir}`);
