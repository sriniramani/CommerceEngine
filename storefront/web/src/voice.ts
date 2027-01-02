/** Listening and speaking. Sound goes to this shop's own server as one short WAV for each sentence.
 * Replies use a voice installed on the shopper's device, so the text isn't sent to a voice company. */

export type VoiceState = "off" | "listening" | "hearing" | "thinking" | "speaking";

function wav(chunks: Float32Array[], rate: number): ArrayBuffer {
  const all = new Float32Array(chunks.reduce((n, c) => n + c.length, 0));
  let at = 0;
  for (const c of chunks) { all.set(c, at); at += c.length; }
  const step = rate / 16000, n = Math.floor(all.length / step), out = new DataView(new ArrayBuffer(44 + n * 2));
  const word = (o: number, s: string) => [...s].forEach((c, i) => out.setUint8(o + i, c.charCodeAt(0)));
  word(0, "RIFF"); out.setUint32(4, 36 + n * 2, true); word(8, "WAVEfmt "); out.setUint32(16, 16, true);
  out.setUint16(20, 1, true); out.setUint16(22, 1, true); out.setUint32(24, 16000, true);
  out.setUint32(28, 32000, true); out.setUint16(32, 2, true); out.setUint16(34, 16, true);
  word(36, "data"); out.setUint32(40, n * 2, true);
  for (let i = 0; i < n; i++) { // the mean of each step, which also removes hiss
    const from = Math.floor(i * step), to = Math.max(from + 1, Math.floor((i + 1) * step));
    let sum = 0;
    for (let j = from; j < to; j++) sum += all[j]!;
    out.setInt16(44 + i * 2, Math.max(-1, Math.min(1, sum / (to - from))) * 32767, true);
  }
  return out.buffer as ArrayBuffer;
}

const voice = () => window.speechSynthesis?.getVoices().find((v) => v.localService && v.lang.startsWith("en"));

export class Call {
  private ctx?: AudioContext;
  private stream?: MediaStream;
  private turn = 0;
  state: VoiceState = "off";
  constructor(
    private heard: (text: string) => Promise<string>, // gives back the words to say
    private change: (s: VoiceState, problem?: string) => void,
    private level: (v: number) => void,
  ) {}

  private to(s: VoiceState, problem?: string) { this.state = s; this.change(s, problem); }

  hush() { window.speechSynthesis?.cancel(); }

  say(text: string) {
    this.hush();
    const v = voice();
    if (!v || !text) { if (this.state !== "off") this.to("listening"); return; }
    const parts = text.split(/(?<=[a-z\d)"][.?!]) +(?=[A-Z"$])/), mine = ++this.turn;
    this.to("speaking");
    parts.forEach((p, i) => {
      const u = new SpeechSynthesisUtterance(p);
      u.voice = v; u.lang = v.lang; u.rate = 1.04;
      if (i === parts.length - 1) u.onend = () => { if (mine === this.turn && this.state === "speaking") this.to("listening"); };
      speechSynthesis.speak(u);
    });
  }

  async start() {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error("Voice needs a secure page and a microphone. You can type instead.");
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    } catch { throw new Error("I can't use the microphone. Allow it in your browser, or type instead."); }
    window.speechSynthesis?.getVoices(); // some browsers load voices only when asked
    this.ctx = new AudioContext();
    await this.ctx.audioWorklet.addModule("/voice/tap.js");
    const tap = new AudioWorkletNode(this.ctx, "tap"), rate = this.ctx.sampleRate;
    this.ctx.createMediaStreamSource(this.stream).connect(tap);
    let noise = 0.005, voiced = 0, quiet = 0, talking = false, kept: Float32Array[] = [], before: Float32Array[] = [], seen = 0;
    tap.port.onmessage = ({ data }: MessageEvent<Float32Array>) => {
      const ms = (data.length / rate) * 1000;
      let sum = 0;
      for (const x of data) sum += x * x;
      const loudness = Math.sqrt(sum / data.length);
      if (++seen % 12 === 0) this.level(Math.min(1, loudness * 9));
      if (this.state === "thinking") return;
      // While the assistant speaks, ask for a louder voice, so its own echo doesn't interrupt it.
      const loud = loudness > Math.max(noise * 3, 0.012) * (this.state === "speaking" ? 2 : 1);
      if (!talking) {
        if (!loud) noise = noise * 0.98 + loudness * 0.02;
        before.push(data);
        if (before.length * ms > 300) before.shift();
        voiced = loud ? voiced + ms : Math.max(0, voiced - ms);
        if (voiced > 90) { talking = true; quiet = 0; kept = before; before = []; this.turn++; this.hush(); this.to("hearing"); }
        return;
      }
      kept.push(data);
      quiet = loud ? 0 : quiet + ms;
      if (quiet > 650 || kept.length * ms > 28000) { talking = false; voiced = 0; const sound = kept; kept = []; void this.send(wav(sound, rate)); }
    };
    this.to("listening");
  }

  private async send(sound: ArrayBuffer) {
    this.to("thinking");
    try {
      const r = await fetch("/api/listen", { method: "POST", body: sound, headers: { "Content-Type": "audio/wav" } });
      const { text } = (await r.json()) as { text?: string };
      if (!r.ok) throw new Error();
      if (!this.ctx) return;
      if (!text || !/\w/.test(text)) return this.to("listening");
      const words = await this.heard(text);
      if (this.ctx) this.say(words);
    } catch { if (this.ctx) this.to("listening", "I didn't catch that. Please say it again."); }
  }

  stop() {
    this.turn++; this.hush();
    this.stream?.getTracks().forEach((t) => t.stop());
    void this.ctx?.close();
    this.ctx = this.stream = undefined;
    this.level(0); this.to("off");
  }
}
