import { t } from "../i18n.js";
import { LuCheck, LuX, LuShieldCheck } from "react-icons/lu";
import { api, ago, toast, useApi, useApp } from "../lib.jsx";
import { Answer, Btn, Card, Empty, PageHead, Pill, Spinner, Stat } from "../ui.jsx";

export default function Quality() {
  const { refresh } = useApp();
  const { data, loading, reload } = useApi("/api/review");
  const mark = async (q, review) => {
    try { await api(`/api/questions/${q.id}/review`, { method: "POST", body: { review } }); toast(t(review === "correct" ? "Marked correct" : "Marked wrong — consider fixing the document or adding an FAQ")); reload(); refresh(); }
    catch (e) { toast(e.message, "bad"); }
  };
  const acc = data && data.checked ? Math.round((100 * data.correct) / data.checked) : null;
  return (
    <>
      <PageHead title={t("Answer quality")} sub={t("Spot-check AI answers. This is the accuracy KPI (target ≥ 90%) on the executive dashboard.")} />
      {data && (
        <div className="stats3">
          <Stat icon={LuShieldCheck} label={t("Accuracy (spot-check)")} value={acc === null ? "—" : `${acc}%`} status={acc !== null && <Pill kind={acc >= 90 ? "ok" : "warn"}>{acc >= 90 ? "on target" : "below target"}</Pill>} sub={t("target ≥ 90%")} />
          <Stat label={t("Answers reviewed")} value={data.checked} sub={t("{n} correct", { n: data.correct })} />
          <Stat label={t("Waiting for review")} value={data.queue.length} sub={t("newest first")} />
        </div>
      )}
      {loading && !data ? <Spinner /> : !data.queue.length ? <Card><Empty icon={LuShieldCheck} title={t("All answers reviewed")} /></Card> : data.queue.map((q) => (
        <Card key={q.id} className="review" title={q.text} sub={`${q.employee} · ${t(q.department)} · ${ago(q.created_at)} · ${q.provider === "pilot" ? t("pilot week") : q.provider}`}
          action={<div className="row gap"><Btn size="sm" kind="primary" icon={LuCheck} onClick={() => mark(q, "correct")}>{t("Correct")}</Btn><Btn size="sm" kind="ghost-bad" icon={LuX} onClick={() => mark(q, "wrong")}>{t("Wrong")}</Btn></div>}>
          <Answer text={q.answer} />
          <div className="row gap wrap">
            {q.sources.map((s) => <Pill key={s.ref}>{s.ref} {t(s.title)}</Pill>)}
            {!q.found && <Pill kind="warn">{t("not found in documents")}</Pill>}
            {q.csat && <Pill kind={q.csat === "sat" ? "ok" : q.csat === "unsat" ? "bad" : ""}>{t(q.csat === "sat" ? "employee: satisfied" : q.csat === "unsat" ? "employee: not satisfied" : "employee: neutral")}</Pill>}
          </div>
        </Card>
      ))}
    </>
  );
}
