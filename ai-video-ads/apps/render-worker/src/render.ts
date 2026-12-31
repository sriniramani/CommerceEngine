// Renders one creative to MP4 with Remotion. Its props decide the file name, so nothing renders twice.
import { existsSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync } from "node:fs";
import { createHash } from "node:crypto";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { TIMES, type BrandKit, type Product, type Storyboard } from "@ads/script-engine/schemas.ts";
import { COMPOSITION, FPS, spoken, stable, type AdProps, type Ratio } from "./props.ts";
import { speak } from "./voice.ts";

const HERE = fileURLToPath(new URL(".", import.meta.url));
const ASSETS = path.join(HERE, "..", "assets");
export interface Rendered { video: string; poster: string; reused: boolean }

export async function buildProps(product: Product, brand: BrandKit, board: Storyboard, ratio: Ratio): Promise<AdProps> {
  const voices = [];
  for (const [i, text] of spoken(board, ratio).entries()) {
    const voice = await speak(text);
    const room = TIMES[i]![1] - TIMES[i]![0];
    if (voice && voice.seconds > room) throw new Error(`The voice of scene ${i + 1} lasts ${voice.seconds.toFixed(1)} s and has ${room} s.`);
    voices.push(voice);
  }
  return { product, brand, board, voices };
}

/** The template and pictures count too, so a changed design is rendered again. */
export function renderKey(props: AdProps, ratio: Ratio): string {
  const h = createHash("sha256").update(ratio + stable(props));
  for (const f of ["Ad.tsx", "Root.tsx"]) h.update(readFileSync(path.join(HERE, f)));
  for (const f of readdirSync(ASSETS).filter((x) => x !== "voice").sort()) h.update(readFileSync(path.join(ASSETS, f)));
  return h.digest("hex").slice(0, 16);
}

let queue: Promise<unknown> = Promise.resolve();
/** One render at a time: each one runs a browser and a video encoder. */
export function render(props: AdProps, ratio: Ratio, outDir: string, log: (s: string) => void = () => {}): Promise<Rendered> {
  const job = queue.then(() => renderNow(props, ratio, outDir, log));
  queue = job.catch(() => {});
  return job;
}

export async function openComposition(props: AdProps, ratio: Ratio) {
  const [{ bundle }, renderer] = await Promise.all([import("@remotion/bundler"), import("@remotion/renderer")]);
  const serveUrl = await bundle({ entryPoint: path.join(HERE, "Root.tsx"), publicDir: ASSETS });
  // Remotion downloads its own small browser the first time (about 100 MB). BROWSER_PATH names another one.
  const browserExecutable = process.env.BROWSER_PATH ?? null;
  await renderer.ensureBrowser({ browserExecutable });
  const composition = await renderer.selectComposition({ serveUrl, id: COMPOSITION[ratio], inputProps: props, browserExecutable });
  return { renderer, common: { serveUrl, composition, inputProps: props, browserExecutable } };
}

async function renderNow(props: AdProps, ratio: Ratio, outDir: string, log: (s: string) => void): Promise<Rendered> {
  const name = `${props.product.sku}-${ratio.replace(":", "x")}-${renderKey(props, ratio)}`;
  const video = path.join(outDir, `${name}.mp4`);
  const poster = path.join(outDir, `${name}.jpg`);
  if (existsSync(video) && existsSync(poster)) return { video, poster, reused: true };
  mkdirSync(outDir, { recursive: true });
  const { renderer, common } = await openComposition(props, ratio);
  try {
    await renderer.renderStill({ ...common, output: poster, frame: 6 * FPS, imageFormat: "jpeg", jpegQuality: 85 });
    let last = 0;
    // Written under another name first, so a render that stops half way is never taken for a finished one.
    const part = path.join(outDir, `${name}.part.mp4`);
    await renderer.renderMedia({ ...common, codec: "h264", crf: 20, pixelFormat: "yuv420p", audioCodec: "aac", concurrency: Number(process.env.RENDER_CONCURRENCY ?? 2), outputLocation: part,
      onProgress: ({ progress }) => { if (progress - last >= 0.2) { last = progress; log(`${COMPOSITION[ratio]} ${Math.round(progress * 100)}%`); } } });
    renameSync(part, video);
  } finally {
    // The bundle sits in the temp folder. Left there, a large batch fills the disk.
    rmSync(common.serveUrl, { recursive: true, force: true });
  }
  return { video, poster, reused: false };
}
