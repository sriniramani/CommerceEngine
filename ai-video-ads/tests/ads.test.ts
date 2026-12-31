import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { test } from "node:test";
import { XmlDocument, XsdValidator } from "libxml2-wasm";
import { LiveMeta } from "@ads/orchestrator-api/adapters/meta-marketing.ts";
import { buildServer } from "@ads/orchestrator-api/server.ts";
import { buildVast } from "@ads/orchestrator-api/services/vast.ts";
import { decide } from "@ads/orchestrator-api/workers/roas-optimizer.ts";
import { stable } from "@ads/render-worker/props.ts";
import { SKU, platform, running } from "./helpers.ts";

// The IAB gives its schema no licence, so it is not in this repository. The first run downloads it.
const FILE = new URL("fixtures/VAST_4.2_schema.xsd", import.meta.url);
if (!existsSync(FILE)) {
  const r = await fetch("https://raw.githubusercontent.com/InteractiveAdvertisingBureau/vast/master/VAST_4.2_schema.xsd");
  assert.ok(r.ok, `The VAST schema download answered ${r.status}`);
  mkdirSync(new URL(".", FILE), { recursive: true });
  writeFileSync(FILE, Buffer.from(await r.arrayBuffer()));
}
assert.equal(createHash("sha256").update(readFileSync(FILE)).digest("hex"), "4768cdea609af2c80b4503a84eae6ee18cee299316e11816de9eac24598308c2", "this is not the VAST schema the tests were written for");
const xsd = XsdValidator.fromDoc(XmlDocument.fromString(readFileSync(FILE, "utf8")));
const valid = (s: string) => xsd.validate(XmlDocument.fromString(s));

test("the VAST tag passes the official 4.2 schema, also with awkward text", async () => {
  const { ads, campaigns, made } = await running();
  const roku = campaigns.find((c) => c.platform === "ctv_roku")!;
  const tag = (await ads.vast(roku.id, made[0]!.id))!;
  valid(tag);
  assert.match(tag, /<Duration>00:00:30<\/Duration>/);
  assert.match(tag, /bitrate="1000"/);
  valid(buildVast({ campaignId: "a", creativeId: "b", adTitle: `<"A" & 'B'>`, advertiser: "R&D", seconds: 30, mediaUrl: "https://x.test/a.mp4?a=1&b=2", bytes: 1, landingPageUrl: "https://x.test", baseUrl: "https://x.test" }));
  assert.throws(() => valid(tag.replace("<AdTitle>", "<NotReal/><AdTitle>")), "the schema check itself works");
});

test("nothing is rendered twice, also after the database has reordered the keys", async () => {
  const { ads, rendered } = await platform();
  const first = await ads.generate(SKU, ["16:9"]);
  const [a, b] = await Promise.all([ads.generate(SKU, ["16:9", "9:16"]), ads.generate(SKU, ["16:9", "9:16"])]);
  assert.deepEqual(rendered, ["16:9", "9:16"]);
  assert.equal(a[0]!.id, first[0]!.id);
  assert.deepEqual(a.map((x) => x.id), b.map((x) => x.id));
  assert.equal(stable({ b: 1, a: [{ d: 1, c: 2 }] }), stable({ a: [{ c: 2, d: 1 }], b: 1 }));
});

test("only an approved video can be launched, and approval runs the firewall again", async () => {
  const { ads, db, meta } = await platform();
  const [c] = await ads.generate(SKU, ["9:16"]);
  const go = () => ads.launch({ sku: SKU, platforms: ["meta"], dailyBudgetCents: 20_000 });
  await assert.rejects(go(), /no approved 9:16/);
  await db.query(`UPDATE video_creatives SET storyboard_json = jsonb_set(storyboard_json, '{board,scenes,0,headline}', '"Cures insomnia"')`);
  await assert.rejects(ads.review(c!.id, true, "Ana"), /can't be approved/);
  await assert.rejects(go(), /no approved/);
  assert.equal(meta.calls.length, 0);
  await assert.rejects(db.query("UPDATE video_creatives SET compliance_status = 'approved', reviewed_by = NULL"), /check/i);
});

test("campaigns start as drafts, and launching again makes no second one", async () => {
  const { ads, db } = await platform();
  const [c] = await ads.generate(SKU, ["16:9"]);
  await ads.review(c!.id, true, "Ana");
  const [x] = await ads.launch({ sku: SKU, platforms: ["ctv_roku", "ctv_roku"], dailyBudgetCents: 20_000 });
  const [y] = await ads.launch({ sku: SKU, platforms: ["ctv_roku"], dailyBudgetCents: 20_000 });
  assert.equal(x!.id, y!.id);
  assert.equal(x!.status, "draft");
  assert.equal(await ads.vast(x!.id, c!.id), null, "a draft serves no ad");
  assert.equal((await db.query("SELECT COUNT(*)::int AS n FROM ad_campaigns"))[0]!.n, 1);
});

test("the budget rules at their edges", () => {
  const act = (spend: number, roas: number, rested = true, budget = 20_000) => decide(spend, roas, rested, budget).action;
  assert.equal(act(4_999, 0), "SKIPPED_LOW_SPEND");
  assert.equal(act(5_000, 1.19), "PAUSE");
  assert.equal(act(5_000, 1.2), "HOLD");
  assert.equal(act(5_000, 2.99), "HOLD");
  assert.equal(act(5_000, 3), "SCALE_UP");
  assert.equal(act(5_000, 3, false), "HOLD");
  assert.equal(act(5_000, 9, true, 500_000), "HOLD");
});

test("a simulated day gives each decision once, and the next hour raises nothing", async () => {
  const { ads, db, meta } = await running();
  await ads.simulateDelivery(SKU);
  assert.deepEqual((await ads.optimize()).map((d) => [d.platform, d.action]).sort(), [["ctv_firetv", "PAUSE"], ["ctv_roku", "HOLD"], ["ctv_samsung", "SKIPPED_LOW_SPEND"], ["meta", "SCALE_UP"]]);
  const budget = async () => Number((await db.query("SELECT daily_budget_cents AS b FROM ad_campaigns WHERE platform = 'meta'"))[0]!.b);
  assert.equal(await budget(), 25_000);
  await ads.optimize();
  assert.equal(await budget(), 25_000);
  assert.equal((await db.query("SELECT status FROM ad_campaigns WHERE platform = 'ctv_firetv'"))[0]!.status, "paused");
  const raise = meta.calls.find((c) => c.call === "setDailyBudget")!.args as { adSetId: string };
  assert.match(raise.adSetId, /adset/, "the budget goes to the ad set");
});

test("the API asks for a key, except for the TV tag and the pixel", async () => {
  const { ads, db, campaigns, made } = await running();
  const app = await buildServer(ads, "secret");
  const auth = { authorization: "Bearer secret" };
  assert.equal((await app.inject({ url: "/v1/skus" })).statusCode, 401);
  assert.equal((await app.inject({ method: "POST", url: "/v1/campaigns/optimize", headers: { authorization: "Bearer wrong" } })).statusCode, 401);
  assert.equal((await app.inject({ url: `/v1/skus/${SKU}`, headers: auth })).json().product.sku, SKU);
  assert.equal((await app.inject({ url: "/v1/skus/NOPE", headers: auth })).statusCode, 404);
  const batch = (await app.inject({ method: "POST", url: "/v1/creatives/generate-batch", headers: auth, payload: { skus: [SKU, "NOPE"] } })).json().results;
  assert.equal(batch[0].creatives.length, 2);
  assert.match(batch[1].error, /no product NOPE/);
  assert.equal((await app.inject({ method: "POST", url: "/v1/campaigns/launch", headers: auth, payload: { sku: SKU, platforms: ["meta"], dailyBudgetCents: 900_000 } })).statusCode, 400);

  const roku = campaigns.find((c) => c.platform === "ctv_roku")!.id;
  const pair = `camp=${roku}&creative=${made[0]!.id}`;
  valid((await app.inject({ url: `/v1/vast/${roku}/${made[0]!.id}.xml` })).body);
  valid((await app.inject({ url: `/v1/vast/${made[0]!.id}/${roku}.xml` })).body);
  assert.equal((await app.inject({ url: "/v1/vast/a/b.xml" })).statusCode, 400);
  for (const url of [`/v1/track/impression?${pair}`, `/v1/track/complete?${pair}`, `/v1/track/start?${pair}`, `/v1/track/made-up?${pair}`, "/v1/track/impression?camp=x", `/v1/track/impression?camp=${roku}&creative=${roku}`]) {
    const r = await app.inject({ url });
    assert.equal(r.statusCode, 200);
    assert.equal(r.headers["content-type"], "image/gif");
  }
  const [n] = await db.query("SELECT impressions, completions, (SELECT COUNT(*)::int FROM ad_events) AS kinds FROM campaign_creatives WHERE campaign_id = $1", [roku]);
  assert.deepEqual([Number(n!.impressions), Number(n!.completions), n!.kinds], [1, 1, 3]);
  await app.close();
});

test("a real Meta launch is paused, for adults, with the budget on the ad set and no token in the address", async () => {
  const calls: { url: string; auth: string; body: Record<string, any> }[] = [];
  const send = (async (url: string, o: any) => { calls.push({ url, auth: o.headers.authorization, body: Object.fromEntries(o.body) }); return Response.json({ id: `id${calls.length}` }); }) as unknown as typeof fetch;
  const meta = new LiveMeta({ token: "tok", adAccountId: "42", pageId: "7", pixelId: "9" }, send);
  const got = await meta.launchVideoAd({ name: "n", videoFile: new URL(import.meta.url).pathname.replace(/^\/([A-Z]:)/, "$1"), posterUrl: "https://x.test/p.jpg", primaryText: "t", headline: "h", landingPageUrl: "https://x.test", dailyBudgetCents: 20_000 });
  assert.deepEqual(got, { campaignId: "id2", adSetId: "id3", adId: "id5" });
  assert.deepEqual(calls.map((c) => c.url.split("/").at(-1)), ["advideos", "campaigns", "adsets", "adcreatives", "ads"]);
  for (const i of [1, 2, 4]) assert.equal(calls[i]!.body.status, "PAUSED");
  assert.equal(JSON.parse(calls[2]!.body.targeting).age_min, 18);
  assert.equal(calls[2]!.body.daily_budget, "20000");
  assert.ok(calls.every((c) => c.auth === "Bearer tok" && !c.url.includes("tok")));
  const broken = new LiveMeta({ token: "tok", adAccountId: "42", pageId: "7", pixelId: null }, (async () => Response.json({ error: { message: "Bad" } }, { status: 400 })) as unknown as typeof fetch);
  await assert.rejects(broken.setStatus("1", "PAUSED"), /Meta answered 400: Bad/);
});
