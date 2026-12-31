// The 30-second ad. One component draws both sizes: 1920x1080 for a TV and 1080x1920 for a phone.
// Every word on screen comes from the storyboard, the product record or the brand kit.
import { QRCodeSVG } from "qrcode.react";
import type { CSSProperties, ReactNode } from "react";
import { AbsoluteFill, Audio, Easing, Img, Sequence, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { TIMES } from "../../script-engine/src/times.ts";
import type { AdProps, Voice } from "./props.ts";

const FPS = 30;
const LEAD = 5; // frames before the voice starts
const box = (left: number, top: number, width: number, height?: number): CSSProperties => ({ position: "absolute", left, top, width, height });
const useTall = () => { const { width, height } = useVideoConfig(); return height > width; };
const useIn = (delay = 0) => { const f = useCurrentFrame(); return spring({ frame: f - delay, fps: FPS, config: { damping: 18, stiffness: 130 } }); };

function Rise({ delay = 0, style, children }: { delay?: number; style?: CSSProperties; children: ReactNode }) {
  const t = useIn(delay);
  return <div style={{ ...style, opacity: Math.min(1, t * 1.3), transform: `translateY(${(1 - t) * 36}px)` }}>{children}</div>;
}

function Headline({ text, size, color, delay = 0 }: { text: string; size: number; color: string; delay?: number }) {
  const f = useCurrentFrame();
  return (
    <div style={{ fontSize: size, fontWeight: 800, lineHeight: 1.02, letterSpacing: "-0.035em", color, textWrap: "balance" }}>
      {text.split(" ").map((w, i) => {
        const t = spring({ frame: f - delay - i * 3, fps: FPS, config: { damping: 16, stiffness: 150 } });
        return <span key={i} style={{ display: "inline-block", marginRight: "0.24em", opacity: Math.min(1, t * 1.4), transform: `translateY(${(1 - t) * 0.5}em)` }}>{w}</span>;
      })}
    </div>
  );
}

/** Soft capsules that drift behind the product. */
function Capsules({ color, count = 7 }: { color: string; count?: number }) {
  const f = useCurrentFrame();
  const { width, height } = useVideoConfig();
  return <>{Array.from({ length: count }, (_, i) => {
    const x = ((i * 0.381 + 0.08) % 1) * width, y = (((i * 0.617 + 0.1) % 1) * height + f * -(0.5 + (i % 3) * 0.3) + height) % height;
    const w = 90 + (i % 4) * 34;
    return <div key={i} style={{ position: "absolute", left: x, top: y, width: w, height: w * 0.38, borderRadius: w, transform: `rotate(${i * 47 + f * 0.25}deg)`, overflow: "hidden", opacity: 0.32, display: "flex" }}>
      <div style={{ flex: 1, background: color }} /><div style={{ flex: 1, background: color, opacity: 0.55 }} />
    </div>;
  })}</>;
}

function Bottle({ file, style, delay = 0, grow = 0.04 }: { file: string; style: CSSProperties; delay?: number; grow?: number }) {
  const f = useCurrentFrame();
  const t = useIn(delay);
  return (
    <div style={{ ...style, opacity: Math.min(1, t * 1.5), transform: `translateY(${(1 - t) * 60}px) scale(${1 + (f / 300) * grow})` }}>
      <div style={{ position: "absolute", left: "6%", right: "6%", bottom: "-1.5%", height: "5%", borderRadius: "50%", background: "radial-gradient(closest-side, rgba(60,35,10,.38), transparent)" }} />
      <Img src={staticFile(file)} style={{ position: "absolute", inset: 0, width: "100%", height: "100%", objectFit: "contain" }} />
    </div>
  );
}

/** Captions follow the voice, a few words at a time. Without a voice they are spread over the scene. */
function Captions({ voice, text, seconds, dark, brand }: { voice: Voice | null; text: string; seconds: number; dark: boolean; brand: AdProps["brand"] }) {
  const tall = useTall();
  const now = (useCurrentFrame() - LEAD) / FPS;
  const plain = text.split(/\s+/);
  const words = voice?.words ?? plain.map((w, i) => ({ text: w, start: (i / plain.length) * (seconds - 0.6), end: ((i + 1) / plain.length) * (seconds - 0.6) }));
  const groups: (typeof words)[] = [[]];
  for (const w of words) {
    const g = groups.at(-1)!;
    g.push(w);
    if (g.length >= (tall ? 5 : 8) || /[.?!,]$/.test(w.text)) groups.push([]);
  }
  // A single left-over word reads better with the group before it.
  const lines = groups.filter((g) => g.length).reduce<(typeof words)[]>((a, g) => { g.length < 2 && a.length ? a.at(-1)!.push(...g) : a.push(g); return a; }, []);
  const line = lines.findLast((g) => now >= g[0]!.start - 0.08);
  if (!line || now > line.at(-1)!.end + 0.7) return null;
  return (
    <div style={{ ...box(tall ? 60 : 200, tall ? 1100 : 760, tall ? 960 : 1520, tall ? 204 : 104), display: "flex", alignItems: "flex-end", justifyContent: "center", textAlign: "center" }}>
      <span style={{ display: "inline-block", padding: tall ? "14px 30px" : "10px 30px", borderRadius: 18, background: dark ? "rgba(0,0,0,.34)" : brand.primaryColor, color: "#fff", fontSize: tall ? 50 : 42, fontWeight: 700, lineHeight: 1.25 }}>
        {line.map((w, i) => <span key={i} style={{ color: now >= w.start - 0.03 ? brand.secondaryColor : "#fff" }}>{w.text}{i < line.length - 1 ? " " : ""}</span>)}
      </span>
    </div>
  );
}

function Source({ label, brand, dark }: { label: string; brand: AdProps["brand"]; dark: boolean }) {
  const tall = useTall();
  return (
    <Rise delay={16} style={{ ...box(tall ? 60 : 96, tall ? 1326 : 884, tall ? 960 : 1728), display: "flex" }}>
      <div style={{ display: "flex", alignItems: "center", gap: 18, padding: "12px 24px 12px 18px", borderRadius: 14, background: dark ? brand.backgroundColor : "#fff", color: brand.primaryColor, fontSize: tall ? 32 : 30, fontWeight: 600, lineHeight: 1.2 }}>
        <span style={{ fontSize: 24, fontWeight: 800, padding: "5px 12px", borderRadius: 8, background: brand.primaryColor, color: "#fff" }}>Source</span>{label}
      </div>
    </Rise>
  );
}

function Legal({ children, color }: { children: ReactNode; color: string }) {
  const tall = useTall();
  return <div style={{ ...box(tall ? 60 : 96, tall ? 1418 : 958, tall ? 960 : 1728), fontSize: tall ? 27 : 25, fontWeight: 500, lineHeight: 1.3, color }}>{children}</div>;
}

function Bar({ product, brand }: Pick<AdProps, "product" | "brand">) {
  const f = useCurrentFrame();
  const { formMg, nutrientMg, form, nutrient } = product.ingredient;
  const ease = { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.out(Easing.cubic) } as const;
  const whole = interpolate(f, [40, 85], [0, 100], ease);
  const part = interpolate(f, [115, 150], [0, (nutrientMg / formMg) * 100], ease);
  const seen = interpolate(f, [120, 140], [0, 1], ease);
  return (
    <div style={{ marginTop: 44 }}>
      <div style={{ fontSize: 32, fontWeight: 600, marginBottom: 14, opacity: whole / 100 }}>{form}: {formMg} mg</div>
      <div style={{ position: "relative", height: 84 }}>
        <div style={{ position: "absolute", inset: 0, width: `${whole}%`, borderRadius: 16, background: brand.secondaryColor }} />
        <div style={{ position: "absolute", top: 0, bottom: 0, width: `${part}%`, borderRadius: 16, background: brand.accentColor }} />
      </div>
      <div style={{ fontSize: 32, fontWeight: 700, marginTop: 14, color: brand.accentColor, opacity: seen }}>{nutrient} itself: {nutrientMg} mg</div>
    </div>
  );
}

function Hook({ board, product, brand }: AdProps) {
  const tall = useTall();
  const f = useCurrentFrame();
  const s = board.scenes[0]!;
  // Close up on the label, so the first frame already shows the product.
  const zoom = interpolate(f, [0, 90], [1, 1.07]);
  return (
    <>
      {tall
        ? <div style={{ ...box(60, 690, 960, 490), borderRadius: 36, overflow: "hidden", background: "#fff" }}>
            <Img src={staticFile(product.imageFile)} style={{ position: "absolute", left: 40, top: -738, width: 880, transform: `scale(${zoom})`, transformOrigin: "50% 66%" }} />
          </div>
        : <div style={{ ...box(885, -690, 1050, 1865), transform: `scale(${zoom}) rotate(-4deg)`, transformOrigin: "50% 75%" }}>
            <Img src={staticFile(product.imageFile)} style={{ width: "100%", height: "100%", objectFit: "contain" }} />
          </div>}
      <div style={tall ? box(60, 276, 960) : box(96, 170, 860)}>
        {/* A negative delay: the words are there in the first frame, before a thumb can move on. */}
        <Headline text={s.headline} size={tall ? 150 : 176} color={brand.primaryColor} delay={-16} />
        <Rise delay={22} style={{ fontSize: 44, fontWeight: 600, marginTop: 30, color: brand.accentColor }}>{s.subheadline}</Rise>
      </div>
    </>
  );
}

function Why({ board, product, brand }: AdProps) {
  const tall = useTall();
  const s = board.scenes[1]!;
  return (
    <>
      <Capsules color={brand.secondaryColor} />
      <Bottle file={product.imageFile} style={tall ? box(60, 276, 330, 586) : box(150, 90, 380, 675)} />
      <div style={{ ...(tall ? box(430, 330, 590) : box(690, 130, 1110)), color: brand.primaryColor }}>
        <Headline text={s.headline} size={tall ? 92 : 122} color={brand.primaryColor} delay={6} />
        <Rise delay={18} style={{ fontSize: tall ? 40 : 46, fontWeight: 500, lineHeight: 1.25, marginTop: 22 }}>{s.subheadline}</Rise>
        {!tall && <Bar product={product} brand={brand} />}
        {!tall && product.labelMark && <Mark text={product.labelMark} brand={brand} />}
      </div>
      {tall && <div style={{ ...box(60, 866, 960), color: brand.primaryColor }}><Bar product={product} brand={brand} /></div>}
      {tall && product.labelMark && <div style={box(430, 740, 590)}><Mark text={product.labelMark} brand={brand} flat /></div>}
    </>
  );
}

function Mark({ text, brand, flat }: { text: string; brand: AdProps["brand"]; flat?: boolean }) {
  return (
    <Rise delay={185} style={{ marginTop: flat ? 0 : 30, display: "flex", alignItems: "center", gap: 16, fontSize: 30, fontWeight: 600, color: brand.primaryColor }}>
      <Check color={brand.primaryColor} size={40} /> Mark on the label: {text}
    </Rise>
  );
}

const Check = ({ color, size }: { color: string; size: number }) => (
  <svg viewBox="0 0 24 24" width={size} height={size} style={{ flex: "none" }}><circle cx="12" cy="12" r="11" fill={color} /><path d="M7 12.5l3.4 3.4L17 9" fill="none" stroke="#fff" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" /></svg>
);

function Benefits({ board, product, brand, voices }: AdProps) {
  const tall = useTall();
  const s = board.scenes[2]!;
  const claims = product.approvedClaims.filter((c) => s.claimIds.includes(c.id));
  const norm = (t: string) => t.toLowerCase().replace(/[^a-z0-9 ]/g, "");
  // Each benefit appears when the voice reaches it.
  const start = (text: string, i: number) => {
    const words = voices[2]?.words ?? [];
    const want = norm(text).split(" ");
    const at = words.findIndex((_, k) => want.slice(0, 3).every((w, j) => norm(words[k + j]?.text ?? "") === w));
    return at >= 0 ? words[at]!.start * FPS + LEAD - 4 : 20 + i * 60;
  };
  return (
    <>
      <div style={{ ...(tall ? box(380, 262, 320, 320) : box(110, 110, 620, 620)), borderRadius: "50%", background: brand.backgroundColor }} />
      <Bottle file={product.imageFile} style={tall ? box(462, 290, 156, 264) : box(278, 170, 284, 500)} />
      <div style={{ ...(tall ? box(60, 610, 960) : box(830, 110, 990)), color: "#fff" }}>
        <Headline text={s.headline} size={tall ? 84 : 100} color={brand.secondaryColor} delay={2} />
        {claims.map((c, i) => (
          <Rise key={c.id} delay={start(c.text, i)} style={{ display: "flex", alignItems: "center", gap: 24, marginTop: tall ? 28 : 40, fontSize: tall ? 44 : 50, fontWeight: 600, lineHeight: 1.18 }}>
            <Check color={brand.accentColor} size={tall ? 56 : 62} /><span>{c.text[0]!.toUpperCase() + c.text.slice(1)}*</span>
          </Rise>
        ))}
      </div>
    </>
  );
}

function Win({ board, product, brand }: AdProps) {
  const tall = useTall();
  const s = board.scenes[3]!;
  const f = useCurrentFrame();
  const price = `$${(product.priceCents / 100).toFixed(2)}`;
  const pulse = 1 + Math.max(0, Math.sin((f - 60) / 9)) * 0.025;
  const facts = (
    <>
      <Headline text={s.headline} size={tall ? 80 : 88} color={brand.primaryColor} delay={2} />
      <Rise delay={14} style={{ marginTop: 26, display: "flex", alignItems: "baseline", gap: 22, flexWrap: "wrap", color: brand.primaryColor }}>
        <span style={{ fontSize: tall ? 92 : 100, fontWeight: 800, letterSpacing: "-0.03em", color: brand.accentColor }}>{price}</span>
        <span style={{ fontSize: 38, fontWeight: 600 }}>{product.size}</span>
      </Rise>
    </>
  );
  return (
    <>
      <Capsules color={brand.secondaryColor} count={6} />
      <Bottle file={product.imageFile} style={tall ? box(60, 290, 370, 657) : box(130, 80, 390, 690)} />
      {tall ? <div style={box(470, 330, 550)}>{facts}</div> : <div style={box(600, 170, 780)}>{facts}
        <Rise delay={24} style={{ marginTop: 30, fontSize: 34, fontWeight: 500, lineHeight: 1.3, color: brand.primaryColor }}>{product.brand}<br />{product.name}</Rise></div>}
      {tall
        ? <Rise delay={30} style={{ ...box(140, 1000, 800, 130), transformOrigin: "center" }}>
            <div style={{ height: 130, borderRadius: 65, background: brand.accentColor, color: "#fff", fontSize: 58, fontWeight: 800, display: "grid", placeItems: "center", transform: `scale(${pulse})` }}>Tap to see the label</div>
          </Rise>
        : <Rise delay={24} style={{ ...box(1420, 130, 400), padding: 32, borderRadius: 28, background: "#fff", textAlign: "center" }}>
            <QRCodeSVG value={product.productUrl} size={336} level="M" fgColor={brand.primaryColor} />
            <div style={{ marginTop: 20, fontSize: 33, fontWeight: 800, color: brand.primaryColor }}>Scan to see the label</div>
          </Rise>}
    </>
  );
}

const SCENES = [Hook, Why, Benefits, Win];

export function Ad(props: AdProps) {
  const { brand, board, product, voices } = props;
  const tall = useTall();
  const frame = useCurrentFrame();
  const spoken = board.scenes.map((s, i) => (i === 3 && tall ? board.phoneCallToAction : s.voiceover));
  return (
    <AbsoluteFill style={{ background: brand.backgroundColor, fontFamily: "AdFont, sans-serif" }}>
      <style>{`@font-face{font-family:AdFont;src:url(${staticFile("inter.woff2")});font-weight:100 900;font-display:block}`}</style>
      <Audio src={staticFile("bed.mp3")} volume={(f) => 0.5 * interpolate(f, [0, 12, 860, 899], [0, 1, 1, 0])} />
      {SCENES.map((Scene, i) => {
        const [from, to] = TIMES[i]!;
        const dark = i === 2;
        const evidence = product.evidence.find((e) => e.id === board.scenes[i]!.evidenceId);
        // The next scene opens over this one, so this one stays a little longer.
        return (
          <Sequence key={i} from={from * FPS} durationInFrames={(to - from) * FPS + (i < 3 ? 12 : 0)}>
            <Wipe first={i === 0} color={dark ? brand.primaryColor : brand.backgroundColor}>
              <Scene {...props} />
              {evidence && <Source label={evidence.label} brand={brand} dark={dark} />}
              {i === 2 && <Legal color="#fff">{brand.fdaDisclaimer}</Legal>}
              {i === 3 && <Legal color={brand.primaryColor}>{`${product.labelWarning} Price on ${new Date(product.priceDate).toLocaleDateString("en-US", { dateStyle: "long", timeZone: "UTC" })}. ${brand.fdaDisclaimer.replace(/^\*/, "")}`}</Legal>}
              <Sequence durationInFrames={(to - from) * FPS} layout="none">
                <Captions voice={voices[i] ?? null} text={spoken[i]!} seconds={to - from} dark={dark} brand={brand} />
              </Sequence>
            </Wipe>
            {voices[i] && <Sequence from={LEAD} layout="none"><Audio src={staticFile(voices[i]!.file)} /></Sequence>}
          </Sequence>
        );
      })}
      {/* The hook has the screen to itself. */}
      <div style={{ opacity: interpolate(frame, [92, 104], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }), position: "absolute", right: tall ? 60 : 96, top: tall ? 196 : 48, display: "flex", alignItems: "center", gap: 14, fontSize: 30, fontWeight: 700, color: frame >= 366 && frame < 663 ? "#fff" : brand.primaryColor }}>
        <Img src={staticFile(brand.logoUrl)} style={{ width: 46, height: 46 }} />{brand.brandName}
      </div>
    </AbsoluteFill>
  );
}

function Wipe({ first, color, children }: { first: boolean; color: string; children: ReactNode }) {
  const f = useCurrentFrame();
  const r = first ? 150 : interpolate(f, [0, 13], [0, 150], { extrapolateRight: "clamp", easing: Easing.inOut(Easing.quad) });
  return <AbsoluteFill style={{ background: color, overflow: "hidden", clipPath: `circle(${r}% at 100% 0%)` }}>{children}</AbsoluteFill>;
}
