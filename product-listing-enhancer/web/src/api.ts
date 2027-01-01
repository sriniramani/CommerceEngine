export type State = "none" | "draft" | "approved" | "rejected";
export interface Card { sku: string; title: string; brand: string; size: string; price: string; kind: "supplement" | "otc"; blocked: string; state: State; calculator: boolean; photo: string }
export interface List { total: number; pages: number; rows: Card[]; counts: { products: number; draft: number; approved: number }; missingKeys: string[] }
export interface Detail extends Card {
  missingKeys: string[];
  review: { status: string; reviewer: string; at: string; note: string } | null;
  made: null | {
    at: string; writer: string; notes: string[];
    images: { file: string; alt: string; kind: string; generatedByModel: boolean }[];
    pictures: { file: string; model: string; aspectRatio: string; providerResponseId: string | null; note: string }[];
    sources: { id: string; label: string; url: string; quote: string; retrievedAt: string }[];
    claims: { where: string; text: string; sourceId: string | null }[];
    leftOut: { where: string; text: string; why: string; action: string }[];
  };
}

const KEY = "listing-key";
const fromAddress = /^#key=(.+)$/.exec(location.hash)?.[1];
if (fromAddress) { sessionStorage.setItem(KEY, decodeURIComponent(fromAddress)); history.replaceState(null, "", location.pathname); }
export const hasKey = () => !!sessionStorage.getItem(KEY);
export const setKey = (k: string) => sessionStorage.setItem(KEY, k);

export async function call(path: string, body?: unknown): Promise<Response> {
  const r = await fetch(path, {
    method: body === undefined ? "GET" : "POST",
    headers: { authorization: `Bearer ${sessionStorage.getItem(KEY) ?? ""}`, ...(body === undefined ? {} : { "content-type": "application/json" }) },
    body: body === undefined ? undefined : JSON.stringify(body),
  }).catch(() => { throw new Error("The server isn't answering. Check that it is still running."); });
  if (r.ok) return r;
  if (r.status === 401) sessionStorage.removeItem(KEY);
  throw new Error(((await r.json().catch(() => null)) as { error?: string } | null)?.error ?? `The server answered ${r.status}.`);
}
export const get = async <T,>(path: string, body?: unknown): Promise<T> => (await call(path, body)).json() as Promise<T>;

/** Make a page and report each step as it starts. */
export async function makePage(sku: string, dryRun: boolean, onStep: (step: string) => void): Promise<void> {
  const r = await call(`/api/products/${sku}/page`, { dryRun });
  const reader = r.body!.pipeThrough(new TextDecoderStream()).getReader();
  let rest = "", done = false;
  for (;;) {
    const { value, done: end } = await reader.read();
    rest += value ?? "";
    const lines = rest.split("\n");
    rest = lines.pop()!;
    for (const l of lines.filter(Boolean)) {
      const m = JSON.parse(l) as { step?: string; error?: string; done?: boolean };
      if (m.error) throw new Error(m.error);
      if (m.step) onStep(m.step);
      done ||= !!m.done;
    }
    if (end) break;
  }
  if (!done) throw new Error("The connection closed before the page was ready. Try again.");
}
