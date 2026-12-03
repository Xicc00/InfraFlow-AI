import { t } from "../../i18n.js";
import { useState } from "react";
import { LuLogOut, LuDownload, LuShield, LuPlaneTakeoff } from "react-icons/lu";
import { api, downloadFile, fdate, go, setToken, toast, useApi, useApp } from "../../lib.jsx";
import { Btn, ErrorBox, Field, Modal } from "../../ui.jsx";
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
