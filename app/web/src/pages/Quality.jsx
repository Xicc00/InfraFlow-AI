import { LuCheck, LuX, LuShieldCheck } from "react-icons/lu";
import { api, ago, toast, useApi, useApp } from "../lib.jsx";
import { Answer, Btn, Card, Empty, PageHead, Pill, Spinner, Stat } from "../ui.jsx";

export default function Quality() {
  const { refresh } = useApp();
  const { data, loading, reload } = useApi("/api/review");
  const mark = async (q, review) => {
    try { await api(`/api/questions/${q.id}/review`, { method: "POST", body: { review } }); toast(review === "correct" ? "Marked correct" : "Marked wrong — consider fixing the document or adding an FAQ"); reload(); refresh(); }
    catch (e) { toast(e.message, "bad"); }
  };
  const acc = data && data.checked ? Math.round((100 * data.correct) / data.checked) : null;
  return (
    <>
      <PageHead title="Answer quality" sub="Spot-check AI answers. This is the accuracy KPI (target ≥ 90%) on the executive dashboard." />
      {data && (
        <div className="stats3">
          <Stat icon={LuShieldCheck} label="Accuracy (spot-check)" value={acc === null ? "—" : `${acc}%`} status={acc !== null && <Pill kind={acc >= 90 ? "ok" : "warn"}>{acc >= 90 ? "on target" : "below target"}</Pill>} sub="target ≥ 90%" />
          <Stat label="Answers reviewed" value={data.checked} sub={`${data.correct} correct`} />
          <Stat label="Waiting for review" value={data.queue.length} sub="newest first" />
        </div>
      )}
      {loading && !data ? <Spinner /> : !data.queue.length ? <Card><Empty icon={LuShieldCheck} title="All answers reviewed" /></Card> : data.queue.map((q) => (
        <Card key={q.id} className="review" title={q.text} sub={`${q.employee} · ${q.department} · ${ago(q.created_at)} · ${q.provider === "pilot" ? "pilot week" : q.provider}`}
          action={<div className="row gap"><Btn size="sm" kind="primary" icon={LuCheck} onClick={() => mark(q, "correct")}>Correct</Btn><Btn size="sm" kind="ghost-bad" icon={LuX} onClick={() => mark(q, "wrong")}>Wrong</Btn></div>}>
          <Answer text={q.answer} />
          <div className="row gap wrap">
            {q.sources.map((s) => <Pill key={s.ref}>{s.ref} {s.title}</Pill>)}
            {!q.found && <Pill kind="warn">not found in documents</Pill>}
            {q.csat && <Pill kind={q.csat === "sat" ? "ok" : q.csat === "unsat" ? "bad" : ""}>employee: {q.csat === "sat" ? "satisfied" : q.csat === "unsat" ? "not satisfied" : "neutral"}</Pill>}
          </div>
        </Card>
      ))}
    </>
  );
}
