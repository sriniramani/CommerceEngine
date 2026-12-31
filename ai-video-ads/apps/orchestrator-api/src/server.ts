// The HTTP service. It listens on this computer only unless HOST says otherwise.
import { createHash, randomBytes, timingSafeEqual } from "node:crypto";
import { existsSync, mkdirSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import fastifyStatic from "@fastify/static";
import Fastify from "fastify";
import { z } from "zod";
import { openDb } from "@ads/db/index.ts";
import { metaFromEnv } from "./adapters/meta-marketing.ts";
import { AdsPlatform, PLATFORMS, ROOT, Refused } from "./platform.ts";
import { EVENTS } from "./services/vast.ts";

const PIXEL = Buffer.from("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7", "base64");
const NO_AD = '<?xml version="1.0" encoding="UTF-8"?>\n<VAST version="4.2" xmlns="http://www.iab.com/VAST"/>\n';
const Sku = z.object({ sku: z.string().min(1).max(100) });
const Pair = z.object({ camp: z.uuid(), creative: z.uuid() });

export async function buildServer(ads: AdsPlatform, adminKey: string) {
  const app = Fastify({ logger: false, bodyLimit: 64 * 1024 });
  const digest = (s: string) => createHash("sha256").update(s).digest();
  const wanted = digest(`Bearer ${adminKey}`);
  mkdirSync(ads.outDir, { recursive: true });

  app.setErrorHandler((e, _req, reply) => {
    if (e instanceof Refused) return reply.code(e.code).send({ error: e.message });
    if (e instanceof z.ZodError) return reply.code(400).send({ error: z.prettifyError(e) });
    const code = (e as { statusCode?: number }).statusCode;
    if (code && code < 500) return reply.code(code).send({ error: (e as Error).message });
    console.error(e);
    return reply.code(500).send({ error: "Something went wrong here. The server log has the details." });
  });

  // TV players and ad servers call these two, so they are open and allow any origin.
  app.get<{ Params: { campaignId: string; file: string } }>("/v1/vast/:campaignId/:file", async (req, reply) => {
    const ids = Pair.parse({ camp: req.params.campaignId, creative: req.params.file.replace(/\.xml$/, "") });
    reply.header("access-control-allow-origin", "*").header("cache-control", "no-store").type("application/xml; charset=utf-8");
    return (await ads.vast(ids.camp, ids.creative)) ?? NO_AD;
  });
  app.get<{ Params: { event: string } }>("/v1/track/:event", async (req, reply) => {
    const event = z.enum(EVENTS).safeParse(req.params.event);
    const pair = Pair.safeParse(req.query);
    reply.header("access-control-allow-origin", "*").header("cache-control", "no-cache, no-store, must-revalidate").type("image/gif");
    // The player always gets its picture. A failed count must not break an ad break.
    if (event.success && pair.success) await ads.track(event.data, pair.data.camp, pair.data.creative).catch(console.error);
    return PIXEL;
  });

  await app.register(async (admin) => {
    admin.addHook("onRequest", async (req, reply) => {
      if (!timingSafeEqual(digest(req.headers.authorization ?? ""), wanted)) return reply.code(401).send({ error: "This needs the operator key." });
    });
    admin.get("/v1/skus", () => ads.skus());
    admin.get("/v1/skus/:sku", (req) => ads.overview(Sku.parse(req.params).sku));
    admin.post("/v1/intel/scan", async (req) => ({ found: await ads.scanCompetitors(Sku.parse(req.body).sku) }));
    admin.post("/v1/creatives/generate-batch", async (req) => {
      const b = z.object({ skus: z.array(z.string()).min(1).max(50), formats: z.array(z.enum(["9:16", "16:9"])).min(1).default(["16:9", "9:16"]) }).parse(req.body);
      const results = [];
      // One SKU that fails doesn't stop the batch.
      for (const sku of new Set(b.skus)) results.push(await ads.generate(sku, b.formats).then((creatives) => ({ sku, creatives }), (e: Error) => ({ sku, error: e.message })));
      return { results };
    });
    admin.post("/v1/creatives/:id/review", async (req) => {
      const b = z.object({ approve: z.boolean(), reviewer: z.string().trim().min(2).max(255) }).parse(req.body);
      return ads.review(z.object({ id: z.uuid() }).parse(req.params).id, b.approve, b.reviewer);
    });
    admin.post("/v1/campaigns/launch", async (req) => {
      const b = z.object({ sku: z.string(), platforms: z.array(z.enum(PLATFORMS)).min(1), dailyBudgetCents: z.number().int().min(100).max(500_000) }).parse(req.body);
      return { campaigns: await ads.launch(b) };
    });
    admin.post("/v1/campaigns/:id/start", (req) => ads.start(z.object({ id: z.uuid() }).parse(req.params).id));
    admin.post("/v1/campaigns/simulate-day", async (req) => { await ads.simulateDelivery(Sku.parse(req.body).sku); return { simulated: true }; });
    admin.post("/v1/campaigns/optimize", async () => ({ decisions: await ads.optimize() }));
  });

  const site = path.join(ROOT, "apps/web/dist");
  await app.register(fastifyStatic, { root: ads.outDir, prefix: "/media/", index: false });
  if (existsSync(site)) await app.register(fastifyStatic, { root: site, prefix: "/", decorateReply: false });
  return app;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const port = Number(process.env.PORT ?? 3000);
  const host = process.env.HOST ?? "127.0.0.1";
  const key = process.env.ADS_ADMIN_KEY || randomBytes(18).toString("base64url");
  const db = await openDb(path.join(ROOT, ".data"));
  const ads = new AdsPlatform({ db, meta: metaFromEnv(), baseUrl: process.env.HOST_BASE_URL ?? `http://127.0.0.1:${port}`, log: console.log });
  await ads.seed();
  const app = await buildServer(ads, key);
  await app.listen({ port, host });
  // The part after # never leaves the browser.
  console.log(`Open http://127.0.0.1:${port}/${process.env.ADS_ADMIN_KEY ? "  and enter ADS_ADMIN_KEY" : `#key=${key}`}`);
  const hour = setInterval(() => ads.optimize().then((d) => d.length && console.log(`Budget rules: ${d.map((x) => x.action).join(", ")}`), console.error), 3_600_000);
  for (const s of ["SIGINT", "SIGTERM"] as const) process.once(s, async () => { clearInterval(hour); await app.close(); await db.close(); process.exit(0); });
}
