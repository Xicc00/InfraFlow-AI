import { t } from "../../i18n.js";
import { LuArrowLeft, LuTrash2 } from "react-icons/lu";
import { api, go, useApi } from "../../lib.jsx";
import { Btn, ErrorBox, PageHead, Spinner, Status } from "../../ui.jsx";
import { ReportBody } from "./ReportBody.jsx";

export function ReportDetail({ id }) {
  const { data: r, loading, error, reload } = useApi(`/api/reports/${id}`);
  const del = async () => { if (!confirm(t("Delete this draft? Its receipts go back to your inbox."))) return; await api(`/api/reports/${id}`, { method: "DELETE" }); go("/reports"); };
  if (loading && !r) return <Spinner />;
  if (error) return <ErrorBox error={error} retry={reload} />;
  return (
    <>
      <button className="link back" onClick={() => window.history.length > 1 ? window.history.back() : go("/reports")}><LuArrowLeft /> {t("Back")}</button>
      <PageHead title={r.title || r.code} sub={<>{r.code} · {r.employee} · <Status s={r.status}>{r.stage}</Status></>}
        actions={r.status === "draft" && r.can_edit && <Btn kind="ghost-bad" icon={LuTrash2} onClick={del}>{t("Delete draft")}</Btn>} />
      <ReportBody r={r} reload={reload} />
    </>
  );
}
