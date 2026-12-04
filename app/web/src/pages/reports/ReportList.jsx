import { t } from "../../i18n.js";
import { useState } from "react";
import { LuPlus, LuFileText } from "react-icons/lu";
import { api, fdate, go, krw, toast, useApi } from "../../lib.jsx";
import { Btn, Card, Empty, ErrorBox, PageHead, Pill, Spinner, Status, Verdict } from "../../ui.jsx";
import { ReportForm } from "./ReportForms.jsx";
import { MyTrips } from "./Trips.jsx";

export function ReportList() {
  const { data, loading, error, reload } = useApi("/api/reports");
  const [creating, setCreating] = useState(false);
  return (
    <>
      <PageHead title={t("Expense reports")} sub={t("Per diem, approval chain (§3) and payment date (§12) are worked out for you")}
        actions={<Btn kind="primary" icon={LuPlus} onClick={() => setCreating(true)}>{t("New report")}</Btn>} />
      <ErrorBox error={error} retry={reload} />
      <MyTrips />
      <Card pad={false} title={t("Expense reports")}>
        {loading ? <div className="card-b"><Spinner /></div> : !data.length ? <div className="card-b"><Empty icon={LuFileText} title={t("No reports yet")}>{t("Create a report, then add receipts to it.")}</Empty></div> : (
          <table className="tbl click">
            <thead><tr><th>{t("Report")}</th><th>{t("Trip")}</th><th className="r">{t("Total")}</th><th>{t("Pre-check")}</th><th>{t("Status")}</th></tr></thead>
            <tbody>
              {data.map((r) => (
                <tr key={r.id} onClick={() => go(`/reports/${r.id}`)}>
                  <td><b>{r.title || t("Untitled")}</b><div className="muted small">{r.code}</div></td>
                  <td>{r.destination || "—"} {r.overseas ? <Pill>{t("overseas")}</Pill> : null}<div className="muted small">{fdate(r.start_date)} – {fdate(r.end_date)}</div></td>
                  <td className="r">{krw(r.total_krw)}</td>
                  <td><Verdict compact {...r.precheck} /></td>
                  <td><Status s={r.status}>{r.stage}</Status>{!r.seen && <Pill kind="info">{t("new")}</Pill>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      {creating && <ReportForm title={t("New expense report")} onClose={() => setCreating(false)}
        onSave={async (body) => { const r = await api("/api/reports", { method: "POST", body }); toast(t("Report created — now add receipts")); go(`/reports/${r.id}`); }} />}
    </>
  );
}
