import { getLang, t } from "./i18n.js";
import { Fragment, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { LuCircleCheck, LuTriangleAlert, LuCircleX, LuInfo, LuX, LuLoaderCircle } from "react-icons/lu";
import { CSAT, REC } from "./lib.jsx";

const tx = (x) => (typeof x === "string" ? t(x) : x);

export function Btn({ kind = "", size = "", icon: I, children, loading, ...p }) {
  return (
    <button className={`btn ${kind} ${size}`} disabled={loading || p.disabled} {...p}>
      {loading ? <LuLoaderCircle className="spin" /> : I ? <I /> : null}
      {children && <span>{tx(children)}</span>}
    </button>
  );
}

export const Pill = ({ kind = "", children, title }) => <span className={`pill ${kind}`} title={title}>{children}</span>;

export function Card({ title, sub, action, children, className = "", pad = true }) {
  return (
    <section className={`card ${className}`}>
      {(title || action) && (
        <header className="card-h">
          <div>{title && <h3>{tx(title)}</h3>}{sub && <p className="muted small">{tx(sub)}</p>}</div>
          {action}
        </header>
      )}
      <div className={pad ? "card-b" : ""}>{children}</div>
    </section>
  );
}

export function PageHead({ title, sub, actions }) {
  return (
    <div className="page-head">
      <div><h1>{tx(title)}</h1>{sub && <p className="muted">{tx(sub)}</p>}</div>
      {actions && <div className="row gap">{actions}</div>}
    </div>
  );
}

export const Spinner = ({ label = "Loading…" }) => <div className="spinner"><LuLoaderCircle className="spin" /> {t(label)}</div>;
export const Typing = () => <span className="typing" aria-label={t("AI is thinking")}><i /><i /><i /></span>;

export function Empty({ icon: I, title, children }) {
  return <div className="empty">{I && <I />}<b>{tx(title)}</b>{children && <div className="muted small">{tx(children)}</div>}</div>;
}

export function ErrorBox({ error, retry }) {
  if (!error) return null;
  return <div className="alert bad"><LuCircleX /> <span>{error}</span>{retry && <button className="link" onClick={retry}>{t("Retry")}</button>}</div>;
}

export function Modal({ title, onClose, children, wide, footer }) {
  useEffect(() => {
    const f = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", f);
    document.body.classList.add("noscroll");
    return () => { window.removeEventListener("keydown", f); document.body.classList.remove("noscroll"); };
  }, [onClose]);
  // rendered at the end of <body>: a dialog opened from inside a card (whose entry animation makes it its own layer)
  // would otherwise sit under the cards that follow it
  return createPortal(
    <div className="modal-bg" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`modal ${wide ? "wide" : ""}`} role="dialog" aria-modal="true" aria-label={title}>
        <header><h3>{tx(title)}</h3><button className="icon-btn" onClick={onClose} aria-label={t("Close")}><LuX /></button></header>
        <div className="modal-b">{children}</div>
        {footer && <footer>{footer}</footer>}
      </div>
    </div>, document.body);
}

export function Field({ label, hint, children, className = "" }) {
  return <label className={`field ${className}`}><span className="lbl">{tx(label)}</span>{children}{hint && <span className="hint">{tx(hint)}</span>}</label>;
}

export function Tabs({ tabs, value, onChange }) {
  const box = useRef(null);
  const [ind, setInd] = useState(null);
  useEffect(() => {
    const b = box.current && box.current.querySelector("button.on");
    setInd(b ? { x: b.offsetLeft, w: b.offsetWidth } : null);
  }, [value, tabs.map((x) => x[2]).join()]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="tabs" role="tablist" ref={box}>
      {ind && <span className="tab-ind" style={{ transform: `translateX(${ind.x}px)`, width: ind.w }} aria-hidden="true" />}
      {tabs.map(([k, l, n]) => (
        <button key={k} role="tab" aria-selected={value === k} className={value === k ? "on" : ""} onClick={() => onChange(k)}>
          {t(l)}{n ? <span className="count">{n}</span> : null}
        </button>
      ))}
    </div>
  );
}

const SEV = { ok: [LuCircleCheck, "ok"], warn: [LuTriangleAlert, "warn"], error: [LuCircleX, "bad"], info: [LuInfo, "info"] };
export function SevIcon({ sev }) { const [I, c] = SEV[sev] || SEV.info; return <I className={`sev ${c}`} />; }

export function Verdict({ verdict, errors = 0, warnings = 0, compact }) {
  const v = verdict === "error"
    ? ["bad", t(errors > 1 ? "Fix {n} things" : "Fix {n} thing", { n: errors }), t("Errors would get this rejected by Finance.")]
    : verdict === "warn" ? ["warn", t("OK — with a note for your approver"), t(warnings > 1 ? "{n} warnings: they don't block you, but the approver sees them." : "{n} warning: it doesn't block you, but the approver sees it.", { n: warnings })]
      : ["ok", t("Good to go"), t("Follows the policy.")];
  if (compact) return <Pill kind={v[0]}>{verdict === "error" ? t(errors > 1 ? "{n} errors" : "{n} error", { n: errors }) : verdict === "warn" ? t(warnings > 1 ? "{n} warnings" : "{n} warning", { n: warnings }) : t("Within policy")}</Pill>;
  return <div className={`verdict ${v[0]}`}><SevIcon sev={verdict === "error" ? "error" : verdict} /><div><b>{v[1]}</b><span>{v[2]}</span></div></div>;
}

/* Rule results; `renderInput(check)` lets a page put a fix-it control under a check (taxi reason, attendees…) */
export function Checks({ items, renderInput, hideOk }) {
  const order = { error: 0, warn: 1, info: 2, ok: 3 };
  const list = [...(items || [])].filter((i) => !(hideOk && i.sev === "ok")).sort((a, b) => order[a.sev] - order[b.sev]);
  if (!list.length) return <p className="muted small">{t("No checks.")}</p>;
  return (
    <ul className="checks">
      {list.map((c, i) => (
        <li key={c.id + i} className={c.sev}>
          <div className="r"><SevIcon sev={c.sev} /><span className="t">{c.text}</span><span className="ref">{c.ref}</span></div>
          {renderInput && c.input && <div className="fix">{renderInput(c)}</div>}
        </li>
      ))}
    </ul>
  );
}

export function RecBadge({ rec, big }) {
  const r = REC[rec];
  if (!r) return null;
  return <span className={`rec ${r.cls} ${big ? "big" : ""}`}><SevIcon sev={r.cls === "bad" ? "error" : r.cls} />{t("AI: {label}", { label: t(r.label) })}</span>;
}

const STATUS = { draft: "", submitted: "info", approved: "ok", paid: "ok", returned: "warn", rejected: "bad", open: "warn", answered: "ok", closed: "" };
export const Status = ({ s, children }) => <Pill kind={STATUS[s] ?? ""}>{children || t(s)}</Pill>;

export function CsatButtons({ value, onRate, label = "Was this helpful?" }) {
  label = t(label);
  const [v, setV] = useState(value || null);
  return (
    <div className="csat">
      <span>{label}</span>
      {CSAT.map(([k, e, l]) => (
        <button key={k} className={v === k ? "on" : ""} disabled={!!v} title={t(l)} aria-label={t(l)} onClick={() => { setV(k); onRate(k); }}>{e}</button>
      ))}
    </div>
  );
}

/* --- answer text: **bold**, bullet lines and clickable citations like (§5), (§9.1), (GA-3) or (FAQ-2) --- */
/* "(§10)" becomes just the chip — its own brackets would show as "( §10 )"; brackets around more text are kept */
const CITE = "§\\d+(?:\\.\\d+)?|GA-\\d+|FAQ-\\d+|D\\d+\\.\\d+";
const CITE_RE = new RegExp(`\\(\\s*(${CITE})\\s*\\)|(${CITE})`, "g");
function cites(text, onCite, key) {
  const out = [];
  let last = 0, j = 0;
  for (const m of text.matchAll(CITE_RE)) {
    if (m.index > last) out.push(<Fragment key={key + "t" + j++}>{text.slice(last, m.index)}</Fragment>);
    const q = m[1] || m[2];
    out.push(<button key={key + "c" + j++} className="cite" onClick={() => onCite && onCite(q.split(".")[0].startsWith("D") ? q : q.replace(/\.\d+$/, ""))}>{q}</button>);
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push(<Fragment key={key + "t" + j}>{text.slice(last)}</Fragment>);
  return out;
}
function inline(text, onCite, key) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((p, i) => {
    if (p.startsWith("**") && p.endsWith("**")) return <b key={key + "b" + i}>{p.slice(2, -2)}</b>;
    return cites(p, onCite, key + i);
  });
}
export function Answer({ text, onCite }) {
  const lines = (text || "").replace(/\r/g, "").split("\n");
  const out = [];
  let list = [];
  const flush = () => { if (list.length) { out.push(<ul key={"u" + out.length}>{list}</ul>); list = []; } };
  lines.forEach((l, i) => {
    const m = l.match(/^\s*(?:[-*•]|\d+\.)\s+(.*)/);
    if (m) list.push(<li key={i}>{inline(m[1], onCite, "l" + i)}</li>);
    else { flush(); if (l.trim()) out.push(<p key={i}>{inline(l, onCite, "p" + i)}</p>); }
  });
  flush();
  return <div className="answer">{out}</div>;
}

/* highlight query terms inside a source excerpt (why did the AI pick this?) */
export function Highlight({ text, terms = [] }) {
  const tt = terms.filter((x) => x && x.length > 2).map((x) => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  if (!tt.length) return <>{text}</>;
  const re = new RegExp(`(${tt.join("|")})`, "gi");
  return <>{text.split(re).map((p, i) => (i % 2 ? <mark key={i}>{p}</mark> : <Fragment key={i}>{p}</Fragment>))}</>;
}

/* A policy section as it reads in the document: tables, lists, headings and bold from its Markdown — no raw "**" or
   "| --- |" — with the question's terms highlighted. Built from React elements only (no HTML injection). */
function mdInline(text, terms, key) {
  return text.split(/(\*\*[^*]+\*\*)/g).map((p, i) => (p.startsWith("**") && p.endsWith("**") && p.length > 4
    ? <b key={key + i}><Highlight text={p.slice(2, -2)} terms={terms} /></b> : <Fragment key={key + i}><Highlight text={p} terms={terms} /></Fragment>));
}
export function SourceText({ text, terms = [] }) {
  const lines = (text || "").replace(/\r/g, "").split("\n");
  const out = [];
  for (let i = 0; i < lines.length;) {
    const l = lines[i];
    if (/^\s*\|/.test(l)) {                                    // a table: consecutive "| a | b |" rows
      const rows = [];
      while (i < lines.length && /^\s*\|/.test(lines[i])) { rows.push(lines[i]); i++; }
      const cells = rows.filter((r) => !/^\s*\|?(\s*:?-{2,}:?\s*\|)+\s*(:?-{2,}:?\s*)?$/.test(r))        // drop "| --- | --- |"
        .map((r) => r.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim()));
      const [head, ...body] = cells;
      out.push(<table key={"t" + i} className="md-tbl"><thead><tr>{(head || []).map((c, j) => <th key={j}>{mdInline(c, terms, "h" + j)}</th>)}</tr></thead>
        <tbody>{body.map((r, k) => <tr key={k}>{r.map((c, j) => <td key={j}>{mdInline(c, terms, `c${k}-${j}`)}</td>)}</tr>)}</tbody></table>);
      continue;
    }
    if (/^\s*(?:[-*•]|\d+\.)\s+/.test(l)) {                     // a list
      const items = [];
      const ordered = /^\s*\d+\./.test(l);
      while (i < lines.length && /^\s*(?:[-*•]|\d+\.)\s+/.test(lines[i])) { items.push(lines[i].replace(/^\s*(?:[-*•]|\d+\.)\s+/, "")); i++; }
      const L = ordered ? "ol" : "ul";
      out.push(<L key={"l" + i}>{items.map((x, k) => <li key={k}>{mdInline(x, terms, "li" + k)}</li>)}</L>);
      continue;
    }
    if (/^\s*#{1,6}\s+/.test(l)) out.push(<p key={i} className="md-h"><b>{mdInline(l.replace(/^\s*#{1,6}\s+/, ""), terms, "hd" + i)}</b></p>);
    else if (l.trim()) out.push(<p key={i}>{mdInline(l, terms, "p" + i)}</p>);
    i++;
  }
  return <div className="src-text md">{out}</div>;
}

export function Stat({ label, value, sub, status, icon: I, animate }) {
  return (
    <div className={`stat ${animate ? "tilt" : ""}`}>
      <div className="stat-l">{I && <I />}{tx(label)}</div>
      <div className="stat-v">{animate && typeof value === "string" ? <CountUp text={value} /> : value}</div>
      {(sub || status) && <div className="stat-s">{sub && <span>{tx(sub)}</span>}{status}</div>}
    </div>
  );
}

const reduced = () => typeof window !== "undefined" && window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/* Animates the first number inside a string once ("−55%", "3.1 h/wk", "7 of 8"). */
export function CountUp({ text, ms = 900 }) {
  const m = String(text).match(/-?\d+(?:\.\d+)?/);
  const target = m ? parseFloat(m[0]) : null;
  const decimals = m && m[0].includes(".") ? m[0].split(".")[1].length : 0;
  const [v, setV] = useState(target === null || reduced() ? target : 0);
  useEffect(() => {
    if (target === null || reduced()) { setV(target); return undefined; }
    let raf; const t0 = performance.now();
    const step = (t) => { const p = Math.min(1, (t - t0) / ms); setV(target * (1 - Math.pow(1 - p, 3))); if (p < 1) raf = requestAnimationFrame(step); };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [target, ms]);
  if (target === null) return <>{text}</>;
  return <>{text.slice(0, m.index)}{Number(v).toFixed(decimals)}{text.slice(m.index + m[0].length)}</>;
}

/* Reveals a new AI answer progressively (about one second), so the answer visibly "arrives". */
export function useTypewriter(text, on) {
  const [n, setN] = useState(on && !reduced() ? 0 : (text || "").length);
  const done = n >= (text || "").length;
  useEffect(() => {
    if (!on || reduced() || !text) { setN((text || "").length); return undefined; }
    let raf; const t0 = performance.now(); const total = Math.min(1400, 300 + text.length * 4);
    const step = (t) => { const p = Math.min(1, (t - t0) / total); setN(Math.round(text.length * p)); if (p < 1) raf = requestAnimationFrame(step); };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [text, on]);
  return [(text || "").slice(0, n), done];
}

const SEAL_WORD = { ko: { approve: "승인", return: "반려", reject: "부결", submit: "제출" }, zh: { approve: "批准", return: "退回", reject: "驳回", submit: "提交" },
  en: { approve: "OK", return: "BACK", reject: "NO", submit: "SENT" } };
const SEAL_SAY = { approve: "Approved by {name} on {date}", return: "Returned by {name} on {date}", reject: "Rejected by {name} on {date}", submit: "Submitted by {name} on {date}" };

/* The approval seal (인주 stamp). SEAL_STYLE=korean (default) keeps 승인 / 반려 on every seal, as on a Korean paper form;
   local puts the reader's language on it. The screen-reader label is always in the reader's language. */
export function Seal({ kind = "approve", name = "", date = "", fresh, style = "korean" }) {
  const id = useRef(`ink${Math.random().toString(36).slice(2, 8)}`).current;
  const lang = getLang();
  const local = style === "local" && lang !== "ko";
  const word = (local ? SEAL_WORD[lang] || SEAL_WORD.en : SEAL_WORD.ko)[kind];
  const ring = { approve: "APPROVED", return: "RETURNED", reject: "REJECTED", submit: "SUBMITTED" }[kind];
  const big = local && lang === "en" ? 17 : 22;
  return (
    <svg className={`seal ${kind} ${fresh && !reduced() ? "fresh" : ""}`} viewBox="0 0 100 100" role="img" aria-label={t(SEAL_SAY[kind], { name, date })}>
      <title>{t(SEAL_SAY[kind], { name, date })}</title>
      <defs>
        <filter id={id}><feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" seed="3" /><feDisplacementMap in="SourceGraphic" scale="2.2" /></filter>
        <path id={`${id}p`} d="M 50,50 m -34,0 a 34,34 0 1,1 68,0" />
      </defs>
      <g filter={`url(#${id})`}>
        <circle cx="50" cy="50" r="45" fill="none" strokeWidth="4" />
        <circle cx="50" cy="50" r="38" fill="none" strokeWidth="1.2" />
        <text fontSize="9" fontWeight="700" letterSpacing="2.4"><textPath href={`#${id}p`} startOffset="50%" textAnchor="middle">{ring}</textPath></text>
        <text x="50" y="60" fontSize={big} fontWeight="800" textAnchor="middle">{word}</text>
        <text x="50" y="76" fontSize="8.5" fontWeight="700" textAnchor="middle">{name}</text>
        <text x="50" y="86" fontSize="7.5" textAnchor="middle">{date}</text>
      </g>
    </svg>
  );
}
