// What JavaScript itself answers for the value rules OpenUI Lang takes from ECMA-262 (spec section 3.1:
// "Clients in other languages MUST reproduce them"), for tests/differential/test_js_semantics.py.
//
// Usage: node tools/reference/js_semantics.mjs <cases.json>
//
// cases.json is a list of [op, ...args]; the answers are printed as one JSON list. Numbers travel as {"n": "<text>"} so that NaN, the infinities
// and -0 survive JSON; the text is read with Number(). Each result is encoded the same way.
import fs from "node:fs";

const [casesPath] = process.argv.slice(2);

const decode = (v) => {
  if (Array.isArray(v)) return v.map(decode);
  if (v && typeof v === "object") {
    if (Object.keys(v).length === 1 && typeof v.n === "string") return v.n === "-0" ? -0 : Number(v.n);
    return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, decode(x)]));
  }
  return v;
};

const encode = (v) => {
  if (typeof v === "number") return { n: Object.is(v, -0) ? "-0" : String(v) };
  return v;
};

// ECMA-402 defines localeCompare with no arguments as a comparison by `new Intl.Collator()`; one collator
// serves every case instead of a new one per call.
const collator = new Intl.Collator();

const OPS = {
  numberToString: (x) => String(x),
  stringToNumber: (s) => Number(s),
  parseFloat: (s) => parseFloat(s),
  toFixed: (x, digits) => x.toFixed(digits),
  round: (x) => Math.round(x),
  looseEquals: (a, b) => a == b, // eslint-disable-line eqeqeq
  strictEquals: (a, b) => a === b,
  objectIs: (a, b) => Object.is(a, b),
  truthy: (v) => !!v,
  typeof: (v) => typeof v,
  string: (v) => String(v),
  trim: (s) => s.trim(),
  localeCompare: (a, b) => Math.sign(collator.compare(a, b)),
  stringify: (v) => JSON.stringify(v),
  regexTest: (pattern, value) => new RegExp(pattern).test(value),
  urlValid: (value) => {
    try {
      new URL(value);
      return true;
    } catch {
      return false;
    }
  },
};

const cases = JSON.parse(fs.readFileSync(casesPath, "utf8"));
const results = cases.map(([op, ...args]) => {
  try {
    return encode(OPS[op](...args.map(decode)));
  } catch (error) {
    return { error: String(error.name) };
  }
});
process.stdout.write(JSON.stringify(results));
