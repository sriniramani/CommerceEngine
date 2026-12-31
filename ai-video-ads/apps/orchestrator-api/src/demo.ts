// The whole flow for one SKU in one command, and a page you can open without a server.
import { copyFileSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { openDb } from "@ads/db/index.ts";
import { MockMeta } from "./adapters/meta-marketing.ts";
import { AdsPlatform, PLATFORMS, ROOT } from "./platform.ts";

const sku = process.argv[2] ?? "SUP-0064";
const say = (s: string) => console.log(s);
const db = await openDb();
// The demo never uses a real ad account, even when one is set up.
const ads = new AdsPlatform({ db, meta: new MockMeta(), baseUrl: "http://127.0.0.1:3000", log: (s) => say(`   ${s}`) });
await ads.seed();
say(`1. Competitors: ${await ads.scanCompetitors(sku)} ads read`);
say("2. Script and video");
const made = await ads.generate(sku, ["16:9", "9:16"]);
say(`3. Review: ${(await Promise.all(made.map((m) => ads.review(m.id, true, "Demo reviewer")))).map((r) => r.compliance_status).join(", ")}`);
const campaigns = await ads.launch({ sku, platforms: [...PLATFORMS], dailyBudgetCents: 20_000 });
for (const c of campaigns) await ads.start(c.id);
say(`4. Campaigns: ${campaigns.length} started, all simulated`);
await ads.simulateDelivery(sku);
say("5. Budget rules after one simulated day");
for (const d of await ads.optimize()) say(`   ${d.platform.padEnd(12)} ${d.action.padEnd(18)} ${d.reason}`);

const out = path.join(ROOT, "demo");
mkdirSync(out, { recursive: true });
const view = await ads.overview(sku);
for (const c of view.creatives) {
  const name = `${sku}-${c.ratio === "9:16" ? "phone" : "tv"}`;
  for (const k of ["video", "poster"] as const) {
    const to = name + path.extname(c[k]);
    copyFileSync(path.join(ads.outDir, path.basename(c[k])), path.join(out, to));
    c[k] = to;
  }
}
if (view.vast) writeFileSync(path.join(out, `${sku}-vast.xml`), view.vast);
// One file with everything in it: a browser won't load module scripts from a disk.
const dist = path.join(ROOT, "apps/web/dist");
const asset = (ext: string) => readFileSync(path.join(dist, "assets", readdirSync(path.join(dist, "assets")).find((f) => f.endsWith(ext))!), "utf8");
const safe = (s: string) => s.replaceAll("</script", "<\\/script");
const page = readFileSync(path.join(dist, "index.html"), "utf8")
  .replace(/<script type="module"[^>]*><\/script>/, "").replace(/<link rel="stylesheet"[^>]*>/, () => `<style>${asset(".css")}</style>`)
  .replace("</body>", () => `<script>window.__DATA__=${JSON.stringify(view).replaceAll("<", "\\u003c")}</script><script>${safe(asset(".js"))}</script></body>`);
writeFileSync(path.join(out, "index.html"), page);
say(`6. Page: ${path.join(out, "index.html")}`);
await db.close();
