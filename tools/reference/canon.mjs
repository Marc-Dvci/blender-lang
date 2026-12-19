// Canonical results from the reference implementation (@openuidev/lang-core), for differential tests.
//
// Usage: node tools/reference/canon.mjs <library.json> <cases.json> <out.json>
//
// cases.json is a list of { id, program } | { id, chunks } | { id, frames } | { id, program, patch }.
// `chunks` returns the streamed and batch results at the end; `frames` returns one result after
// every chunk (what a renderer draws mid-stream) and the final one.
// The summary follows spec/fixtures/1.0/README.md ("How the tree is summarized") and is the same one
// tests/core/test_conformance.py computes, so the two implementations can be compared case by case. It
// adds `dataSources`, the "where does this come from" view of the program.
import fs from "node:fs";
import * as z from "zod/v4";
import {
  createLibrary,
  createParser,
  createStore,
  createStreamingParser,
  dataSources,
  defineComponent,
  evaluate,
  evaluateRoot,
  markReactive,
  mergeStatements,
} from "@openuidev/lang-core";

const [libraryPath, casesPath, outPath] = process.argv.slice(2);
const spec = JSON.parse(fs.readFileSync(libraryPath, "utf8"));
const schema = spec.schema;

const FUNCTIONS = { Upper: ({ text }) => String(text ?? "").toUpperCase() };

const library = {
  ...createLibrary({
    components: Object.entries(spec.components).map(([name, { signature, description }]) => {
      const bindable = new Set([...signature.matchAll(/(\w+)\??: \$binding</g)].map((m) => m[1]));
      const props = Object.keys(schema.$defs[name].properties ?? {}).map((key) => {
        const s = z.any();
        if (bindable.has(key)) markReactive(s);
        return [key, s];
      });
      return defineComponent({ name, description, props: z.object(Object.fromEntries(props)), component: null });
    }),
    root: spec.root,
  }),
  toJSONSchema: () => schema,
};
const functions = Object.fromEntries(
  Object.entries(schema.functions ?? {}).map(([name, f]) => [name, { ...f, fn: FUNCTIONS[name] }]),
);
const actionParams = Object.fromEntries(
  Object.entries(schema.actions ?? {}).map(([name, a]) => [name, Object.keys(a.params.properties ?? {})]),
);
const json = (v) => (v === undefined ? v : JSON.parse(JSON.stringify(v)));

function summarizeAction(s, ev) {
  switch (s.type) {
    case "continue_conversation":
      return { action: "ToAssistant", args: s.context == null ? [s.message] : [s.message, s.context] };
    case "open_url":
      return { action: "OpenUrl", args: [s.url] };
    case "set":
      return { action: "Set", args: [s.target, ev(s.valueAST) ?? null] };
    case "reset":
      return { action: "Reset", args: s.targets };
    case "run":
      return { action: "Run", args: [s.statementId] };
    default: {
      const params = s.params ?? {};
      const keys = actionParams[s.name] ?? Object.keys(params);
      return { action: s.name, args: keys.map((k) => summarize(params[k], ev)) };
    }
  }
}

function summarize(v, ev) {
  if (v == null || typeof v !== "object") return v ?? null;
  if (Array.isArray(v)) return v.map((x) => summarize(x, ev));
  if (v.type === "element") {
    const props = Object.entries(v.props)
      .map(([k, pv]) => [k, summarize(pv, ev)])
      .filter(([, s]) => s !== null);
    return { type: v.typeName, props: Object.fromEntries(props) };
  }
  if (Array.isArray(v.steps)) return { actions: v.steps.map((s) => summarizeAction(s, ev)) };
  if (v.__reactive === "assign") return { $binding: v.target };
  return Object.fromEntries(Object.entries(v).map(([k, pv]) => [k, summarize(pv, ev)]));
}

function canonical(result) {
  const store = createStore();
  store.initialize(result.stateDeclarations ?? {}, {});
  const ctx = {
    getState: (name) => store.get(name) ?? null,
    resolveRef: (name) => {
      const q = result.queryStatements.find((s) => s.statementId === name);
      if (q) return q.defaultsAST ? evaluate(q.defaultsAST, ctx) : null;
      const m = result.mutationStatements.some((s) => s.statementId === name);
      return m ? { status: "idle", data: null, error: null } : null;
    },
    functions,
    actions: schema.actions,
  };
  const runtimeErrors = [];
  const tree = evaluateRoot(result, { ctx, library, store, errors: runtimeErrors });
  const errors = [...result.meta.errors, ...runtimeErrors].map(({ code, statementId }) => ({
    code,
    statementId: statementId ?? null,
  }));
  return {
    root: json(summarize(tree, (ast) => evaluate(ast, ctx))) ?? null,
    errors,
    unresolved: [...new Set(result.meta.unresolved)].sort(),
    orphans: [...new Set(result.meta.orphaned)].sort(),
    incomplete: result.meta.incomplete,
    state: json(result.stateDeclarations ?? {}),
    sources: json(dataSources(result)) ?? null,
  };
}

const parse = (text) => createParser(schema, spec.root).parse(text);

function run(c) {
  try {
    if (c.frames) {
      // What a renderer draws while the answer streams: the parse after every chunk, then the end.
      const parser = createStreamingParser(schema, spec.root);
      const frames = c.frames.map((chunk) => canonical(parser.push(chunk, false)));
      return { frames, final: canonical(parser.getResult(true)) };
    }
    if (c.chunks) {
      const parser = createStreamingParser(schema, spec.root);
      c.chunks.forEach((chunk, i) => parser.push(chunk, i === c.chunks.length - 1));
      return { streamed: canonical(parser.getResult(true)), batch: canonical(parse(c.chunks.join(""))) };
    }
    if (c.patch !== undefined) {
      const merged = mergeStatements(c.program, c.patch);
      const statements = merged.split("\n").flatMap((l) => /^(\$?\w+)\s*=(?!=)/.exec(l)?.[1] ?? []);
      return { ...canonical(parse(merged)), statements, merged };
    }
    return canonical(parse(c.program));
  } catch (e) {
    return { crash: String(e && e.message ? e.message : e) };
  }
}

const cases = JSON.parse(fs.readFileSync(casesPath, "utf8"));
const out = Object.fromEntries(cases.map((c) => [c.id, run(c)]));
fs.writeFileSync(outPath, JSON.stringify(out, null, 1) + "\n");
console.log(`${cases.length} cases -> ${outPath}`);
