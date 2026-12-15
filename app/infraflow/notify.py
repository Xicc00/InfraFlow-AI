"""Notifications: every event is stored for the person (the bell in the app) and, when SMTP is configured, e-mailed.

Events: a report needs your approval · it was approved / returned / rejected · it was escalated to you (§3.1) · a
reminder before the 3-business-day limit · ready for payment (Finance) · paid / returned by Finance · your question was
answered · travel advance requested / paid / overdue · approvals delegated to you (§3.3).
Messages use the recipient's language (the language they last used in the app). Demo and example addresses
(*.demo, example.com, *.test, *.invalid) are never mailed.
"""
import json
import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr

from . import config, db, i18n, tenancy

log = logging.getLogger("infraflow.notify")
SILENT = {"on": False}            # the demo seed writes history without notifications
NO_MAIL = (".demo", "@example.com", "@example.org", ".example", ".test", ".invalid", "@localhost")

T = {
    "approval_needed": ({"en": "Approval needed: {title}", "ko": "결재 요청: {title}", "zh": "待审批：{title}"},
                        {"en": "{employee} submitted \"{title}\" ({amount} KRW). Your approval as {step} is needed within 3 business days (§3.1).",
                         "ko": "{employee}님이 \"{title}\"({amount}원)을 제출했습니다. {step}(으)로서 3영업일 이내에 결재해 주세요 (§3.1).",
                         "zh": "{employee} 提交了“{title}”（{amount} 韩元），需要你以{step}身份在 3 个工作日内审批（§3.1）。"}),
    "approved": ({"en": "Approved: {title}", "ko": "승인 완료: {title}", "zh": "已批准：{title}"},
                 {"en": "\"{title}\" is fully approved. Finance checks it and pays it with the payroll on {date} (§12.1).",
                  "ko": "\"{title}\"이(가) 최종 승인되었습니다. 재무팀 확인 후 {date} 급여와 함께 지급됩니다 (§12.1).",
                  "zh": "“{title}”已全部批准。财务核对后，将随 {date} 的工资一起支付（§12.1）。"}),
    "returned": ({"en": "Returned for correction: {title}", "ko": "보완 요청: {title}", "zh": "退回修改：{title}"},
                 {"en": "{approver} returned \"{title}\": {comment}", "ko": "{approver}님이 \"{title}\"을(를) 반려했습니다: {comment}",
                  "zh": "{approver} 退回了“{title}”：{comment}"}),
    "rejected": ({"en": "Rejected: {title}", "ko": "거절: {title}", "zh": "已拒绝：{title}"},
                 {"en": "{approver} rejected \"{title}\": {comment}", "ko": "{approver}님이 \"{title}\"을(를) 거절했습니다: {comment}",
                  "zh": "{approver} 拒绝了“{title}”：{comment}"}),
    "escalated": ({"en": "Escalated to you: {title}", "ko": "상위 결재자에게 이관: {title}", "zh": "已上报给你：{title}"},
                  {"en": "\"{title}\" waited more than 3 business days for {previous}, so it moved to you (§3.1).",
                   "ko": "\"{title}\"이(가) {previous}님에게서 3영업일을 넘겨 대기해 귀하에게 이관되었습니다 (§3.1).",
                   "zh": "“{title}”在 {previous} 处等待超过 3 个工作日，已自动转给你（§3.1）。"}),
    "escalated_away": ({"en": "Moved to {target}: {title}", "ko": "{target}님에게 이관됨: {title}", "zh": "已转给 {target}：{title}"},
                       {"en": "\"{title}\" waited more than 3 business days and was escalated to {target} (§3.1).",
                        "ko": "\"{title}\"이(가) 3영업일을 넘겨 {target}님에게 이관되었습니다 (§3.1).",
                        "zh": "“{title}”等待超过 3 个工作日，已上报给 {target}（§3.1）。"}),
    "reminder": ({"en": "Reminder: {title} is waiting for you", "ko": "알림: {title} 결재 대기 중", "zh": "提醒：{title} 等待你审批"},
                 {"en": "\"{title}\" has waited {days} business days. After 3 it is escalated to your manager (§3.1).",
                  "ko": "\"{title}\"이(가) {days}영업일째 대기 중입니다. 3영업일이 지나면 상위 결재자에게 이관됩니다 (§3.1).",
                  "zh": "“{title}”已等待 {days} 个工作日，超过 3 个工作日将上报给你的上级（§3.1）。"}),
    "ready_for_payment": ({"en": "Ready for payment: {title}", "ko": "지급 대기: {title}", "zh": "待付款：{title}"},
                          {"en": "{employee}'s \"{title}\" is fully approved — check it and pay {payout} KRW on {date} (§3.5, §12).",
                           "ko": "{employee}님의 \"{title}\"이(가) 최종 승인되었습니다 — 확인 후 {date}에 {payout}원을 지급하세요 (§3.5, §12).",
                           "zh": "{employee} 的“{title}”已全部批准——请核对，并于 {date} 支付 {payout} 韩元（§3.5、§12）。"}),
    "paid": ({"en": "Paid: {title}", "ko": "지급 완료: {title}", "zh": "已支付：{title}"},
             {"en": "{payout} KRW for \"{title}\" was paid with the payroll on {date}.", "ko": "\"{title}\" {payout}원이 {date} 급여와 함께 지급되었습니다.",
              "zh": "“{title}”的 {payout} 韩元已随 {date} 的工资支付。"}),
    "repay": ({"en": "Please repay {owed} KRW: {title}", "ko": "{owed}원 반납 요청: {title}", "zh": "请退还 {owed} 韩元：{title}"},
              {"en": "Your travel advance was more than \"{title}\". Repay {owed} KRW within 10 business days (§14.3).",
               "ko": "출장 가지급금이 \"{title}\" 정산액보다 많습니다. {owed}원을 10영업일 이내에 반납하세요 (§14.3).",
               "zh": "你的出差预支款多于“{title}”的报销额。请在 10 个工作日内退还 {owed} 韩元（§14.3）。"}),
    "finance_returned": ({"en": "Finance returned: {title}", "ko": "재무팀 반려: {title}", "zh": "财务退回：{title}"},
                         {"en": "Finance checked \"{title}\" before payment and returned it: {comment}", "ko": "재무팀이 지급 전 확인에서 \"{title}\"을(를) 반려했습니다: {comment}",
                          "zh": "财务在付款前核对“{title}”后将其退回：{comment}"}),
    "ticket_answered": ({"en": "Answered: {subject}", "ko": "답변 완료: {subject}", "zh": "已答复：{subject}"},
                        {"en": "The Admin desk answered your question \"{subject}\".", "ko": "관리팀이 \"{subject}\" 질문에 답변했습니다.",
                         "zh": "行政服务台已答复你的问题“{subject}”。"}),
    "advance_requested": ({"en": "Travel advance requested: {employee}", "ko": "가지급금 신청: {employee}", "zh": "预支款申请：{employee}"},
                          {"en": "{employee} requests a travel advance of {amount} KRW for \"{title}\" (estimate {estimate} KRW, §14).",
                           "ko": "{employee}님이 \"{title}\" 출장 가지급금 {amount}원을 신청했습니다 (예상 경비 {estimate}원, §14).",
                           "zh": "{employee} 为“{title}”申请出差预支款 {amount} 韩元（预计费用 {estimate} 韩元，§14）。"}),
    "trip_request": ({"en": "Pre-approval needed: {name} — {destination}", "ko": "사전 승인 요청: {name} — {destination}", "zh": "待事前审批：{name} — {destination}"},
                     {"en": "{name} asks to travel to {destination} ({start} – {end}), estimated {total} KRW. Approve it to issue the Pre-Approval Number (§2).",
                      "ko": "{name}님이 {destination} 출장({start} – {end}, 예상 {total}원)을 신청했습니다. 승인하면 사전 승인 번호가 발급됩니다 (§2).",
                      "zh": "{name} 申请前往 {destination} 出差（{start} – {end}），预计 {total} 韩元。批准后系统签发事前审批编号（§2）。"}),
    "trip_changed": ({"en": "Pre-approval changed: {name} — {code}", "ko": "사전 승인 변경: {name} — {code}", "zh": "事前审批已变更：{name} — {code}"},
                     {"en": "{name} changed the trip to {destination} (now estimated {total} KRW). It needs your approval again; the number {code} stays (§2.5).",
                      "ko": "{name}님이 {destination} 출장 내용을 변경했습니다(현재 예상 {total}원). 다시 승인이 필요하며 번호 {code}는 그대로입니다 (§2.5).",
                      "zh": "{name} 变更了前往 {destination} 的出差（现预计 {total} 韩元），需要你重新审批；编号 {code} 不变（§2.5）。"}),
    "mail_receipt": ({"en": "{n} receipt(s) from your e-mail", "ko": "이메일로 받은 영수증 {n}장", "zh": "来自邮件的收据 {n} 张"},
                     {"en": "Your e-mail \"{subject}\" became {n} receipt(s) in your receipt inbox, checked by the rules ({problems} point(s) to look at). Open Receipts to add them to a report.",
                      "ko": "이메일 \"{subject}\"이(가) 영수증 보관함에 {n}장으로 들어왔고 규정 점검을 마쳤습니다 (확인할 점 {problems}건). 영수증 화면에서 보고서에 추가하세요.",
                      "zh": "你的邮件“{subject}”已作为 {n} 张收据存入收据收件箱，并已按规则检查（{problems} 处需注意）。请到收据页面把它们加入报销单。"}),
    "request_approval": ({"en": "Request to approve: {code}", "ko": "승인할 요청: {code}", "zh": "待审批申请：{code}"},
                         {"en": "{employee} asks: {title}. Open Approvals → Other requests to approve or reject it.",
                          "ko": "{employee}님의 요청: {title}. 승인 → 기타 요청에서 승인하거나 반려하세요.",
                          "zh": "{employee} 申请：{title}。请在“审批 → 其他申请”中批准或驳回。"}),
    "request_new": ({"en": "New request on the Admin desk: {code}", "ko": "관리팀 데스크 새 요청: {code}", "zh": "管理服务台新申请：{code}"},
                    {"en": "{employee} asks: {title}.", "ko": "{employee}님의 요청: {title}.", "zh": "{employee} 申请：{title}。"}),
    "request_done": ({"en": "Done: {code}", "ko": "처리 완료: {code}", "zh": "已办理：{code}"},
                     {"en": "{by} finished your request \"{title}\". {comment}", "ko": "{by}님이 \"{title}\" 요청을 처리했습니다. {comment}",
                      "zh": "{by} 已办理你的申请“{title}”。{comment}"}),
    "request_rejected": ({"en": "Not approved: {code}", "ko": "승인되지 않음: {code}", "zh": "未获批准：{code}"},
                         {"en": "{by} did not approve your request \"{title}\": {comment}", "ko": "{by}님이 \"{title}\" 요청을 승인하지 않았습니다: {comment}",
                          "zh": "{by} 未批准你的申请“{title}”：{comment}"}),
    "budget_crossed": ({"en": "Budget {cc}: {pct}% used", "ko": "예산 {cc}: {pct}% 사용", "zh": "预算 {cc}：已用 {pct}%"},
                       {"en": "With report {code} approved, cost center {cc} has used {used} KRW of its {year} budget of {budget} KRW ({pct}%, counting reports waiting for approval and pre-approved trips).",
                        "ko": "보고서 {code} 승인으로 코스트 센터 {cc}의 {year}년 예산 {budget}원 중 {used}원({pct}%)을 사용했습니다 (승인 대기 보고서와 사전 승인된 출장 포함).",
                        "zh": "报销单 {code} 批准后，成本中心 {cc} 的 {year} 年预算 {budget} 韩元已使用 {used} 韩元（{pct}%，含待审批报销单和已事前审批的出差）。"}),
    "trip_approved": ({"en": "Trip approved: {code}", "ko": "출장 승인: {code}", "zh": "出差已批准：{code}"},
                      {"en": "Your trip to {destination} from {start} is approved. Pre-Approval Number {code} — start the expense report from it (§2.1).",
                       "ko": "{start}부터의 {destination} 출장이 승인되었습니다. 사전 승인 번호 {code} — 이 번호로 경비 보고서를 시작하세요 (§2.1).",
                       "zh": "你 {start} 起前往 {destination} 的出差已获批准。事前审批编号 {code}——可以直接用它创建报销单（§2.1）。"}),
    "trip_rejected": ({"en": "Trip not approved: {destination}", "ko": "출장 미승인: {destination}", "zh": "出差未获批准：{destination}"},
                      {"en": "Your pre-approval request for {destination} was not approved: \"{comment}\"",
                       "ko": "{destination} 출장 사전 승인 요청이 승인되지 않았습니다: \"{comment}\"",
                       "zh": "你前往 {destination} 的事前审批申请未获批准：“{comment}”"}),
    "advance_paid": ({"en": "Travel advance paid: {title}", "ko": "가지급금 지급: {title}", "zh": "预支款已支付：{title}"},
                     {"en": "{amount} KRW was paid to your payroll account. It is settled in the expense report for \"{title}\" (§14.3).",
                      "ko": "{amount}원이 급여 계좌로 지급되었습니다. \"{title}\" 경비 보고서에서 정산됩니다 (§14.3).",
                      "zh": "{amount} 韩元已打入你的工资账户，将在“{title}”的报销单中结算（§14.3）。"}),
    "advance_overdue": ({"en": "Travel advance not settled: {title}", "ko": "가지급금 미정산: {title}", "zh": "预支款未结算：{title}"},
                        {"en": "The advance of {amount} KRW for \"{title}\" is not settled 30 days after the trip; it will be deducted from the next payroll (§14.4).",
                         "ko": "\"{title}\" 가지급금 {amount}원이 출장 후 30일이 지나도록 정산되지 않아 다음 급여에서 차감됩니다 (§14.4).",
                         "zh": "“{title}”的预支款 {amount} 韩元在出差后 30 天仍未结算，将从下次工资中扣除（§14.4）。"}),
    "delegated": ({"en": "You approve on behalf of {name}", "ko": "{name}님 대결 지정", "zh": "你被指定为 {name} 的代理审批人"},
                  {"en": "{name} is away until {until}. Their approvals come to you (대결, §3.3); {n} are waiting now.",
                   "ko": "{name}님이 {until}까지 부재 중입니다. 결재가 귀하에게 옵니다 (대결, §3.3). 현재 {n}건 대기 중입니다.",
                   "zh": "{name} 在 {until} 前不在岗，其审批将转给你（代批，§3.3）；目前有 {n} 件待批。"}),
    "card_missing": ({"en": "Corporate-card payments without a receipt: {n}", "ko": "영수증 없는 법인카드 결제: {n}건", "zh": "没有收据的公司卡付款：{n} 笔"},
                     {"en": "The card statement for {period} has {n} payment(s) on your corporate card with no receipt in InfraFlow yet. Please add the receipts (§13).",
                      "ko": "{period} 카드 명세서에 귀하의 법인카드 결제 {n}건이 아직 InfraFlow에 영수증이 없습니다. 영수증을 올려 주세요 (§13).",
                      "zh": "{period} 的信用卡账单中，你的公司卡有 {n} 笔付款还没有在 InfraFlow 中提交收据。请补交收据（§13）。"}),
    "system_alert": ({"en": "System alert: {check}", "ko": "시스템 경고: {check}", "zh": "系统警报：{check}"},
                     {"en": "{detail} Security & operations shows the details.",
                      "ko": "{detail} 보안 및 운영 화면에서 자세한 내용을 확인하세요.",
                      "zh": "{detail} 详情见「安全与运维」页面。"}),
    "test": ({"en": "InfraFlow AI test e-mail", "ko": "InfraFlow AI 테스트 메일", "zh": "InfraFlow AI 测试邮件"},
             {"en": "E-mail notifications work.", "ko": "메일 알림이 작동합니다.", "zh": "邮件通知工作正常。"}),
}


def smtp_ready():
    return bool(config.SMTP_HOST and config.SMTP_FROM)


def deliverable(email):
    e = (email or "").lower()
    return "@" in e and not any(e.endswith(x) for x in NO_MAIL)


def render(kind, lang, vals):
    subj, body = T[kind]
    lang = lang if lang in ("en", "ko", "zh") else "en"
    return subj[lang].format(**vals), body[lang].format(**vals)


def localized(kind, vals, lang):
    """Subject and text of a notification in one language; words like the approval step are translated too."""
    before = i18n.lang()
    i18n.set_lang(lang)
    try:
        return render(kind, lang, {k: (i18n.w(v) if k in ("step",) else v) for k, v in vals.items()})
    finally:
        i18n.set_lang(before)


def for_reader(n):
    """A stored notification in the language of the current request (the bell, the admin log). Rows written before
    schema v4 have no values and keep the text they were sent with."""
    n = dict(n)
    vals = db.jload(n.pop("vals", None), None)
    if vals is not None and n.get("kind") in T:
        try:
            n["subject"], body = localized(n["kind"], vals, i18n.lang())
            if "body" in n:
                n["body"] = body
        except (KeyError, IndexError, ValueError):
            pass
    return n


def send(user_id, kind, link="", at=None, **vals):
    """Store the notification and, if possible, e-mail it in the background. Never raises."""
    if SILENT["on"] or not user_id:
        return None
    try:
        u = db.q1("SELECT id, email, name, lang, active FROM users WHERE id=?", user_id)
        if not u or not u["active"]:
            return None
        lang = u["lang"] or "en"
        raw = {k: ("" if v is None else str(v)) for k, v in vals.items()}
        subject, text = localized(kind, raw, lang)          # the e-mail: in the recipient's language
        mail = smtp_ready() and deliverable(u["email"])
        status = "queued" if mail else ("app only" if not smtp_ready() else "not mailed (demo or example address)")
        nid = db.insert("notifications", user_id=u["id"], kind=kind, subject=subject, body=text, link=link, email=u["email"],
                        status=status, created_at=(at.isoformat() if at else db.now_s()), vals=json.dumps(raw, ensure_ascii=False))
        if mail:
            tenancy.spawn(_deliver, nid)
        from . import chat, webpush
        chat.push_async(nid)                                # and to Slack / Teams / KakaoWork, when the person is there
        webpush.send_to_user(u["id"], subject, text, link, kind)   # and to the phones and computers that allowed notifications
        return nid
    except Exception:  # a notification must never break the business action
        log.exception("notification failed")
        return None


def _deliver(nid):
    n = db.q1("SELECT * FROM notifications WHERE id=?", nid)
    if not n:
        return
    msg = EmailMessage()
    msg["Subject"] = n["subject"]
    msg["From"] = formataddr((config.SMTP_FROM_NAME, config.SMTP_FROM))
    msg["To"] = n["email"]
    base = tenancy.app_url()
    link = f"\n\n{base}/#{n['link']}" if base and n["link"] else ""
    msg.set_content(f"{n['body']}{link}\n\n— InfraFlow AI · {tenancy.company()}")
    try:
        if config.SMTP_SECURITY == "ssl":
            s = smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, timeout=15, context=ssl.create_default_context())
        else:
            s = smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=15)
            if config.SMTP_SECURITY == "starttls":
                s.starttls(context=ssl.create_default_context())
        with s:
            if config.SMTP_USER:
                s.login(config.SMTP_USER, config.SMTP_PASSWORD)
            s.send_message(msg)
        db.update("notifications", nid, status="sent", sent_at=db.now_s(), error=None)
    except (OSError, smtplib.SMTPException) as e:
        db.update("notifications", nid, status="failed", error=str(e)[:300])
        log.warning("e-mail to %s failed: %s", n["email"], e)


def retry_failed():
    """Hourly: try failed e-mails of the last day once more."""
    if not smtp_ready():
        return 0
    rows = db.q("SELECT id FROM notifications WHERE status='failed' AND created_at > ?", (db.now().replace(microsecond=0)).isoformat()[:10])
    for r in rows:
        _deliver(r["id"])
    return len(rows)


def mine(user_id, n=20):
    rows = db.q("SELECT id, kind, subject, body, vals, link, created_at, read_at FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT ?", user_id, n)
    return [for_reader(r) for r in rows]


def unread(user_id):
    return db.val("SELECT COUNT(*) FROM notifications WHERE user_id=? AND read_at IS NULL", user_id) or 0


def mark_read(user_id):
    db.ex("UPDATE notifications SET read_at=? WHERE user_id=? AND read_at IS NULL", db.now_s(), user_id)


def status():
    counts = {r["status"]: r["n"] for r in db.q("SELECT status, COUNT(*) AS n FROM notifications GROUP BY status")}
    recent = [for_reader(r) for r in db.q("""SELECT n.id, n.kind, n.subject, n.vals, n.status, n.error, n.created_at, n.sent_at, u.name AS user
                                              FROM notifications n LEFT JOIN users u ON u.id=n.user_id ORDER BY n.id DESC LIMIT 12""")]
    return {"smtp": smtp_ready(), "host": config.SMTP_HOST, "from": config.SMTP_FROM, "app_url": config.APP_URL, "counts": counts, "recent": recent}


def finance_team():
    """Who checks and pays approved reports (§3.5): Finance staff (with separation of duties) or the Admin desk, and the
    Finance Director."""
    from . import config
    ids = [u["id"] for u in db.q("SELECT id FROM users WHERE role='finance' AND active=1")]
    if not config.SEPARATE_DUTIES or not ids:
        ids += [u["id"] for u in db.q("SELECT id FROM users WHERE role='admin' AND active=1")]
    fd = db.get_setting("finance_director_id")
    return list(dict.fromkeys(ids + ([fd] if fd else [])))
