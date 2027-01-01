import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { z } from "zod";

export const APP = fileURLToPath(new URL("../", import.meta.url));
/** The CommerceEngine repository this folder is part of. */
export const REPO = path.resolve(APP, "..");

if (existsSync(path.join(APP, ".env"))) process.loadEnvFile(path.join(APP, ".env"));

const Env = z.object({
  TAVILY_API_KEY: z.string().default(""),
  GEMINI_API_KEY: z.string().default(""),
  GEMINI_TEXT_MODEL: z.string().min(1).default("gemini-3.8-flash"),
  GEMINI_IMAGE_MODEL: z.string().min(1).refine((m) => !m.startsWith("imagen"), "Imagen is retired. Use a Gemini image model.").default("gemini-3.1-flash-image"),
  TAVILY_MAX_AGE_HOURS: z.coerce.number().int().min(-1).max(720).default(168),
  PORT: z.coerce.number().int().default(3100),
  LISTING_ADMIN_KEY: z.string().default(""),
  PRODUCT_PAGES: z.string().default(path.join(APP, "output")),
  PYTHON: z.string().default(""),
});
// An empty line in .env means "use the default".
export const config = Env.parse(Object.fromEntries(Object.entries(process.env).filter(([, v]) => v !== "")));

/** Which keys a live run still needs. */
export const missingKeys = (): string[] => (["TAVILY_API_KEY", "GEMINI_API_KEY"] as const).filter((k) => !config[k]);

/** A request that can't be carried out, with words for the person who made it. */
export class Refused extends Error {
  code: number;
  constructor(code: number, message: string) { super(message); this.code = code; }
}
