// The app where a person makes, reads and approves product pages. It listens on this computer only
// unless HOST says otherwise.
import { execFile } from "node:child_process";
import { createHash, randomBytes, timingSafeEqual } from "node:crypto";
import { createReadStream, existsSync } from "node:fs";
import { mkdir, readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { Readable } from "node:stream";
import { pathToFileURL } from "node:url";
import { promisify } from "node:util";
import fastifyStatic from "@fastify/static";
import Fastify from "fastify";
import { GoogleGenAI } from "@google/genai";
import { z } from "zod";
import { catalog, find } from "./catalog.ts";
import { APP, config, missingKeys, Refused, REPO } from "./config.ts";
import { enhance, folderOf, review, stateOf, type State } from "./pipeline.ts";
import { doseFacts } from "./renderers/html-page.ts";
import { Shopper } from "./schemas/dosage-calculator.ts";
import type { Sku } from "./schemas/sku.ts";
import { calculate, explain } from "./services/dosage-engine.ts";
import { dollars } from "./services/gemini-content.ts";

const run = promisify(execFile);
const PAGE = 24;

/** The next step of the workflow: the Python publisher reads the approved page and drafts listings. */
export type Publisher = (sku: string, folder: string) => Promise<string>;
const python = () => config.PYTHON || [".venv/Scripts/python.exe", ".venv/bin/python"].map((p) => path.join(REPO, p)).find(existsSync) || "python";
const publish: Publisher = async (sku, folder) => {
  const args = ["-m", "src.publisher.pipeline", "--items", sku, "--output", folder, ...(sku.startsWith("SUP-") ? [] : ["--demo"])];
  const { stdout } = await run(python(), args, { cwd: REPO, timeout: 90_000, windowsHide: true, env: { ...process.env, PYTHONUTF8: "1", PRODUCT_PAGES: config.PRODUCT_PAGES } });
  return stdout.trim();
};

const words = catalog.map((s) => `${s.sku} ${s.title} ${s.brand} ${s.category} ${s.ingredients.map((i) => i.name).join(" ")}`.toLowerCase());
const card = (s: Sku, state: State) => ({
  sku: s.sku, title: s.title, brand: s.brand, size: s.size, price: dollars(s.priceCents), kind: s.kind, blocked: s.blocked, state,
  calculator: !!s.servingRules && !s.forChildren && !s.blocked, photo: s.image.startsWith("https:") ? s.image : s.image && `/photos/${s.sku}`,
});

export async function buildServer(adminKey: string, o: { publish?: Publisher } = {}) {
  const app = Fastify({ logger: false, bodyLimit: 64 * 1024 });
  const digest = (s: string) => createHash("sha256").update(s).digest();
  const wanted = digest(`Bearer ${adminKey}`);
  const busy = new Set<string>();
  await mkdir(config.PRODUCT_PAGES, { recursive: true });

  app.setErrorHandler((e, _req, reply) => {
    if (e instanceof Refused) return reply.code(e.code).send({ error: e.message });
    if (e instanceof z.ZodError) return reply.code(400).send({ error: z.prettifyError(e) });
    const code = (e as { statusCode?: number }).statusCode;
    if (code && code < 500) return reply.code(code).send({ error: (e as Error).message });
    console.error(e);
    return reply.code(500).send({ error: "Something went wrong here. The server log has the details." });
  });

  const states = async () => {
    const made = (await readdir(config.PRODUCT_PAGES)).filter((n) => !n.startsWith("."));
    return new Map(await Promise.all(made.map(async (n) => [n, (await stateOf(n)).state] as const)));
  };
  const skuOf = (req: { params: unknown }) => find(z.object({ sku: z.string().max(40) }).parse(req.params).sku);

  await app.register(async (admin) => {
    admin.addHook("onRequest", async (req, reply) => {
      if (!timingSafeEqual(digest(req.headers.authorization ?? ""), wanted)) return reply.code(401).send({ error: "This needs the operator key." });
    });

    admin.get("/api/products", async (req) => {
      const q = z.object({ q: z.string().max(100).default(""), show: z.enum(["all", "supplement", "otc", "draft", "approved"]).default("all"), page: z.coerce.number().int().min(0).default(0) }).parse(req.query);
      const made = await states(), ask = q.q.toLowerCase().split(/\s+/).filter(Boolean);
      const rows = catalog.filter((s, i) => ask.every((w) => words[i]!.includes(w)) && (q.show === "all" || s.kind === q.show || made.get(s.sku) === q.show));
      const count = (state: State) => catalog.reduce((n, s) => n + Number(made.get(s.sku) === state), 0);
      return { total: rows.length, pages: Math.ceil(rows.length / PAGE), rows: rows.slice(q.page * PAGE, (q.page + 1) * PAGE).map((s) => card(s, made.get(s.sku) ?? "none")), counts: { products: catalog.length, draft: count("draft"), approved: count("approved") }, missingKeys: missingKeys() };
    });

    admin.get("/api/products/:sku", async (req) => {
      const sku = skuOf(req), { state, review: decision } = await stateOf(sku.sku);
      const json = async (f: string) => JSON.parse(await readFile(path.join(folderOf(sku.sku), f), "utf8"));
      const made = state === "none" ? null : { product: await json("product.json"), sources: await json("sources.json"), pictures: await json("images/manifest.json") };
      return { ...card(sku, state), review: decision, missingKeys: missingKeys(), made: made && { at: made.product.made.at, writer: made.product.made.writer, images: made.product.page.images, pictures: made.pictures, ...made.sources } };
    });

    // One line of JSON for each step, so the screen can show where the work is.
    admin.post("/api/products/:sku/page", async (req, reply) => {
      const sku = skuOf(req), { dryRun } = z.object({ dryRun: z.boolean() }).parse(req.body);
      if (busy.has(sku.sku)) throw new Refused(409, "This page is already being made.");
      busy.add(sku.sku);
      const out = new Readable({ read() {} }), line = (v: unknown) => out.push(`${JSON.stringify(v)}\n`);
      enhance(sku, { dryRun, onStep: (step) => line({ step }) })
        .then(() => line({ done: true }), (e: Error) => { if (!(e instanceof Refused)) console.error(e); line({ error: e instanceof Refused ? e.message : "The page could not be made. The server log has the details." }); })
        .finally(() => { busy.delete(sku.sku); out.push(null); });
      return reply.type("application/x-ndjson").send(out);
    });

    admin.post("/api/products/:sku/review", async (req) => {
      const sku = skuOf(req);
      if (busy.has(sku.sku)) throw new Refused(409, "This page is being made again. Wait for it to finish.");
      return review(sku, z.object({ approve: z.boolean(), reviewer: z.string().trim().min(2).max(100), labelChecked: z.boolean().default(false), note: z.string().max(1000).default("") }).parse(req.body));
    });

    admin.post("/api/products/:sku/listings", async (req) => {
      const sku = skuOf(req);
      if ((await stateOf(sku.sku)).state !== "approved") throw new Refused(409, "Approve the page first.");
      const folder = path.join(REPO, "output", "listings", sku.sku);
      try { return { text: await (o.publish ?? publish)(sku.sku, folder), folder }; }
      catch (e) { console.error(e); throw new Refused(502, `The publisher did not finish. Run it yourself to see why: python -m src.publisher.pipeline --items ${sku.sku}`); }
    });

    admin.post("/api/products/:sku/dosage", async (req) => {
      const result = calculate(doseFacts(skuOf(req)), Shopper.parse(req.body));
      // Only the finished sentence goes to the model. Age, weight and health answers never do.
      const reword = config.GEMINI_API_KEY ? async (text: string) => (await new GoogleGenAI({ apiKey: config.GEMINI_API_KEY }).models.generateContent({ model: config.GEMINI_TEXT_MODEL, contents: `Say this in one or two friendly, plain sentences. Keep every number and add nothing:\n${text}` })).text ?? text : undefined;
      return { ...result, explanation: await explain(result, reword) };
    });
  });

  // Photos and drafts hold nothing secret, and a picture or a frame can't send the key.
  app.get("/photos/:sku", async (req, reply) => {
    const sku = skuOf(req);
    if (!sku.image || sku.image.startsWith("https:")) throw new Refused(404, "No photo is stored here.");
    return reply.type(sku.image.endsWith(".png") ? "image/png" : "image/jpeg").header("cache-control", "max-age=3600").send(createReadStream(path.join(REPO, sku.image)));
  });
  await app.register(fastifyStatic, { root: config.PRODUCT_PAGES, prefix: "/pages/", index: false, cacheControl: false, setHeaders: (r) => { r.header("access-control-allow-origin", "*").header("cache-control", "no-cache"); } });
  const site = path.join(APP, "web/dist");
  if (existsSync(site)) await app.register(fastifyStatic, { root: site, prefix: "/", decorateReply: false });
  return app;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const key = config.LISTING_ADMIN_KEY || randomBytes(18).toString("base64url");
  const app = await buildServer(key);
  await app.listen({ port: config.PORT, host: process.env.HOST ?? "127.0.0.1" });
  // The part after # never leaves the browser.
  console.log(`Open http://127.0.0.1:${config.PORT}/${config.LISTING_ADMIN_KEY ? "  and enter LISTING_ADMIN_KEY" : `#key=${key}`}`);
  if (missingKeys().length) console.log(`Dry runs only: ${missingKeys().join(" and ")} not set in .env.`);
  for (const s of ["SIGINT", "SIGTERM"] as const) process.once(s, () => { void app.close().then(() => process.exit(0)); });
}
