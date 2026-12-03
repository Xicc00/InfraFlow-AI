import { t } from "../../i18n.js";
import { useState } from "react";
import { LuLogOut } from "react-icons/lu";
import { api, go, setToken, toast, useApp } from "../../lib.jsx";
import { Btn, ErrorBox, Field, Modal } from "../../ui.jsx";

/* My account: change password (other devices are signed out) and sign out everywhere. Open to every role. */
export function AccountModal({ onClose }) {
  const { me, refresh } = useApp();
  const demo = me.user.demo_account;
  const [f, setF] = useState({ current: "", next: "", again: "" });
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const save = async () => {
    setErr(null);
    if (f.next !== f.again) { setErr(t("The two new passwords are not the same.")); return; }
    setBusy(true);
    try {
      const r = await api("/api/auth/password", { method: "POST", body: { current: f.current, new: f.next } });
      setToken(r.token); refresh(); toast(t("Password changed — other devices were signed out")); onClose();
    } catch (e) { setErr(e.message); }
    setBusy(false);
  };
  const everywhere = async () => {
    try { await api("/api/auth/logout", { method: "POST", body: { everywhere: true } }); setToken(null); go("/home"); window.location.reload(); }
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
    </Modal>
  );
}
