import { t } from "../../i18n.js";
import { useState } from "react";
import { LuThumbsUp, LuThumbsDown, LuCheck, LuUndo2, LuBan } from "react-icons/lu";
import { api, toast } from "../../lib.jsx";
import { Btn, Card, Field, RecBadge } from "../../ui.jsx";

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
