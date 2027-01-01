// npm run enhance -- --sku=SUP-0247 --dry-run
import { parseArgs } from "node:util";
import { find, fromFile } from "./catalog.ts";
import { Refused } from "./config.ts";
import { enhance } from "./pipeline.ts";

const USAGE = `npm run enhance -- --sku=SUP-0247 [--dry-run]
npm run enhance -- --file=examples/sample-sku.json [--dry-run]

--sku      a product from the catalog
--file     one product as JSON, in our shape or Shopify's
--dry-run  no web search and no model, so no keys and no cost
--out      the folder for the result (default: output)`;

try {
  const { values: v } = parseArgs({ options: { sku: { type: "string" }, file: { type: "string" }, out: { type: "string" }, "dry-run": { type: "boolean", default: false }, help: { type: "boolean", default: false } } });
  if (v.help || !v.sku === !v.file) { console.log(USAGE); process.exit(v.help ? 0 : 2); }
  const r = await enhance(v.sku ? find(v.sku) : fromFile(v.file!), { dryRun: v["dry-run"], outDir: v.out, onStep: (s) => console.log(`- ${s}`) });
  for (const n of r.notes) console.log(`  Note: ${n}`);
  for (const c of r.changes) console.log(`  Left out (${c.where}): ${c.text.slice(0, 110)} -- ${c.why}`);
  console.log(`\nDraft ready: ${r.folder}\nOpen index.html there, or run "npm start" to review and approve it.`);
} catch (e) {
  console.error(`Stopped: ${e instanceof Refused ? e.message : (e as Error).message}`);
  process.exitCode = 1;
}
