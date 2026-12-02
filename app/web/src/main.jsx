import { createRoot } from "react-dom/client";
import { useCallback, useEffect, useState } from "react";
import {
  LuHouse, LuMessagesSquare, LuReceipt, LuFileText, LuInbox, LuCheckCheck, LuBookOpen, LuShieldCheck, LuChartColumn,
  LuSettings, LuLogOut, LuMenu, LuX, LuSparkles, LuBot, LuLock, LuArrowRight,
} from "react-icons/lu";
import { api, AppCtx, getToken, go, ROLE_LABEL, setToken, Toaster, useApp, useRoute } from "./lib.jsx";
import { Btn, ErrorBox, Seal, Spinner } from "./ui.jsx";
import Home from "./pages/Home.jsx";
import Ask from "./pages/Ask.jsx";
import Receipts from "./pages/Receipts.jsx";
import { ReportList, ReportDetail } from "./pages/Reports.jsx";
import Approvals from "./pages/Approvals.jsx";
import { MyRequests, Desk } from "./pages/Tickets.jsx";
import Knowledge from "./pages/Knowledge.jsx";
import Quality from "./pages/Quality.jsx";
import Insights from "./pages/Insights.jsx";
import Settings from "./pages/Settings.jsx";

const NAV = [
  { group: "Workspace", items: [
    ["home", "Home", LuHouse], ["ask", "Ask AI", LuMessagesSquare], ["receipts", "Receipts", LuReceipt, "inbox"],
    ["reports", "Reports", LuFileText, "decisions"], ["requests", "My requests", LuInbox, "answers"]] },
  { group: "Approve", roles: ["manager", "executive"], items: [["approvals", "Approvals", LuCheckCheck, "approvals"]] },
  { group: "Admin desk", roles: ["admin"], items: [["desk", "Tickets", LuInbox, "tickets"], ["knowledge", "Knowledge base", LuBookOpen],
    ["quality", "Answer quality", LuShieldCheck, "review"]] },
  { group: "Management", roles: ["admin", "executive", "manager"], items: [["insights", "Insights", LuChartColumn], ["settings", "Settings", LuSettings, null, ["admin", "executive"]]] },
];
const HOME_OF = { employee: "/home", manager: "/approvals", admin: "/desk", executive: "/insights" };
const PAGES = { home: Home, ask: Ask, receipts: Receipts, reports: ReportList, approvals: Approvals, requests: MyRequests, desk: Desk,
  knowledge: Knowledge, quality: Quality, insights: Insights, settings: Settings };

function Logo({ light }) {
  return (
    <div className={`logo ${light ? "light" : ""}`}>
      <svg viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="8" fill="#0F9F8F" /><path d="M8 21 L14 11 L18 17 L21 13 L25 21" fill="none" stroke="#fff" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" /></svg>
      <span>InfraFlow <b>AI</b></span>
    </div>
  );
}

function Login({ config, onLogin }) {
  const [email, setEmail] = useState("");
  const [pw, setPw] = useState("");
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(null);
  const submit = async (e, em = email, p = pw) => {
    e && e.preventDefault();
    setBusy(em || "form"); setErr(null);
    try { const r = await api("/api/auth/login", { method: "POST", body: { email: em, password: p } }); onLogin(r); }
    catch (x) { setErr(x.message); setBusy(null); }
  };
  return (
    <div className="login">
      <div className="login-brand">
        <Logo light />
        <h1>One place to ask, check and approve.</h1>
        <p>InfraFlow AI answers policy questions with sources, reads receipts, checks them against the rules and routes approvals — so the Admin team stops answering the same question twenty times a week.</p>
        <div className="scene" aria-hidden="true">
          <div className="sc-receipt">
            <b>HOTEL SAKURA</b><i /><i /><i className="w" /><i />
            <div className="sc-total"><span>TOTAL</span><span>¥79,400</span></div>
            <div className="sc-scan" />
          </div>
          <div className="sc-flow">
            <div className="sc-field f1"><small>Merchant</small>Hotel Sakura Shinjuku, Tokyo</div>
            <div className="sc-field f2"><small>Total</small>₩754,300 for 2 nights</div>
            <div className="sc-check c1"><span className="ok">✓</span>Itemized receipt attached<em>§9.1</em></div>
            <div className="sc-check c2"><span className="warn">!</span>27,150 KRW over the Tokyo cap<em>§5</em></div>
            <div className="sc-ai c3"><span>AI</span>Review: hotel above cap, the rest is within policy</div>
          </div>
          <div className="sc-seal"><Seal kind="approve" name="Choi" date="12.02" /></div>
        </div>
        <p className="foot">{config.company} · fictional demo data · v{config.version}</p>
      </div>
      <div className="login-form">
        <form onSubmit={submit} className="card card-b">
          <h2>Sign in</h2>
          <label className="field"><span className="lbl">Work email</span><input type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" required /></label>
          <label className="field"><span className="lbl">Password</span><input type="password" value={pw} onChange={(e) => setPw(e.target.value)} autoComplete="current-password" required /></label>
          <ErrorBox error={err} />
          <Btn kind="primary" type="submit" loading={busy === "form"}>Sign in</Btn>
        </form>
        {config.demo_mode && config.demo_accounts.length > 0 && (
          <div className="demo-accounts">
            <p className="muted small"><LuSparkles /> Demo — one click to sign in as a role (password <code>{config.demo_password}</code>)</p>
            {config.demo_accounts.map((a) => (
              <button key={a.email} className="demo-acc" disabled={!!busy} onClick={() => submit(null, a.email, config.demo_password)}>
                <span className={`avatar r-${a.role}`}>{a.name.split(" ").map((x) => x[0]).join("").slice(0, 2)}</span>
                <span><b>{a.label}</b><small>{a.name} · {a.title}</small></span>
                {busy === a.email ? <Spinner label="" /> : <LuArrowRight />}
              </button>
            ))}
          </div>
        )}
        <p className="muted small center"><LuLock /> API keys stay on the server. Demo data only — do not enter real personal or financial data.</p>
      </div>
    </div>
  );
}

function Sidebar({ open, onClose }) {
  const { me, page, logout } = useApp();
  const u = me.user;
  return (
    <>
      {open && <div className="scrim" onClick={onClose} />}
      <aside className={`side ${open ? "open" : ""}`}>
        <div className="side-top"><Logo light /><button className="icon-btn only-m" onClick={onClose} aria-label="Close menu"><LuX /></button></div>
        <nav>
          {NAV.filter((g) => !g.roles || g.roles.includes(u.role)).map((g) => (
            <div key={g.group} className="nav-g">
              <div className="nav-h">{g.group}</div>
              {g.items.filter((it) => !it[4] || it[4].includes(u.role)).map(([k, label, I, badge]) => (
                <a key={k} href={`#/${k}`} className={page === k ? "on" : ""} onClick={onClose}>
                  <I /><span>{label}</span>{badge && me.badges[badge] ? <span className="badge">{me.badges[badge]}</span> : null}
                </a>
              ))}
            </div>
          ))}
        </nav>
        <div className="side-foot">
          <div className={`ai-pill ${me.ai.active === "offline" ? "off" : "on"}`} title={me.ai.label}><LuBot /> <span>{me.ai.active === "offline" ? "AI offline · rules only" : me.ai.label}</span></div>
          <div className="me">
            <span className={`avatar r-${u.role}`}>{u.name.split(" ").map((x) => x[0]).join("").slice(0, 2)}</span>
            <span className="me-t"><b>{u.name}</b><small>{ROLE_LABEL[u.role]} · {u.department}</small></span>
            <button className="icon-btn" onClick={logout} title="Sign out" aria-label="Sign out"><LuLogOut /></button>
          </div>
        </div>
      </aside>
    </>
  );
}

function App() {
  const [config, setConfig] = useState(null);
  const [me, setMe] = useState(null);
  const [err, setErr] = useState(null);
  const [menu, setMenu] = useState(false);
  const route = useRoute();

  const refresh = useCallback(async () => {
    if (!getToken()) { setMe(false); return; }
    try { setMe(await api("/api/me")); } catch (e) { if (e.status === 401) setMe(false); else setErr(e.message); }
  }, []);
  useEffect(() => {
    api("/api/config").then(setConfig).catch((e) => setErr(e.message));
    refresh();
    const out = () => setMe(false);
    window.addEventListener("infraflow:logout", out);
    return () => window.removeEventListener("infraflow:logout", out);
  }, [refresh]);
  useEffect(() => { if (me) refresh(); }, [route.path]); // eslint-disable-line react-hooks/exhaustive-deps

  if (err && !config) return <div className="boot"><ErrorBox error={err} /></div>;
  if (!config || me === null) return <div className="boot"><Spinner label="Starting InfraFlow AI…" /></div>;
  if (!me) return <><Login config={config} onLogin={(r) => { setToken(r.token); go(HOME_OF[r.user.role] || "/home"); refresh(); }} /><Toaster /></>;

  const logout = () => { setToken(null); setMe(false); go("/home"); };
  const Page = PAGES[route.page] || Home;
  const ctx = { me, config, refresh, logout, page: route.page, route };
  return (
    <AppCtx.Provider value={ctx}>
      <div className="shell">
        <Sidebar open={menu} onClose={() => setMenu(false)} />
        <main>
          <div className="topbar only-m">
            <button className="icon-btn" onClick={() => setMenu(true)} aria-label="Open menu"><LuMenu /></button>
            <Logo />
            <span />
          </div>
          {config.demo_mode && <div className="demo-bar">Demo environment · fictional company and data · <b>{me.user.name}</b> ({ROLE_LABEL[me.user.role]})</div>}
          <div className="page">
            {route.page === "reports" && route.id ? <ReportDetail id={route.id} /> : <Page key={route.page} />}
          </div>
        </main>
      </div>
      <Toaster />
    </AppCtx.Provider>
  );
}

createRoot(document.getElementById("root")).render(<App />);
