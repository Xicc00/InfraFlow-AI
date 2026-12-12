import { t } from "../i18n.js";
import { Fragment, useState } from "react";
import { LuCheck, LuX, LuShieldCheck, LuWrench, LuRefreshCw, LuScanLine, LuFlaskConical, LuTarget, LuGavel, LuPlus } from "react-icons/lu";
import { api, ago, toast, useApi, useApp } from "../lib.jsx";
import { BarChart, CHART_COLORS as C, HBars } from "../charts.jsx";
import { Answer, Btn, Card, Empty, ErrorBox, Field, Modal, PageHead, Pill, Spinner, Stat, Tabs } from "../ui.jsx";

/* Answer quality as a closed loop: spot-check → why was it wrong → fix it (FAQ) → regression check after every change.
   Plus receipt reading (OCR): a benchmark on receipts with known values and how often employees had to correct the AI. */
const weekLabel = (w) => (w.week === "live" ? t("Since pilot") : t("Week {n}", { n: w.week }));
const FIELD = { merchant: "Merchant", date: "Date", time: "Time", total: "Total", currency: "Currency", category: "Category", city: "City",
  nights: "Nights", usedDate: "Travel date", usedTime: "Departure time" };
const pct = (a, b) => (b ? Math.round((100 * a) / b) : null);
/* what started a regression run (server text; document names stay as they are) */
export const trig = (s) => { const m = /^(Document uploaded|Document switched on|Document switched off|Document deleted|Section deleted): (.*)$/.exec(s || ""); return m ? t(`${m[1]}: {x}`, { x: m[2] }) : t(s); };

export default function Quality() {
  const { refresh, me } = useApp();
  const admin = me.user.role === "admin";
  const ov = useApi("/api/quality");
  const queue = useApi(admin ? "/api/review" : null);
  const [tab, setTab] = useState(admin ? "review" : "trends");
  const [wrong, setWrong] = useState(null);
  const [fix, setFix] = useState(null);
  const reload = () => { ov.reload(); queue.reload(); refresh(); };
  const mark = async (q) => {
    try { await api(`/api/questions/${q.id}/review`, { method: "POST", body: { review: "correct" } }); toast(t("Marked correct — it is now a regression test case")); reload(); }
    catch (e) { toast(e.message, "bad"); }
  };
  if (ov.error) return <><PageHead title={t("Answer quality")} /><ErrorBox error={ov.error} retry={ov.reload} /></>;
  if (!ov.data) return <><PageHead title={t("Answer quality")} /><Spinner /></>;
  const d = ov.data, reg = d.regression.last, bench = d.ocr.benchmark;
  const open = d.wrong.filter((w) => !w.fix_ref).length;
  return (
    <>
      <PageHead title={t("Answer quality")} sub={t("Spot-check AI answers, fix the wrong ones and make sure a fix stays fixed. Accuracy is the KPI on the executive dashboard (target ≥ 90%).")} />
      <div className="stats4">
        <Stat icon={LuShieldCheck} label={t("Accuracy (spot-check)")} value={d.accuracy === null ? "—" : `${d.accuracy}%`}
          status={d.accuracy !== null && <Pill kind={d.accuracy >= d.target ? "ok" : "warn"}>{t(d.accuracy >= d.target ? "on target" : "below target")}</Pill>}
          sub={t("{c} of {n} reviewed answers correct", { c: d.correct, n: d.reviewed })} />
        <Stat icon={LuWrench} label={t("Wrong answers fixed")} value={`${d.fixed}/${d.wrong.length}`} sub={t("fixed = the correct answer is published as an FAQ")} />
        <Stat icon={LuRefreshCw} label={t("Regression check")} value={reg ? `${reg.passed}/${reg.total}` : "—"}
          status={reg && <Pill kind={reg.passed === reg.total ? "ok" : "bad"}>{t(reg.passed === reg.total ? "all still right" : "something broke")}</Pill>}
          sub={reg ? `${trig(reg.trigger)} · ${ago(reg.created_at)}` : t("not run yet")} />
        <Stat icon={LuScanLine} label={t("Receipt reading (OCR)")} value={bench ? `${bench.rate}%` : "—"}
          sub={bench ? t("fields right on {n} sample receipts · {m}", { n: bench.receipts.length, m: bench.provider }) : t("benchmark not run yet")} />
      </div>
      <Tabs value={tab} onChange={setTab} tabs={[
        ...(admin ? [["review", "To review", queue.data?.queue.length]] : []),
        ["wrong", "Wrong answers", open], ["trends", "Trends"], ["regression", "Regression check"], ["golden", "Golden answers"], ["ocr", "Receipt reading"]]} />

      {tab === "review" && (queue.loading && !queue.data ? <Spinner /> : !queue.data.queue.length
        ? <Card><Empty icon={LuShieldCheck} title={t("All answers reviewed")} /></Card>
        : queue.data.queue.map((q) => (
          <Card key={q.id} className="review" title={q.text} sub={`${q.employee} · ${t(q.department)} · ${ago(q.created_at)} · ${q.provider === "pilot" ? t("pilot week") : q.provider === "fallback" ? t("AI unavailable — answered with policy quotes") : q.provider}`}
            action={<div className="row gap"><Btn size="sm" kind="primary" icon={LuCheck} onClick={() => mark(q)}>{t("Correct")}</Btn><Btn size="sm" kind="ghost-bad" icon={LuX} onClick={() => setWrong(q)}>{t("Wrong")}</Btn></div>}>
            <Answer text={q.answer} />
            <div className="row gap wrap">
              {q.sources.map((s) => <Pill key={s.ref}>{s.ref} {t(s.title)}</Pill>)}
              {!q.found && <Pill kind="warn">{t("not found in documents")}</Pill>}
              {q.csat && <Pill kind={q.csat === "sat" ? "ok" : q.csat === "unsat" ? "bad" : ""}>{t(q.csat === "sat" ? "employee: satisfied" : q.csat === "unsat" ? "employee: not satisfied" : "employee: neutral")}</Pill>}
            </div>
          </Card>)))}

      {tab === "wrong" && (!d.wrong.length ? <Card><Empty icon={LuCheck} title={t("No wrong answers")} /></Card> : (
        <Card pad={false} title={t("Answers marked wrong")} sub={t("Each one is fixed by publishing the correct answer as an FAQ — the next employee who asks gets it, and it becomes a regression test case.")}>
          <ul className="wrong-list">
            {d.wrong.map((w) => (
              <li key={w.id}>
                <div className="grow">
                  <b>{w.text}</b>
                  <div className="row gap wrap mt-s">
                    <Pill kind="warn">{t(d.reason_options.find((r) => r.key === w.review_reason)?.label || "Not classified yet")}</Pill>
                    {w.topic && w.topic !== "gap" && <Pill>{w.topic}</Pill>}
                    <span className="muted small">{t("asked")} {ago(w.created_at)}</span>
                    {w.review_note && <span className="muted small">“{w.review_note}”</span>}
                  </div>
                </div>
                {w.fix_ref ? <Pill kind="ok"><LuCheck /> {t("Fixed by {ref}", { ref: w.fix_ref })}</Pill>
                  : admin && <Btn size="sm" kind="primary" icon={LuWrench} onClick={() => setFix(w)}>{t("Fix with an FAQ")}</Btn>}
              </li>))}
          </ul>
        </Card>))}

      {tab === "trends" && <Trends d={d} />}
      {tab === "regression" && <Regression d={d} admin={admin} onRun={reload} />}
      {tab === "ocr" && <Ocr d={d} admin={admin} onRun={reload} />}
      {tab === "golden" && <Golden admin={admin} />}
      {wrong && <WrongModal q={wrong} reasons={d.reason_options} onClose={() => setWrong(null)} onDone={() => { setWrong(null); reload(); }} />}
      {fix && <FixModal w={fix} reasons={d.reason_options} onClose={() => setFix(null)} onDone={() => { setFix(null); reload(); setTab("regression"); }} />}
    </>
  );
}

function Trends({ d }) {
  const weeks = d.weeks.filter((w) => w.reviewed);
  return (
    <>
      <div className="grid2">
        <Card title={t("Accuracy per week")} sub={t("Share of spot-checked answers that were correct")}>
          {weeks.length ? <BarChart label={t("Accuracy per week")} fmt={(v) => `${v}%`} height={220} max={100}
            data={weeks.map((w) => ({ label: weekLabel(w), value: w.accuracy, color: w.accuracy >= d.target ? C.s1 : C.bad, tip: `${weekLabel(w)}: ${w.correct}/${w.reviewed} · ${w.accuracy}%` }))}
            targets={[{ value: d.target, label: t("Target"), sub: `≥ ${d.target}%` }]} /> : <Empty title={t("No reviews yet")} />}
        </Card>
        <Card title={t("Questions not in the documents")} sub={t("Share of questions the AI could not answer from the documents — each one is a knowledge gap to close")}>
          <BarChart label={t("Questions not in the documents")} fmt={(v) => `${v}%`} height={220}
            data={d.weeks.map((w) => ({ label: weekLabel(w), value: w.gap_rate, color: C.base, tip: `${weekLabel(w)}: ${w.not_found}/${w.asked}` }))} />
        </Card>
      </div>
      <div className="grid2">
        <Card title={t("Why answers were wrong")} sub={t("Tells you what to fix: the search, the AI instructions or the document itself")}>
          {d.reasons.length ? <HBars items={d.reasons.map((r) => ({ label: t(r.label), value: r.n, color: C.bad }))} /> : <Empty title={t("No wrong answers")} />}
        </Card>
        <Card title={t("Accuracy by policy section")} sub={t("Weakest first")} pad={false}>
          <table className="tbl compact">
            <thead><tr><th>{t("Section")}</th><th className="r">{t("Correct")}</th><th className="r">{t("Accuracy")}</th></tr></thead>
            <tbody>{d.topics.map((x) => {
              const a = pct(x.correct, x.reviewed);
              return <tr key={x.topic}><td><b>{x.topic}</b> <span className="muted small">{t(x.title)}</span></td><td className="r">{x.correct}/{x.reviewed}</td>
                <td className="r"><Pill kind={a >= d.target ? "ok" : "warn"}>{a}%</Pill></td></tr>;
            })}</tbody>
          </table>
        </Card>
      </div>
    </>
  );
}

function Regression({ d, admin, onRun }) {
  const [busy, setBusy] = useState(false);
  const r = d.regression.last;
  const run = async () => { setBusy(true); try { const x = await api("/api/quality/regression", { method: "POST" }); toast(t("{p}/{n} questions still find their section", { p: x.passed, n: x.total }), x.passed === x.total ? "ok" : "bad"); onRun(); } catch (e) { toast(e.message, "bad"); } setBusy(false); };
  return (
    <>
      <Card title={<><LuFlaskConical /> {t("Regression check")}</>} action={admin && <Btn size="sm" icon={LuRefreshCw} loading={busy} onClick={run}>{t("Run now")}</Btn>}
        sub={t("Every reviewed question with a known right section is a test case ({n} now). After each knowledge-base change, each case is searched again; it passes when its section is still among the top 3 the AI is given. Runs on the keyword layer: same result every time, no AI cost.", { n: d.regression.cases })}>
        {!r ? <Empty title={t("Not run yet")} /> : (
          <>
            <div className={`reg-result ${r.passed === r.total ? "ok" : "bad"}`}>
              <b>{r.passed}/{r.total}</b>
              <span>{t(r.passed === r.total ? "All reviewed questions still find their section." : "Some reviewed questions no longer find their section — check the last knowledge-base change.")}<br />
                <small className="muted">{trig(r.trigger)} · {ago(r.created_at)}</small></span>
            </div>
            {r.failed.length > 0 && (
              <table className="tbl compact mt">
                <thead><tr><th>{t("Question")}</th><th>{t("Expected")}</th><th>{t("Found instead (top 3)")}</th></tr></thead>
                <tbody>{r.failed.map((f, i) => <tr key={i}><td>{f.question}</td><td><Pill kind="warn">{f.expected}</Pill></td><td className="muted">{f.got.join(" · ") || "—"}</td></tr>)}</tbody>
              </table>)}
          </>)}
      </Card>
      <Card title={t("History")} sub={t("Each knowledge-base change starts a check automatically")} pad={false}>
        <table className="tbl compact">
          <thead><tr><th>{t("When")}</th><th>{t("What changed")}</th><th className="r">{t("Passed")}</th></tr></thead>
          <tbody>{[...d.regression.history].reverse().map((h) => (
            <tr key={h.id}><td className="muted">{ago(h.created_at)}</td><td>{trig(h.trigger)}</td>
              <td className="r"><Pill kind={h.passed === h.total ? "ok" : "bad"}>{h.passed}/{h.total}</Pill></td></tr>))}</tbody>
        </table>
      </Card>
    </>
  );
}

/* Golden answers: the AI is asked like an employee would ask; the answer must contain the values the policy sets and cite
   the section, and a second AI call judges whether it is correct and supported. Runs after an AI engine or policy change. */
function Golden({ admin }) {
  const g = useApi("/api/quality/golden");
  const [busy, setBusy] = useState(false);
  const [add, setAdd] = useState(null);
  const [open, setOpen] = useState(null);
  if (g.error) return <ErrorBox error={g.error} retry={g.reload} />;
  if (!g.data) return <Spinner />;
  const L = g.data.last;
  const run = async () => { setBusy(true); try { const x = await api("/api/quality/golden", { method: "POST" }); toast(t("{p}/{n} golden answers right", { p: x.passed, n: x.total }), x.passed === x.total ? "ok" : "bad"); g.reload(); } catch (e) { toast(e.message, "bad"); } setBusy(false); };
  const save = async () => {
    try { await api("/api/quality/golden/cases", { method: "POST", body: { question: add.question, expect: add.expect.split(";").map((x) => x.trim()).filter(Boolean), refs: add.refs.split(/[;,\s]+/).filter(Boolean) } });
      setAdd(null); g.reload(); toast(t("Golden question added")); } catch (e) { toast(e.message, "bad"); }
  };
  const mark = (ok) => ok ? <Pill kind="ok"><LuCheck /></Pill> : <Pill kind="bad"><LuX /></Pill>;
  return (
    <>
      <Card title={<><LuGavel /> {t("Golden answers")}</>} action={admin && <span className="row gap">
          <Btn size="sm" kind="ghost" icon={LuPlus} onClick={() => setAdd({ question: "", expect: "", refs: "" })}>{t("Add a question")}</Btn>
          <Btn size="sm" icon={LuRefreshCw} loading={busy} onClick={run}>{t("Run now")}</Btn></span>}
        sub={t("The AI answers {n} questions whose right answer is known: the amounts the rules enforce and the questions the Admin added. An answer passes when it contains the right values, cites the section, and a second AI call judges it correct and supported by the policy. Runs by itself after the AI engine or a policy document changes.", { n: g.data.cases.length })}>
        {!L ? <p className="muted">{t("Not run yet.")}</p> : (
          <p><b className={L.passed === L.total ? "ok-c" : "bad-c"}>{L.passed}/{L.total}</b> {t("right")} · {t(L.trigger)} · {L.provider} · {ago(L.created_at)}</p>)}
      </Card>
      {L && (
        <Card pad={false}>
          <table className="tbl compact golden-tbl">
            <thead><tr><th>{t("Question")}</th><th>{t("Must contain")}</th><th>{t("Values")}</th><th>{t("Section")}</th><th>{t("Judge")}</th></tr></thead>
            <tbody>{L.results.map((x) => (<Fragment key={x.id}>
              <tr className="click" onClick={() => setOpen(open === x.id ? null : x.id)}>
                <td><b>{x.question}</b><div className="muted small">{t(x.source)}{x.mode !== "ai" ? ` · ${t(x.mode)}` : ""}</div></td>
                <td>{[...x.expect, ...x.refs].join(" · ")}</td><td>{mark(x.facts)}</td><td>{mark(x.refs)}</td>
                <td>{!x.judge ? "—" : x.judge.error ? <Pill>{x.judge.error}</Pill> : <span title={x.judge.reason}>{mark(x.judge.correct && x.judge.supported)}</span>}</td>
              </tr>
              {open === x.id && <tr><td colSpan={5}><Answer text={x.answer} />{x.judge?.reason && <p className="muted small">{t("Judge:")} {x.judge.reason}</p>}</td></tr>}
            </Fragment>))}</tbody>
          </table>
        </Card>)}
      {add && (
        <Modal title={t("Add a golden question")} onClose={() => setAdd(null)} footer={<><Btn onClick={() => setAdd(null)}>{t("Cancel")}</Btn><Btn kind="primary" onClick={save}>{t("Add")}</Btn></>}>
          <Field label={t("Question, as an employee would ask it")}><input value={add.question} onChange={(e) => setAdd({ ...add, question: e.target.value })} /></Field>
          <Field label={t("Values the answer must contain")} hint={t("separate with ; — e.g. 30 days; Department Head")}><input value={add.expect} onChange={(e) => setAdd({ ...add, expect: e.target.value })} /></Field>
          <Field label={t("Section it must cite")} hint="§10"><input value={add.refs} onChange={(e) => setAdd({ ...add, refs: e.target.value })} /></Field>
        </Modal>)}
    </>
  );
}

function Ocr({ d, admin, onRun }) {
  const { me } = useApp();
  const [busy, setBusy] = useState(false);
  const b = d.ocr.benchmark, live = d.ocr.live;
  const offline = me.ai.active === "offline";
  const run = async () => { setBusy(true); try { const x = await api("/api/quality/ocr-benchmark", { method: "POST" }); toast(t("{p} of {n} fields read correctly", { p: x.passed, n: x.total })); onRun(); } catch (e) { toast(e.message, "bad"); } setBusy(false); };
  const fields = b ? Object.keys(FIELD).filter((f) => b.receipts.some((r) => r.fields && f in r.fields)) : [];
  return (
    <>
      <Card title={<><LuTarget /> {t("Benchmark: sample receipts with known values")}</>}
        sub={t("The current AI model reads each sample receipt; every field is compared with the value printed on it. Meal and Client Entertainment count as the same category — the employee chooses.")}
        action={admin && <Btn size="sm" icon={LuScanLine} loading={busy} disabled={offline} onClick={run} title={offline ? t("Needs an AI model (Settings → AI engine)") : ""}>{t(b ? "Run again" : "Run benchmark")}</Btn>}>
        {!b ? <Empty title={t(offline ? "Needs an AI model (Settings → AI engine)" : "Not run yet")} /> : (
          <>
            <p className="small muted">{t("{p} of {n} fields right ({r}%) · {m} · {when}", { p: b.passed, n: b.total, r: b.rate, m: b.provider, when: ago(b.created_at) })}</p>
            <div className="tbl-scroll">
              <table className="tbl compact ocr-grid">
                <thead><tr><th>{t("Receipt")}</th>{fields.map((f) => <th key={f}>{t(FIELD[f])}</th>)}</tr></thead>
                <tbody>{b.receipts.map((r) => (
                  <tr key={r.key}><td><b>{t(r.label)}</b>{r.error && <div className="bad-c small">{t(r.error)}</div>}</td>
                    {fields.map((f) => (f in (r.fields || {}) ? (
                      <td key={f} className={r.fields[f] ? "ok-c" : "bad-c"} title={`${t("read")}: ${r.read?.[f] ?? "—"} · ${t("on the receipt")}: ${r.expected?.[f] ?? "—"}`}>
                        {r.fields[f] ? <LuCheck /> : <><LuX /> <small>{String(r.read?.[f] ?? "—")}</small></>}
                      </td>) : <td key={f} className="muted">·</td>))}
                  </tr>))}</tbody>
              </table>
            </div>
          </>)}
      </Card>
      <Card title={t("In daily use: fields employees had to correct")} sub={t("Receipts the AI read and an employee saved — a changed field means the AI misread it (or the employee chose differently).")}>
        {!live.receipts ? <Empty title={t("No AI-read receipts saved yet")} /> : (
          <>
            <p className="small muted">{t("{n} receipts · {u} saved without any change · {a}% of fields unchanged", { n: live.receipts, u: live.receipts_unchanged, a: live.field_accuracy })}</p>
            <HBars items={Object.entries(live.corrected).map(([f, v]) => ({ label: `${t(FIELD[f] || f)} (${v.changed}/${v.of})`, value: v.changed, color: v.changed ? C.bad : C.base }))} />
          </>)}
      </Card>
    </>
  );
}

function WrongModal({ q, reasons, onClose, onDone }) {
  const [reason, setReason] = useState(reasons[0].key);
  const [note, setNote] = useState("");
  const [answer, setAnswer] = useState("");
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true); setErr(null);
    try { await api(`/api/questions/${q.id}/review`, { method: "POST", body: { review: "wrong", reason, note, answer: answer.trim() || undefined } });
      toast(t(answer.trim() ? "Marked wrong and fixed with an FAQ" : "Marked wrong — fix it from the Wrong answers tab")); onDone(); }
    catch (e) { setErr(e.message); }
    setBusy(false);
  };
  return (
    <Modal title={t("Why is this answer wrong?")} onClose={onClose} wide
      footer={<><Btn onClick={onClose}>{t("Cancel")}</Btn><Btn kind="primary" loading={busy} onClick={save}>{t(answer.trim() ? "Mark wrong & publish FAQ" : "Mark wrong")}</Btn></>}>
      <p><b>{q.text}</b></p>
      <div className="reason-pick">
        {reasons.map((r) => <label key={r.key} className={reason === r.key ? "on" : ""}><input type="radio" name="reason" checked={reason === r.key} onChange={() => setReason(r.key)} /> {t(r.label)}</label>)}
      </div>
      <Field label={t("Note (optional)")}><input value={note} onChange={(e) => setNote(e.target.value)} placeholder={t("e.g. it quoted the hotel rule instead of the taxi rule")} /></Field>
      <Field label={t("Correct answer (optional)")} hint={t("Published as an FAQ: the next employee who asks gets it, and it becomes a regression test case.")}>
        <textarea rows={4} value={answer} onChange={(e) => setAnswer(e.target.value)} />
      </Field>
      <ErrorBox error={err} />
    </Modal>
  );
}

function FixModal({ w, reasons, onClose, onDone }) {
  const [answer, setAnswer] = useState("");
  const [reason, setReason] = useState(w.review_reason || reasons[0].key);
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true); setErr(null);
    try { const r = await api(`/api/questions/${w.id}/fix`, { method: "POST", body: { answer, reason } });
      toast(t("Published as an FAQ · regression {p}/{n}", { p: r.regression.passed, n: r.regression.total }), r.regression.passed === r.regression.total ? "ok" : "bad"); onDone(); }
    catch (e) { setErr(e.message); }
    setBusy(false);
  };
  return (
    <Modal title={t("Fix with an FAQ")} onClose={onClose} wide footer={<><Btn onClick={onClose}>{t("Cancel")}</Btn><Btn kind="primary" loading={busy} onClick={save}>{t("Publish FAQ")}</Btn></>}>
      <p><b>{w.text}</b></p>
      <div className="callout small"><Answer text={w.answer} /></div>
      {!w.review_reason && (
        <Field label={t("Why was it wrong?")}><select value={reason} onChange={(e) => setReason(e.target.value)}>{reasons.map((r) => <option key={r.key} value={r.key}>{t(r.label)}</option>)}</select></Field>)}
      <Field label={t("Correct answer")} hint={t("Cite the clause, e.g. (§5.1). The next employee who asks gets this answer.")}>
        <textarea rows={5} value={answer} onChange={(e) => setAnswer(e.target.value)} autoFocus />
      </Field>
      <ErrorBox error={err} />
    </Modal>
  );
}
