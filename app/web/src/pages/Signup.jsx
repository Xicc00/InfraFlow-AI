import { useEffect, useRef, useState } from "react";
import { LuArrowRight, LuBuilding2, LuCircleCheck, LuLock } from "react-icons/lu";
import { t } from "../i18n.js";
import { api } from "../lib.jsx";
import { Btn, ErrorBox } from "../ui.jsx";

const REASON = {
  invalid: "Use 3 to 30 lowercase letters, digits or hyphens, starting with a letter.",
  reserved: "This address is reserved. Choose another one.",
  taken: "This address is already taken.",
};

/* The main domain when several companies run on one installation: a company starts its own pilot here and gets
   its own address (acme.<domain>), database and first administrator account. */
export default function Signup({ config, switcher, logo, lang }) {
  const [f, setF] = useState({ company: "", slug: "", name: "", email: "", password: "", code: "" });
  const [check, setCheck] = useState(null);           // { ok, reason } for the address typed
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(null);
  const touched = useRef(false);
  const set = (k) => (e) => {
    const v = e.target.value;
    setF((x) => {
      const n = { ...x, [k]: v };
      if (k === "company" && !touched.current) n.slug = v.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 30);
      return n;
    });
    if (k === "slug") touched.current = true;
  };
  useEffect(() => {
    if (!f.slug) { setCheck(null); return undefined; }
    const id = setTimeout(() => api(`/api/signup/check?slug=${encodeURIComponent(f.slug)}`).then(setCheck).catch(() => setCheck(null)), 350);
    return () => clearTimeout(id);
  }, [f.slug]);
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    try { setDone(await api("/api/signup", { method: "POST", body: { ...f, lang } })); }
    catch (x) { setErr(x.message); }
    setBusy(false);
  };
  const open = config.signup?.open;
  return (
    <div className="login">
      <div className="login-brand">
        {logo}
        <h1>{t("Start a free pilot for your company.")}</h1>
        <p>{t("Your company gets its own address, its own database and an administrator account. The pilot runs {n} days with up to 4 departments; afterwards choose a plan in Settings → Plan & usage.", { n: config.signup?.trial_days || 21 })}</p>
        <ul className="signup-points">
          <li><LuCircleCheck /> {t("Policy answers with sources, receipt checks and approvals from day one")}</li>
          <li><LuCircleCheck /> {t("Your data is kept apart from every other company's")}</li>
          <li><LuCircleCheck /> {t("Pay by card (Toss Payments or Stripe) when the pilot ends, or ask for an invoice")}</li>
        </ul>
        <p className="foot">InfraFlow AI · v{config.version}</p>
      </div>
      <div className="login-form">
        <div className="login-lang">{switcher}</div>
        {done ? (
          <div className="card card-b">
            <h2><LuCircleCheck className="ok-c" /> {t("Your pilot is ready")}</h2>
            <p>{t("Sign in at your company's address with the email and password you just chose. The pilot runs until {date}.", { date: done.trial_ends })}</p>
            <p className="signup-url"><b>{done.url}</b></p>
            <a className="btn primary" href={done.url}>{t("Open {name}", { name: f.company })} <LuArrowRight /></a>
          </div>
        ) : !open ? (
          <div className="card card-b"><h2>{t("Sign-up is closed")}</h2><p>{t("Sign-up is closed. Contact us for an account.")}</p></div>
        ) : (
          <form onSubmit={submit} className="card card-b">
            <h2><LuBuilding2 /> {t("Create your company")}</h2>
            <label className="field"><span className="lbl">{t("Company name")}</span>
              <input value={f.company} onChange={set("company")} maxLength={120} autoComplete="organization" required /></label>
            <label className="field"><span className="lbl">{t("Address")}</span>
              <span className="addr-input"><input value={f.slug} onChange={set("slug")} maxLength={30} pattern="[a-z][a-z0-9-]{1,28}[a-z0-9]"
                aria-describedby="slug-hint" autoCapitalize="off" spellCheck={false} required /><span className="addr-suffix">.{config.base_domain}</span></span>
              <span id="slug-hint" className={`hint small ${check && !check.ok ? "bad-c" : check?.ok ? "ok-c" : "muted"}`}>
                {check && !check.ok ? t(REASON[check.reason] || REASON.invalid) : check?.ok ? t("Available") : t("Lowercase letters, digits and hyphens")}</span></label>
            <label className="field"><span className="lbl">{t("Your name")}</span>
              <input value={f.name} onChange={set("name")} maxLength={120} autoComplete="name" required /></label>
            <label className="field"><span className="lbl">{t("Work email")}</span>
              <input type="email" value={f.email} onChange={set("email")} autoComplete="email" required /></label>
            <label className="field"><span className="lbl">{t("Password")}</span>
              <input type="password" value={f.password} onChange={set("password")} minLength={10} autoComplete="new-password" required />
              <span className="hint small muted">{t("At least 10 characters. You sign in with it as the first administrator.")}</span></label>
            {config.signup?.code && <label className="field"><span className="lbl">{t("Invitation code")}</span>
              <input value={f.code} onChange={set("code")} autoComplete="off" required /></label>}
            <ErrorBox error={err} />
            <Btn kind="primary" type="submit" loading={busy} disabled={check && !check.ok}>{t("Start the pilot")}</Btn>
          </form>
        )}
        <p className="muted small center"><LuLock /> {t("Card details are only ever entered on the payment provider's own page.")}</p>
      </div>
    </div>
  );
}
