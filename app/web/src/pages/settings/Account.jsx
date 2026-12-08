import { t } from "../../i18n.js";
import { useState } from "react";
import { LuLogOut, LuDownload, LuShield, LuPlaneTakeoff, LuSmartphone, LuCopy, LuKeyRound } from "react-icons/lu";
import { api, downloadFile, fdate, go, toast, useApi, useApp } from "../../lib.jsx";
import { Btn, ErrorBox, Field, Modal, Pill, Spinner } from "../../ui.jsx";
import { PrivacyModal } from "./Privacy.jsx";

/* My account: change password (other devices are signed out) and sign out everywhere. Open to every role. */
export function AccountModal({ onClose }) {
  const { me, refresh } = useApp();
  const demo = me.user.demo_account;
  const [f, setF] = useState({ current: "", next: "", again: "" });
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const [privacy, setPrivacy] = useState(false);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const save = async () => {
    setErr(null);
    if (f.next !== f.again) { setErr(t("The two new passwords are not the same.")); return; }
    setBusy(true);
    try {
      await api("/api/auth/password", { method: "POST", body: { current: f.current, new: f.next } });   // the server renews the session cookie
      refresh(); toast(t("Password changed — other devices were signed out")); onClose();
    } catch (e) { setErr(e.message); }
    setBusy(false);
  };
  const everywhere = async () => {
    try { await api("/api/auth/logout", { method: "POST", body: { everywhere: true } }); go("/home"); window.location.reload(); }
    catch (e) { toast(e.message, "bad"); }
  };
  return (
    <Modal title={t("My account")} onClose={onClose}
      footer={<>{!demo && <Btn icon={LuLogOut} onClick={everywhere}>{t("Sign out on all devices")}</Btn>}<span className="grow" /><Btn onClick={onClose}>{t("Close")}</Btn>
        {!demo && <Btn kind="primary" loading={busy} onClick={save} disabled={!f.current || !f.next}>{t("Change password")}</Btn>}</>}>
      <p><b>{me.user.name}</b> · {me.user.email}</p>
      {demo ? <p className="muted">{t("Demo accounts are shared by every visitor and keep the demo password. In a real pilot everyone sets their own password here.")}</p> : (
        <div className="fields">
          <Field label={t("Current password")}><input type="password" value={f.current} onChange={set("current")} autoComplete="current-password" /></Field>
          <Field label={t("New password")} hint={t("at least 10 characters")}><input type="password" value={f.next} onChange={set("next")} autoComplete="new-password" /></Field>
          <Field label={t("New password again")}><input type="password" value={f.again} onChange={set("again")} autoComplete="new-password" /></Field>
        </div>)}
      <ErrorBox error={err} />
      <TwoStep />
      {me.user.role !== "employee" && <Away />}
      <div className="row gap wrap mt">
        <Btn size="sm" icon={LuDownload} onClick={() => downloadFile("/api/me/data", "infraflow-my-data.json").catch((e) => toast(e.message, "bad"))}>{t("Download my data")}</Btn>
        <Btn size="sm" icon={LuShield} onClick={() => setPrivacy(true)}>{t("Personal information notice")}</Btn>
      </div>
      {privacy && <PrivacyModal onClose={() => setPrivacy(false)} />}
    </Modal>
  );
}

/* §3.3 대결: while away, approvals go to a delegate at the same job level or higher. */
function Away() {
  const { me, refresh } = useApp();
  const { data: people } = useApi("/api/me/delegates");
  const [d, setD] = useState(me.user.delegate ? String(me.user.delegate.id) : "");
  const [until, setUntil] = useState(me.user.away_until || "");
  const [busy, setBusy] = useState(false);
  const save = async (clear) => {
    setBusy(true);
    try {
      const r = await api("/api/me/away", { method: "POST", body: clear ? {} : { delegate_id: Number(d), until } });
      toast(clear ? t("Welcome back — {n} waiting approval(s) returned to you", { n: r.moved }) : t("Delegate set — {n} waiting approval(s) moved", { n: r.moved }));
      if (clear) { setD(""); setUntil(""); }
      refresh();
    } catch (e) { toast(e.message, "bad"); }
    setBusy(false);
  };
  const away = me.user.delegate && me.user.away_until;
  return (
    <div className="away">
      <h4><LuPlaneTakeoff /> {t("Away & delegate (대결, §3.3)")}</h4>
      {away ? <p className="small">{t("Away until {date} — {name} approves on your behalf.", { date: fdate(me.user.away_until, true), name: me.user.delegate.name })}</p>
        : <p className="small muted">{t("While you are away, your approvals go to a colleague at the same job level or higher.")}</p>}
      <div className="row gap wrap">
        <Field label={t("Delegate")}><select value={d} onChange={(e) => setD(e.target.value)}>
          <option value="">{t("— choose —")}</option>{(people || []).map((p) => <option key={p.id} value={p.id}>{p.name} · {t(p.department)}</option>)}</select></Field>
        <Field label={t("Back on")}><input type="date" value={until} onChange={(e) => setUntil(e.target.value)} /></Field>
      </div>
      <div className="row gap">
        <Btn size="sm" kind="primary" loading={busy} disabled={!d || !until} onClick={() => save(false)}>{t("Save")}</Btn>
        {away && <Btn size="sm" onClick={() => save(true)}>{t("I'm back")}</Btn>}
      </div>
    </div>
  );
}

/* Two-step sign-in: after the password, a 6-digit code from an authenticator app (Google Authenticator, Microsoft
   Authenticator, 1Password …). Set up with a QR code; ten single-use recovery codes for a lost phone. */
function TwoStep() {
  const { data, loading, reload } = useApi("/api/auth/2fa");
  const [setup, setSetup] = useState(false);
  const [ask, setAsk] = useState(null);                 // "off" | "codes": confirm with the password
  const [codes, setCodes] = useState(null);
  if (loading || !data) return <div className="twostep"><Spinner /></div>;
  return (
    <div className="twostep">
      <h4><LuSmartphone /> {t("Two-step sign-in")} {data.enabled ? <Pill kind="ok">{t("on")}</Pill> : <Pill>{t("off")}</Pill>}
        {data.required && <Pill kind="info">{t("required for your role")}</Pill>}</h4>
      {data.demo_account ? <p className="small muted">{t("Demo accounts are shared by every visitor, so two-step sign-in is switched off for them. In a real pilot everyone turns it on here.")}</p>
        : data.enabled ? (
          <>
            <p className="small">{t("After your password, sign-in asks for the code from your authenticator app. {n} recovery codes left.", { n: data.recovery_left })}</p>
            <div className="row gap wrap">
              <Btn size="sm" icon={LuKeyRound} onClick={() => setAsk("codes")}>{t("New recovery codes")}</Btn>
              {!data.required && <Btn size="sm" kind="ghost-bad" onClick={() => setAsk("off")}>{t("Turn off")}</Btn>}
            </div>
          </>
        ) : (
          <>
            <p className="small muted">{t("Protects your account even if your password leaks: signing in also needs a code from your phone.")}</p>
            <Btn size="sm" kind="primary" icon={LuSmartphone} onClick={() => setSetup(true)}>{t("Set up two-step sign-in")}</Btn>
          </>
        )}
      {setup && <Modal title={t("Set up two-step sign-in")} onClose={() => { setSetup(false); reload(); }}>
        <MfaSetup onDone={() => { setSetup(false); reload(); }} />
      </Modal>}
      {ask && <ConfirmPassword kind={ask} onClose={() => setAsk(null)} onDone={(r) => { setAsk(null); reload(); if (r && r.recovery_codes) setCodes(r.recovery_codes); }} />}
      {codes && <Modal title={t("New recovery codes")} onClose={() => setCodes(null)} footer={<Btn kind="primary" onClick={() => setCodes(null)}>{t("Done")}</Btn>}>
        <RecoveryCodes codes={codes} />
      </Modal>}
    </div>
  );
}

function ConfirmPassword({ kind, onClose, onDone }) {
  const [pw, setPw] = useState("");
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const go2 = async () => {
    setBusy(true); setErr(null);
    try {
      const r = await api(kind === "off" ? "/api/auth/2fa/disable" : "/api/auth/2fa/recovery", { method: "POST", body: { password: pw } });
      if (kind === "off") toast(t("Two-step sign-in is off"));
      onDone(r);
    } catch (e) { setErr(e.message); setBusy(false); }
  };
  return (
    <Modal title={kind === "off" ? t("Turn off two-step sign-in?") : t("New recovery codes")} onClose={onClose}
      footer={<><Btn onClick={onClose}>{t("Cancel")}</Btn><Btn kind={kind === "off" ? "ghost-bad" : "primary"} loading={busy} disabled={!pw} onClick={go2}>{t("Confirm")}</Btn></>}>
      <p>{kind === "off" ? t("Signing in will need only your password again.") : t("The old recovery codes stop working.")}</p>
      <Field label={t("Current password")}><input type="password" value={pw} onChange={(e) => setPw(e.target.value)} autoComplete="current-password" autoFocus /></Field>
      <ErrorBox error={err} />
    </Modal>
  );
}

export function RecoveryCodes({ codes }) {
  const text = codes.join("\n");
  return (
    <>
      <p>{t("Keep these recovery codes somewhere safe (a password manager or on paper). Each one signs you in once if you lose your phone. They are shown only now.")}</p>
      <ol className="recovery-codes">{codes.map((c) => <li key={c}><code>{c}</code></li>)}</ol>
      <div className="row gap">
        <Btn size="sm" icon={LuCopy} onClick={() => navigator.clipboard?.writeText(text).then(() => toast(t("Copied")))}>{t("Copy")}</Btn>
        <Btn size="sm" icon={LuDownload} onClick={() => {
          const url = URL.createObjectURL(new Blob([`InfraFlow AI — ${t("recovery codes")}\n\n${text}\n`], { type: "text/plain" }));
          const a = Object.assign(document.createElement("a"), { href: url, download: "infraflow-recovery-codes.txt" });
          document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 2000);
        }}>{t("Download")}</Btn>
      </div>
    </>
  );
}

/* The set-up itself (also shown at sign-in when the role requires it): scan → type the code → keep the recovery codes. */
export function MfaSetup({ onDone }) {
  const [s, setS] = useState(null);
  const [code, setCode] = useState("");
  const [codes, setCodes] = useState(null);
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const start = async () => { setErr(null); try { setS(await api("/api/auth/2fa/setup", { method: "POST", body: {} })); } catch (e) { setErr(e.message); } };
  const confirm = async (e) => {
    e && e.preventDefault();
    setBusy(true); setErr(null);
    try { const r = await api("/api/auth/2fa/enable", { method: "POST", body: { code } }); setCodes(r.recovery_codes); toast(t("Two-step sign-in is on")); }
    catch (x) { setErr(x.message); }
    setBusy(false);
  };
  if (codes) return <><RecoveryCodes codes={codes} /><div className="row mt"><span className="grow" /><Btn kind="primary" onClick={onDone}>{t("I saved them — continue")}</Btn></div></>;
  if (!s) return (
    <>
      <ol className="steps-plain">
        <li>{t("Install an authenticator app on your phone (Google Authenticator, Microsoft Authenticator, 1Password …).")}</li>
        <li>{t("Scan the QR code that appears next.")}</li>
        <li>{t("Type the 6-digit code the app shows.")}</li>
      </ol>
      <ErrorBox error={err} />
      <Btn kind="primary" icon={LuSmartphone} onClick={start}>{t("Show the QR code")}</Btn>
    </>
  );
  return (
    <form onSubmit={confirm} className="mfa-setup">
      <img src={s.qr} alt={t("QR code for the authenticator app")} className="mfa-qr" width="200" height="200" />
      <div>
        <p className="small">{t("Scan this with the authenticator app. No camera? Add an account by hand with this key:")}</p>
        <p className="mfa-key"><code>{s.secret}</code></p>
        <Field label={t("6-digit code from the app")}><input value={code} onChange={(e) => setCode(e.target.value)} inputMode="numeric" autoComplete="one-time-code"
          maxLength={7} placeholder="123456" autoFocus /></Field>
        <ErrorBox error={err} />
        <Btn kind="primary" type="submit" loading={busy} disabled={code.replace(/\D/g, "").length !== 6}>{t("Turn on")}</Btn>
      </div>
    </form>
  );
}
