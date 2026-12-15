import { t, tj } from "./i18n.js";
import { createRoot } from "react-dom/client";
import { disablePush, startPwa } from "./pwa.js";
import { Component, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { installFx } from "./fx.js";
import { LuHouse, LuMessagesSquare, LuReceipt, LuFileText, LuInbox, LuCheckCheck, LuBookOpen, LuShieldCheck, LuChartColumn, LuLogOut, LuKeyRound, LuBanknote, LuBell, LuMenu, LuX, LuSparkles, LuBot, LuLock, LuArrowRight, LuSmartphone, LuUsers, LuScale, LuCalculator, LuHistory, LuCreditCard, LuPlug, LuServerCog, LuPiggyBank } from "react-icons/lu";
import { api, AppCtx, duty, go, ROLE_LABEL, Toaster, useApp, useNarrow, useRoute } from "./lib.jsx";
import { applyLang, getLang, initialLang, LANGS } from "./i18n.js";
import { Btn, ErrorBox, Modal, Seal, Spinner } from "./ui.jsx";
import Home from "./pages/Home.jsx";
import Ask from "./pages/Ask.jsx";
import Receipts from "./pages/receipts/index.js";
import { ReportList, ReportDetail, ReportPrint } from "./pages/reports/index.js";
import Approvals from "./pages/Approvals.jsx";
import { MyRequests, Desk } from "./pages/Tickets.jsx";
import Knowledge from "./pages/Knowledge.jsx";
import Quality from "./pages/Quality.jsx";
import Insights from "./pages/Insights.jsx";
import { AccountingPage, AiPage, AuditPage, IntegrationsPage, PeoplePage, PlanPage, PolicyPage, SystemPage } from "./pages/Settings.jsx";
import Payments from "./pages/Payments.jsx";
import Budgets from "./pages/Budgets.jsx";
import { AccountModal, MfaSetup } from "./pages/settings/Account.jsx";
import { NotificationsModal, PrivacyModal } from "./pages/settings/Privacy.jsx";
import Pet from "./pet/Pet.jsx";
import Signup from "./pages/Signup.jsx";
import BillingCard from "./pages/settings/BillingCard.jsx";
import { PlanCard } from "./pages/settings/SystemCards.jsx";

const NAV = [
  { group: "Workspace", items: [
    ["home", "Home", LuHouse], ["ask", "Ask AI", LuMessagesSquare], ["receipts", "Receipts", LuReceipt, "inbox"],
    ["reports", "Reports", LuFileText, "decisions"], ["requests", "My requests", LuInbox, "answers"]] },
  { group: "Approve", roles: ["manager", "executive", "admin", "finance"], items: [["approvals", "Approvals", LuCheckCheck, "approvals"]] },
  { group: "Admin desk", roles: ["admin"], items: [["desk", "Tickets", LuInbox, "tickets"], ["knowledge", "Knowledge base", LuBookOpen],
    ["quality", "Answer quality", LuShieldCheck, "review"]] },
  { group: "Organisation", items: [
    ["people", "People & organisation", LuUsers, null, ["admin", "executive", "auditor", "it"]],
    ["policy", "Policy limits", LuScale, null, ["admin", "executive", "auditor", "finance"]]] },
  { group: "Finance", items: [
    ["payments", "Payments", LuBanknote, "payments", "finance_view"],
    ["budgets", "Budgets", LuPiggyBank, null, ["admin", "executive", "auditor", "finance", "manager"]],
    ["accounting", "Accounting setup", LuCalculator, null, ["admin", "executive", "auditor", "finance"]]] },
  { group: "Management", items: [
    ["insights", "Insights", LuChartColumn, null, ["admin", "executive", "manager", "finance", "auditor"]],
    ["audit", "Audit trail", LuHistory, null, ["admin", "executive", "auditor", "it"]],
    ["plan", "Plan & billing", LuCreditCard, null, "settings"]] },
  { group: "System", items: [
    ["ai", "AI engine", LuBot, null, ["admin", "executive", "auditor", "it"]],
    ["integrations", "Sign-in & chat apps", LuPlug, null, "it"],
    ["system", "Security & operations", LuServerCog, null, ["admin", "executive", "auditor", "it"]]] },
];
const HOME_OF = { employee: "/home", manager: "/approvals", admin: "/desk", executive: "/insights", finance: "/payments", auditor: "/insights", it: "/system" };
/* Links from before the split (#/settings?tab=…, e-mails, payment pages) open the page that now holds that part. */
const LEGACY_SETTINGS = { people: "/people", finance: "/accounting", ai: "/ai", connect: "/integrations", system: "/system", plan: "/plan" };
function legacySettings(role) {
  const h = window.location.hash;
  const billing = h.match(/[?&]billing=(\w+)/);
  if (billing) return `/plan?billing=${billing[1]}`;
  const tab = h.match(/[?&]tab=([a-z]+)/);
  return (tab && LEGACY_SETTINGS[tab[1]]) || { finance: "/accounting", it: "/system" }[role] || "/system";
}
/* Who sees Payments and Settings follows the server (config.duties: separation of duties, the IT administrator). */
const roleOk = (allowed, role, duties) => !allowed || (typeof allowed === "string" ? duty(allowed, role, duties) : allowed.includes(role));
/* Pages a role may open: the same list the sidebar shows. A typed URL for any other page goes to the role's start page. */
const pagesFor = (role, duties) => new Set(["home", ...NAV.filter((g) => !g.roles || g.roles.includes(role))
  .flatMap((g) => g.items.filter((it) => roleOk(it[4], role, duties)).map((it) => it[0]))]);
function Redirect({ to }) { useEffect(() => { go(to); }, [to]); return null; }

/* A page that fails to render shows a message in its own area; the menu and the rest of the app keep working. */
class PageBoundary extends Component {
  constructor(props) { super(props); this.state = { err: null }; }
  static getDerivedStateFromError(err) { return { err }; }
  componentDidCatch(err) { console.error(err); }
  render() {
    if (!this.state.err) return this.props.children;
    return <ErrorBox error={t("This page could not be shown. Check your connection and try again.")} retry={() => this.setState({ err: null })} />;
  }
}
const PAGES = { home: Home, ask: Ask, receipts: Receipts, reports: ReportList, approvals: Approvals, requests: MyRequests, desk: Desk,
  knowledge: Knowledge, quality: Quality, insights: Insights, payments: Payments, people: PeoplePage, policy: PolicyPage,
  accounting: AccountingPage, budgets: Budgets, audit: AuditPage, plan: PlanPage, ai: AiPage, integrations: IntegrationsPage, system: SystemPage };

export function Mark({ size = 30 }) {
  return (
    <svg className="mark" width={size} height={size} viewBox="0 0 40 40" aria-hidden="true">
      <defs>
        <linearGradient id="mk-g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#5B4BFF" /><stop offset="1" stopColor="#16C6B8" /></linearGradient>
        <linearGradient id="mk-h" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#fff" stopOpacity=".35" /><stop offset=".5" stopColor="#fff" stopOpacity="0" /></linearGradient>
      </defs>
      <rect width="40" height="40" rx="12" fill="url(#mk-g)" />
      <rect width="40" height="40" rx="12" fill="url(#mk-h)" />
      <path d="M13 30V14.5a4.5 4.5 0 0 1 4.5-4.5H27" fill="none" stroke="#fff" strokeWidth="4" strokeLinecap="round" />
      <path d="M13 20.5h9" fill="none" stroke="#fff" strokeWidth="4" strokeLinecap="round" opacity=".78" />
      <circle className="mark-dot" cx="28.5" cy="20.5" r="2.7" fill="#fff" />
    </svg>
  );
}

export function LangSwitch({ lang, onChange }) {
  return (
    <div className="lang" role="group" aria-label="Language">
      {LANGS.map(([k, short, name]) => (
        <button key={k} className={lang === k ? "on" : ""} onClick={() => onChange(k)} title={name} aria-pressed={lang === k}>{short}</button>
      ))}
    </div>
  );
}

function Logo({ light }) {
  return <div className={`logo ${light ? "light" : ""}`}><Mark /><span>InfraFlow</span><i className="ai-tag">AI</i></div>;
}

const SSO_ERROR = { no_account: "There is no InfraFlow account for this address yet. Ask the Admin desk to add you.",
  domain: "This sign-in is only for the company's own e-mail addresses.", inactive: "This account is deactivated. Ask the Admin desk.",
  expired: "The sign-in took too long. Try again.", denied: "The sign-in was cancelled.", plan: "The plan's limit of people is reached. Ask the Admin desk.",
  other: "Single sign-on did not work. Try again, or ask the Admin desk." };

function Login({ config, onLogin, lang, onLang }) {
  const [privacy, setPrivacy] = useState(false);
  const [email, setEmail] = useState("");
  const [pw, setPw] = useState("");
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(null);
  const [mfa, setMfa] = useState(null);                  // { ticket } after a right password, when two-step sign-in is on
  const [code, setCode] = useState("");
  const ssoErr = new URLSearchParams(window.location.search).get("sso_error");   // the identity provider sent the browser back with a problem
  const submit = async (e, em = email, p = pw) => {
    e && e.preventDefault();
    setBusy(em || "form"); setErr(null);
    try {
      if (config.demo_sandbox) await api("/api/demo/start", { method: "POST" }).catch(() => null);   // this browser's own copy of the demo
      const r = await api("/api/auth/login", { method: "POST", body: { email: em, password: p } });
      if (r.mfa_required) { setMfa({ ticket: r.mfa_ticket }); setCode(""); setBusy(null); return; }
      onLogin(r);
    } catch (x) { setErr(x.message); setBusy(null); }
  };
  const submitCode = async (e) => {
    e.preventDefault();
    setBusy("code"); setErr(null);
    try { onLogin(await api("/api/auth/mfa", { method: "POST", body: { ticket: mfa.ticket, code } })); }
    catch (x) { setErr(x.message); setBusy(null); if (x.status === 401 && /took too long/.test(x.data?.error || "")) setMfa(null); }
  };
  return (
    <div className="login">
      <div className="login-brand">
        <Logo light />
        <h1>{t("One place to ask, check and approve.")}</h1>
        <p>{t("InfraFlow AI answers policy questions with sources, reads receipts, checks them against the rules and routes approvals — so the Admin team stops answering the same question twenty times a week.")}</p>
        <div className="scene" aria-hidden="true">
          <div className="sc-receipt">
            <b>{t("HOTEL SAKURA")}</b><i /><i /><i className="w" /><i />
            <div className="sc-total"><span>{t("TOTAL")}</span><span>¥79,400</span></div>
            <div className="sc-scan" />
          </div>
          <div className="sc-flow">
            <div className="sc-field f1"><small>{t("Merchant")}</small>{t("Hotel Sakura Shinjuku, Tokyo")}</div>
            <div className="sc-field f2"><small>{t("Total")}</small>{t("₩754,300 for 2 nights")}</div>
            <div className="sc-check c1"><span className="ok">✓</span>{t("Itemized receipt attached")}<em>§9.1</em></div>
            <div className="sc-check c2"><span className="warn">!</span>{t("27,150 KRW over the Tokyo cap")}<em>§5</em></div>
            <div className="sc-ai c3"><span>{t("AI")}</span>{t("Review: hotel above cap, the rest is within policy")}</div>
          </div>
          <div className="sc-seal"><Seal kind="approve" name="Choi" date="12.02" /></div>
        </div>
        <p className="foot">{config.company} · {t("fictional demo data")} · v{config.version}</p>
      </div>
      <div className="login-form">
        <div className="login-lang"><LangSwitch lang={lang} onChange={onLang} /></div>
        {mfa ? (
          <form onSubmit={submitCode} className="card card-b">
            <h2><LuSmartphone /> {t("Two-step sign-in")}</h2>
            <p className="small muted">{t("Enter the 6-digit code from your authenticator app. Lost your phone? Type one of your recovery codes instead.")}</p>
            <label className="field"><span className="lbl">{t("Code")}</span><input value={code} onChange={(e) => setCode(e.target.value)} autoComplete="one-time-code"
              inputMode="text" maxLength={14} placeholder="123456" autoFocus required /></label>
            <ErrorBox error={err} />
            <Btn kind="primary" type="submit" loading={busy === "code"}>{t("Verify")}</Btn>
            <button type="button" className="link small" onClick={() => { setMfa(null); setErr(null); setPw(""); }}>{t("Back")}</button>
          </form>
        ) : (
        <form onSubmit={submit} className="card card-b">
          <h2>{t("Sign in")}</h2>
          {config.sso?.enabled && <>
            <a className="btn primary sso-btn" href="/api/auth/sso/start"><LuKeyRound /> {t("Sign in with {name}", { name: t(config.sso.label) })}</a>
            {ssoErr && <p className="bad-c small">{t(SSO_ERROR[ssoErr] || SSO_ERROR.other)}</p>}
            <div className="or"><span>{t(config.sso.sso_only ? "Admins only:" : "or")}</span></div></>}
          <label className="field"><span className="lbl">{t("Work email")}</span><input type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" required /></label>
          <label className="field"><span className="lbl">{t("Password")}</span><input type="password" value={pw} onChange={(e) => setPw(e.target.value)} autoComplete="current-password" required /></label>
          <ErrorBox error={err} />
          <Btn kind="primary" type="submit" loading={busy === "form"}>{t("Sign in")}</Btn>
        </form>)}
        {!mfa && config.demo_mode && config.demo_accounts.length > 0 && (
          <div className="demo-accounts">
            <p className="muted small"><LuSparkles /> {tj("Demo — one click to sign in as a role (password {pw})", { pw: <code key="pw">{config.demo_password}</code> })}</p>
            {config.demo_accounts.map((a) => (
              <button key={a.email} className="demo-acc" disabled={!!busy} onClick={() => submit(null, a.email, config.demo_password)}>
                <span className={`avatar r-${a.role}`}>{a.name.split(" ").map((x) => x[0]).join("").slice(0, 2)}</span>
                <span><b>{t(a.label)}</b><small>{a.name} · {t(a.title)}</small></span>
                {busy === a.email ? <Spinner label="" /> : <LuArrowRight />}
              </button>
            ))}
          </div>
        )}
        <p className="muted small center"><LuLock /> {t("API keys stay on the server. Demo data only — do not enter real personal or financial data.")}
          {" "}<button type="button" className="link" onClick={() => setPrivacy(true)}>{t("Personal information notice")}</button></p>
        {privacy && <PrivacyModal onClose={() => setPrivacy(false)} />}
      </div>
    </div>
  );
}

function Sidebar({ open, onClose }) {
  const { me, page, logout, lang, changeLang, config } = useApp();
  const u = me.user;
  const nav = useRef(null);
  const [ind, setInd] = useState(null);
  const [account, setAccount] = useState(false);
  const [notes, setNotes] = useState(false);
  const { refresh } = useApp();
  useLayoutEffect(() => {
    const a = nav.current && nav.current.querySelector("a.on");
    setInd(a ? { y: a.offsetTop, h: a.offsetHeight } : null);
  }, [page, me.user.role]);
  return (
    <>
      {open && <div className="scrim" onClick={onClose} />}
      <aside className={`side ${open ? "open" : ""}`}>
        <div className="side-top"><Logo />
          <span className="row">
            <button className="icon-btn bell" onClick={() => setNotes(true)} title={t("Notifications")} aria-label={t("Notifications")}><LuBell />{me.badges.notifications ? <i>{me.badges.notifications}</i> : null}</button>
            <button className="icon-btn only-m" onClick={onClose} aria-label={t("Close menu")}><LuX /></button>
          </span></div>
        <nav ref={nav}>
          {ind && <span className="nav-ind" style={{ transform: `translateY(${ind.y}px)`, height: ind.h }} aria-hidden="true" />}
          {NAV.filter((g) => (!g.roles || g.roles.includes(u.role)) && g.items.some((it) => roleOk(it[4], u.role, config.duties))).map((g) => (
            <div key={g.group} className="nav-g">
              <div className="nav-h">{t(g.group)}</div>
              {g.items.filter((it) => roleOk(it[4], u.role, config.duties)).map(([k, label, I, badge]) => (
                <a key={k} href={`#/${k}`} className={page === k ? "on" : ""} onClick={onClose}>
                  <I /><span>{t(label)}</span>{badge && me.badges[badge] ? <span className="badge">{me.badges[badge]}</span> : null}
                </a>
              ))}
            </div>
          ))}
        </nav>
        <div className="side-foot">
          <LangSwitch lang={lang} onChange={changeLang} />
          <div className={`ai-pill ${me.ai.active === "offline" ? "off" : "on"}`} title={me.ai.label}><LuBot /> <span>{me.ai.active === "offline" ? t("AI offline · rules only") : me.ai.label}</span></div>
          <div className="me">
            <span className={`avatar r-${u.role}`}>{u.name.split(" ").map((x) => x[0]).join("").slice(0, 2)}</span>
            <span className="me-t"><b>{u.name}</b><small>{t(ROLE_LABEL[u.role])} · {t(u.department)}</small></span>
            <button className="icon-btn" onClick={() => setAccount(true)} title={t("My account")} aria-label={t("My account")}><LuKeyRound /></button>
            <button className="icon-btn" onClick={logout} title={t("Sign out")} aria-label={t("Sign out")}><LuLogOut /></button>
          </div>
        </div>
      </aside>
      {account && <AccountModal onClose={() => setAccount(false)} />}
      {notes && <NotificationsModal onClose={() => setNotes(false)} onRead={refresh} />}
    </>
  );
}

/* A company whose subscription has ended (several companies on one server): admins can pay and take the data out,
   everyone else sees who to ask. Nothing has been deleted. */
function Paused({ admin, name, onLogout }) {
  return (
    <div className="paused">
      <div className="row between"><Logo /><Btn kind="ghost" icon={LuLogOut} onClick={onLogout}>{t("Sign out")}</Btn></div>
      <h1>{t("{name}'s InfraFlow AI is paused", { name })}</h1>
      <p>{admin ? t("The subscription has ended or a payment is overdue. Choose a plan and pay below; everything is back at once. The data is kept and backups can be downloaded under Security & operations.")
        : t("The subscription has ended or a payment is overdue. Your administrator can renew it; nothing has been deleted.")}</p>
      {admin && <><BillingCard /><PlanCard /></>}
    </div>);
}

function App() {
  const [config, setConfig] = useState(null);
  const [me, setMe] = useState(null);
  const [err, setErr] = useState(null);
  const [menu, setMenu] = useState(false);
  const narrow = useNarrow();
  useEffect(() => { if (!narrow) setMenu(false); }, [narrow]);            // widened to desktop: the drawer and its scrim go away
  useEffect(() => {
    if (!menu) return undefined;
    const esc = (e) => { if (e.key === "Escape") setMenu(false); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [menu]);
  const [lang, setLang] = useState(() => { const l = initialLang(); applyLang(l); return l; });
  const route = useRoute();
  const changeLang = (l) => { applyLang(l); setLang(l); api("/api/config").then(setConfig).catch(() => {}); };

  const refresh = useCallback(async () => {       // the session is an HttpOnly cookie: /api/me says whether there is one
    try { setMe(await api("/api/me")); } catch (e) { if (e.status === 401) setMe(false); else setErr(e.message); }
  }, []);
  useEffect(() => {
    api("/api/config").then(setConfig).catch((e) => setErr(e.message));
    refresh();
    const out = () => setMe(false);
    window.addEventListener("infraflow:logout", out);
    window.addEventListener("infraflow:mfa-setup", refresh);
    const paused = () => api("/api/config").then(setConfig).catch(() => {});
    window.addEventListener("infraflow:paused", paused);
    return () => { window.removeEventListener("infraflow:logout", out); window.removeEventListener("infraflow:mfa-setup", refresh);
      window.removeEventListener("infraflow:paused", paused); };
  }, [refresh]);
  useEffect(() => { if (me) refresh(); }, [route.path]); // eslint-disable-line react-hooks/exhaustive-deps

  if (err && !config) return <div className="boot"><ErrorBox error={err} /></div>;
  if (config?.site === "signup") return <><Signup config={config} lang={lang} logo={<Logo light />} switcher={<LangSwitch lang={lang} onChange={changeLang} />} /><Toaster /></>;
  if (!config || me === null) return <div className="boot"><Spinner label={t("Starting InfraFlow AI…")} /></div>;
  if (!me) return <><Login config={config} lang={lang} onLang={changeLang} onLogin={(r) => { go(HOME_OF[r.user.role] || "/home"); refresh(); api("/api/config").then(setConfig).catch(() => {}); }} /><Pet key="out" page="login" character={config.assistant} /><Toaster /></>;

  /* signing out also stops this device's notifications, so the next person on a shared computer does not get them */
  const logout = () => { disablePush().catch(() => {}).finally(() => api("/api/auth/logout", { method: "POST", body: {} }).catch(() => {}).finally(() => { setMe(false); go("/home"); })); };
  const Page = PAGES[route.page] || Home;
  if (route.page === "settings") return <Redirect to={legacySettings(me.user.role)} />;
  const allowed = pagesFor(me.user.role, config.duties).has(route.page);
  const privacyGate = me.user.privacy_required && <PrivacyModal ack onAck={refresh} />;
  // REQUIRE_2FA: this role signs in with a code from an authenticator app — set it up before anything else
  const blocked = me.user.mfa_setup_required;          // nothing else opens until it is set up (the server refuses it too)
  const mfaGate = !me.user.privacy_required && blocked && (
    <Modal title={t("Set up two-step sign-in")} onClose={() => {}} footer={<Btn icon={LuLogOut} onClick={logout}>{t("Sign out")}</Btn>}>
      <p>{t("Your role handles approvals, payments or settings, so signing in needs a code from your phone as well as your password.")}</p>
      <MfaSetup onDone={refresh} />
    </Modal>);
  const ctx = { me, config, refresh, logout, page: route.page, route, lang, changeLang };
  const tenant = config.tenant;
  if (tenant?.blocked) return <AppCtx.Provider value={ctx}><Paused admin={duty("billing", me.user.role, config.duties)} name={config.company} onLogout={logout} /><Toaster /></AppCtx.Provider>;
  return (
    <AppCtx.Provider value={ctx}>
      <div className="shell">
        <Sidebar open={menu} onClose={() => setMenu(false)} />
        <main>
          <div className="topbar only-m">
            <button className="icon-btn" onClick={() => setMenu(true)} aria-label={t("Open menu")}><LuMenu /></button>
            <Logo />
            <span />
          </div>
          {tenant?.state === "past_due" && <div className="bill-banner" role="status">{duty("billing", me.user.role, config.duties)
            ? <>{t("The last payment for {name} did not go through.", { name: config.company })} <a href="#/plan">{t("Plan & billing")}</a></>
            : t("The subscription needs attention. Your administrator has been told; work continues as usual.")}</div>}
          {config.demo_mode && <div className="demo-bar">{t("Demo environment · fictional company and data ·")}{config.demo_copy && <> {t("your own copy, others do not see your changes ·")}</>} <b>{me.user.name}</b> ({t(ROLE_LABEL[me.user.role])})</div>}
          <div className="page">
            <div className="page-in" key={route.path}>{blocked ? null : !allowed ? <Redirect to={HOME_OF[me.user.role] || "/home"} /> : (
              <PageBoundary>{route.page === "reports" && route.id ? (route.sub === "print" ? <ReportPrint id={route.id} /> : <ReportDetail id={route.id} />) : <Page />}</PageBoundary>)}</div>
          </div>
        </main>
      </div>
      {privacyGate}
      {mfaGate}
      {!blocked && !(route.page === "reports" && route.sub === "print") && <Pet key={me.user.id} user={me.user} page={route.page} aiOn={me.ai.active !== "offline"} character={config.assistant} />}
      <Toaster />
    </AppCtx.Provider>
  );
}

installFx();
startPwa();
createRoot(document.getElementById("root")).render(<App />);
