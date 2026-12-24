import { type CSSProperties, useEffect, useRef } from "react";

export type StageMoment = { id: number; stage: string; company: string; x: number; y: number; active: number };

export const EFFECT_MS: Record<string, number> = { offer: 4800, interviewing: 3800, rejected: 5000 };

const CONFETTI = ["#0246f1", "#d4a72c", "#2f7a55", "#86198f", "#f1d9a9", "#0e1430", "#9db5fb"];
const SPARKS = ["#0246f1", "#d4a72c", "#9db5fb"];

type Piece = {
  x: number; y: number; vx: number; vy: number; size: number;
  angle: number; spin: number; color: string; shape: number; life: number;
};

// shoot confetti from both bottom corners and the status pill
function confetti(w: number, h: number, x: number, y: number): Piece[] {
  const pieces: Piece[] = [];
  const burst = (ox: number, oy: number, aim: number, spread: number, count: number, speed: number) => {
    for (let i = 0; i < count; i++) {
      const a = aim + (Math.random() - 0.5) * spread;
      const v = speed * (0.55 + Math.random() * 0.6);
      pieces.push({
        x: ox, y: oy, vx: Math.cos(a) * v, vy: Math.sin(a) * v, size: 6 + Math.random() * 7,
        angle: Math.random() * Math.PI * 2, spin: (Math.random() - 0.5) * 0.35,
        color: CONFETTI[i % CONFETTI.length], shape: i % 3, life: 1,
      });
    }
  };
  burst(0, h, -Math.PI / 3, 0.7, 120, Math.sqrt(h) * 0.8);
  burst(w, h, (-2 * Math.PI) / 3, 0.7, 120, Math.sqrt(h) * 0.8);
  burst(x, y, -Math.PI / 2, Math.PI * 1.6, 70, 15);
  return pieces;
}

// float sparkles up from the status pill and the bottom edge
function sparkles(w: number, h: number, x: number, y: number): Piece[] {
  return Array.from({ length: 110 }, (_, i) => {
    const fromPill = i < 60;
    return {
      x: fromPill ? x + (Math.random() - 0.5) * 120 : Math.random() * w,
      y: fromPill ? y + (Math.random() - 0.5) * 30 : h + Math.random() * 40,
      vx: (Math.random() - 0.5) * 1.2, vy: -(1.5 + Math.random() * 3), size: 3 + Math.random() * 6,
      angle: Math.random() * Math.PI, spin: (Math.random() - 0.5) * 0.08,
      color: SPARKS[i % SPARKS.length], shape: 3, life: 0.6 + Math.random() * 0.4,
    };
  });
}

function drawPiece(ctx: CanvasRenderingContext2D, p: Piece) {
  ctx.save();
  ctx.globalAlpha = Math.max(p.life, 0);
  ctx.translate(p.x, p.y);
  ctx.rotate(p.angle);
  ctx.fillStyle = p.color;
  if (p.shape === 0) {
    ctx.scale(1, Math.cos(p.angle * 2));
    ctx.fillRect(-p.size / 2, -p.size / 4, p.size, p.size / 2);
  } else if (p.shape === 1) {
    ctx.beginPath();
    ctx.arc(0, 0, p.size / 3, 0, Math.PI * 2);
    ctx.fill();
  } else if (p.shape === 2) {
    ctx.scale(Math.cos(p.angle * 1.5), 1);
    ctx.beginPath();
    ctx.moveTo(0, -p.size / 2);
    ctx.lineTo(p.size / 2, p.size / 2);
    ctx.lineTo(-p.size / 2, p.size / 2);
    ctx.fill();
  } else {
    const s = p.size;
    ctx.beginPath();
    ctx.moveTo(0, -s);
    ctx.quadraticCurveTo(0, 0, s, 0);
    ctx.quadraticCurveTo(0, 0, 0, s);
    ctx.quadraticCurveTo(0, 0, -s, 0);
    ctx.quadraticCurveTo(0, 0, 0, -s);
    ctx.fill();
  }
  ctx.restore();
}

function useParticles(canvas: React.RefObject<HTMLCanvasElement | null>, moment: StageMoment) {
  useEffect(() => {
    const element = canvas.current;
    const ctx = element?.getContext("2d");
    if (!element || !ctx || moment.stage === "rejected") return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const dpr = window.devicePixelRatio || 1;
    const w = window.innerWidth;
    const h = window.innerHeight;
    element.width = w * dpr;
    element.height = h * dpr;
    ctx.scale(dpr, dpr);
    const offer = moment.stage === "offer";
    const pieces = offer ? confetti(w, h, moment.x, moment.y) : sparkles(w, h, moment.x, moment.y);
    let frame = 0;
    let raf = 0;
    const tick = () => {
      ctx.clearRect(0, 0, w, h);
      for (const p of pieces) {
        if (p.life <= 0) continue;
        if (offer) {
          p.vx *= 0.98;
          p.vy = Math.min(p.vy * 0.985 + 0.2, 3.2);
          p.x += p.vx + Math.sin((frame + p.size * 10) / 12) * 0.9;
          if (frame > 190) p.life -= 0.015;
        } else {
          p.vy -= 0.012;
          p.x += p.vx + Math.sin(frame / 14 + p.size) * 0.5;
          p.life -= 0.009;
        }
        p.y += p.vy;
        p.angle += p.spin;
        drawPiece(ctx, p);
      }
      frame += 1;
      raf = requestAnimationFrame(tick);
    };
    tick();
    return () => cancelAnimationFrame(raf);
  }, [canvas, moment]);
}

function CalendarIcon() {
  return (
    <svg className="fx-icon" viewBox="0 0 48 48" aria-hidden="true">
      <rect x="7" y="10" width="34" height="31" rx="5" />
      <path d="M7 19h34M16 6v8M32 6v8" />
      <path className="fx-check" d="M17 30l5 5 10-10" />
    </svg>
  );
}

function TrophyIcon() {
  return (
    <svg className="fx-icon" viewBox="0 0 48 48" aria-hidden="true">
      <path d="M15 8h18v10a9 9 0 0 1-18 0z" />
      <path d="M15 12H8a6 6 0 0 0 7 8M33 12h7a6 6 0 0 1-7 8M24 27v7M17 41h14M19 34h10v7H19z" />
    </svg>
  );
}

function PaperPlane() {
  return (
    <svg className="fx-plane" viewBox="0 0 64 64" aria-hidden="true">
      <path d="M6 30L58 8 44 56 30 38z" />
      <path d="M58 8L30 38v14l7-9" />
    </svg>
  );
}

export function StageEffect({ moment, onDone }: { moment: StageMoment; onDone: () => void }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const done = useRef(onDone);
  done.current = onDone;
  const ms = EFFECT_MS[moment.stage];
  useParticles(canvas, moment);

  useEffect(() => {
    const timer = window.setTimeout(() => done.current(), ms);
    return () => window.clearTimeout(timer);
  }, [moment.id, ms]);

  const style = { "--fx-ms": `${ms}ms` } as CSSProperties;
  const still = moment.active === 1 ? "1 application still in play." : `${moment.active} applications still in play.`;

  return (
    <div className={`stage-fx fx-${moment.stage}`} style={style} role="status">
      <canvas ref={canvas} className="fx-canvas" />
      {moment.stage === "interviewing" && [0, 1, 2].map((ring) => (
        <span key={ring} className="fx-ring" style={{ left: moment.x, top: moment.y, animationDelay: `${ring * 260}ms` }} />
      ))}
      {moment.stage === "offer" && (
        <div className="fx-card">
          <TrophyIcon />
          <p className="fx-eyebrow">Offer</p>
          <h2 className="fx-title">You got an offer from {moment.company}!</h2>
          <p className="fx-sub">All that tailoring paid off. Take a moment, this one is yours.</p>
        </div>
      )}
      {moment.stage === "interviewing" && (
        <div className="fx-card">
          <CalendarIcon />
          <p className="fx-eyebrow">Interview</p>
          <h2 className="fx-title">{moment.company} wants to talk</h2>
          <p className="fx-sub">Reread the posting, pick two stories that prove the fit, and look up the team.</p>
        </div>
      )}
      {moment.stage === "rejected" && (
        <>
          <div className="fx-card fx-before">
            <p className="fx-eyebrow">Rejected</p>
            <h2 className="fx-title">{moment.company} passed this time</h2>
          </div>
          <PaperPlane />
          <div className="fx-card fx-after">
            <h2 className="fx-title">On to the next one</h2>
            <p className="fx-sub">{moment.active > 0 ? still : "Every no makes room for the right yes."}</p>
          </div>
        </>
      )}
    </div>
  );
}
