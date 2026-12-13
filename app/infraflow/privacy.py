"""Personal information: the notice every user can read (and acknowledges once in a real installation), the
retention clean-up, and "download my data". Written for Korea's Personal Information Protection Act (PIPA) — the
company should still have its own notice reviewed; this one is generated from the settings actually in force.
"""
import datetime as dt
import re
import time
import urllib.parse

from . import ai, auth, backup, config, db, notify, redact, tenancy

REMOVED = "[removed after the retention period]"
WHERE = {
    "United States / Google data centres outside Korea": {"ko": "미국 / 한국 밖의 Google 데이터센터", "zh": "美国 / 韩国境外的 Google 数据中心"},
    "United States": {"ko": "미국", "zh": "美国"},
    "inside the company network": {"ko": "회사 내부 네트워크", "zh": "公司内部网络"},
}


def ai_recipient():
    """Where questions and receipt images go right now — named in the notice (overseas transfer, PIPA Art. 28-8)."""
    active = ai.active()
    if active == "gemini":
        return {"name": "Google LLC (Gemini API)", "where": "United States / Google data centres outside Korea", "overseas": True}
    if active == "claude":
        return {"name": "Anthropic PBC (Claude API)", "where": "United States", "overseas": True}
    korea = ("koreacentral", "koreasouth", "asia-northeast3", "ap-northeast-2")       # Azure, Google Cloud, AWS regions in Korea
    if active == "azure":
        return {"name": "Microsoft (Azure OpenAI Service)", "where": config.AZURE_OPENAI_REGION, "overseas": config.AZURE_OPENAI_REGION not in korea}
    if active == "vertex":
        return {"name": "Google Cloud (Vertex AI)", "where": config.VERTEX_LOCATION, "overseas": config.VERTEX_LOCATION not in korea}
    if active == "bedrock":
        return {"name": "Amazon Web Services (Bedrock)", "where": config.BEDROCK_REGION, "overseas": config.BEDROCK_REGION not in korea}
    if active == "openai":
        host = urllib.parse.urlparse(config.OPENAI_BASE_URL).hostname or ""
        local = host in ("localhost", "ollama") or bool(re.match(r"^(127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)", host))
        return {"name": config.OPENAI_LABEL, "where": "inside the company network" if local else host, "overseas": False if local else None}
    return {"name": None, "where": None, "overseas": False}


TEXT = {
    "en": {
        "title": "Personal information notice",
        "who": "{company} processes the personal information below to run business-travel and expense administration. Questions: {contact}.",
        "what_h": "What is collected",
        "what": ["Account: name, work e-mail, department, role and job title.",
                 "Questions you ask the AI and the answers. Chat messages to Flower, the assistant in the corner, are not stored.",
                 "Receipt images and the fields read from them (merchant, date, time, amount, city). Card numbers are not read or stored.",
                 "Expense reports, approval decisions and comments, payments and travel advances.",
                 "Sign-in records (time, IP address) and an audit trail of actions."],
        "why_h": "Why",
        "why": "To check and reimburse business expenses under the company travel policy, to keep the records tax law requires, to answer policy questions, and to protect accounts from misuse.",
        "ai_h": "Processing by an AI service",
        "ai_on": "To answer questions and read receipts, the text of questions (including chat messages to Flower, with a summary of your open tasks) and receipt images are sent to {name} ({where}).{overseas}",
        "ai_overseas": " This is a transfer of personal information outside Korea.",
        "ai_masked": " Resident registration, card, phone, passport and bank account numbers in what you type are masked before it is sent.",
        "ai_off": "No outside AI service is used: answers quote the documents and receipts are typed in.",
        "mail": "E-mail notifications are sent through the company's mail server ({host}).",
        "keep_h": "How long it is kept",
        "keep": ["Expense reports, receipts and approvals: {years} years (5 years after the tax filing deadline, policy §21.4), then deleted.",
                 "Questions and answers: {qdays} days, then the text is removed (statistics stay without names).",
                 "Receipt images that never became an expense line: {odays} days.",
                 "Failed sign-in records: 24 hours. Notifications: {ndays} days. Audit trail: {adays} days.",
                 "Database backups: the newest {bkeep} daily copies."],
        "rights_h": "Your rights",
        "rights": "You can see and download your data (My account → Download my data). Ask the Admin desk to correct or delete it; records that the law requires the company to keep are deleted when their period ends.",
        "security_h": "Protection",
        "security": "Passwords are stored as salted PBKDF2 hashes, sessions end on sign-out, repeated wrong passwords are throttled, receipt links expire, access is limited by role, and the database is backed up daily.",
        "ack": "I have read this notice",
    },
    "ko": {
        "title": "개인정보 처리 안내",
        "who": "{company}은(는) 출장·경비 업무를 처리하기 위해 아래 개인정보를 처리합니다. 문의: {contact}.",
        "what_h": "수집 항목",
        "what": ["계정: 이름, 업무용 이메일, 부서, 역할, 직책.",
                 "AI에 한 질문과 답변. 화면 구석의 도우미 Flower와 나눈 대화는 저장하지 않습니다.",
                 "영수증 이미지와 판독 항목(가맹점, 날짜, 시각, 금액, 도시). 카드 번호는 읽거나 저장하지 않습니다.",
                 "경비 보고서, 결재 결정과 의견, 지급 및 가지급금.",
                 "로그인 기록(시각, IP 주소)과 작업 감사 기록."],
        "why_h": "처리 목적",
        "why": "회사 출장 규정에 따른 경비 확인·지급, 세법상 보관 의무 이행, 규정 질문 답변, 계정 부정 사용 방지.",
        "ai_h": "AI 서비스를 통한 처리",
        "ai_on": "질문에 답하고 영수증을 읽기 위해 질문 내용(Flower와의 대화와 남은 할 일 요약 포함)과 영수증 이미지가 {name}({where})에 전송됩니다.{overseas}",
        "ai_overseas": " 이는 개인정보의 국외 이전에 해당합니다.",
        "ai_masked": " 입력한 내용 속 주민등록번호, 카드·전화·여권·계좌 번호는 전송 전에 가려집니다.",
        "ai_off": "외부 AI 서비스를 사용하지 않습니다. 답변은 문서를 인용하고 영수증은 직접 입력합니다.",
        "mail": "메일 알림은 회사 메일 서버({host})를 통해 발송됩니다.",
        "keep_h": "보유 기간",
        "keep": ["경비 보고서·영수증·결재 기록: {years}년(법인세 신고기한으로부터 5년, 규정 §21.4) 후 삭제.",
                 "질문과 답변: {qdays}일 후 내용 삭제(이름 없는 통계만 유지).",
                 "경비 항목으로 저장되지 않은 영수증 이미지: {odays}일.",
                 "로그인 실패 기록: 24시간. 알림: {ndays}일. 감사 기록: {adays}일.",
                 "데이터베이스 백업: 최근 {bkeep}일치."],
        "rights_h": "정보주체의 권리",
        "rights": "'내 계정 → 내 데이터 내려받기'에서 본인 정보를 확인하고 내려받을 수 있습니다. 정정·삭제는 관리팀에 요청하세요. 법령상 보관 의무가 있는 기록은 보관 기간이 끝나면 삭제됩니다.",
        "security_h": "안전성 확보 조치",
        "security": "비밀번호는 솔트를 적용한 PBKDF2 해시로 저장하고, 로그아웃 시 세션을 종료하며, 반복된 비밀번호 오류를 제한하고, 영수증 링크는 만료되며, 역할별로 접근을 제한하고, 데이터베이스를 매일 백업합니다.",
        "ack": "안내를 읽었습니다",
    },
    "zh": {
        "title": "个人信息处理说明",
        "who": "{company} 为办理差旅与报销业务，处理以下个人信息。咨询：{contact}。",
        "what_h": "收集的信息",
        "what": ["账户：姓名、工作邮箱、部门、角色、职务。",
                 "你向 AI 提出的问题及回答。与角落里的助手 Flower 的聊天内容不会保存。",
                 "收据图片及识别出的字段（商户、日期、时间、金额、城市）。不读取也不保存卡号。",
                 "报销单、审批决定与意见、付款和出差预支款。",
                 "登录记录（时间、IP 地址）和操作审计记录。"],
        "why_h": "处理目的",
        "why": "按公司差旅制度核对并报销费用、履行税法规定的保存义务、回答制度问题、防止账户被滥用。",
        "ai_h": "通过 AI 服务处理",
        "ai_on": "为回答问题和识别收据，问题文本（包括与 Flower 的聊天和你的待办摘要）和收据图片会发送给 {name}（{where}）。{overseas}",
        "ai_overseas": "这属于个人信息的境外传输。",
        "ai_masked": "你输入内容中的身份证号（居民登录号）、银行卡、电话、护照和银行账号在发送前会被遮盖。",
        "ai_off": "不使用外部 AI 服务：回答直接引用文档，收据由本人录入。",
        "mail": "邮件通知通过公司邮件服务器（{host}）发送。",
        "keep_h": "保存期限",
        "keep": ["报销单、收据和审批记录：{years} 年（自税务申报期限起 5 年，制度 §21.4），之后删除。",
                 "问题和回答：{qdays} 天后删除内容（只保留不含姓名的统计）。",
                 "未成为报销明细的收据图片：{odays} 天。",
                 "登录失败记录：24 小时。通知：{ndays} 天。审计记录：{adays} 天。",
                 "数据库备份：最近 {bkeep} 天。"],
        "rights_h": "你的权利",
        "rights": "可在“我的账户 → 下载我的数据”中查看并下载本人信息。如需更正或删除，请联系行政服务台；法律要求公司保存的记录将在保存期满后删除。",
        "security_h": "保护措施",
        "security": "密码以加盐 PBKDF2 哈希保存；退出登录即终止会话；反复输错密码会被限制；收据链接会过期；按角色限制访问；数据库每日备份。",
        "ack": "我已阅读本说明",
    },
}


def notice(lang="en"):
    L = TEXT.get(lang, TEXT["en"])
    r = ai_recipient()
    vals = {"company": tenancy.company(), "contact": config.PRIVACY_CONTACT or {"en": "the Admin desk", "ko": "관리팀", "zh": "行政服务台"}.get(lang, "the Admin desk"),
            "years": config.RECORD_RETENTION_YEARS, "qdays": config.QUESTION_RETENTION_DAYS, "odays": config.ORPHAN_IMAGE_DAYS,
            "ndays": config.NOTIFICATION_RETENTION_DAYS, "adays": config.AUDIT_RETENTION_DAYS, "bkeep": config.BACKUP_KEEP}
    where = WHERE.get(r["where"], {}).get(lang, r["where"])          # a host name stays as it is
    ai_text = (L["ai_on"].format(name=r["name"], where=where, overseas=L["ai_overseas"] if r["overseas"] else "") if r["name"] else L["ai_off"])
    if r["name"] and redact.kinds() and (ai.kind_of(ai.active()) == "cloud" or config.AI_REDACT_LOCAL):
        ai_text += L["ai_masked"]
    if notify.smtp_ready():
        ai_text += " " + L["mail"].format(host=config.SMTP_HOST)
    sections = [
        {"h": L["what_h"], "items": L["what"]},
        {"h": L["why_h"], "p": L["why"]},
        {"h": L["ai_h"], "p": ai_text},
        {"h": L["keep_h"], "items": [x.format(**vals) for x in L["keep"]]},
        {"h": L["rights_h"], "p": L["rights"]},
        {"h": L["security_h"], "p": L["security"]},
    ]
    return {"title": L["title"], "intro": L["who"].format(**vals), "sections": sections, "ack": L["ack"], "version": config.PRIVACY_VERSION,
            "ai": r, "required": not config.DEMO_MODE}


def needs_ack(user):
    return (not config.DEMO_MODE) and (user.get("privacy_ack") or "") != config.PRIVACY_VERSION


def my_data(user_id):
    """Everything the app holds about one person (PIPA right of access)."""
    u = db.q1("""SELECT u.id, u.email, u.name, u.role, u.title, u.pilot, u.active, u.created_at, u.lang, u.corporate_card, u.privacy_ack,
                        d.name AS department FROM users u LEFT JOIN departments d ON d.id=u.department_id WHERE u.id=?""", user_id)
    reports = db.q("SELECT * FROM reports WHERE user_id=? ORDER BY id", user_id)
    for r in reports:
        r.pop("ai_checks", None)
    return {"exported_at": db.now_s(), "company": tenancy.company(), "profile": u,
            "questions": db.q("SELECT id, text, answer, found, csat, created_at FROM questions WHERE user_id=? ORDER BY id", user_id),
            "expenses": db.q("""SELECT id, report_id, merchant, date, time, amount, currency, amount_krw, category, city, nights, persons, payment,
                                       source, created_at FROM expenses WHERE user_id=? ORDER BY id""", user_id),
            "reports": reports,
            "approvals_by_me": db.q("SELECT id, report_id, label, decision, comment, decided_at FROM approvals WHERE approver_id=? ORDER BY id", user_id),
            "tickets": db.q("SELECT id, subject, detail, status, answer, created_at, answered_at FROM tickets WHERE user_id=? ORDER BY id", user_id),
            "notifications": db.q("SELECT kind, subject, created_at, status FROM notifications WHERE user_id=? ORDER BY id", user_id),
            "sign_ins": [{**r, "detail": auth.mask_ips(r["detail"])} for r in
                         db.q("SELECT action, detail, created_at FROM audit WHERE user_id=? AND action IN ('login','lockout','password') ORDER BY id DESC LIMIT 200", user_id)]}


def retention(now=None):
    """Daily clean-up of data past its retention period. Returns what was removed."""
    now = now or db.now()
    out = {}
    # receipt images that never became (or no longer are) an expense line
    used = {r["receipt"] for r in db.q("SELECT DISTINCT receipt FROM expenses WHERE receipt IS NOT NULL")}
    cutoff = time.time() - config.ORPHAN_IMAGE_DAYS * 86400
    n = 0
    from . import storage
    for name, mtime in list(storage.listing()):                # the data volume or the bucket
        if name not in used and mtime < cutoff:
            storage.delete(name)
            db.ex("DELETE FROM ocr_reads WHERE substr(receipt_hash,1,32)=?", name.split(".")[0])
            n += 1
    out["receipt_images"] = n
    # question text after QUESTION_RETENTION_DAYS (aggregate fields stay for the KPIs)
    qcut = (now - _days(config.QUESTION_RETENTION_DAYS)).isoformat()
    out["questions"] = len(db.q("SELECT id FROM questions WHERE created_at < ? AND text != ?", qcut, REMOVED))
    db.ex("UPDATE questions SET text=?, answer=NULL, sources='[]', review_note=NULL, user_id=NULL WHERE created_at < ? AND text != ?", REMOVED, qcut, REMOVED)
    db.ex("UPDATE tickets SET subject=?, detail='', ai_answer=NULL, answer=NULL WHERE created_at < ? AND subject != ?", REMOVED, qcut, REMOVED)
    # expense records after RECORD_RETENTION_YEARS (closed reports only)
    rcut = now.date().replace(year=now.year - config.RECORD_RETENTION_YEARS).isoformat()
    old = db.q("SELECT id FROM reports WHERE end_date < ? AND status IN ('paid','rejected')", rcut)
    for r in old:
        db.ex("DELETE FROM expenses WHERE report_id=?", r["id"])
        db.ex("DELETE FROM reports WHERE id=?", r["id"])
    out["reports"] = len(old)
    cut = (now - _days(config.NOTIFICATION_RETENTION_DAYS)).isoformat()
    out["notifications"] = db.val("SELECT COUNT(*) FROM notifications WHERE created_at < ?", cut) or 0
    db.ex("DELETE FROM notifications WHERE created_at < ?", cut)
    # the audit log is append-only: retention removes the oldest rows and keeps the last removed hash as the chain's anchor
    out["audit"] = db.audit_prune((now - _days(config.AUDIT_RETENTION_DAYS)).isoformat())
    backup.prune()
    return out


def _days(n):
    return dt.timedelta(days=n)
