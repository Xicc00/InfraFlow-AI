import { t } from "../i18n.js";
import { useEffect, useRef, useState } from "react";
import { LuUpload, LuSearch, LuFileText, LuBookMarked, LuTrash2, LuEye, LuLanguages, LuBrainCircuit, LuKeyRound, LuLayers, LuScale, LuCircleCheck, LuTriangleAlert } from "react-icons/lu";
import { api, ago, fileToBase64, num, toast, useApi, useApp } from "../lib.jsx";
import { Btn, Card, Empty, ErrorBox, Highlight, Modal, PageHead, Pill, Spinner } from "../ui.jsx";
import { trig } from "./Quality.jsx";

const KIND = { policy: ["Policy", "info"], faq: ["FAQ", "ok"], upload: ["Uploaded", ""] };
const SAMPLES = ["When do I need a pre-approval number?", "KTX 특실을 타도 되나요?", "我们部门叫“预算代码”，表格上应该填什么？", "Who pays the no-show fee if I miss my hotel?"];

/* How the AI finds the right section: keywords always, KO/ZH term map always, meaning (embeddings) when configured */
function Engine({ admin }) {
  const { data: st, reload } = useApi("/api/kb/status");
  const [busy, setBusy] = useState(false);
  if (!st) return null;
  const sem = st.semantic;
  const build = async () => { setBusy(true); try { await api("/api/kb/reindex", { method: "POST" }); toast(t("Semantic index is up to date")); reload(); } catch (e) { toast(e.message, "bad"); } setBusy(false); };
  return (
    <div className="engine">
      <div className="eng"><LuKeyRound /><div><b>{t("Keywords")}</b><span>{t("BM25 ranking over {n} sections in {d} documents", { n: st.sections, d: st.documents })}</span></div><Pill kind="ok">{t("always on")}</Pill></div>
      <div className="eng"><LuLanguages /><div><b>{t("Korean / Chinese term map")}</b><span>{t("{n} terms map 한국어 and 中文 questions to the English documents", { n: st.terms })}</span></div><Pill kind="ok">{t("always on")}</Pill></div>
      <div className="eng"><LuBrainCircuit /><div><b>{t("Meaning (semantic search)")}</b>
        <span>{sem.provider ? t("{model} · {a} of {b} sections indexed", { model: sem.model, a: sem.indexed, b: sem.total }) : t("Set GEMINI_API_KEY (or OPENAI_EMBED_MODEL for Ollama) on the server to turn it on")}</span></div>
        {sem.provider ? (sem.indexed >= sem.total && !sem.cooling_down ? <Pill kind="ok">{t("on")}</Pill>
          : admin ? <Btn size="sm" loading={busy} onClick={build}>{t("Build index")}</Btn> : <Pill kind="warn">{t("indexing")}</Pill>) : <Pill>{t("off")}</Pill>}
      </div>
      {sem.error && <p className="muted small">{t("Last embedding error:")} {sem.error}</p>}
    </div>
  );
}
const VIA = { keywords: ["keywords", "info"], meaning: ["meaning", "ok"], glossary: ["glossary", ""], fallback: ["no match — sent in full", "warn"] };

/* ---- where a rule comes from: seed/policy_basis.md rendered per section ---- */
const BASIS_TYPE = { LAW: ["Law", "info"], PUBLIC: ["Public benchmark", "ok"], MARKET: ["Market data", ""], PRACTICE: ["Common practice", ""], COMPANY: ["Company decision", "warn"] };
function inlineMd(text, key) {
  const out = [];
  const re = /\*\*([^*]+)\*\*|\[([^\]]+)\]\(([^)]+)\)|\*\(([^)]*)\)\*/g;
  let last = 0, m, i = 0;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    if (m[1]) out.push(<b key={key + i++}>{m[1]}</b>);
    else if (m[2]) out.push(<a key={key + i++} href={m[3]} target="_blank" rel="noopener noreferrer">{m[2]}</a>);
    else out.push(<span key={key + i++} className="btypes">{m[4].split(/(\bLAW\b|\bPUBLIC\b|\bMARKET\b|\bPRACTICE\b|\bCOMPANY\b)/).map((w, j) => BASIS_TYPE[w]
      ? <Pill key={j} kind={BASIS_TYPE[w][1]}>{t(BASIS_TYPE[w][0])}</Pill> : w.trim() ? <span key={j} className="muted"> {w.trim()} </span> : null)}</span>);
    last = re.lastIndex;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}
export function BasisText({ text }) {
  const items = (text || "").split(/\n(?=- )/).map((x) => x.replace(/^- /, "").replace(/\s*\n\s*/g, " ").trim()).filter(Boolean);
  return <ul className="basis">{items.map((x, i) => <li key={i}>{inlineMd(x, "b" + i)}</li>)}</ul>;
}
function BasisModal({ onClose }) {
  const { data, loading } = useApi("/api/kb/basis");
  return (
    <Modal wide title={t("Where every rule comes from")} onClose={onClose}>
      <p className="muted small">{t("Each amount in the demo documents is traced to a law, a public benchmark or market data. Company decisions are marked so they can be validated in the pilot.")}</p>
      <p className="small">{Object.entries(BASIS_TYPE).map(([k, [l, kind]]) => <Pill key={k} kind={kind}>{t(l)}</Pill>)}</p>
      {loading || !data ? <Spinner /> : (
        <div className="chunks">{data.sections.map((s) => (
          <details key={s.ref}><summary>{(s.ref.startsWith("§") || s.ref.startsWith("GA-")) && <span className="ref-tag">{s.ref}</span>} {t(s.title || s.ref)}</summary><BasisText text={s.text} /></details>
        ))}</div>
      )}
    </Modal>
  );
}

function DocModal({ id, onClose, onChanged, admin }) {
  const { data: d, loading, reload } = useApi(`/api/kb/docs/${id}`);
  const delChunk = async (c) => { if (!confirm(t("Remove {ref}?", { ref: c.ref }))) return; try { await api(`/api/kb/chunks/${c.id}`, { method: "DELETE" }); reload(); onChanged(); } catch (e) { toast(e.message, "bad"); } };
  return (
    <Modal wide title={d ? t(d.title) : t("Document")} onClose={onClose}>
      {loading && !d ? <Spinner /> : (
        <>
          <p className="muted small">{d.filename || "—"} · {t("{n} sections", { n: d.chunks })} · {t("{n} characters", { n: num(d.chars) })} · {t("the AI cites the tag on the left")}</p>
          <div className="chunks">
            {d.chunks_list.map((c) => (
              <details key={c.id}>
                <summary><span className="ref-tag">{c.ref}</span> {t(c.title)}{admin && d.kind === "faq" && <button className="icon-btn" onClick={(e) => { e.preventDefault(); delChunk(c); }} aria-label={t("Remove")}><LuTrash2 /></button>}</summary>
                <pre className="src-text">{c.text}</pre>
                {c.basis && <div className="basis-box"><b><LuScale /> {t("Basis & sources")}</b><BasisText text={c.basis} /></div>}
              </details>
            ))}
            {!d.chunks_list.length && <Empty title={t("No entries yet")} />}
          </div>
        </>
      )}
    </Modal>
  );
}

/* After every change the reviewed questions are searched again (Answer quality → Regression check). */
function RegressionStrip({ tick }) {
  const { data, reload } = useApi("/api/quality/regression");
  useEffect(() => { if (tick) { const x = setTimeout(reload, 1500); return () => clearTimeout(x); } }, [tick]); // eslint-disable-line react-hooks/exhaustive-deps
  const r = data && data.last;
  if (!r) return null;
  const ok = r.passed === r.total;
  return (
    <a className={`reg-strip ${ok ? "ok" : "bad"}`} href="#/quality">
      {ok ? <LuCircleCheck /> : <LuTriangleAlert />}
      <span>{t(ok ? "Regression check: all {n} reviewed questions still find their section" : "Regression check: {f} of {n} reviewed questions no longer find their section",
        { n: r.total, f: r.total - r.passed })} <small className="muted">· {trig(r.trigger)} · {ago(r.created_at)}</small></span>
    </a>
  );
}

export default function Knowledge() {
  const { me, config } = useApp();
  const admin = me.user.role === "admin";
  const { data, loading, error, reload } = useApi("/api/kb/docs");
  const [view, setView] = useState(null);
  const [basisOpen, setBasisOpen] = useState(false);
  const [up, setUp] = useState(false);
  const [q, setQ] = useState(() => t("When do I need a pre-approval number?"));
  const [res, setRes] = useState(null);
  const [tick, setTick] = useState(0);
  const changed = () => { reload(); setTick((x) => x + 1); };
  const file = useRef(null);
  const upload = async (f) => {
    if (!f) return;
    setUp(true);
    try {
      const d = await api("/api/kb/docs", { method: "POST", body: { filename: f.name, data: await fileToBase64(f) } });
      toast(t("{title}: {n} sections indexed — the AI can answer from it now", { title: d.title, n: d.chunks })); changed();
    } catch (e) { toast(e.message, "bad"); }
    setUp(false);
  };
  const toggle = async (d) => { await api(`/api/kb/docs/${d.id}`, { method: "PATCH", body: { status: d.status === "active" ? "inactive" : "active" } }); changed(); };
  const del = async (d) => { if (!confirm(t("Delete \"{title}\"? The AI will stop using it.", { title: d.title }))) return; try { await api(`/api/kb/docs/${d.id}`, { method: "DELETE" }); changed(); } catch (e) { toast(e.message, "bad"); } };
  const test = async (e) => { e.preventDefault(); try { setRes(await api("/api/kb/search", { method: "POST", body: { q } })); } catch (x) { toast(x.message, "bad"); } };

  return (
    <>
      <PageHead title={t("Knowledge base")} sub={config.demo_mode ? `${t("The documents the AI is allowed to answer from — nothing else")} · ${t("Public demo: uploads are removed after 2 hours")}` : t("The documents the AI is allowed to answer from — nothing else")}
        actions={admin && <><Btn kind="primary" icon={LuUpload} loading={up} onClick={() => file.current.click()}>{t("Upload document")}</Btn>
          <input ref={file} type="file" hidden accept=".md,.txt,.pdf,.docx" onChange={(e) => { upload(e.target.files[0]); e.target.value = ""; }} /></>} />
      <Card pad={false}>
        {loading ? <div className="card-b"><Spinner /></div> : error ? <div className="card-b"><ErrorBox error={error} retry={reload} /></div> : (
          <table className="tbl">
            <thead><tr><th>{t("Document")}</th><th>{t("Type")}</th><th className="r">{t("Sections")}</th><th>{t("Updated")}</th><th>{t("Status")}</th><th /></tr></thead>
            <tbody>
              {data.map((d) => (
                <tr key={d.id} className={d.status !== "active" ? "dim" : ""}>
                  <td><span className="cat">{d.kind === "faq" ? <LuBookMarked /> : <LuFileText />}</span> <b>{t(d.title)}</b><div className="muted small">{d.filename || t("Published answers from the Admin desk")}{d.uploaded_by_name ? ` · ${d.uploaded_by_name}` : ""}</div></td>
                  <td><Pill kind={KIND[d.kind][1]}>{t(KIND[d.kind][0])}</Pill></td>
                  <td className="r">{d.chunks}</td>
                  <td>{ago(d.updated_at)}</td>
                  <td>{admin ? <button className={`switch ${d.status === "active" ? "on" : ""}`} onClick={() => toggle(d)} aria-label={t("Active")}><i /></button> : t(d.status)}</td>
                  <td className="r nowrap"><button className="icon-btn" onClick={() => setView(d.id)} aria-label={t("View")}><LuEye /></button>
                    {admin && !(config.demo_locks && d.kind !== "upload") && <button className="icon-btn" onClick={() => del(d)} aria-label={t("Delete")}><LuTrash2 /></button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <div className="card-b row gap wrap kb-foot"><p className="muted small grow">{t("Supported: .md, .txt, .pdf, .docx — up to 8 MB. Every heading becomes a citable section; tags such as §5 or GA-3 at the start of a heading are kept.")}</p>
          <Btn size="sm" icon={LuScale} onClick={() => setBasisOpen(true)}>{t("Where every rule comes from")}</Btn></div>
      </Card>
      {admin && <RegressionStrip tick={tick} />}
      <Card title={<><LuLayers /> {t("How the AI finds the right section")}</>} sub={t("Only the best sections go to the model — the knowledge base can grow without slowing answers down")}>
        <Engine admin={admin} />
      </Card>
      <Card title={<><LuSearch /> {t("Test retrieval")}</>} sub={t("See exactly which sections the AI would read for a question — and why")}>
        <form className="row gap" onSubmit={test}><input value={q} onChange={(e) => setQ(e.target.value)} className="grow" /><Btn kind="primary" type="submit">{t("Test")}</Btn></form>
        <div className="chips small-chips">{SAMPLES.map((x) => <button key={x} type="button" className="chip" onClick={() => setQ(x)}>{x}</button>)}</div>
        {res && (
          <div className="retr">
            <p className="small">{t("Search words:")} {res.tokens.map((w) => <code key={w}>{w}</code>)}{" "}
              <Pill kind={res.mode === "hybrid" ? "ok" : "info"}>{t(res.mode === "hybrid" ? "keywords + meaning" : "keywords")}</Pill>
              {res.fallback && <Pill kind="warn">{t("no section matched — the AI gets every section and decides")}</Pill>}</p>
            {res.translated.map((x) => <p key={x.term} className="gloss small"><LuLanguages /> “{x.term}” → <b>{x.to}</b> {t("(term map)")}</p>)}
            {res.glossary.map((g) => <p key={g.term} className="gloss small"><LuLanguages /> “{g.matched}” → <b>{g.term}</b> {t("(glossary)")}</p>)}
            {res.chunks.map((c, i) => (
              <details key={c.ref + i} open={i === 0}>
                <summary><span className="ref-tag">{c.ref}</span> {t(c.title)} <span className="muted small">· {t(c.doc)}</span>{" "}
                  {(c.via || []).map((v) => <Pill key={v} kind={VIA[v][1]}>{t(VIA[v][0])}{v === "keywords" && c.score ? ` ${c.score}` : ""}{v === "meaning" && c.similarity != null ? ` ${c.similarity}` : ""}</Pill>)}</summary>
                <pre className="src-text"><Highlight text={c.text} terms={c.matched && c.matched.length ? c.matched : res.tokens} /></pre>
              </details>
            ))}
          </div>
        )}
      </Card>
      {view && <DocModal id={view} admin={admin} onClose={() => setView(null)} onChanged={reload} />}
      {basisOpen && <BasisModal onClose={() => setBasisOpen(false)} />}
    </>
  );
}
