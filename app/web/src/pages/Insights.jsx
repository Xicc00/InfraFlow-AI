import { getLang, t } from "../i18n.js";
import { useState } from "react";
import { LuSparkles, LuRefreshCw, LuUsers, LuClock, LuShieldCheck, LuSmile, LuTrendingDown, LuReceipt, LuCheckCheck, LuLightbulb, LuCalculator } from "react-icons/lu";
import { api, fdate, krw, num, toast, useApi, useApp } from "../lib.jsx";
import { Answer, Btn, Card, Empty, Field, PageHead, Pill, Spinner, Stat } from "../ui.jsx";
import { BarChart, CHART_COLORS as C, HBars, Heatmap, People, StackedBars } from "../charts.jsx";

const ok = (b) => <Pill kind={b ? "ok" : "warn"}>{t(b ? "on target" : "below target")}</Pill>;

function Calculator({ reduction }) {
  const [c, setC] = useState({ emp: 1000, q: 1, min: 8, res: reduction, cost: 35000 });
  const set = (k) => (e) => setC({ ...c, [k]: Number(e.target.value) || 0 });
  const hrs = (c.emp * c.q * c.min) / 60, fteNow = hrs / 40, fteAI = fteNow * (1 - c.res / 100), freed = (hrs * c.res) / 100, annual = freed * 52 * c.cost;
  return (
    <Card title={<><LuCalculator /> {t("Staffing impact")}</>} sub={t("For executives: what the pilot result means for Admin headcount at your size")}>
      <div className="calc-in">
        <Field label={t("Employees")}><input type="number" value={c.emp} onChange={set("emp")} /></Field>
        <Field label={t("Repeat questions / employee / week")}><input type="number" step="0.1" value={c.q} onChange={set("q")} /></Field>
        <Field label={t("Admin minutes per question")}><input type="number" value={c.min} onChange={set("min")} /></Field>
        <Field label={t("AI takes off Admin (%)")} hint={t("pilot result")}><input type="number" value={c.res} onChange={set("res")} /></Field>
        <Field label={t("Admin cost / hour (KRW)")}><input type="number" value={c.cost} onChange={set("cost")} /></Field>
      </div>
      <div className="calc-out">
        <div className="crow"><b>{t("Today")}</b><People fte={fteNow} /><b className="r">{fteNow.toFixed(1)} FTE</b></div>
        <div className="crow"><b>{t("With InfraFlow AI")}</b><People fte={fteAI} /><b className="r">{fteAI.toFixed(1)} FTE</b></div>
      </div>
      <p className="calc-sum">{t("{h} hours of repeat questions per week today. With the AI taking {r}% off Admin, {fte} FTE ({f} h/week) move to higher-value work — about {m} million KRW per year. Compare: Company Package 30 million KRW per year.", { h: num(hrs), r: c.res, fte: (fteNow - fteAI).toFixed(1), f: num(freed), m: num(annual / 1e6) })}</p>
    </Card>
  );
}

function Tally({ tally, onSaved }) {
  const [v, setV] = useState(tally);
  const save = async () => { try { await api("/api/insights/tally", { method: "PUT", body: v }); toast(t("Tally saved")); onSaved(); } catch (e) { toast(e.message, "bad"); } };
  return (
    <div className="tally">
      <span className="small muted">{t("Admin tally — questions that still reached the Admin team by phone/messenger:")}</span>
      {[["base", "Baseline"], ["w1", "Week 1"], ["w2", "Week 2"], ["w3", "Week 3"]].map(([k, l]) => (
        <label key={k}>{t(l)}<input type="number" min="0" value={v[k]} onChange={(e) => setV({ ...v, [k]: Number(e.target.value) || 0 })} /></label>
      ))}
      <Btn size="sm" onClick={save}>{t("Save")}</Btn>
    </div>
  );
}

const deptName = (n) => (n || "").split(" and ").map((x) => t(x)).join(t(" and "));
const weekLabel = (x) => (x.week === "live" ? t("Since pilot") : t("Week {n}", { n: x.week }));

export default function Insights() {
  const { me, config } = useApp();
  const vendor = config.demo_mode;      // the public demo shows the seller's view; a customer's installation its own
  const { data: d, loading, reload } = useApi("/api/insights");
  const [ai, setAi] = useState(null);
  const [aiBusy, setAiBusy] = useState(false);
  const role = me.user.role;
  if (loading && !d) return <Spinner />;
  if (!d) return null;
  const k = d.kpis, w = d.weekly, tal = k.tally;
  const runAI = async () => { setAiBusy(true); try { setAi(await api("/api/insights/ai", { method: "POST" })); } catch (e) { toast(e.message, "bad"); } setAiBusy(false); };
  const start = d.pilot_start, end = new Date(new Date(start).getTime() + 18 * 864e5).toISOString().slice(0, 10);

  return (
    <>
      <PageHead title={t("Insights")} sub={vendor ? t("Pilot {a} – {b} · {n} users in 4 departments (simulated pilot data) + live use since", { a: fdate(start), b: fdate(end, true), n: d.pilot_users })
        : t("Pilot {a} – {b} · {n} pilot users, then everyday use", { a: fdate(start), b: fdate(end, true), n: d.pilot_users })}
        actions={<><Btn icon={LuRefreshCw} onClick={reload}>{t("Refresh")}</Btn>{(role === "admin" || role === "executive") && <Btn kind="primary" icon={LuSparkles} loading={aiBusy} onClick={runAI}>{t("AI recommendations")}</Btn>}</>} />
      {ai && <Card className="ai-reco" title={<><LuLightbulb /> {t("Recommendations")}</>} sub={t(ai.mode === "rules" ? "rule-based summary (AI offline)" : "written by the AI from the numbers below")}><Answer text={ai.text} /></Card>}

      <div className={`gonogo ${d.go ? "go" : "nogo"}`}>
        <div><b>{d.go ? (vendor ? t("GO — propose the Department Plan") : t("GO — roll out to more departments")) : t("NOT YET — keep piloting")}</b>
          <span>{d.go ? t("Start with {d} (heaviest question load), then expand department by department.", { d: deptName(d.first_department) }) : t("Fix the gaps below and re-measure.")}</span></div>
        <ul>{d.criteria.map((c) => <li key={c.label} className={c.ok ? "ok" : "bad"}>{c.ok ? "✔" : "✖"} {t(c.label, c.vars)} <b>{/^\d+ of \d+$/.test(String(c.value)) ? t("{a} of {b}", { a: String(c.value).split(" of ")[0], b: String(c.value).split(" of ")[1] }) : c.value}</b></li>)}</ul>
      </div>

      <div className="kpis">
        <Stat animate icon={LuTrendingDown} label={t("Repeat questions to Admin")} value={`−${k.tally_reduction}%`} sub={t("{a} → {b} per week · target −40%", { a: tal.base, b: tal.w3 })} status={ok(k.tally_reduction >= 40)} />
        <Stat animate icon={LuSmile} label={t("Satisfaction (CSAT)")} value={`${k.csat}%`} sub={t("{a} of {b} ratings · target ≥ 80%", { a: k.csat_sat, b: k.csat_n })} status={ok(k.csat >= 80)} />
        <Stat animate icon={LuShieldCheck} label={t("Answer accuracy")} value={`${k.accuracy}%`} sub={t("{a} of {b} spot-checked · target ≥ 90%", { a: k.accuracy_correct, b: k.accuracy_n })} status={ok(k.accuracy >= 90)} />
        <Stat animate icon={LuClock} label={t("Admin time freed (week 3)")} value={t("{n} h/wk", { n: k.w3_hours })} sub={t("{a} questions × {b} min", { a: k.w3_resolved, b: d.min_per_question })} />
        <Stat animate icon={LuReceipt} label={t("Receipts pre-checked")} value={k.receipts} sub={t("{a} issues caught before Finance · {b}% clean first time", { a: k.issues_caught, b: k.receipts_pass })} />
        <Stat animate icon={LuUsers} label={t("Weekly active users")} value={t("{a} of {b}", { a: k.wau_w3, b: d.pilot_users })} sub={t("weeks 1–3: {list} · target ≥ 6", { list: w.slice(0, 3).map((x) => x.wau).join(" · ") })} status={ok(w.slice(0, 3).every((x) => x.wau >= 6))} />
      </div>

      <div className="grid2">
        <Card title={t("Repeat questions reaching Admin")} sub={t("Admin tally per week — the workload the AI removes")}>
          <BarChart label={t("Repeat questions to Admin per week")} fmt={(v) => v}
            data={[{ label: "Baseline", value: tal.base, color: C.base }, { label: "Week 1", value: tal.w1 }, { label: "Week 2", value: tal.w2 }, { label: "Week 3", value: tal.w3 }]
              .map((x) => ({ ...x, label: t(x.label), tip: `${t(x.label)}: ${t("{n} questions", { n: x.value })}${x.label !== "Baseline" && tal.base ? ` (${t("{n}% fewer than baseline", { n: Math.round((100 * (tal.base - x.value)) / tal.base) })})` : ""}` }))}
            targets={[{ value: tal.base * 0.6, label: t("Pilot target −40%"), sub: t("≤ {n} / week", { n: (tal.base * 0.6).toFixed(1) }) }, { value: tal.base * 0.4, label: t("Stretch −60%"), sub: t("≤ {n} / week", { n: (tal.base * 0.4).toFixed(1) }) }]} />
          {role === "admin" && <Tally tally={tal} onSaved={reload} />}
        </Card>
        <Card title={t("Satisfaction by week")} sub={t("Share of ratings — answers and receipt checks")}>
          <StackedBars percent label={t("CSAT by week")} target={{ value: 0.8, label: t("Target 80%"), sub: t("satisfied") }}
            series={[{ key: "sat", label: t("Satisfied"), color: C.s1 }, { key: "neu", label: t("Neutral"), color: C.neu }, { key: "unsat", label: t("Not satisfied"), color: C.bad }]}
            groups={w.map((x) => ({ ...x, label: weekLabel(x), top: `${x.csat}%` }))} />
        </Card>
      </div>

      <div className="grid2">
        <Card title={t("Questions per week")} sub={t("Resolved by the AI vs. sent to the Admin desk")}>
          <StackedBars label={t("Questions per week")}
            series={[{ key: "resolved", label: t("Resolved by AI"), color: C.s1 }, { key: "other", label: t("Answered, not rated useful"), color: C.neu }, { key: "escalated", label: t("Sent to Admin"), color: "#F2A541" }]}
            groups={w.map((x) => ({ ...x, label: weekLabel(x), other: Math.max(0, x.questions - x.resolved - x.escalated), top: x.questions }))} />
        </Card>
        <Card title={<><LuCheckCheck /> {t("Approvals")}</>} sub={t("AI recommends, managers decide")}>
          <div className="stats2">
            <Stat label={t("Average time to decision")} value={d.approvals.avg_hours === null ? "—" : t("{n} h", { n: d.approvals.avg_hours })} sub={t("{n} decisions · limit 3 business days (§3.1)", { n: d.approvals.decided })} />
            <Stat label={t("Waiting now")} value={d.approvals.pending} sub={d.approvals.overdue ? t("{n} overdue", { n: d.approvals.overdue }) : t("none overdue")} />
            <Stat label={t("Managers agreed with the AI")} value={d.approvals.agreement_pct === null ? "—" : `${d.approvals.agreement_pct}%`} sub={t("{n} clear approve/return cases", { n: d.approvals.agreement_n })} />
            <Stat label={t("Recommendation helpful")} value={d.approvals.helpful_pct === null ? "—" : `${d.approvals.helpful_pct}%`} sub={t("{n} 👍/👎 ratings", { n: d.approvals.feedback_n })} />
          </div>
          <p className="muted small">{t("Admin desk: {a} open · {b} answered · {c} FAQ entries published · {d} active documents.", { a: d.desk.open, b: d.desk.answered, c: d.desk.faq, d: d.desk.docs })}</p>
        </Card>
      </div>

      <Card title={t("Where do questions concentrate?")} sub={vendor ? t("Questions by department and policy section — sell the Department Plan where the load is")
        : t("Questions by department and policy section — roll out next where the load is")}>
        <p className="lead-reco"><b>{vendor ? t("Recommended first paid department: {d}.", { d: deptName(d.first_department) }) : t("Roll out next to: {d}.", { d: deptName(d.first_department) })}</b> {d.departments[0] && t("{q} questions ({u} per pilot user), {r}% resolved by the AI.", { q: d.departments[0].questions, u: d.departments[0].per_user ?? "—", r: d.departments[0].resolved_pct })}</p>
        <Heatmap rows={d.departments.map((x) => ({ ...x, name: t(x.name) }))} cols={d.topic_cols.map((c) => ({ ...c, label: c.key === "gap" ? t("Gap") : c.label, title: t(c.title), short: getLang() === "en" ? (c.title || "").split(" ")[0] : t(c.title).split(/[（(]/)[0].trim() }))} get={(r, key) => r.topics[key]} rowLabel={t("Department")} />
        <table className="tbl compact">
          <thead><tr><th>{t("Department")}</th><th className="r">{t("Pilot users")}</th><th className="r">{t("Questions")}</th><th className="r">{t("Per user")}</th><th className="r">{t("Resolved by AI")}</th><th className="r">{t("Unanswered")}</th><th className="r">{t("CSAT")}</th><th className="r">{t("Admin hours saved")}</th></tr></thead>
          <tbody>{d.departments.map((x) => <tr key={x.name}><td><b>{t(x.name)}</b></td><td className="r">{x.users || "—"}</td><td className="r">{x.questions}</td><td className="r">{x.per_user ?? "—"}</td><td className="r">{x.resolved_pct}%</td><td className="r">{x.gaps}</td><td className="r">{x.csat === null ? "—" : `${x.csat}%`}</td><td className="r">{x.hours} h</td></tr>)}</tbody>
        </table>
      </Card>

      <div className="grid2">
        <Card title={t("Knowledge gaps")} sub={t("Questions no document answers — each one is a policy or FAQ decision")}>
          {d.gaps.length ? (
            <ul className="list">
              {d.gaps.map((g) => (
                <li key={g.question}><span><b>{g.question}</b><small>{g.count}× · {g.departments.map((x) => t(x)).join(", ")}</small></span>
                  <Pill kind={g.status === "FAQ published" ? "ok" : g.status === "No ticket" ? "bad" : "warn"}>{t(g.status)}</Pill></li>
              ))}
            </ul>
          ) : <Empty title={t("No gaps — every question was answered")} />}
          {role === "admin" && <a className="link small" href="#/desk">{t("Answer open tickets on the Admin desk →")}</a>}
        </Card>
        <Card title={t("Receipt issues caught")} sub={t("Before Finance saw them — what to train employees on")}>
          {d.issues.length ? <HBars items={d.issues.map((i) => ({ label: t(i.label), value: i.count }))} /> : <Empty title={t("No receipt checks yet")} />}
        </Card>
      </div>
      {role !== "manager" && <Calculator reduction={k.tally_reduction} />}
      <p className="muted small">{vendor ? t("Business value used in the pricing: {m} Admin minutes per resolved question · Department Plan {p} per department per month.", { m: d.min_per_question, p: krw(300000) })
        : t("Value used in these numbers: {m} Admin minutes saved per resolved question.", { m: d.min_per_question })}</p>
    </>
  );
}
