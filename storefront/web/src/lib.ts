import { useEffect, useState, useSyncExternalStore } from "react";

export type Fsa = { status: "eligible" | "letter" | "ask"; label: string; why: string; url: string };
export type Card = {
  sku: string; name: string; brand: string; kind: "supplement" | "otc"; category: string; size: string;
  price_cents: number; per_serving_cents: number | null; servings: number | null; image: string; url: string;
  amount: string; rating: number | null; reviews: number; fsa: Fsa; tested: string[]; diets: string[]; needs: string[];
};
export type Evidence = { ingredient: string; need: string; grade: string; label: string; quote: string; url: string };
export type Detail = {
  card: Card; facts: { name: string; amount: string; unit: string; daily_value: string }[]; serving_size: string;
  other_ingredients: string; ingredients: string[]; directions: string; warnings: string; california: string;
  claims: string[]; marks: string[]; evidence: Evidence[];
  limits: { nutrient: string; text: string; limit: string; percent: number }[];
  ask_first: string[]; cheaper: Card[]; similar: Card[]; label_url: string; store_url: string; price_date: string; store: string;
};
export type Held = { name: string; why: string; quote: string; url: string };
export type Problem = { kind: string; level: "stop" | "ask"; text: string; skus: string[]; quote: string; url: string };
export type CartView = {
  quote: {
    subtotal: string; discount: string; shipping: string; total: string; promo_code: string; promo_problem: string; tax: string;
    fsa: { eligible: number; letter: number; ask: number }; goods_cents: number; to_free_cents: number; free_from_cents: number;
  };
  review: {
    verdict: "ok" | "ask" | "stop"; problems: Problem[]; notes: string[];
    totals: { nutrient: string; amount: string; limit: string; percent: number }[]; uncounted: string[]; note: string;
  };
  cards: Card[]; seen: string;
};
export type Facet = { value: string; label: string; count: number };
export type Found = { total: number; items: Card[]; facets: Record<string, Facet[]> };
export type Picks = {
  status: string; text: string; choices: { tag: string; why: string; card: Card }[];
  sources: { name: string; purpose: string; quote: string; url: string; label: string }[];
  held: Held[]; missing: string[]; ask: string;
};
export type FsaPlan = {
  at_risk_cents: number; spent_cents: number; left_cents: number; still_at_risk_cents: number;
  picks: { need: string; sku: string }[]; skipped: string[]; text: string; cards: Card[];
};
export type Home = {
  name: string; products: number; brands: number; needs: Facet[]; fsa_needs: { key: string; name: string }[];
  fsa: { year: number; limit_cents: number; carryover_cents: number; url: string }; popular: Card[]; tested: Card[];
};

export const usd = (cents: number) => (cents / 100).toLocaleString("en-US", { style: "currency", currency: "USD" });
/** Cost of one serving. Under ten cents it keeps a tenth of a cent, so small prices still compare. */
export const each = (c: Card) =>
  c.per_serving_cents == null ? "" : c.per_serving_cents < 10 ? `${c.per_serving_cents.toFixed(1)}¢` : usd(Math.round(c.per_serving_cents));

export async function api<T>(path: string, body?: unknown): Promise<T> {
  const r = await fetch(path, body === undefined ? undefined : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Something went wrong. Please try again.");
  return data as T;
}

/** Loads ``path`` when it changes. An old answer never replaces a newer one. */
export function useApi<T>(path: string | null): { data: T | null; error: string } {
  const [state, set] = useState<{ path: string | null; data: T | null; error: string }>({ path: null, data: null, error: "" });
  useEffect(() => {
    if (!path) return;
    let live = true;
    api<T>(path).then(
      (data) => live && set({ path, data, error: "" }),
      (e: Error) => live && set({ path, data: null, error: e.message }),
    );
    return () => { live = false; };
  }, [path]);
  return { data: state.data, error: state.path === path ? state.error : "" };
}

// ---- What the browser remembers -----------------------------------------------------------------

type State = { cart: Record<string, number>; about: string; promo: string; compare: string[]; panel: "" | "cart" | "ask" | "notes"; say: string };

function read<T>(box: Storage, key: string, empty: T): T {
  try { return JSON.parse(box.getItem(key) ?? "") as T; } catch { return empty; }
}
let state: State = {
  cart: read(localStorage, "cart", {}),
  about: read(sessionStorage, "about", ""), // health notes go when the tab closes
  promo: "", compare: [], panel: "", say: "",
};
const listeners = new Set<() => void>();
export const get = () => state;
export function set(change: Partial<State>) {
  state = { ...state, ...change };
  try {
    localStorage.setItem("cart", JSON.stringify(state.cart));
    sessionStorage.setItem("about", JSON.stringify(state.about));
  } catch { /* private windows may refuse; the page still works */ }
  listeners.forEach((f) => f());
}
export const useShop = () => useSyncExternalStore((f) => (listeners.add(f), () => listeners.delete(f)), get);
export const MAX_LINES = 20;

export function put(sku: string, quantity: number) {
  const cart = { ...state.cart };
  if (quantity < 1) delete cart[sku];
  else if (sku in cart || Object.keys(cart).length < MAX_LINES) cart[sku] = Math.min(quantity, 20);
  else return false;
  set({ cart });
  return true;
}
export function add(sku: string, quantity = 1) {
  const had = state.cart[sku] ?? 0;
  const cart = { ...state.cart };
  delete cart[sku]; // so the item added last is last in the cart
  if (Object.keys(cart).length >= MAX_LINES) {
    set({ say: "Your cart is full. Remove an item first." });
    return false;
  }
  cart[sku] = Math.min(had + quantity, 20);
  set({ cart, say: "Added to your cart" });
  return true;
}
export function toggleCompare(sku: string) {
  const now = state.compare;
  set({ compare: now.includes(sku) ? now.filter((s) => s !== sku) : [...now, sku].slice(-4) });
}
export const count = (cart: Record<string, number>) => Object.values(cart).reduce((a, b) => a + b, 0);

/** The cart as the server prices and checks it, a moment after the last change. */
export function useCart() {
  const { cart, about, promo } = useShop();
  const key = JSON.stringify([cart, about, promo]);
  const [view, setView] = useState<{ key: string; data: CartView | null; error: string }>({ key: "", data: null, error: "" });
  useEffect(() => {
    let live = true;
    const timer = setTimeout(() => {
      api<CartView>("/api/cart", { items: cart, about_me: about, promo }).then(
        (data) => live && setView({ key, data, error: "" }),
        (e: Error) => live && setView({ key, data: null, error: e.message }),
      );
    }, 120);
    return () => { live = false; clearTimeout(timer); };
  }, [key]);
  return { ...view, fresh: view.key === key };
}

// ---- Pages --------------------------------------------------------------------------------------

const moved = new Set<() => void>();
window.addEventListener("popstate", () => moved.forEach((f) => f()));
export function go(to: string, keep = false) {
  if (to !== location.pathname + location.search) history[keep ? "replaceState" : "pushState"](null, "", to);
  moved.forEach((f) => f());
  if (!keep) window.scrollTo({ top: 0, behavior: "instant" });
}
export const usePlace = () => useSyncExternalStore((f) => (moved.add(f), () => moved.delete(f)), () => location.pathname + location.search);
