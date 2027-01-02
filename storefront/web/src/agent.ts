/** ``window.__AGENTIC_API__``: what a shopping agent in the browser can call.
 *
 * Every method returns plain JSON and uses the same server checks as the page. There is no method
 * that places an order: a person does that. */
import { add, api, get, go, put, set, type Card, type CartView, type FsaPlan, type Picks } from "./lib";

const view = () => api<CartView>("/api/cart", { items: get().cart, about_me: get().about, promo: get().promo });

const methods = {
  /** Short records. Options: need, fsa, diet, kind, max_cents, sort, size. */
  searchCatalog: (q = "", options: Record<string, string | number> = {}) =>
    api<{ total: number; items: unknown[] }>(`/api/agent/search?${new URLSearchParams({ q, ...Object.fromEntries(Object.entries(options).map(([k, v]) => [k, String(v)])) })}`),
  getProduct: (sku: string) => api(`/api/product/${encodeURIComponent(sku)}`),
  getFsaEligible: (q = "") => methods.searchCatalog(q, { fsa: "eligible" }),
  recommend: (need: string) => api<Picks>("/api/match", { need, about_me: get().about }),
  /** Medicines, allergies and conditions. Set these before recommending or checking. */
  setHealthNotes(text: string) { set({ about: String(text).slice(0, 500) }); return { ok: true }; },
  async addToCart(sku: string, quantity = 1) {
    try { await api<{ card: Card }>(`/api/product/${encodeURIComponent(sku)}`); } catch { return { ok: false, error: "SKU not found" }; }
    if (!Number.isInteger(quantity) || quantity < 1 || quantity > 20) return { ok: false, error: "Quantity must be 1 to 20" };
    if (!add(sku, quantity)) return { ok: false, error: "The cart is full" };
    const { review, quote } = await view();
    return { ok: true, sku, verdict: review.verdict, problems: review.problems, total: quote.total };
  },
  removeFromCart(sku: string) { put(sku, 0); return { ok: true }; },
  checkIngredientOverlap: async () => (await view()).review,
  /** Picks one item for each need. It never buys more of something just to use up a balance. */
  async optimizeFsaBudget(balanceUsd: number, carryoverUsd = 0, needs: string[] = [], addItems = false) {
    const plan = await api<FsaPlan>("/api/fsa", { balance_cents: Math.round(balanceUsd * 100), carryover_cents: Math.round(carryoverUsd * 100), needs, about_me: get().about });
    if (addItems) plan.picks.forEach((p) => add(p.sku));
    return plan;
  },
  async getCheckoutManifest() {
    const { quote, review, cards, seen } = await view();
    return {
      timestamp: new Date().toISOString(), simulation: true, requires_human: true,
      items: cards.map((c) => ({ sku: c.sku, name: c.name, quantity: get().cart[c.sku], usd: c.price_cents / 100, fsa: c.fsa.status })),
      quote, review, seen,
    };
  },
  openCheckout() { go("/checkout"); return { ok: true, note: "A person must press the order button." }; },
};

const about = {
  store: "See /llms.txt", methods: Object.keys(methods), money: "US dollars, priced by the server",
  rules: ["Call setHealthNotes before you recommend.", "verdict stop: do not buy together.", "verdict ask: a pharmacist must look first.", "A person places the order."],
};

declare global { interface Window { __AGENTIC_API__: typeof methods & { describe: () => typeof about } } }
window.__AGENTIC_API__ = Object.freeze({ ...methods, describe: () => about });
