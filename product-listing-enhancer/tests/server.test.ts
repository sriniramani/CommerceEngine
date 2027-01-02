import { afterAll, beforeAll, expect, it, vi } from "vitest";

// Hoisted, so that the settings are in place before any file reads them.
await vi.hoisted(async () => {
  const [{ mkdtempSync }, { tmpdir }, { join }] = await Promise.all([import("node:fs"), import("node:os"), import("node:path")]);
  Object.assign(process.env, { PRODUCT_PAGES: mkdtempSync(join(tmpdir(), "listing-")), GEMINI_API_KEY: "", TAVILY_API_KEY: "" });
});
const { buildServer } = await import("../src/server.ts");
const publish = vi.fn(async () => "HELD: 4 files");
const app = await buildServer("secret", { publish });
const headers = { authorization: "Bearer secret" };
const get = (url: string) => app.inject({ url, headers });
const post = (url: string, payload: object) => app.inject({ method: "POST", url, headers, payload });

beforeAll(() => { vi.spyOn(globalThis, "fetch").mockRejectedValue(new Error("offline")); });
afterAll(() => app.close());

it("needs the operator key", async () => {
  for (const url of ["/api/products", "/api/products/SUP-0127"]) expect((await app.inject({ url })).statusCode).toBe(401);
  expect((await app.inject({ method: "POST", url: "/api/products/SUP-0127/page", headers: { authorization: "Bearer wrong" }, payload: { dryRun: true } })).statusCode).toBe(401);
});
it("lists and searches the whole catalog", async () => {
  expect((await get("/api/products")).json().counts.products).toBe(1652);
  const found = (await get("/api/products?q=nature%20made%20calcium&show=supplement")).json();
  expect(found.rows.map((r: { sku: string }) => r.sku)).toContain("SUP-0127");
  expect((await get("/api/products?show=nonsense")).statusCode).toBe(400);
});
it("answers 404 for an unknown product and for odd paths", async () => {
  for (const u of ["/api/products/NOPE", "/api/products/..%2f..%2f.env", "/pages/..%2f.env", "/pages/%2e%2e/.env", "/photos/..%2f.env"]) expect((await get(u)).statusCode, u).toBeGreaterThanOrEqual(400);
});
it("takes a product from the catalog to the publisher, in order", async () => {
  const at = "/api/products/SUP-0127";
  expect((await get(at)).json().state).toBe("none");
  expect((await post(`${at}/listings`, {})).statusCode).toBe(409);
  const lines = (await post(`${at}/page`, { dryRun: true })).body.trim().split("\n").map((l) => JSON.parse(l));
  expect(lines.map((l) => l.step ?? l.done)).toEqual(["Research", "Write", "Check claims", "Pictures", "Build page", true]);
  expect((await app.inject({ url: "/pages/SUP-0127/index.html" })).statusCode).toBe(200);
  expect((await post(`${at}/listings`, {})).statusCode).toBe(409);
  expect((await post(`${at}/review`, { approve: true, reviewer: "Test Person" })).statusCode).toBe(409);
  expect((await post(`${at}/review`, { approve: true, reviewer: "Test Person", labelChecked: true })).statusCode).toBe(200);
  expect((await get(at)).json()).toMatchObject({ state: "approved", review: { reviewer: "Test Person" } });
  expect((await post(`${at}/listings`, {})).json().text).toContain("HELD");
  expect(publish).toHaveBeenCalledTimes(1);
}, 30_000);
it("refuses a live run without keys, and a blocked product", async () => {
  expect((await post("/api/products/SUP-0127/page", { dryRun: false })).body).toContain("TAVILY_API_KEY");
  expect((await post("/api/products/SUP-0644/page", { dryRun: true })).body).toContain("adult daily limit");
});
it("works out an amount, and checks what it is given", async () => {
  expect((await post("/api/products/SUP-0127/dosage", { age: 40, weight: 180, weightUnit: "lbs" })).json()).toMatchObject({ status: "ok", recommendedDailyServings: 1 });
  expect((await post("/api/products/SUP-0127/dosage", { age: 15, weight: 120, weightUnit: "lbs" })).json().status).toBe("not_for_you");
  expect((await post("/api/products/SUP-0127/dosage", { age: 40, weight: 180, weightUnit: "stone" })).statusCode).toBe(400);
});
