import { useRef, useState } from "react";
import { t } from "./i18n.js";

/* Small SVG charts in the app's design system: thin marks, 4px rounded data-ends, direct labels,
   one y-axis, recessive grid, hover tooltip on every mark. */
const C = { s1: "#5B4BFF", base: "#A9AEC0", neu: "#CDD0DC", bad: "#FF5A4E", grid: "#EEF0F6", axis: "#B4B9C8", ink: "#0E1120", muted: "#5E6478", target: "#0E1120" };
export const CHART_COLORS = C;

function useTip() {
  const ref = useRef(null);
  const [tip, setTip] = useState(null);
  const show = (e, content) => {
    const b = ref.current.getBoundingClientRect();
    setTip({ x: e.clientX - b.left, y: e.clientY - b.top, content, right: e.clientX - b.left > b.width * 0.6 });
  };
  const el = tip && (
    <div className="tip" style={{ left: tip.right ? undefined : tip.x + 12, right: tip.right ? `calc(100% - ${tip.x - 12}px)` : undefined, top: tip.y - 10 }}>{tip.content}</div>
  );
  return { ref, show, hide: () => setTip(null), el };
}

const bar = (x, y0, w, h) => (h <= 4 ? `M${x},${y0} v${-h} h${w} v${h} z` : `M${x},${y0} v${-(h - 4)} q0,-4 4,-4 h${w - 8} q4,0 4,4 v${h - 4} z`);

/* vertical bars with optional dashed target lines (labelled in the right margin) */
export function BarChart({ data, targets = [], label, fmt = (v) => v, height = 230, max: fixedMax }) {
  const tip = useTip();
  const W = 560, H = height, L = 34, B = 28, T = 18, PR = targets.length ? W - 112 : W - 8;
  const max = fixedMax || Math.max(1, ...data.map((d) => d.value), ...targets.map((x) => x.value)) * 1.15;
  const y = (v) => H - B - (v / max) * (H - B - T);
  const bw = Math.min(56, ((PR - L) / data.length) * 0.55), gap = (PR - L - bw * data.length) / data.length;
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((p) => p * max);
  let prev = null;
  return (
    <div className="chart" ref={tip.ref}>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label}>
        {ticks.map((v, i) => <g key={i}><line x1={L} x2={PR} y1={y(v)} y2={y(v)} stroke={C.grid} /><text x={L - 6} y={y(v) + 4} textAnchor="end" className="ax">{Math.round(v)}</text></g>)}
        {/* target lines under the bars and their numbers, so a dashed line never runs through a value */}
        {targets.map((tg) => <line key={tg.label} x1={L} x2={PR} y1={y(tg.value)} y2={y(tg.value)} stroke={C.target} strokeDasharray="5 4" strokeWidth="1.2" />)}
        {data.map((d, i) => {
          const x = L + gap / 2 + i * (bw + gap), h = H - B - y(d.value);
          return (
            <g key={d.label} onMouseMove={(e) => tip.show(e, d.tip || `${d.label}: ${fmt(d.value)}`)} onMouseLeave={tip.hide}>
              <rect x={x - gap / 2} y={T} width={bw + gap} height={H - B - T} fill="transparent" />
              <path className="grow" style={{ animationDelay: `${i * 90}ms` }} d={bar(x, H - B, bw, Math.max(0, h))} fill={d.color || C.s1} />
              <text x={x + bw / 2} y={y(d.value) - 6} textAnchor="middle" className="val">{fmt(d.value)}</text>
              <text x={x + bw / 2} y={H - B + 17} textAnchor="middle" className="ax">{d.label}</text>
            </g>
          );
        })}
        {targets.map((tg) => {
          let yy = y(tg.value);
          const ly = prev !== null && Math.abs(yy - prev) < 26 ? prev + 26 : yy;
          prev = ly;
          return (
            <g key={tg.label}>
              <text x={PR + 6} y={ly + 4} className="tl">{tg.label}</text>
              <text x={PR + 6} y={ly + 16} className="ax">{tg.sub}</text>
            </g>
          );
        })}
        <line x1={L} x2={PR} y1={H - B} y2={H - B} stroke={C.axis} />
      </svg>
      {tip.el}
    </div>
  );
}

/* stacked bars; `percent` = 100% stacked (share), otherwise counts. series: [{key,label,color}] */
export function StackedBars({ groups, series, percent, target, label, height = 230 }) {
  const tip = useTip();
  const W = 560, H = height, L = 34, B = 28, T = 22, PR = target ? W - 112 : W - 8;
  const totals = groups.map((g) => series.reduce((s, k) => s + (g[k.key] || 0), 0));
  const max = percent ? 1 : Math.max(1, ...totals) * 1.15;
  const y = (v) => H - B - (v / max) * (H - B - T);
  const bw = Math.min(56, ((PR - L) / groups.length) * 0.55), gap = (PR - L - bw * groups.length) / groups.length;
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((p) => p * max);
  return (
    <div className="chart" ref={tip.ref}>
      <div className="legend">{series.map((s) => <span key={s.key}><i style={{ background: s.color }} />{s.label}</span>)}</div>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label}>
        {ticks.map((v, i) => <g key={i}><line x1={L} x2={PR} y1={y(v)} y2={y(v)} stroke={C.grid} /><text x={L - 6} y={y(v) + 4} textAnchor="end" className="ax">{percent ? `${Math.round(v * 100)}%` : Math.round(v)}</text></g>)}
        {groups.map((g, i) => {
          const x = L + gap / 2 + i * (bw + gap), tot = totals[i];
          let acc = 0;
          const segs = series.filter((s) => g[s.key]).map((s, j, arr) => {
            const v = percent ? g[s.key] / tot : g[s.key];
            const y1 = y(acc), y2 = y(acc + v), last = j === arr.length - 1;
            acc += v;
            const h = Math.max(0, y1 - y2 - (last ? 0 : 2));
            return <path key={s.key} className="grow" style={{ animationDelay: `${i * 90 + j * 60}ms` }} d={last ? bar(x, y1, bw, y1 - y2) : `M${x},${y1} v${-h} h${bw} v${h} z`} fill={s.color} />;
          });
          const tip = `${g.label}: ` + series.map((s) => `${g[s.key] || 0} ${s.label.toLowerCase()}`).join(" · ");
          return (
            <g key={g.label} onMouseMove={(e) => tip.show(e, tip)} onMouseLeave={tip.hide}>
              <rect x={x - gap / 2} y={T} width={bw + gap} height={H - B - T} fill="transparent" />
              {tot ? segs : <text x={x + bw / 2} y={y(0.06 * max)} textAnchor="middle" className="ax">{t("no data")}</text>}
              {tot ? <text x={x + bw / 2} y={y(percent ? 1 : tot) - 6} textAnchor="middle" className="val">{g.top}</text> : null}
              <text x={x + bw / 2} y={H - B + 17} textAnchor="middle" className="ax">{g.label}</text>
            </g>
          );
        })}
        {target && <g><line x1={L} x2={PR} y1={y(target.value)} y2={y(target.value)} stroke={C.target} strokeDasharray="5 4" strokeWidth="1.2" />
          <text x={PR + 6} y={y(target.value) + 4} className="tl">{target.label}</text><text x={PR + 6} y={y(target.value) + 16} className="ax">{target.sub}</text></g>}
        <line x1={L} x2={PR} y1={H - B} y2={H - B} stroke={C.axis} />
      </svg>
      {tip.el}
    </div>
  );
}

const RAMP = ["#F5F4FF", "#E2DEFF", "#C6BEFF", "#A498FF", "#8070FF", "#5B4BFF", "#4333D8"];
export function Heatmap({ rows, cols, get, rowLabel = "Department" }) {
  const max = Math.max(1, ...rows.flatMap((r) => cols.map((c) => get(r, c.key) || 0)));
  return (
    <div className="heat-wrap">
      <table className="heat">
        <thead><tr><th>{rowLabel}</th>{cols.map((c) => <th key={c.key} title={c.title}>{c.label}<small>{c.key === "gap" ? t("not covered") : (c.short ?? c.title)}</small></th>)}</tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.name}>
              <th>{r.name}</th>
              {cols.map((c) => {
                const v = get(r, c.key) || 0, gap = c.key === "gap";
                const k = v ? Math.min(RAMP.length - 1, 1 + Math.floor((v / max) * (RAMP.length - 2))) : 0;
                return <td key={c.key} title={`${r.name} · ${c.label} ${c.title}: ${t("{n} questions", { n: v })}`}
                  style={{ background: gap && v ? "#FDECEC" : RAMP[k], color: gap && v ? "#C53030" : k >= 4 ? "#fff" : C.ink }}>{v || ""}</td>;
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function HBars({ items, color = C.s1 }) {
  const max = Math.max(1, ...items.map((i) => i.value));
  return (
    <div className="hbars">
      {items.map((i) => (
        <div className="hbar" key={i.label} title={`${i.label}: ${i.value}`}>
          <span className="hl">{i.label}</span>
          <span className="ht"><i style={{ width: `${(100 * i.value) / max}%`, background: i.color || color }} /></span>
          <b>{i.value}</b>
        </div>
      ))}
    </div>
  );
}

export function People({ fte }) {
  const icons = [];
  let n = fte;
  for (let i = 0; i < Math.ceil(fte - 1e-9) && i < 24; i++) {
    const f = Math.round(Math.min(1, n) * 4) / 4;
    icons.push(
      <svg key={i} viewBox="0 0 26 40" aria-hidden="true">
        <defs><clipPath id={`pc${i}-${f}`}><rect x="0" y="0" width={26 * f} height="40" /></clipPath></defs>
        <g fill="#D6DCE4"><circle cx="13" cy="8" r="6" /><path d="M3 38 v-14 a10 10 0 0 1 20 0 v14 z" /></g>
        <g fill="#5B4BFF" clipPath={`url(#pc${i}-${f})`}><circle cx="13" cy="8" r="6" /><path d="M3 38 v-14 a10 10 0 0 1 20 0 v14 z" /></g>
      </svg>,
    );
    n -= 1;
  }
  return <div className="people">{icons.length ? icons : <span className="muted small">0</span>}</div>;
}
