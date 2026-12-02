import { useState } from "react";
import { LuSparkles, LuRefreshCw, LuUsers, LuClock, LuShieldCheck, LuSmile, LuTrendingDown, LuReceipt, LuCheckCheck, LuLightbulb, LuCalculator } from "react-icons/lu";
import { api, fdate, krw, num, toast, useApi, useApp } from "../lib.jsx";
import { Answer, Btn, Card, Empty, Field, PageHead, Pill, Spinner, Stat } from "../ui.jsx";
import { BarChart, CHART_COLORS as C, HBars, Heatmap, People, StackedBars } from "../charts.jsx";

const ok = (b, t = "on target", f = "below target") => <Pill kind={b ? "ok" : "warn"}>{b ? t : f}</Pill>;

function Calculator({ reduction }) {
  const [c, setC] = useState({ emp: 1000, q: 1, min: 8, res: reduction, cost: 35000 });
  const set = (k) => (e) => setC({ ...c, [k]: Number(e.target.value) || 0 });
  const hrs = (c.emp * c.q * c.min) / 60, fteNow = hrs / 40, fteAI = fteNow * (1 - c.res / 100), freed = (hrs * c.res) / 100, annual = freed * 52 * c.cost;
  return (
    <Card title={<><LuCalculator /> Staffing impact</>} sub="For executives: what the pilot result means for Admin headcount at your size">
      <div className="calc-in">
        <Field label="Employees"><input type="number" value={c.emp} onChange={set("emp")} /></Field>
        <Field label="Repeat questions / employee / week"><input type="number" step="0.1" value={c.q} onChange={set("q")} /></Field>
        <Field label="Admin minutes per question"><input type="number" value={c.min} onChange={set("min")} /></Field>
        <Field label="AI takes off Admin (%)" hint="pilot result"><input type="number" value={c.res} onChange={set("res")} /></Field>
        <Field label="Admin cost / hour (KRW)"><input type="number" value={c.cost} onChange={set("cost")} /></Field>
      </div>
      <div className="calc-out">
        <div className="crow"><b>Today</b><People fte={fteNow} /><b className="r">{fteNow.toFixed(1)} FTE</b></div>
        <div className="crow"><b>With InfraFlow AI</b><People fte={fteAI} /><b className="r">{fteAI.toFixed(1)} FTE</b></div>
      </div>
      <p className="calc-sum">{num(hrs)} hours of repeat questions per week today. With the AI taking {c.res}% off Admin, <b>{(fteNow - fteAI).toFixed(1)} FTE</b> ({num(freed)} h/week) move to higher-value work — about <b>{num(annual / 1e6)} million KRW per year</b>. Compare: Company Package 30 million KRW per year.</p>
    </Card>
  );
}

function Tally({ t, onSaved }) {
  const [v, setV] = useState(t);
  const save = async () => { try { await api("/api/insights/tally", { method: "PUT", body: v }); toast("Tally saved"); onSaved(); } catch (e) { toast(e.message, "bad"); } };
  return (
    <div className="tally">
      <span className="small muted">Admin tally — questions that still reached the Admin team by phone/messenger:</span>
      {[["base", "Baseline"], ["w1", "Week 1"], ["w2", "Week 2"], ["w3", "Week 3"]].map(([k, l]) => (
        <label key={k}>{l}<input type="number" min="0" value={v[k]} onChange={(e) => setV({ ...v, [k]: Number(e.target.value) || 0 })} /></label>
      ))}
      <Btn size="sm" onClick={save}>Save</Btn>
    </div>
  );
}

export default function Insights() {
  const { me } = useApp();
  const { data: d, loading, reload } = useApi("/api/insights");
  const [ai, setAi] = useState(null);
  const [aiBusy, setAiBusy] = useState(false);
  const role = me.user.role;
  if (loading && !d) return <Spinner />;
  if (!d) return null;
  const k = d.kpis, w = d.weekly, t = k.tally;
  const runAI = async () => { setAiBusy(true); try { setAi(await api("/api/insights/ai", { method: "POST" })); } catch (e) { toast(e.message, "bad"); } setAiBusy(false); };
  const start = d.pilot_start, end = new Date(new Date(start).getTime() + 18 * 864e5).toISOString().slice(0, 10);

  return (
    <>
      <PageHead title="Insights" sub={<>Pilot {fdate(start)} – {fdate(end, true)} · {d.pilot_users} users in 4 departments (simulated pilot data) + live use since</>}
        actions={<><Btn icon={LuRefreshCw} onClick={reload}>Refresh</Btn>{role !== "manager" && <Btn kind="primary" icon={LuSparkles} loading={aiBusy} onClick={runAI}>AI recommendations</Btn>}</>} />
      {ai && <Card className="ai-reco" title={<><LuLightbulb /> Recommendations</>} sub={ai.mode === "rules" ? "rule-based summary (AI offline)" : "written by the AI from the numbers below"}><Answer text={ai.text} /></Card>}

      <div className={`gonogo ${d.go ? "go" : "nogo"}`}>
        <div><b>{d.go ? "GO — propose the Department Plan" : "NOT YET — keep piloting"}</b>
          <span>{d.go ? `Start with ${d.first_department} (heaviest question load), then expand department by department.` : "Fix the gaps below and re-measure."}</span></div>
        <ul>{d.criteria.map((c) => <li key={c.label} className={c.ok ? "ok" : "bad"}>{c.ok ? "✔" : "✖"} {c.label} <b>{c.value}</b></li>)}</ul>
      </div>

      <div className="kpis">
        <Stat animate icon={LuTrendingDown} label="Repeat questions to Admin" value={`−${k.tally_reduction}%`} sub={`${t.base} → ${t.w3} per week · target −40%`} status={ok(k.tally_reduction >= 40)} />
        <Stat animate icon={LuSmile} label="Satisfaction (CSAT)" value={`${k.csat}%`} sub={`${k.csat_sat} of ${k.csat_n} ratings · target ≥ 80%`} status={ok(k.csat >= 80)} />
        <Stat animate icon={LuShieldCheck} label="Answer accuracy" value={`${k.accuracy}%`} sub={`${k.accuracy_correct} of ${k.accuracy_n} spot-checked · target ≥ 90%`} status={ok(k.accuracy >= 90)} />
        <Stat animate icon={LuClock} label="Admin time freed (week 3)" value={`${k.w3_hours} h/wk`} sub={`${k.w3_resolved} questions × ${d.min_per_question} min`} />
        <Stat animate icon={LuReceipt} label="Receipts pre-checked" value={k.receipts} sub={`${k.issues_caught} issues caught before Finance · ${k.receipts_pass}% clean first time`} />
        <Stat animate icon={LuUsers} label="Weekly active users" value={`${k.wau_w3} of ${d.pilot_users}`} sub={`weeks 1–3: ${w.slice(0, 3).map((x) => x.wau).join(" · ")} · target ≥ 6`} status={ok(w.slice(0, 3).every((x) => x.wau >= 6))} />
      </div>

      <div className="grid2">
        <Card title="Repeat questions reaching Admin" sub="Admin tally per week — the workload the AI removes">
          <BarChart label="Repeat questions to Admin per week" fmt={(v) => v}
            data={[{ label: "Baseline", value: t.base, color: C.base }, { label: "Week 1", value: t.w1 }, { label: "Week 2", value: t.w2 }, { label: "Week 3", value: t.w3 }]
              .map((x) => ({ ...x, tip: `${x.label}: ${x.value} questions${x.label !== "Baseline" && t.base ? ` (${Math.round((100 * (t.base - x.value)) / t.base)}% fewer than baseline)` : ""}` }))}
            targets={[{ value: t.base * 0.6, label: "Pilot target −40%", sub: `≤ ${(t.base * 0.6).toFixed(1)} / week` }, { value: t.base * 0.4, label: "Stretch −60%", sub: `≤ ${(t.base * 0.4).toFixed(1)} / week` }]} />
          {role === "admin" && <Tally t={t} onSaved={reload} />}
        </Card>
        <Card title="Satisfaction by week" sub="Share of ratings — answers and receipt checks">
          <StackedBars percent label="CSAT by week" target={{ value: 0.8, label: "Target 80%", sub: "satisfied" }}
            series={[{ key: "sat", label: "Satisfied", color: C.s1 }, { key: "neu", label: "Neutral", color: C.neu }, { key: "unsat", label: "Not satisfied", color: C.bad }]}
            groups={w.map((x) => ({ ...x, top: `${x.csat}%` }))} />
        </Card>
      </div>

      <div className="grid2">
        <Card title="Questions per week" sub="Resolved by the AI vs. sent to the Admin desk">
          <StackedBars label="Questions per week"
            series={[{ key: "resolved", label: "Resolved by AI", color: C.s1 }, { key: "other", label: "Answered, not rated useful", color: C.neu }, { key: "escalated", label: "Sent to Admin", color: "#F2A541" }]}
            groups={w.map((x) => ({ ...x, other: Math.max(0, x.questions - x.resolved - x.escalated), top: x.questions }))} />
        </Card>
        <Card title={<><LuCheckCheck /> Approvals</>} sub="AI recommends, managers decide">
          <div className="stats2">
            <Stat label="Average time to decision" value={d.approvals.avg_hours === null ? "—" : `${d.approvals.avg_hours} h`} sub={`${d.approvals.decided} decisions · limit 3 business days (§3.1)`} />
            <Stat label="Waiting now" value={d.approvals.pending} sub={d.approvals.overdue ? `${d.approvals.overdue} overdue` : "none overdue"} />
            <Stat label="Managers agreed with the AI" value={d.approvals.agreement_pct === null ? "—" : `${d.approvals.agreement_pct}%`} sub={`${d.approvals.agreement_n} clear approve/return cases`} />
            <Stat label="Recommendation helpful" value={d.approvals.helpful_pct === null ? "—" : `${d.approvals.helpful_pct}%`} sub={`${d.approvals.feedback_n} 👍/👎 ratings`} />
          </div>
          <p className="muted small">Admin desk: {d.desk.open} open · {d.desk.answered} answered · {d.desk.faq} FAQ entries published · {d.desk.docs} active documents.</p>
        </Card>
      </div>

      <Card title="Where do questions concentrate?" sub="Questions by department and policy section — sell the Department Plan where the load is">
        <p className="lead-reco"><b>Recommended first paid department{d.first_department && d.first_department.includes(" and ") ? "s" : ""}: {d.first_department}.</b> {d.departments[0] && `${d.departments[0].questions} questions${d.departments[0].per_user ? ` (${d.departments[0].per_user} per pilot user)` : ""}, ${d.departments[0].resolved_pct}% resolved by the AI.`}</p>
        <Heatmap rows={d.departments} cols={d.topic_cols} get={(r, key) => r.topics[key]} />
        <table className="tbl compact">
          <thead><tr><th>Department</th><th className="r">Pilot users</th><th className="r">Questions</th><th className="r">Per user</th><th className="r">Resolved by AI</th><th className="r">Unanswered</th><th className="r">CSAT</th><th className="r">Admin hours saved</th></tr></thead>
          <tbody>{d.departments.map((x) => <tr key={x.name}><td><b>{x.name}</b></td><td className="r">{x.users || "—"}</td><td className="r">{x.questions}</td><td className="r">{x.per_user ?? "—"}</td><td className="r">{x.resolved_pct}%</td><td className="r">{x.gaps}</td><td className="r">{x.csat === null ? "—" : `${x.csat}%`}</td><td className="r">{x.hours} h</td></tr>)}</tbody>
        </table>
      </Card>

      <div className="grid2">
        <Card title="Knowledge gaps" sub="Questions no document answers — each one is a policy or FAQ decision">
          {d.gaps.length ? (
            <ul className="list">
              {d.gaps.map((g) => (
                <li key={g.question}><span><b>{g.question}</b><small>{g.count}× · {g.departments.join(", ")}</small></span>
                  <Pill kind={g.status === "FAQ published" ? "ok" : g.status === "No ticket" ? "bad" : "warn"}>{g.status}</Pill></li>
              ))}
            </ul>
          ) : <Empty title="No gaps — every question was answered" />}
          {role === "admin" && <a className="link small" href="#/desk">Answer open tickets on the Admin desk →</a>}
        </Card>
        <Card title="Receipt issues caught" sub="Before Finance saw them — what to train employees on">
          {d.issues.length ? <HBars items={d.issues.map((i) => ({ label: i.label, value: i.count }))} /> : <Empty title="No receipt checks yet" />}
        </Card>
      </div>
      {role !== "manager" && <Calculator reduction={k.tally_reduction} />}
      <p className="muted small">Business value used in the pricing: {d.min_per_question} Admin minutes per resolved question · Department Plan {krw(300000)} per department per month.</p>
    </>
  );
}
