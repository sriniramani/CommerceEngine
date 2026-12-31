import assert from "node:assert/strict";
import { test } from "node:test";
import { checkProduct, checkStoryboard } from "@ads/script-engine/claims.ts";
import { claudeWriter, generateStoryboard, templateWriter } from "@ads/script-engine/generate-storyboard.ts";
import type { Storyboard } from "@ads/script-engine/schemas.ts";
import { findGaps } from "@ads/intel-worker/scout.ts";
import { brand, product } from "./helpers.ts";

const p = product();
const good = () => templateWriter(p, brand(), null, []);
const change = async (f: (b: Storyboard) => void) => { const b = await good(); f(b); return checkStoryboard(b, p); };

test("the offline script passes", async () => assert.deepEqual(checkStoryboard(await good(), p), []));

for (const [name, text, want] of [
  ["a treatment word", "It treats tired muscles.", /treatment word: "treats"/],
  ["a disease", "Made for people with insomnia.", /disease: "insomnia"/],
  ["another form of the word", "A natural remedy.", /treatment word: "remedy"/],
  ["a claim without proof", "Clinically proven.", /can't prove: "clinically proven"/],
  ["an absorption claim", "4x absorption.", /says 4, which is not/],
  ["a discount", "Now 20% off.", /20% off/],
  ["a number from nowhere", "Now with 500 milligrams.", /says 500/],
  ["a benefit that is not approved", "It helps you sleep.", /health claim that is not on the approved list/],
] as const) test(`the firewall stops ${name}`, async () => {
  assert.match((await change((b) => { b.scenes[1]!.voiceover = text; })).join(" "), want);
  assert.match((await change((b) => { b.phoneCallToAction = text; })).join(" "), want, "the phone line is checked too");
  assert.match((await change((b) => { b.scenes[3]!.subheadline = text; })).join(" "), want, "so are the words on screen");
});

test("a reworded claim, a missing source and a greeting are stopped", async () => {
  assert.match((await change((b) => { b.scenes[2]!.voiceover = "Magnesium helps nerves and muscles."; })).join(" "), /rewords the approved claim/);
  assert.match((await change((b) => { b.scenes[2]!.evidenceId = null; })).join(" "), /without showing its source/);
  assert.match((await change((b) => { b.scenes[1]!.evidenceId = "pmid-31221294"; })).join(" "), /not on file/);
  assert.match((await change((b) => { b.scenes[0]!.voiceover = "Hey guys, check this."; })).join(" "), /greeting/);
  assert.match((await change((b) => { b.scenes[0]!.voiceover = "word ".repeat(12); })).join(" "), /12 words for 3 seconds/);
  assert.match((await change((b) => { b.scenes.pop(); })).join(" "), /4 scenes, not 3/);
});

test("a claim that its source doesn't say blocks the product", async () => {
  const bad = structuredClone(p);
  bad.approvedClaims[0]!.text = "supports deep sleep";
  assert.equal(checkProduct(bad).length, 1);
  await assert.rejects(generateStoryboard(bad, brand(), null), /product record is not ready/);
});

test("a bad draft goes back with its problems, and three bad drafts are an error", async () => {
  const seen: string[][] = [];
  const write = async (_p: unknown, _b: unknown, _c: unknown, problems: string[]) => {
    seen.push(problems);
    const b = await good();
    if (seen.length === 1) b.scenes[1]!.voiceover = "It cures everything.";
    return b;
  };
  const got = await generateStoryboard(p, brand(), null, { write, name: "fake" });
  assert.equal(got.attempts, 2);
  assert.match(seen[1]!.join(), /cures/);
  let calls = 0;
  const never = async () => { calls++; const b = await good(); b.scenes[0]!.headline = "The cure"; return b; };
  await assert.rejects(generateStoryboard(p, brand(), null, { write: never, name: "fake" }), /after 3 drafts/);
  assert.equal(calls, 3);
});

test("the Claude writer sends the record as data and refuses a cut-off reply", async () => {
  const board = await good();
  let sent: any;
  const client = (stop_reason: string) => ({ beta: { messages: { parse: async (x: unknown) => { sent = x; return { stop_reason, parsed_output: board }; } } } }) as any;
  assert.deepEqual(await claudeWriter(client("end_turn"))(p, brand(), null, ["Scene 1 is wrong."]), board);
  assert.equal(sent.model, "claude-opus-5-6");
  assert.match(sent.messages[0].content, /<record>.*Scene 1 is wrong/s);
  assert.ok(!sent.system[0].text.includes(p.sku), "the cached part is the same for every SKU");
  await assert.rejects(claudeWriter(client("max_tokens"))(p, brand(), null, []), /max_tokens/);
});

test("gaps come from the transcript only", () => {
  assert.equal(findGaps("Magnesium. 500 mg in every serving.", p).length, 3);
  assert.deepEqual(findGaps(null, p), []);
});
