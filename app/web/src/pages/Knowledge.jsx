import { t } from "../i18n.js";
import { useRef, useState } from "react";
import { LuUpload, LuSearch, LuFileText, LuBookMarked, LuTrash2, LuEye, LuLanguages } from "react-icons/lu";
import { api, ago, fileToBase64, num, toast, useApi, useApp } from "../lib.jsx";
import { Btn, Card, Empty, Highlight, Modal, PageHead, Pill, Spinner } from "../ui.jsx";

const KIND = { policy: ["Policy", "info"], faq: ["FAQ", "ok"], upload: ["Uploaded", ""] };

function DocModal({ id, onClose, onChanged, admin }) {
  const { data: d, loading, reload } = useApi(`/api/kb/docs/${id}`);
  const delChunk = async (c) => { if (!confirm(t("Remove {ref}?", { ref: c.ref }))) return; await api(`/api/kb/chunks/${c.id}`, { method: "DELETE" }); reload(); onChanged(); };
  return (
    <Modal wide title={d ? d.title : "Document"} onClose={onClose}>
      {loading && !d ? <Spinner /> : (
        <>
          <p className="muted small">{d.filename || "—"} · {t("{n} sections", { n: d.chunks })} · {t("{n} characters", { n: num(d.chars) })} · {t("the AI cites the tag on the left")}</p>
          <div className="chunks">
            {d.chunks_list.map((c) => (
              <details key={c.id}>
                <summary><span className="ref-tag">{c.ref}</span> {c.title}{admin && d.kind === "faq" && <button className="icon-btn" onClick={(e) => { e.preventDefault(); delChunk(c); }} aria-label={t("Remove")}><LuTrash2 /></button>}</summary>
                <pre className="src-text">{c.text}</pre>
              </details>
            ))}
            {!d.chunks_list.length && <Empty title={t("No entries yet")} />}
          </div>
        </>
      )}
    </Modal>
  );
}

export default function Knowledge() {
  const { me } = useApp();
  const admin = me.user.role === "admin";
  const { data, loading, reload } = useApi("/api/kb/docs");
  const [view, setView] = useState(null);
  const [up, setUp] = useState(false);
  const [q, setQ] = useState(() => t("When do I need a pre-approval number?"));
  const [res, setRes] = useState(null);
  const file = useRef(null);
  const upload = async (f) => {
    if (!f) return;
    setUp(true);
    try {
      const d = await api("/api/kb/docs", { method: "POST", body: { filename: f.name, data: await fileToBase64(f) } });
      toast(t("{title}: {n} sections indexed — the AI can answer from it now", { title: d.title, n: d.chunks })); reload();
    } catch (e) { toast(e.message, "bad"); }
    setUp(false);
  };
  const toggle = async (d) => { await api(`/api/kb/docs/${d.id}`, { method: "PATCH", body: { status: d.status === "active" ? "inactive" : "active" } }); reload(); };
  const del = async (d) => { if (!confirm(t("Delete \"{title}\"? The AI will stop using it.", { title: d.title }))) return; await api(`/api/kb/docs/${d.id}`, { method: "DELETE" }); reload(); };
  const test = async (e) => { e.preventDefault(); try { setRes(await api("/api/kb/search", { method: "POST", body: { q } })); } catch (x) { toast(x.message, "bad"); } };

  return (
    <>
      <PageHead title={t("Knowledge base")} sub={t("The documents the AI is allowed to answer from — nothing else")}
        actions={admin && <><Btn kind="primary" icon={LuUpload} loading={up} onClick={() => file.current.click()}>{t("Upload document")}</Btn>
          <input ref={file} type="file" hidden accept=".md,.txt,.pdf,.docx" onChange={(e) => { upload(e.target.files[0]); e.target.value = ""; }} /></>} />
      <Card pad={false}>
        {loading ? <div className="card-b"><Spinner /></div> : (
          <table className="tbl">
            <thead><tr><th>{t("Document")}</th><th>{t("Type")}</th><th className="r">{t("Sections")}</th><th>{t("Updated")}</th><th>{t("Status")}</th><th /></tr></thead>
            <tbody>
              {data.map((d) => (
                <tr key={d.id} className={d.status !== "active" ? "dim" : ""}>
                  <td><span className="cat">{d.kind === "faq" ? <LuBookMarked /> : <LuFileText />}</span> <b>{d.title}</b><div className="muted small">{d.filename || t("Published answers from the Admin desk")}{d.uploaded_by_name ? ` · ${d.uploaded_by_name}` : ""}</div></td>
                  <td><Pill kind={KIND[d.kind][1]}>{t(KIND[d.kind][0])}</Pill></td>
                  <td className="r">{d.chunks}</td>
                  <td>{ago(d.updated_at)}</td>
                  <td>{admin ? <button className={`switch ${d.status === "active" ? "on" : ""}`} onClick={() => toggle(d)} aria-label={t("Active")}><i /></button> : t(d.status)}</td>
                  <td className="r nowrap"><button className="icon-btn" onClick={() => setView(d.id)} aria-label={t("View")}><LuEye /></button>
                    {admin && <button className="icon-btn" onClick={() => del(d)} aria-label={t("Delete")}><LuTrash2 /></button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="muted small card-b">{t("Supported: .md (headings become citable sections), .txt, .pdf, .docx — up to 8 MB. Pilot scope: one high-frequency document first.")}</p>
      </Card>
      <Card title={<><LuSearch /> {t("Test retrieval")}</>} sub={t("See exactly which sections the AI would read for a question — and why")}>
        <form className="row gap" onSubmit={test}><input value={q} onChange={(e) => setQ(e.target.value)} className="grow" /><Btn kind="primary" type="submit">{t("Test")}</Btn></form>
        {res && (
          <div className="retr">
            <p className="small">{t("Search words:")} {res.tokens.map((w) => <code key={w}>{w}</code>)} {res.fallback && <Pill kind="warn">{t("no keyword match — all sections go to the AI (e.g. Korean/Chinese)")}</Pill>}</p>
            {res.glossary.map((g) => <p key={g.term} className="gloss small"><LuLanguages /> “{g.matched}” → <b>{g.term}</b> {t("(glossary)")}</p>)}
            {res.chunks.map((c, i) => (
              <details key={c.ref + i} open={i === 0}>
                <summary><span className="ref-tag">{c.ref}</span> {c.title} <span className="muted small">· {c.doc}</span> {c.score ? <Pill kind="info">{t("score {n}", { n: c.score })}</Pill> : <Pill>{t("always included")}</Pill>}</summary>
                <pre className="src-text"><Highlight text={c.text} terms={res.tokens} /></pre>
              </details>
            ))}
          </div>
        )}
      </Card>
      {view && <DocModal id={view} admin={admin} onClose={() => setView(null)} onChanged={reload} />}
    </>
  );
}
