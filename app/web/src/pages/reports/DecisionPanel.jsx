import { t } from "../../i18n.js";
import { useState } from "react";
import { LuThumbsUp, LuThumbsDown, LuCheck, LuUndo2, LuBan, LuPiggyBank } from "react-icons/lu";
import { api, krw, toast } from "../../lib.jsx";
import { Btn, Card, Field, RecBadge } from "../../ui.jsx";

/* what approving the report does to its cost center's annual budget (from 80 % a warning, above 100 % an alert) */
export function BudgetImpact({ b }) {
  if (!b) return null;
  const cls = b.level === "over" ? "bad" : b.level === "warn" ? "warn" : "ok";
  return (
    <div className={`budget-impact ${cls}`}>
      <LuPiggyBank />
      <div>
        <b>{t(b.level === "over" ? "Approving this goes over the {cc} budget for {year}" : b.level === "warn" ? "Approving this uses most of the {cc} budget for {year}" : "{cc} budget for {year}", { cc: b.code, year: b.year })}</b>
        <div className="bud-bar" role="img" aria-label={t("{pct}% of the budget after this report", { pct: b.pct_after })}>
          <span className="before" style={{ width: `${Math.min(100, b.pct_before)}%` }} />
          <span className="this" style={{ width: `${Math.max(0, Math.min(100, b.pct_after) - Math.min(100, b.pct_before))}%` }} />
        </div>
        <span className="small">{t("{before} → {after} of {budget} ({pct}%), counting reports waiting for approval and pre-approved trips", { before: krw(b.before), after: krw(b.after), budget: krw(b.budget), pct: b.pct_after })}</span>
      </div>
    </div>);
}

export function DecisionPanel({ r, onDone }) {
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(null);
  const [fb, setFb] = useState(r.ai?.feedback ?? null);
  const decide = async (decision) => {
    setBusy(decision);
    try {
      await api(`/api/approvals/${r.my_approval_id}/decide`, { method: "POST", body: { decision, comment } });
      toast(t(decision === "approve" ? "Approved" : decision === "return" ? "Returned to the employee" : "Rejected"));
      onDone();
    } catch (x) { toast(x.message, "bad"); }
    setBusy(null);
  };
  const rate = (v) => { setFb(v); api(`/api/reports/${r.id}/feedback`, { method: "POST", body: { value: v } }).then(() => toast(t("Thanks — this tunes the recommendations"))); };
  return (
    <Card className="decide" title={t("Your decision")} sub={t("AI recommends, you decide (§3: 3 business days per approver)")}>
      <div className="ai-box">
        <RecBadge rec={r.ai?.rec} big />
        <p>{r.ai?.summary}</p>
        {r.note && <p className="note"><b>{t("Employee note:")}</b> {r.note}</p>}
        <BudgetImpact b={r.budget_impact} />
        <div className="fb">{t("Was this recommendation helpful?")}
          <button className={fb === 1 ? "on" : ""} onClick={() => rate(1)} aria-label={t("Helpful")}><LuThumbsUp /></button>
          <button className={fb === -1 ? "on" : ""} onClick={() => rate(-1)} aria-label={t("Not helpful")}><LuThumbsDown /></button>
        </div>
      </div>
      <Field label={t("Comment to the employee (required to return or reject)")}><textarea rows={2} value={comment} onChange={(e) => setComment(e.target.value)} placeholder={t("e.g. Please add the attendee list (§8.1).")} /></Field>
      <div className="row gap wrap">
        <Btn kind="primary" icon={LuCheck} loading={busy === "approve"} onClick={() => decide("approve")}>{t("Approve")}</Btn>
        <Btn kind="warn" icon={LuUndo2} loading={busy === "return"} onClick={() => decide("return")}>{t("Return for correction")}</Btn>
        <Btn kind="ghost-bad" icon={LuBan} loading={busy === "reject"} onClick={() => decide("reject")}>{t("Reject")}</Btn>
      </div>
    </Card>
  );
}
