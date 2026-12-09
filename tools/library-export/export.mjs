// Exports OpenUI's default component library (@openuidev/react-ui openuiLibrary) as a LibrarySpec,
// with its prompt options and the system prompt the reference implementation generates from them.
// Blender Lang renders this library natively; tests/extension/test_default_library.py checks that
// the Python prompt generator reproduces the reference prompt byte for byte.
//
// Usage (from this folder): npm install && node export.mjs <out-dir>
import fs from "node:fs";
import path from "node:path";
import { generateSystemPrompt } from "@openuidev/react-lang";
import { openuiLibrary, openuiPromptOptions } from "@openuidev/react-ui/genui-lib";

const outDir = process.argv[2] ?? ".";
fs.mkdirSync(outDir, { recursive: true });
const spec = openuiLibrary.toSpec();
fs.writeFileSync(path.join(outDir, "openui-library.spec.json"), JSON.stringify(spec, null, 1));
fs.writeFileSync(path.join(outDir, "openui-prompt-options.json"), JSON.stringify(openuiPromptOptions, null, 1));
fs.writeFileSync(
  path.join(outDir, "openui-system-prompt.txt"),
  generateSystemPrompt({ library: spec, promptOptions: openuiPromptOptions }),
);
console.log(`${Object.keys(spec.components).length} components -> ${outDir}`);
