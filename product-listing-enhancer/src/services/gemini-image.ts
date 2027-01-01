// Three pictures for each SKU from one product photo.
//
// With a key, Gemini edits the photo. Without one (a dry run), the photo itself is placed on a
// drawn background, so its label can't change. Either way a person compares the label before approval.
import { createHash } from "node:crypto";
import { readFile, realpath } from "node:fs/promises";
import path from "node:path";
import { GoogleGenAI } from "@google/genai";
import sharp, { type OverlayOptions } from "sharp";
import { config, REPO, Refused } from "../config.ts";
import type { PageImage } from "../schemas/enhanced-page.ts";
import type { Sku } from "../schemas/sku.ts";
import { amountText, type GeminiLike } from "./gemini-content.ts";

export const PROMPT_VERSION = "listing-image-1";
type Kind = PageImage["kind"];
export interface ImageLog {
  file: string; model: string; promptVersion: string; sourceImageRef: string; aspectRatio: string; providerResponseId: string | null; prompt: string | null; note: string;
}
const KINDS: { kind: Kind; ratio: "1:1" | "4:5"; w: number; h: number }[] = [
  { kind: "hero-studio", ratio: "1:1", w: 1024, h: 1024 },
  { kind: "lifestyle-context", ratio: "4:5", w: 1024, h: 1280 },
  { kind: "ingredient-callout", ratio: "1:1", w: 1024, h: 1024 },
];
/** Below this many pixels a label can't be read, so a model would have to invent its words. */
const MIN_EDIT = 400;
const MAX_BYTES = 15 * 1024 * 1024;
const xml = (s: string) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const svg = (w: number, h: number, body: string) => Buffer.from(`<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">${body}</svg>`);

/** Scene words and colors by what the product is for. */
function scene(sku: Sku): { words: string; wall: [string, string]; table: string; light: string; prop: string } {
  const topics = `${sku.category} ${sku.title} ${sku.evidence.map((e) => e.topic).join(" ")}`.toLowerCase();
  if (/sleep|melatonin|stress/.test(topics)) return { words: "a calm bedside table in soft evening light, with a glass of water", wall: ["#c9cfdd", "#aab3c7"], table: "#8c7a6b", light: "#fff1d6", prop: "#7f8aa3" };
  if (/creatine|protein|pre-?workout|amino|performance/.test(topics)) return { words: "a tidy bench in a bright gym, with a folded towel", wall: ["#dfe3e4", "#c3cacc"], table: "#6f777a", light: "#ffffff", prop: "#97a2a5" };
  return { words: "a morning kitchen counter with daylight from a window and a green plant", wall: ["#eef1ea", "#dbe3d6"], table: "#cdb79c", light: "#ffffff", prop: "#8fae8c" };
}

export function prompt(kind: Kind, sku: Sku): string {
  const keep = "Keep the product exactly as it is in the photo: the same label text, letter for letter, the same logo, colors, bottle shape, cap and net weight. Do not add, remove, translate or redraw any word on the label. Show one product only. Add no seals, awards, prices, people or health claims.";
  const main = sku.ingredients.slice(0, 2).map((i) => i.name).join(" and ") || sku.title;
  const what: Record<Kind, string> = {
    "hero-studio": "Place the product in a clean studio shot on a seamless background with a soft gradient and natural shadows. Correct the color and light only.",
    "lifestyle-context": `Place the product on ${scene(sku).words}. Realistic light and scale.`,
    "ingredient-callout": `Place the product on the left of a clean editorial still life. On the right show ${main} in its natural or raw form. Add no text.`,
  };
  return `${what[kind]} ${keep}`;
}

/** Read the product photo from this repository or from an https address. */
export async function loadPhoto(ref: string): Promise<Buffer> {
  if (!/^[a-z]+:\/\//i.test(ref)) {
    // realpath, so that a link can't lead out of the repository.
    const file = await realpath(path.resolve(REPO, ref)).catch(() => { throw new Refused(404, `There is no photo at ${ref}.`); });
    if (path.relative(await realpath(REPO), file).startsWith("..")) throw new Refused(400, "The photo must be inside this repository.");
    return readFile(file);
  }
  const url = new URL(ref);
  if (url.protocol !== "https:") throw new Refused(400, "The photo address must start with https.");
  const r = await fetch(url, { signal: AbortSignal.timeout(20_000), headers: { accept: "image/*" } });
  if (!r.ok || !r.headers.get("content-type")?.startsWith("image/") || Number(r.headers.get("content-length") ?? 0) > MAX_BYTES) throw new Error(`The photo could not be read (${r.status}).`);
  const data = Buffer.from(await r.arrayBuffer());
  if (data.length > MAX_BYTES) throw new Error("The photo is too large.");
  return data;
}

/** A plain bottle with the product's name, when there is no photo. */
function drawnProduct(sku: Sku): Buffer {
  const words = sku.title.split(/\s+/), lines: string[] = [""];
  for (const w of words) if (`${lines.at(-1)} ${w}`.length > 17) lines.push(w); else lines[lines.length - 1] = `${lines.at(-1)} ${w}`.trim();
  const text = lines.slice(0, 5).map((l, i) => `<text x="210" y="${330 + i * 40}" font-family="Inter,Arial,sans-serif" font-size="29" font-weight="700" fill="#17301f" text-anchor="middle">${xml(l)}</text>`).join("");
  return svg(420, 680, `<defs><linearGradient id="b"><stop offset="0" stop-color="#dfe5e0"/><stop offset=".3" stop-color="#fff"/><stop offset="1" stop-color="#ccd5ce"/></linearGradient></defs>
    <rect x="70" y="10" width="280" height="110" rx="18" fill="#1f4a33"/><rect x="20" y="112" width="380" height="558" rx="46" fill="url(#b)"/><rect x="20" y="250" width="380" height="300" fill="#a9dda0"/>${text}
    <text x="210" y="610" font-family="Inter,Arial,sans-serif" font-size="22" fill="#3c4a41" text-anchor="middle">Drawing, not a photo</text>`);
}

/**
 * Cut the product out of a plain white background. It starts at the edges and stops at the first
 * color, so white inside the label stays. null when the background isn't white or the cut leaks.
 */
export async function cutOut(photo: Buffer): Promise<Buffer | null> {
  const img = sharp(photo).rotate().resize(1000, 1000, { fit: "inside", withoutEnlargement: true }).ensureAlpha();
  const { data, info: { width: w, height: h } } = await img.raw().toBuffer({ resolveWithObject: true });
  const clear = (i: number) => data[i * 4 + 3]! < 8;
  const white = (i: number) => clear(i) || Math.min(data[i * 4]!, data[i * 4 + 1]!, data[i * 4 + 2]!) >= 249;
  const edge: number[] = [];
  for (let x = 0; x < w; x++) edge.push(x, (h - 1) * w + x);
  for (let y = 0; y < h; y++) edge.push(y * w, y * w + w - 1);
  if (edge.filter(white).length < edge.length * 0.9) return null;
  const out = new Uint8Array(w * h), todo = edge.filter((i) => white(i) && !out[i] && (out[i] = 1));
  while (todo.length) {
    const i = todo.pop()!, x = i % w;
    for (const n of [x > 0 ? i - 1 : -1, x < w - 1 ? i + 1 : -1, i - w, i + w]) if (n >= 0 && n < w * h && !out[n] && white(n)) { out[n] = 1; todo.push(n); }
  }
  let left = w, right = 0, top = h, bottom = 0, kept = 0;
  for (let i = 0; i < w * h; i++) if (!out[i]) { kept++; const x = i % w, y = (i - x) / w; left = Math.min(left, x); right = Math.max(right, x); top = Math.min(top, y); bottom = Math.max(bottom, y); }
  if (kept < w * h * 0.04 || kept / ((right - left + 1) * (bottom - top + 1)) < 0.62) return null;
  const mask = Buffer.alloc(w * h);
  for (let i = 0; i < w * h; i++) mask[i] = out[i] ? 0 : data[i * 4 + 3]!;
  const soft = await sharp(mask, { raw: { width: w, height: h, channels: 1 } }).blur(0.7).toColourspace("b-w").raw().toBuffer();
  for (let i = 0; i < w * h; i++) data[i * 4 + 3] = Math.min(soft[i]!, data[i * 4 + 3]!);
  return sharp(data, { raw: { width: w, height: h, channels: 4 } }).extract({ left, top, width: right - left + 1, height: bottom - top + 1 }).png().toBuffer();
}

async function compose(kind: Kind, sku: Sku, cut: Buffer | null, photo: Buffer, w: number, h: number): Promise<Buffer> {
  const box = kind === "hero-studio" ? { w: 640, h: 760, x: 512, floor: 900 } : kind === "lifestyle-context" ? { w: 560, h: 720, x: 470, floor: 1090 } : { w: 430, h: 690, x: 280, floor: 860 };
  // At most 3 times its size: a tiny photo would only turn into a blur.
  const size = await sharp(cut ?? photo).metadata();
  box.w = Math.min(box.w, (size.width ?? 0) * 3 || box.w); box.h = Math.min(box.h, (size.height ?? 0) * 3 || box.h);
  // A photo that can't be cut out cleanly is shown whole, as a card.
  const item = cut
    ? await sharp(cut).resize(box.w, box.h, { fit: "inside" }).png().toBuffer({ resolveWithObject: true })
    : await sharp(photo).rotate().resize(box.w, box.h, { fit: "inside" }).flatten({ background: "#fff" }).ensureAlpha().png().toBuffer({ resolveWithObject: true });
  const { width: iw, height: ih } = item.info, left = Math.round(box.x - iw / 2);
  if (kind !== "lifestyle-context" && ih < box.h * 0.6) box.floor = Math.round(h / 2 + ih / 2 + 40);
  const top = Math.round(box.floor - ih);
  const s = scene(sku);
  const back = kind === "lifestyle-context"
    ? `<defs><linearGradient id="w" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${s.wall[0]}"/><stop offset="1" stop-color="${s.wall[1]}"/></linearGradient>
       <linearGradient id="t" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${s.table}"/><stop offset="1" stop-color="${s.table}" stop-opacity=".82"/></linearGradient>
       <filter id="b"><feGaussianBlur stdDeviation="16"/></filter><filter id="c"><feGaussianBlur stdDeviation="7"/></filter></defs>
       <rect width="${w}" height="${h}" fill="#fff"/><rect width="${w}" height="960" fill="url(#w)"/>
       <g filter="url(#b)" fill="${s.light}" opacity=".62"><path d="M560 60 L760 20 L640 470 L440 510Z"/><path d="M800 12 L1000 -28 L880 422 L680 462Z"/><path d="M430 550 L630 510 L550 810 L350 850Z"/><path d="M670 502 L870 462 L790 762 L590 802Z"/></g>
       <rect y="945" width="${w}" height="${h - 945}" fill="url(#t)"/><rect y="945" width="${w}" height="5" fill="#fff" opacity=".35"/>
       <g filter="url(#c)"><g fill="${s.prop}"><ellipse cx="900" cy="640" rx="46" ry="150" transform="rotate(18 900 640)"/><ellipse cx="820" cy="680" rx="40" ry="130" transform="rotate(-20 820 680)"/><ellipse cx="965" cy="730" rx="38" ry="120" transform="rotate(42 965 730)"/></g>
       <path d="M800 820 h160 l-18 190 h-124Z" fill="#f4f1ea"/></g><ellipse cx="885" cy="1012" rx="100" ry="14" fill="#000" opacity=".16" filter="url(#c)"/>`
    : `<defs><radialGradient id="g" cx=".5" cy=".42" r=".75"><stop offset="0" stop-color="#ffffff"/><stop offset="1" stop-color="${kind === "hero-studio" ? "#dfe6e1" : "#e3ece4"}"/></radialGradient></defs><rect width="${w}" height="${h}" fill="url(#g)"/>`;
  const shade = cut
    ? `<defs><filter id="s" x="-50%" y="-200%" width="200%" height="500%"><feGaussianBlur stdDeviation="17"/></filter><filter id="k" x="-50%" y="-200%" width="200%" height="500%"><feGaussianBlur stdDeviation="5"/></filter></defs><ellipse cx="${box.x + 14}" cy="${box.floor - 4}" rx="${iw * 0.52}" ry="25" fill="#16261c" opacity=".34" filter="url(#s)"/><ellipse cx="${box.x}" cy="${box.floor - 4}" rx="${iw * 0.44}" ry="8" fill="#16261c" opacity=".5" filter="url(#k)"/>`
    : `<defs><filter id="s" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="18"/></filter></defs><rect x="${left}" y="${top + 14}" width="${iw}" height="${ih}" rx="22" fill="#16261c" opacity=".22" filter="url(#s)"/>`;
  const layers: OverlayOptions[] = [{ input: svg(w, h, shade) }, { input: cut ? item.data : await sharp(item.data).composite([{ input: svg(iw, ih, `<rect width="${iw}" height="${ih}" rx="22" fill="#fff"/>`), blend: "dest-in" }]).png().toBuffer(), left, top }];
  if (kind === "ingredient-callout") {
    const rows = [...sku.ingredients].sort((a, b) => Number(a.amount === null) - Number(b.amount === null)).slice(0, 4);
    const big = rows.length < 3 ? 1.4 : 1, step = 172 * big, at = 512 - rows.length * step / 2;
    layers.push({ input: svg(w, h, rows.map((r, n) => {
      const words = r.name.split(/\s+/), lines: string[] = [""];
      for (const t of words) if (`${lines.at(-1)} ${t}`.trim().length > 21 / big) lines.push(t); else lines[lines.length - 1] = `${lines.at(-1)} ${t}`.trim();
      const name = lines.length > 2 ? [lines[0]!, `${lines[1]}…`] : lines;
      const y = at + n * step;
      return `<path d="M548 ${y} H964" stroke="#1f4a33" stroke-opacity=".28" stroke-width="2"/><text x="548" y="${y + 62 * big}" font-family="Inter,Arial,sans-serif" font-size="${44 * big}" font-weight="700" fill="#1f4a33">${r.amount === null ? "" : xml(amountText(r))}</text><text x="548" y="${y + 104 * big}" font-family="Inter,Arial,sans-serif" font-size="${29 * big}" fill="#2c3a31">${name.map((l, k) => `<tspan x="548" dy="${k ? 34 * big : 0}">${xml(l)}</tspan>`).join("")}</text>`;
    }).join("")) });
  }
  return sharp(svg(w, h, back)).composite(layers).png().toBuffer();
}

async function edit(kind: Kind, sku: Sku, photo: Buffer, ratio: string, client: GeminiLike): Promise<{ data: Buffer; id: string | null }> {
  const png = await sharp(photo).rotate().resize(1536, 1536, { fit: "inside", withoutEnlargement: true }).png().toBuffer();
  const r = await client.models.generateContent({
    model: config.GEMINI_IMAGE_MODEL,
    contents: [{ role: "user", parts: [{ inlineData: { mimeType: "image/png", data: png.toString("base64") } }, { text: prompt(kind, sku) }] }],
    config: { responseModalities: ["IMAGE"], imageConfig: { aspectRatio: ratio, imageSize: "1K" } },
  });
  const data = r.candidates?.[0]?.content?.parts?.find((p) => p.inlineData?.data)?.inlineData?.data;
  if (!data) throw new Error("the model returned no picture");
  return { data: Buffer.from(data, "base64"), id: r.responseId ?? null };
}

export async function enhanceImages(sku: Sku, o: { dryRun: boolean; client?: GeminiLike; load?: typeof loadPhoto }): Promise<{ images: PageImage[]; files: Map<string, Buffer>; log: ImageLog[]; notes: string[] }> {
  const notes: string[] = [];
  let photo: Buffer, real = false;
  try {
    if (!sku.image) throw new Error("There is no photo on file.");
    photo = await sharp(await (o.load ?? loadPhoto)(sku.image)).rotate().png().toBuffer();
    real = true;
  } catch (e) {
    notes.push(`${(e as Error).message} A drawing stands in for it.`);
    photo = await sharp(drawnProduct(sku)).png().toBuffer();
  }
  const { width: pw = 0, height: ph = 0 } = await sharp(photo).metadata();
  const small = real && Math.max(pw, ph) < MIN_EDIT;
  if (small) notes.push(`The photo is only ${pw} by ${ph} pixels, too small to read the label. Get a larger one before you use these pictures.`);
  const client = o.dryRun || !real || small ? null : o.client ?? new GoogleGenAI({ apiKey: config.GEMINI_API_KEY });
  const cut = real ? await cutOut(photo) : photo;
  const files = new Map<string, Buffer>([["images/source.png", photo]]), images: PageImage[] = [], log: ImageLog[] = [];
  for (const { kind, ratio, w, h } of KINDS) {
    let made: { data: Buffer; id: string | null } | null = null, note = "";
    if (client) made = await edit(kind, sku, photo, ratio, client).catch((e: Error) => { note = `Gemini failed: ${e.message.slice(0, 200)}. The photo was placed on a drawn background instead.`; notes.push(`${kind}: ${note}`); return null; });
    const data = made ? await sharp(made.data).resize(w, h, { fit: "cover" }).png().toBuffer() : await compose(kind, sku, cut, photo, w, h);
    const file = `images/${kind}.png`;
    files.set(file, data);
    files.set(`images/${kind}.webp`, await sharp(data).webp({ quality: 86 }).toBuffer());
    const alt = { "hero-studio": sku.title, "lifestyle-context": `${sku.title} on a table`, "ingredient-callout": `${sku.title} with its main ingredients${sku.ingredients.length ? `: ${sku.ingredients.slice(0, 4).map((i) => `${i.name}${i.amount === null ? "" : ` ${amountText(i)}`}`).join(", ")}` : ""}` }[kind];
    images.push({ file, kind, alt, width: w, height: h, sha256: createHash("sha256").update(data).digest("hex"), generatedByModel: !!made });
    log.push({ file, model: made ? config.GEMINI_IMAGE_MODEL : "none: drawn by code", promptVersion: PROMPT_VERSION, sourceImageRef: real ? sku.image : "none: drawing", aspectRatio: ratio, providerResponseId: made?.id ?? null, prompt: made ? prompt(kind, sku) : null, note });
  }
  return { images, files, log, notes };
}
