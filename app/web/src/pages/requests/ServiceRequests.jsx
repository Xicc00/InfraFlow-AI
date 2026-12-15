/* General-affairs requests on forms (purchase, supplies, certificates, facilities…): the employee asks on a form the
   Admin desk defined, the approvers on the form's route decide, the Admin desk fulfils it with a note and a file. */
import { t } from "../../i18n.js";
import { useEffect, useState } from "react";
import { LuShoppingCart, LuPencil, LuFileText, LuWrench, LuIdCard, LuClipboardList, LuSparkles, LuSend, LuCheck, LuX, LuPlay, LuPaperclip, LuPlus,
  LuTrash2, LuArrowUp, LuArrowDown, LuDownload } from "react-icons/lu";
import { api, ago, fdate, fileToDataURL, num, pdfToDataURL, toast, useApi } from "../../lib.jsx";
import { Btn, Card, Empty, Field, Modal, Pill, Spinner } from "../../ui.jsx";

export const FORM_ICON = { cart: LuShoppingCart, pencil: LuPencil, file: LuFileText, wrench: LuWrench, card: LuIdCard, form: LuClipboardList };
const STATUS = { approval: ["warn", "Waiting for approval"], open: ["info", "With the Admin desk"], in_progress: ["info", "In progress"],
  done: ["ok", "Done"], rejected: ["bad", "Not approved"], cancelled: ["", "Cancelled"] };
const ROUTE = { none: "No approval — straight to the Admin desk", manager: "Direct Manager", manager_head: "Direct Manager → Department Head" };
const TYPES = [["text", "Short text"], ["textarea", "Long text"], ["number", "Number"], ["date", "Date"], ["select", "Choice"], ["checkbox", "Yes / no"]];

export function RequestStatus({ r }) {
  const [kind, label] = STATUS[r.status] || ["", r.status];
  return <Pill kind={kind}>{t(label)}{r.status === "approval" && r.step_label ? ` · ${t(r.step_label)}` : ""}</Pill>;
}

function show(f, v) {
  if (v === null || v === undefined || v === "") return <span className="muted">—</span>;
  if (f.type === "checkbox") return t(v ? "Yes" : "No");
  if (f.type === "number") return num(v);
  if (f.type === "date") return fdate(v);
  return f.type === "select" ? t(v) : String(v);
}

/* the answers, the approvals so far and the Admin desk's result */
export function RequestBody({ r }) {
  return (
    <>
      <dl className="sr-answers">{(r.fields || []).map((f) => <div key={f.key}><dt>{t(f.label)}</dt><dd>{show(f, r.answers[f.key])}</dd></div>)}</dl>
      {(r.history || []).length > 0 && (
        <ul className="sr-history">{r.history.map((h, i) => (
          <li key={i}>{h.decision === "approve" ? <LuCheck className="ok-c" /> : <LuX className="bad-c" />} <b>{h.name}</b> {t(h.decision === "approve" ? "approved" : "did not approve")} · {ago(h.at)}
            {h.comment && <div className="muted small">“{h.comment}”</div>}</li>))}</ul>)}
      {(r.result_note || r.result_url) && (
        <div className={`sr-result ${r.status}`}>
          <div><b>{t(r.status === "rejected" ? "Reason" : "From the Admin desk")}</b>{r.assignee && <span className="muted small"> · {r.assignee}</span>}</div>
          {r.result_note && <p>{r.result_note}</p>}
          {r.result_url && <a className="btn sm" href={r.result_url} target="_blank" rel="noreferrer"><LuDownload /> {t("Open the attached file")}</a>}
        </div>)}
    </>
  );
}

function FieldInput({ f, value, set }) {
  if (f.type === "textarea") return <textarea rows={3} value={value ?? ""} onChange={(e) => set(e.target.value)} />;
  if (f.type === "select") return (
    <select value={value ?? ""} onChange={(e) => set(e.target.value)}><option value="">{t("Choose…")}</option>{f.options.map((o) => <option key={o} value={o}>{t(o)}</option>)}</select>);
  if (f.type === "checkbox") return <label className="check-inline"><input type="checkbox" checked={!!value} onChange={(e) => set(e.target.checked)} /> {t("Yes")}</label>;
  return <input type={f.type === "number" ? "number" : f.type === "date" ? "date" : "text"} min={f.type === "number" ? 0 : undefined} value={value ?? ""} onChange={(e) => set(e.target.value)} />;
}

/* "What do you need?" → the form that fits (AI or keywords), filled where the text already says it */
export function NewServiceRequest({ onClose, onDone, onQuestion }) {
  const { data: types } = useApi("/api/request-types");
  const [text, setText] = useState("");
  const [type, setType] = useState(null);
  const [vals, setVals] = useState({});
  const [busy, setBusy] = useState(null);
  const [hint, setHint] = useState(null);
  const find = async () => {
    setBusy("find");
    try {
      const { suggestion } = await api("/api/requests/suggest", { method: "POST", body: { text } });
      const tp = suggestion && (types || []).find((x) => x.id === suggestion.type_id);
      if (tp) { setType(tp); setVals(suggestion.values || {}); setHint(suggestion.by); } else toast(t("No form fits — pick one below or ask the Admin desk a question"), "warn");
    } catch (e) { toast(e.message, "bad"); }
    setBusy(null);
  };
  const send = async () => {
    const missing = type.fields.find((f) => f.required && f.type !== "checkbox" && (vals[f.key] === undefined || vals[f.key] === null || String(vals[f.key]).trim() === ""));
    if (missing) { toast(t("{label}: this field is required.", { label: t(missing.label) }), "warn"); return; }
    setBusy("send");
    try { const r = await api("/api/requests", { method: "POST", body: { type_id: type.id, values: vals } }); toast(t("Request {code} sent", { code: r.code })); onDone(r); }
    catch (e) { toast(e.message, "bad"); }
    setBusy(null);
  };
  return (
    <Modal wide title={t(type ? type.name : "New request")} onClose={onClose}
      footer={type ? <><Btn onClick={() => { setType(null); setVals({}); setHint(null); }}>{t("Back")}</Btn><Btn kind="primary" icon={LuSend} loading={busy === "send"} onClick={send}>{t("Send request")}</Btn></>
        : <Btn onClick={onClose}>{t("Cancel")}</Btn>}>
      {!type ? (
        <>
          <Field label={t("What do you need?")} hint={t("e.g. “a second monitor”, “재직증명서 영문 1부”, “会议室空调坏了” — the right form opens")}>
            <div className="row gap"><input value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && text.trim().length > 2) find(); }} />
              <Btn icon={LuSparkles} loading={busy === "find"} disabled={text.trim().length < 3} onClick={find}>{t("Find the form")}</Btn></div>
          </Field>
          <div className="sr-forms">
            {(types || []).map((tp) => { const I = FORM_ICON[tp.icon] || LuClipboardList; return (
              <button key={tp.id} className="sr-form" onClick={() => { setType(tp); setVals({}); setHint(null); }}>
                <I /><b>{t(tp.name)}</b><span className="muted small">{t(tp.description)}</span>
                <span className="small sr-route">{tp.route.length ? tp.route.map((x) => t(x)).join(" → ") : t("No approval")}{tp.sla_days ? ` · ${t("usually {n} business day(s)", { n: tp.sla_days })}` : ""}</span>
              </button>); })}
          </div>
          {onQuestion && <p className="small muted">{t("Something else?")} <button className="link" onClick={onQuestion}>{t("Ask the Admin desk a question")}</button></p>}
        </>
      ) : (
        <>
          {hint && <p className="small"><Pill kind="ai"><LuSparkles /> {t(hint === "ai" ? "Form picked and filled in by the AI — check it" : "Form picked from your words")}</Pill></p>}
          <p className="muted small">{t(type.description)} {type.route.length ? t("Approval: {route}.", { route: type.route.map((x) => t(x)).join(" → ") }) : t("No approval needed.")}</p>
          <div className="fields">
            {type.fields.map((f) => (
              <Field key={f.key} label={`${t(f.label)}${f.required ? " *" : ""}`} className={f.type === "textarea" ? "span2" : ""}>
                <FieldInput f={f} value={vals[f.key]} set={(v) => setVals((x) => ({ ...x, [f.key]: v }))} /></Field>))}
          </div>
        </>
      )}
    </Modal>
  );
}

/* My requests → Requests tab */
export function MyServiceRequests({ creating, setCreating, onQuestion }) {
  const { data, loading, reload } = useApi("/api/requests");
  const [open, setOpen] = useState(null);
  const detail = useApi(open ? `/api/requests/${open}` : null);
  const cancel = async (r) => { if (!confirm(t("Cancel this request?"))) return; try { await api(`/api/requests/${r.id}/cancel`, { method: "POST" }); reload(); detail.reload(); } catch (e) { toast(e.message, "bad"); } };
  return (
    <>
      <Card pad={false}>
        {loading && !data ? <div className="card-b"><Spinner /></div> : !(data || []).length ? (
          <div className="card-b"><Empty icon={LuClipboardList} title={t("No requests yet")}>{t("Purchases, office supplies, certificates, repairs — ask on a form and follow it here.")}</Empty></div>) : (
          <ul className="tickets">
            {data.map((r) => { const I = FORM_ICON[r.type_icon] || LuClipboardList; return (
              <li key={r.id} className={open === r.id ? "open" : ""}>
                <button className="t-row" onClick={() => { setOpen(open === r.id ? null : r.id); if (!r.seen) setTimeout(reload, 400); }}>
                  <span><b><I /> {r.title}</b><small>{r.code} · {t("sent {when}", { when: ago(r.created_at) })}{r.approver ? ` · ${t("with {name}", { name: r.approver })}` : ""}</small></span>
                  <span className="row gap">{!r.seen && <Pill kind="info">{t("Update")}</Pill>}<RequestStatus r={r} /></span>
                </button>
                {open === r.id && <div className="t-body">{detail.data && detail.data.id === r.id ? <>
                  <RequestBody r={detail.data} />
                  {detail.data.can_cancel && <Btn size="sm" kind="ghost-bad" onClick={() => cancel(r)}>{t("Cancel request")}</Btn>}</> : <Spinner />}</div>}
              </li>); })}
          </ul>)}
      </Card>
      {creating && <NewServiceRequest onClose={() => setCreating(false)} onQuestion={onQuestion} onDone={(r) => { setCreating(false); reload(); setOpen(r.id); }} />}
    </>
  );
}

/* Approvals → Requests tab */
export function RequestApprovals({ onChanged }) {
  const { data, loading, reload } = useApi("/api/requests?approvals=1");
  const [deciding, setDeciding] = useState(null);
  if (loading && !data) return <Spinner />;
  if (!(data || []).length) return <Card><Empty icon={LuClipboardList} title={t("No requests waiting")}>{t("Purchase and other requests from your team that need your approval appear here.")}</Empty></Card>;
  return (
    <div className="trip-cards">
      {data.map((r) => <RequestApprovalCard key={r.id} id={r.id} onDecide={(decision) => setDeciding({ r, decision })} />)}
      {deciding && <Decide {...deciding} onClose={() => setDeciding(null)} onDone={() => { setDeciding(null); reload(); onChanged && onChanged(); }} />}
    </div>
  );
}

function RequestApprovalCard({ id, onDecide }) {
  const { data: r } = useApi(`/api/requests/${id}`);
  if (!r) return <Card><Spinner /></Card>;
  return (
    <Card title={<>{r.employee} · {t(r.type_name)}</>} action={<code>{r.code}</code>} sub={`${t(r.department)} · ${ago(r.created_at)}${r.behalf ? " · " + t("for {name} (대결)", { name: r.behalf }) : ""}`}>
      <RequestBody r={r} />
      {r.can_decide && <div className="row gap mt">
        <Btn kind="primary" icon={LuCheck} onClick={() => onDecide("approve")}>{t("Approve")}</Btn>
        <Btn kind="ghost-bad" icon={LuX} onClick={() => onDecide("reject")}>{t("Reject")}</Btn></div>}
    </Card>);
}

function Decide({ r, decision, onClose, onDone }) {
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const go_ = async () => {
    setBusy(true);
    try { await api(`/api/requests/${r.id}/decide`, { method: "POST", body: { decision, comment } }); toast(t(decision === "approve" ? "Approved" : "Rejected")); onDone(); }
    catch (e) { toast(e.message, "bad"); }
    setBusy(false);
  };
  return (
    <Modal title={t(decision === "approve" ? "Approve the request" : "Reject the request")} onClose={onClose}
      footer={<><Btn onClick={onClose}>{t("Cancel")}</Btn><Btn kind={decision === "approve" ? "primary" : "ghost-bad"} loading={busy} onClick={go_}>{t(decision === "approve" ? "Approve" : "Reject")}</Btn></>}>
      <p className="small">{r.code} · {r.title}</p>
      <Field label={t(decision === "approve" ? "Note for the employee (optional)" : "Why not? (the employee sees this)")}><textarea rows={3} value={comment} onChange={(e) => setComment(e.target.value)} /></Field>
    </Modal>);
}

/* Admin desk → Requests tab: start, finish with a note and a file, or turn down */
export function DeskRequests({ onChanged }) {
  const [st, setSt] = useState("active");
  const { data, loading, reload } = useApi(`/api/requests?desk=1&status=${st}`);
  const [sel, setSel] = useState(null);
  useEffect(() => { if (data && data.length && !data.some((x) => x.id === sel)) setSel(data[0].id); if (data && !data.length) setSel(null); }, [data]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <>
      <div className="seg-row">{[["active", "To do"], ["approval", "In approval"], ["done", "Finished"]].map(([k, l]) => (
        <button key={k} className={`chip ${st === k ? "on" : ""}`} onClick={() => setSt(k)}>{t(l)}</button>))}</div>
      {loading && !data ? <Spinner /> : !(data || []).length ? <Card><Empty icon={LuClipboardList} title={t("No requests here")}>{t("Inbox zero.")}</Empty></Card> : (
        <div className="appr">
          <div className="appr-list">
            {data.map((r) => { const I = FORM_ICON[r.type_icon] || LuClipboardList; return (
              <button key={r.id} className={`appr-card ${sel === r.id ? "on" : ""}`} onClick={() => setSel(r.id)}>
                <div className="row between"><b className="clip"><I /> {r.title}</b><RequestStatus r={r} /></div>
                <div className="muted small">{r.code} · {r.employee} · {ago(r.created_at)}</div>
              </button>); })}
          </div>
          <div className="appr-main">{sel && <DeskRequest key={sel} id={sel} onChanged={() => { reload(); onChanged && onChanged(); }} />}</div>
        </div>)}
    </>
  );
}

function DeskRequest({ id, onChanged }) {
  const { data: r, reload } = useApi(`/api/requests/${id}`);
  const [note, setNote] = useState("");
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(null);
  if (!r) return <Spinner />;
  const work = async (action) => {
    setBusy(action);
    try {
      const body = { action, note };
      if (file && action === "done") body[file.type === "application/pdf" || /\.pdf$/i.test(file.name) ? "pdf" : "image"] = file.type === "application/pdf" || /\.pdf$/i.test(file.name) ? await pdfToDataURL(file) : await fileToDataURL(file);
      await api(`/api/requests/${id}/work`, { method: "POST", body });
      toast(t(action === "start" ? "Started — the employee sees it is in progress" : action === "done" ? "Done — the employee was told" : "Turned down — the employee was told why"));
      setNote(""); setFile(null); reload(); onChanged();
    } catch (e) { toast(e.message, "bad"); }
    setBusy(null);
  };
  return (
    <div className="col">
      <Card title={r.title} sub={`${r.code} · ${r.employee} · ${t(r.department)} · ${ago(r.created_at)}`} action={<RequestStatus r={r} />}>
        <RequestBody r={r} />
      </Card>
      {r.can_work && (
        <Card title={t("Handle it")}>
          {r.status === "open" && <Btn icon={LuPlay} loading={busy === "start"} onClick={() => work("start")}>{t("Start — I'm on it")}</Btn>}
          <Field label={t("Note for the employee")}><textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder={t("e.g. Ordered; delivery on Thursday. / Certificate attached.")} /></Field>
          <div className="row gap wrap">
            <label className="btn sm"><LuPaperclip /> {file ? file.name : t("Attach a file (optional)")}<input type="file" hidden accept="image/*,application/pdf,.pdf" onChange={(e) => setFile(e.target.files[0] || null)} /></label>
            <Btn kind="primary" icon={LuCheck} loading={busy === "done"} onClick={() => work("done")}>{t("Mark as done")}</Btn>
            <Btn kind="ghost-bad" icon={LuX} loading={busy === "reject"} disabled={note.trim().length < 3} onClick={() => work("reject")}>{t("Turn down")}</Btn>
          </div>
        </Card>)}
    </div>
  );
}

/* Admin desk → Forms tab: the forms employees fill in */
export function FormsAdmin() {
  const { data, loading, reload } = useApi("/api/request-types?all=1");
  const [edit, setEdit] = useState(null);
  if (loading && !data) return <Spinner />;
  return (
    <>
      <Card pad={false} title={t("Request forms")} sub={t("What employees can ask the Admin desk for, the fields they fill in and who approves")}
        action={<Btn size="sm" icon={LuPlus} onClick={() => setEdit({ name: "", description: "", keywords: "", approval: "none", sla_days: 2, icon: "form", active: true, fields: [{ label: "", type: "text", required: true }] })}>{t("New form")}</Btn>}>
        <table className="tbl">
          <thead><tr><th>{t("Form")}</th><th>{t("Approval")}</th><th>{t("Fields")}</th><th /></tr></thead>
          <tbody>{data.map((tp) => { const I = FORM_ICON[tp.icon] || LuClipboardList; return (
            <tr key={tp.id} className={tp.active ? "" : "inactive"}>
              <td><b><I /> {t(tp.name)}</b> {!tp.active && <Pill>{t("switched off")}</Pill>}<div className="muted small">{t(tp.description)}</div></td>
              <td className="small">{t(ROUTE[tp.approval])}</td>
              <td className="small">{tp.fields.length}</td>
              <td className="r"><Btn size="sm" kind="ghost" onClick={() => setEdit(tp)}>{t("Edit")}</Btn></td>
            </tr>); })}</tbody>
        </table>
      </Card>
      {edit && <FormEditor initial={edit} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); reload(); }} />}
    </>
  );
}

function FormEditor({ initial, onClose, onSaved }) {
  const [f, setF] = useState({ ...initial, fields: initial.fields.map((x) => ({ ...x, options: (x.options || []).join("\n") })) });
  const [busy, setBusy] = useState(false);
  const set = (k, v) => setF((x) => ({ ...x, [k]: v }));
  const setField = (i, k, v) => setF((x) => ({ ...x, fields: x.fields.map((y, j) => (j === i ? { ...y, [k]: v } : y)) }));
  const move = (i, d) => setF((x) => { const a = [...x.fields]; const j = i + d; if (j < 0 || j >= a.length) return x; [a[i], a[j]] = [a[j], a[i]]; return { ...x, fields: a }; });
  const save = async () => {
    setBusy(true);
    const body = { ...f, fields: f.fields.map((x) => ({ ...x, options: x.type === "select" ? x.options.split("\n").map((o) => o.trim()).filter(Boolean) : undefined })) };
    try { await api(initial.id ? `/api/request-types/${initial.id}` : "/api/request-types", { method: initial.id ? "PATCH" : "POST", body }); toast(t("Form saved")); onSaved(); }
    catch (e) { toast(e.message, "bad"); }
    setBusy(false);
  };
  return (
    <Modal wide title={t(initial.id ? "Edit form" : "New form")} onClose={onClose} footer={<><Btn onClick={onClose}>{t("Cancel")}</Btn><Btn kind="primary" loading={busy} onClick={save}>{t("Save")}</Btn></>}>
      <div className="fields">
        <Field label={t("Name")}><input value={f.name} onChange={(e) => set("name", e.target.value)} placeholder={t("e.g. Parking permit")} /></Field>
        <Field label={t("Who approves")}><select value={f.approval} onChange={(e) => set("approval", e.target.value)}>{Object.entries(ROUTE).map(([k, l]) => <option key={k} value={k}>{t(l)}</option>)}</select></Field>
        <Field label={t("Description")} className="span2"><input value={f.description || ""} onChange={(e) => set("description", e.target.value)} /></Field>
        <Field label={t("Words people use for it")} hint={t("helps the AI and the search pick this form; any language")}><input value={f.keywords || ""} onChange={(e) => set("keywords", e.target.value)} /></Field>
        <Field label={t("Usually done within (business days)")}><input type="number" min="0" max="60" value={f.sla_days ?? 0} onChange={(e) => set("sla_days", Number(e.target.value))} /></Field>
        <label className="check-inline span2"><input type="checkbox" checked={!!f.active} onChange={(e) => set("active", e.target.checked)} /> {t("Employees can use this form")}</label>
      </div>
      <h4>{t("Fields")}</h4>
      <div className="form-fields">
        {f.fields.map((x, i) => (
          <div key={i} className="form-field">
            <input value={x.label} onChange={(e) => setField(i, "label", e.target.value)} placeholder={t("Label, e.g. Car number")} aria-label={t("Label")} />
            <select value={x.type} onChange={(e) => setField(i, "type", e.target.value)} aria-label={t("Type")}>{TYPES.map(([k, l]) => <option key={k} value={k}>{t(l)}</option>)}</select>
            <label className="check-inline"><input type="checkbox" checked={!!x.required} onChange={(e) => setField(i, "required", e.target.checked)} /> {t("required")}</label>
            <span className="row">
              <button className="icon-btn" onClick={() => move(i, -1)} aria-label={t("Move up")}><LuArrowUp /></button>
              <button className="icon-btn" onClick={() => move(i, 1)} aria-label={t("Move down")}><LuArrowDown /></button>
              <button className="icon-btn" onClick={() => setF((y) => ({ ...y, fields: y.fields.filter((_, j) => j !== i) }))} aria-label={t("Remove")}><LuTrash2 /></button></span>
            {x.type === "select" && <textarea rows={2} value={x.options} onChange={(e) => setField(i, "options", e.target.value)} placeholder={t("One option per line")} />}
          </div>))}
        <Btn size="sm" kind="ghost" icon={LuPlus} onClick={() => setF((y) => ({ ...y, fields: [...y.fields, { label: "", type: "text", required: false, options: "" }] }))}>{t("Add a field")}</Btn>
      </div>
    </Modal>
  );
}
