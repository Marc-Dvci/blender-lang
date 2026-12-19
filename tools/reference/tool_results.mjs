// What lang-core's extractToolResult takes from each MCP tool result, for
// tests/differential/test_reference_parity.py.
//
// Usage: node tools/reference/tool_results.mjs <results.json>
//
// Prints one JSON list: {"value": ...} for each result, or {"error": <the tool's error text>}.
import fs from "node:fs";
import { extractToolResult, McpToolError } from "@openuidev/lang-core";

const results = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const out = results.map((result) => {
  try {
    const value = extractToolResult(result);
    return { value: value === undefined ? null : value };
  } catch (error) {
    if (error instanceof McpToolError) return { error: error.message };
    return { crash: String(error) };
  }
});
process.stdout.write(JSON.stringify(out));
