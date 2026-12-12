import { useState } from "react";
import { LuFileUp, LuFolderKanban, LuPlus, LuShieldCheck, LuShieldAlert, LuDownload } from "react-icons/lu";
import { t } from "../../i18n.js";
import { api, ROLE_LABEL, toast, useApi } from "../../lib.jsx";
import { Btn, Card, ErrorBox, Field, Modal, Pill, Spinner } from "../../ui.jsx";

/* Project cost centers: a report charged to another department's or a project's budget is co-signed by its owner (§11). */
export function CostCentersCard({ edit, people }) {
  const cc = useApi("/api/admin/cost-centers");
  const [add, setAdd] = useState(null);
  const [busy, setBusy] = useState(false);
  const owners = (people || []).filter((u) => u.active && u.role !== "employee");
  const save = async () => {
    setBusy(true);
    try { await api("/api/admin/cost-centers", { method: "POST", body: add }); setAdd(null); cc.reload(); toast(t("Cost center added")); }
    catch (e) { toast(e.message, "bad"); }
    setBusy(false);
  };
  const patch = async (c, body) => { try { await api(`/api/admin/cost-centers/${c.id}`, { method: "PATCH", body }); cc.reload(); } catch (e) { toast(e.message, "bad"); } };
  return (
    <Card title={<><LuFolderKanban /> {t("Project cost centers")}</>} pad={false}
      sub={t("A report charged to another department's cost center or to a project gets one more approval step: the cost center owner co-signs (§11).")}
      action={edit && <Btn size="sm" icon={LuPlus} onClick={() => setAdd({ code: "CC-", name: "", owner_id: owners[0]?.id || "" })}>{t("Add cost center")}</Btn>}>
      {cc.loading ? <div className="card-b"><Spinner /></div> : !cc.data?.length ? <p className="card-b muted small">{t("No project cost centers yet.")}</p> : (
        <table className="tbl compact">
          <thead><tr><th>{t("Cost Center")}</th><th>{t("Name")}</th><th>{t("Owner (co-signs)")}</th><th /></tr></thead>
          <tbody>{cc.data.map((c) => (
            <tr key={c.id} className={c.active ? "" : "inactive"}>
              <td><b>{c.code}</b></td><td>{t(c.name)}<div className="muted small">{c.department ? t(c.department) : ""}</div></td>
              <td>{edit ? (
                <select value={c.owner_id || ""} onChange={(e) => patch(c, { owner_id: Number(e.target.value) })} aria-label={t("Owner (co-signs)")}>
                  {owners.map((u) => <option key={u.id} value={u.id}>{u.name} · {t(u.department)}</option>)}
                </select>) : c.owner || "—"}</td>
              <td className="r">{edit && <Btn size="sm" kind="ghost" onClick={() => patch(c, { active: !c.active })}>{t(c.active ? "Close" : "Reopen")}</Btn>}
                {!c.active && <Pill kind="bad">{t("closed")}</Pill>}</td>
            </tr>))}</tbody>
        </table>)}
      {add && (
        <Modal title={t("Add cost center")} onClose={() => setAdd(null)} footer={<><Btn onClick={() => setAdd(null)}>{t("Cancel")}</Btn><Btn kind="primary" loading={busy} onClick={save}>{t("Add")}</Btn></>}>
          <div className="fields">
            <Field label={t("Cost Center Code")} hint="CC-1234"><input value={add.code} onChange={(e) => setAdd({ ...add, code: e.target.value.toUpperCase() })} /></Field>
            <Field label={t("Name")}><input value={add.name} onChange={(e) => setAdd({ ...add, name: e.target.value })} placeholder={t("e.g. Smart Factory project")} /></Field>
            <Field label={t("Owner (co-signs)")}><select value={add.owner_id} onChange={(e) => setAdd({ ...add, owner_id: Number(e.target.value) })}>
              {owners.map((u) => <option key={u.id} value={u.id}>{u.name} · {t(u.department)}</option>)}</select></Field>
          </div>
        </Modal>)}
    </Card>
  );
}

const EXAMPLE = "email,name,department,role,position,title,cost_center,language\nkim.sora@acme.example,Kim Sora,Sales,employee,member,Account Manager,,ko\npark.minho@acme.example,Park Minho,Logistics,manager,manager,Logistics Lead,CC-5120,en";

function saveCsv(rows, name) {
  const esc = (v) => /[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v);
  const text = "﻿" + [Object.keys(rows[0]).join(","), ...rows.map((r) => Object.values(r).map(esc).join(","))].join("\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

/* People from a CSV file (HR export): preview first, then create / update; new people get a one-time password each. */
export function ImportPeople({ onClose, onDone }) {
  const [text, setText] = useState("");
  const [preview, setPreview] = useState(null);
  const [result, setResult] = useState(null);
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const run = async (apply) => {
    setBusy(true); setErr(null);
    try {
      const r = await api("/api/admin/users/import", { method: "POST", body: { csv: text, apply } });
      if (apply) { setResult(r); onDone(); } else setPreview(r);
    } catch (e) { setErr(e.message); }
    setBusy(false);
  };
  const file = async (f) => { if (f) { setText(await f.text()); setPreview(null); } };
  const s = preview?.summary;
  return (
    <Modal wide title={t("Import people from a CSV file")} onClose={onClose} footer={result ? <Btn kind="primary" onClick={onClose}>{t("Done")}</Btn> : <>
      <Btn onClick={onClose}>{t("Cancel")}</Btn>
      {!preview ? <Btn kind="primary" loading={busy} disabled={!text.trim()} onClick={() => run(false)}>{t("Check the file")}</Btn>
        : <Btn kind="primary" loading={busy} disabled={!!s.error || !(s.create + s.update)} onClick={() => run(true)}>{t("Import {n} people", { n: s.create + s.update })}</Btn>}</>}>
      {result ? (<>
        <p>{t("{a} added, {b} updated, {c} new departments.", { a: result.summary.create, b: result.summary.update, c: result.new_departments })}</p>
        {result.passwords.length > 0 && <>
          <p className="warn-c small">{t("Each new person has a one-time password, shown only now. Download the list and hand each password over privately (or let them sign in with single sign-on).")}</p>
          <Btn icon={LuDownload} onClick={() => saveCsv(result.passwords, "infraflow-new-people.csv")}>{t("Download the passwords (CSV)")}</Btn>
        </>}
      </>) : (<>
        <p className="muted small">{t("Columns: email, name, department (required); role, position (member / manager / head), title, cost_center (for a new department), language (en / ko / zh). The first line names the columns; Korean and Chinese column names work too.")}</p>
        <div className="row gap">
          <label className="btn sm"><LuFileUp /> {t("Choose a CSV file")}<input type="file" accept=".csv,text/csv,text/plain" hidden onChange={(e) => file(e.target.files[0])} /></label>
          <Btn size="sm" kind="ghost" onClick={() => { setText(EXAMPLE); setPreview(null); }}>{t("Show an example")}</Btn>
        </div>
        <Field label={t("CSV")}><textarea rows={6} className="mono" value={text} onChange={(e) => { setText(e.target.value); setPreview(null); }} /></Field>
        {preview && (<>
          <p className="small">{t("{a} to add, {b} to update, {c} unchanged, {d} with errors.", { a: s.create, b: s.update, c: s.skip, d: s.error })}
            {preview.new_departments.length > 0 && " " + t("New departments: {list}.", { list: preview.new_departments.map((d) => `${d.name} (${d.cost_center})`).join(", ") })}</p>
          <div className="tbl-scroll import-scroll"><table className="tbl compact">
            <thead><tr><th>#</th><th>{t("Action")}</th><th>{t("Name")}</th><th>{t("Department")}</th><th>{t("Role")}</th></tr></thead>
            <tbody>{preview.rows.map((r) => (
              <tr key={r.line}><td className="muted">{r.line}</td>
                <td><Pill kind={{ create: "ok", update: "info", skip: "", error: "bad" }[r.action]}>{t({ create: "add", update: "update", skip: "unchanged", error: "error" }[r.action])}</Pill>
                  {r.problem && <div className="small bad-c">{t(r.problem)}</div>}</td>
                <td><b>{r.name}</b><div className="muted small">{r.email}</div></td>
                <td>{t(r.department)}{r.new_department && <Pill kind="info">{t("new")}</Pill>}{r.position !== "member" && <div className="muted small">{t(r.position === "head" ? "Department Head" : "Direct Manager")}</div>}</td>
                <td>{t(ROLE_LABEL[r.role] || r.role)}</td></tr>))}</tbody>
          </table></div>
        </>)}
      </>)}
      <ErrorBox error={err} />
    </Modal>
  );
}

/* The audit log's hash chain: intact, or where it breaks (Settings → Audit trail). */
export function AuditIntegrity() {
  const v = useApi("/api/admin/audit/verify");
  if (!v.data) return null;
  const d = v.data;
  return (
    <p className={`audit-chain small ${d.ok ? "" : "bad-c"}`}>
      {d.ok ? <LuShieldCheck /> : <LuShieldAlert />}{" "}
      {d.ok ? t("Hash chain intact: {n} entries; the database refuses changes and deletions.", { n: d.rows })
        : t("The hash chain breaks at entry #{id}: an entry was changed, removed or inserted.", { id: d.broken_at })}
      {d.ok && !d.guard?.on && <> {t("The append-only guard is not active ({error}).", { error: d.guard?.error || "—" })}</>}
    </p>);
}
