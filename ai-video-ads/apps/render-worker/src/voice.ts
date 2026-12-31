// Voiceover with word times. A line is paid for once: the file name is the hash of the words and the voice.
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import type { Voice, Word } from "./props.ts";

export const VOICES = new URL("../assets/voice/", import.meta.url);
/** The voice of the lines that ship with the repository. They were made offline with Kokoro. */
export const SHIPPED_VOICE = "kokoro/af_heart";

export const voiceKey = (text: string, voice: string) => createHash("sha256").update(`${voice}\n${text}`).digest("hex").slice(0, 24);

export async function speak(text: string): Promise<Voice | null> {
  const { ELEVENLABS_API_KEY: key, ELEVENLABS_VOICE_ID: id } = process.env;
  const live = key && id ? `elevenlabs/${id}` : null;
  for (const voice of [live, SHIPPED_VOICE]) {
    const meta = voice && new URL(`${voiceKey(text, voice)}.json`, VOICES);
    if (meta && existsSync(meta)) return JSON.parse(readFileSync(meta, "utf8"));
  }
  if (!live) return null;
  const r = await fetch(`https://api.elevenlabs.io/v1/text-to-speech/${encodeURIComponent(id!)}/with-timestamps?output_format=mp3_44100_128`, {
    method: "POST",
    headers: { "xi-api-key": key!, "content-type": "application/json" },
    body: JSON.stringify({ text, model_id: process.env.ELEVENLABS_MODEL ?? "eleven_multilingual_v2" }),
    signal: AbortSignal.timeout(60_000),
  });
  if (!r.ok) throw new Error(`The voice service answered ${r.status}`);
  const got = (await r.json()) as { audio_base64: string; alignment: { characters: string[]; character_start_times_seconds: number[]; character_end_times_seconds: number[] } };
  const words: Word[] = [];
  let word: Word | null = null;
  got.alignment.characters.forEach((c, i) => {
    if (/\s/.test(c)) { word = null; return; }
    if (!word) words.push((word = { text: "", start: got.alignment.character_start_times_seconds[i]!, end: 0 }));
    word.text += c;
    word.end = got.alignment.character_end_times_seconds[i]!;
  });
  const name = voiceKey(text, live);
  const made: Voice = { file: `voice/${name}.mp3`, seconds: words.at(-1)?.end ?? 0, words };
  mkdirSync(VOICES, { recursive: true });
  writeFileSync(new URL(`${name}.mp3`, VOICES), Buffer.from(got.audio_base64, "base64"));
  writeFileSync(new URL(`${name}.json`, VOICES), JSON.stringify(made));
  return made;
}
