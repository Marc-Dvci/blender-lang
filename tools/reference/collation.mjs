// Writes src/openui_lang/_collation_table.py: the collation weights ICU gives the characters of Latin,
// Greek and Cyrillic text, so that `@Sort` orders strings in Blender as `localeCompare` orders them in a
// browser or in Node.
//
// Usage: node tools/reference/collation.mjs <out.py>
//
// The model is ICU's own: a string is a list of collation elements, each with a letter weight
// (primary), an accent weight (secondary) and a case weight (tertiary); strings compare by their letters
// first, then by their accents, then by their case. An accented character is its letter followed by its
// marks, as Unicode decomposes it (`é` is `e` and U+0301), so only base characters and marks need
// weights. Every weight is read off Intl.Collator: the letters are sorted, and the primary weight
// changes where `sensitivity: "base"` sees a difference; the marks are sorted on a carrier letter; a
// letter with an accent of its own (`ø`) gets the accent weight that falls where ICU puts it. A character
// ICU reads as several letters (`æ` as `ae`, `ϗ` as `και`) is written as those letters, with an accent
// after the first one (`æ` sorts after `äe`) or a case weight that sets it apart from them.
//
// The characters are printable ASCII, Latin-1, Latin Extended-A and B, the IPA extensions, the spacing
// modifiers, the combining marks, Greek, Cyrillic, Latin Extended Additional, the punctuation of U+2010
// to U+205E, the Latin ligatures and the euro sign; any character that decomposes into them is covered too.
import fs from "node:fs";

const [outPath] = process.argv.slice(2);
const RANGES = [
  [0x20, 0x7e],
  [0xa0, 0x24f],
  [0x250, 0x2af],
  [0x2b0, 0x2ff],
  [0x300, 0x36f],
  [0x370, 0x3ff],
  [0x400, 0x4ff],
  [0x1e00, 0x1eff],
  [0x2010, 0x205e],
  [0x20ac, 0x20ac],
  [0xfb00, 0xfb06],
];
const chars = [];
for (const [from, to] of RANGES) {
  for (let c = from; c <= to; c++) {
    const ch = String.fromCodePoint(c);
    if (/\p{L}|\p{N}|\p{P}|\p{S}|\p{Zs}|\p{Cf}|\p{M}/u.test(ch)) chars.push(ch);
  }
}

const base = new Intl.Collator("en-US", { sensitivity: "base" });
const accent = new Intl.Collator("en-US", { sensitivity: "accent" });
const full = new Intl.Collator("en-US");
const isMark = (c) => /\p{M}/u.test(c);
const byFull = (a, b) => full.compare(a, b) || a.codePointAt(0) - b.codePointAt(0);

const ignorable = chars.filter((c) => full.compare(c, "") === 0);

// ─── Marks: accent weights, from 2 (1 is a letter's own, unaccented weight) ───
const CARRIER = "a";
// A mark that changes the letters (U+0363 to U+036F are small letters written above) sorts as a letter.
const letterMarks = chars.filter((c) => isMark(c) && !ignorable.includes(c) && base.compare(CARRIER + c, CARRIER) !== 0);
const marks = chars
  .filter((c) => isMark(c) && !ignorable.includes(c) && !letterMarks.includes(c))
  .sort((x, y) => byFull(CARRIER + x, CARRIER + y));
const markWeights = {};
{
  let w = 1;
  let last = null; // the last mark with an accent weight
  for (const m of marks) {
    if (accent.compare(CARRIER + m, CARRIER) === 0) {
      markWeights[m] = 0; // no accent weight: only case, which this model leaves out
      continue;
    }
    if (last === null || accent.compare(CARRIER + last, CARRIER + m) !== 0) w += 1;
    markWeights[m] = w;
    last = m;
  }
}
const weightedMarks = marks.filter((m) => markWeights[m] > 0);

// The accent weight that puts `c` where ICU puts it among `prefix + mark + suffix`.
function accentWeightBetween(c, prefix, suffix) {
  let below = 1;
  for (const m of weightedMarks) {
    const order = accent.compare(prefix + m + suffix, c);
    if (order === 0) return markWeights[m];
    if (order < 0) below = Math.max(below, markWeights[m]);
  }
  const above = weightedMarks.map((m) => markWeights[m]).filter((w) => w > below);
  return above.length ? (below + Math.min(...above)) / 2 : below + 0.5;
}

// ─── Base characters: those Unicode does not decompose, and those ICU sorts as letters of their own ───
const decomposes = (c) => c.normalize("NFD") !== c;
const atoms = chars.filter((c) => {
  if (letterMarks.includes(c)) return true;
  if (isMark(c) || ignorable.includes(c)) return false;
  if (!decomposes(c)) return true;
  // `й` decomposes, but ICU sorts it as its own letter, not as `и` with a breve.
  return base.compare(c, c.normalize("NFD")[0]) !== 0;
});

// Contractions: two characters ICU reads as one letter (`l·` is `ŀ`, an l with an accent), written as
// the base character they equal.
const contractions = {};
for (const x of atoms) {
  for (const y of atoms) {
    if (base.compare(x + y, x) !== 0) continue;
    const same = atoms.find((c) => [...c].length === 1 && full.compare(c, x + y) === 0);
    if (same !== undefined) contractions[x + y] = same;
  }
}

const countLetters = (m) => [...m].filter((x) => !isMark(x)).length;
const expansions = {};

function expansionOf(c, plain) {
  const lower = c === c.toLowerCase() && c !== c.toUpperCase();
  const cased = (m) => (lower ? m.toLowerCase() : m);
  const candidates = [c.normalize("NFKD"), c.toLowerCase(), cased(c.toUpperCase())];
  for (const form of [...candidates]) candidates.push([...form].filter((x) => !isMark(x)).join(""));
  const asciiLetters = plain.filter((x) => /^[a-z0-9]$/i.test(x));
  for (const a of asciiLetters) for (const b of asciiLetters) candidates.push(cased(a + b));
  for (const m of candidates) {
    // A contraction such as `l·` is one letter, so `ŀ` is not two.
    if (countLetters(m) > 1 && base.compare(m, [...m][0]) !== 0 && base.compare(c, m) === 0) return m;
  }
  return null;
}

function groupsOf(plain) {
  const sorted = [...plain].sort(byFull);
  const groups = [];
  sorted.forEach((c, i) => {
    if (i === 0 || base.compare(sorted[i - 1], c) !== 0) groups.push([]);
    groups[groups.length - 1].push(c);
  });
  return groups;
}

for (const c of atoms) {
  const m = expansionOf(c, atoms);
  if (m) expansions[c] = m;
}
// A letter alone in its group may still be several letters whose first is the letter before it
// (`ʨ` is `tɕ`, `ϗ` is `και`). Search two and three letters until no new one turns up.
for (let round = 0; round < 4; round++) {
  const plain = atoms.filter((c) => !(c in expansions));
  const groups = groupsOf(plain);
  const leaders = groups.map((g) => g[0]);
  let found = 0;
  groups.forEach((group, index) => {
    if (index === 0) return;
    const c = group[0];
    const first = groups[index - 1][0];
    let letters = leaders.find((x) => base.compare(c, first + x) === 0);
    letters = letters === undefined ? undefined : first + letters;
    if (letters === undefined) {
      // The second letter is the last one that does not take `first + x` past `c`.
      const before = leaders.filter((x) => base.compare(first + x, c) < 0).pop();
      const third = before === undefined ? undefined : leaders.find((x) => base.compare(c, first + before + x) === 0);
      if (third !== undefined) letters = first + before + third;
    }
    if (letters === undefined) return;
    // The whole group reads as these letters; each member takes them in its own case.
    for (const member of group) {
      const lower = member === member.toLowerCase() && member !== member.toUpperCase();
      const own = lower ? letters.toLowerCase() : member === member.toUpperCase() ? letters.toUpperCase() : letters;
      const m = [own, letters, letters.toLowerCase(), letters.toUpperCase()].find((x) => base.compare(member, x) === 0);
      if (m !== undefined) {
        expansions[member] = m;
        found += 1;
      }
    }
  });
  if (found === 0) break;
}

// ─── Weights of the base characters ───
const plain = atoms.filter((c) => !(c in expansions));
const groups = groupsOf(plain);
const weights = {};
groups.forEach((group, index) => {
  const leader = group[0];
  // A letter that differs from the group's first only by an accent of its own (`ø` and `o`).
  const accentOf = {};
  for (const c of group) accentOf[c] = accent.compare(c, leader) === 0 ? 0 : accentWeightBetween(c, leader, "");
  let t = 0;
  group.forEach((c, i) => {
    if (i > 0) {
      const prev = group[i - 1];
      if (accentOf[prev] !== accentOf[c]) t = 0;
      else if (full.compare(prev, c) !== 0) t += 1;
    }
    weights[c] = [index + 1, accentOf[c], t];
  });
});

// ─── How an expansion differs from its letters ───
// Level 2: an accent after the first letter, with this weight. Level 3: the case weight of the last
// letter moves half a step toward the side the character sorts on (1 after its letters, -1 before).
const expansionRows = {};
for (const [c, m] of Object.entries(expansions)) {
  const letters = [...m];
  if (accent.compare(c, m) !== 0) {
    expansionRows[c] = [m, 2, 0, accentWeightBetween(c, letters[0], letters.slice(1).join(""))];
  } else {
    expansionRows[c] = [m, 3, full.compare(c, m), 0];
  }
}

// A Python string literal as ruff formats it: double quotes, non-ASCII as \u escapes.
const py = (text) =>
  text.includes('"') && !text.includes("'")
    ? `'${text}'`
    : JSON.stringify(text).replace(/[\u007f-\uffff]/g, (ch) => `\\u${ch.charCodeAt(0).toString(16).padStart(4, "0")}`);
const num = (x) => (Number.isInteger(x) ? String(x) : String(x));
const lines = [
  '"""Collation weights for Latin, Greek and Cyrillic text, as ICU gives them.',
  "",
  "Generated by tools/reference/collation.mjs with " +
    `ICU ${process.versions.icu}, CLDR ${process.versions.cldr}, Unicode ${process.versions.unicode}, locale en-US.`,
  '"""',
  "",
  "# Base character: (letter, accent of its own or 0, case). Letters sort by the first number.",
  "WEIGHTS: dict[str, tuple[int, float, int]] = {",
  ...Object.entries(weights).map(([c, w]) => `    ${py(c)}: (${w.map(num).join(", ")}),`),
  "}",
  "",
  "# Combining mark: its accent weight (0: none).",
  "MARKS: dict[str, float] = {",
  ...marks.map((m) => `    ${py(m)}: ${num(markWeights[m])},`),
  "}",
  "",
  "# Character ICU reads as several letters: (letters, level, side, accent weight); see collation.mjs.",
  "EXPANSIONS: dict[str, tuple[str, int, int, float]] = {",
  ...Object.entries(expansionRows).map(([c, r]) => `    ${py(c)}: (${py(r[0])}, ${r.slice(1).map(num).join(", ")}),`),
  "}",
  "",
  "# Two characters ICU reads as one letter, and the character they equal.",
  "CONTRACTIONS: dict[str, str] = {",
  ...Object.entries(contractions).map(([pair, c]) => `    ${py(pair)}: ${py(c)},`),
  "}",
  "",
  `IGNORABLE = frozenset(${py(ignorable.join(""))})`,
  "",
];
fs.writeFileSync(outPath, lines.join("\n"));
console.log(
  `${Object.keys(weights).length} base characters, ${marks.length} marks, ` +
    `${Object.keys(expansionRows).length} expansions -> ${outPath}`,
);
