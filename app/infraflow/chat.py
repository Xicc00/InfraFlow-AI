"""Chat apps: Slack, Microsoft Teams and KakaoWork — ask the policy, forward a receipt, approve in one click.

Employees do not open a browser to ask "can I take a taxi from the airport at 11 pm?". In the company's chat app they ask
the bot and get the answer with its policy sections; they forward a receipt photo or PDF and it lands in their receipt
inbox, checked; an approver gets each request as a card with the AI's recommendation and approves it with one click
(returning or rejecting needs a comment, so it opens the app). Every person is matched to their InfraFlow account by the
verified e-mail address the chat platform gives for them; nobody can act for someone else.

| platform    | ask                              | receipt          | approve in chat       | settings                                    |
| Slack       | /infraflow, DM or @mention       | file in a DM     | button                | bot token, signing secret                   |
| Teams       | chat with the bot                | image attachment | Adaptive Card button  | app ID, password, tenant (+ catalog app ID) |
| KakaoWork   | "질문하기" button → modal         | —                | button                | app key, callback token                     |
| NAVER WORKS | chat with the bot                | image or file    | button (postback)     | client ID/secret, service account + key,    |
|             |                                  |                  |                       | bot ID, bot secret                          |

The settings live in Settings → Chat apps (secrets encrypted in the database, per company when several companies share
the server) or, for a single company, in .env (SLACK_*, TEAMS_*, KAKAOWORK_*, NAVERWORKS_*); Settings win.

Requests from the platforms are verified: Slack's HMAC signature (v0) with a 5-minute window, the Bot Framework's signed
JWT (keys from its OpenID metadata, audience = the app ID), NAVER WORKS' HMAC signature (X-WORKS-Signature, the bot
secret), and for KakaoWork a secret token in the callback URL (KakaoWork signs nothing).
"""
import base64
import hashlib
import hmac
import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import jwt

from . import ai, config, db, i18n, kb, net, services, tenancy

log = logging.getLogger("infraflow.chat")


APPS = {   # platform → (field, .env setting, secret)
    "slack": [("bot_token", "SLACK_BOT_TOKEN", True), ("signing_secret", "SLACK_SIGNING_SECRET", True)],
    "teams": [("app_id", "TEAMS_APP_ID", False), ("app_password", "TEAMS_APP_PASSWORD", True), ("tenant_id", "TEAMS_TENANT_ID", False),
              ("catalog_app_id", "TEAMS_CATALOG_APP_ID", False)],
    "kakaowork": [("app_key", "KAKAOWORK_APP_KEY", True), ("callback_token", "KAKAOWORK_CALLBACK_TOKEN", True)],
    "naverworks": [("client_id", "NAVERWORKS_CLIENT_ID", False), ("client_secret", "NAVERWORKS_CLIENT_SECRET", True),
                   ("service_account", "NAVERWORKS_SERVICE_ACCOUNT", False), ("private_key", "NAVERWORKS_PRIVATE_KEY", True),
                   ("bot_id", "NAVERWORKS_BOT_ID", False), ("bot_secret", "NAVERWORKS_BOT_SECRET", True)],
}
REQUIRED = {"slack": ("bot_token", "signing_secret"), "teams": ("app_id", "app_password"), "kakaowork": ("app_key", "callback_token"),
            "naverworks": ("client_id", "client_secret", "service_account", "private_key", "bot_id", "bot_secret")}
DEFAULTS = {("teams", "tenant_id"): "botframework.com"}
CACHE_SECONDS = 30
_stored: dict = {}            # company → (settings as stored, read at)


def _secret(platform, field) -> bool:
    return next(sec for f, _, sec in APPS[platform] if f == field)


def stored() -> dict:
    k = tenancy.key()
    hit = _stored.get(k)
    if hit and time.monotonic() - hit[1] < CACHE_SECONDS:
        return hit[0]
    try:
        val = db.get_setting("chat_apps", {}) or {}
    except Exception:  # noqa: BLE001 — no database (unit use)
        val = {}
    _stored[k] = (val, time.monotonic())
    return val


def setting(platform: str, field: str) -> str:
    """A chat app's setting: Settings → Chat apps first (secrets kept encrypted), then .env — but never the server's .env
    for a company on a shared installation (each company connects its own workspace)."""
    v = (stored().get(platform) or {}).get(field)
    if v:
        if _secret(platform, field):
            from . import sso
            return sso.unseal(v) or ""
        return v
    if not tenancy.multi():
        env = next(e for f, e, _ in APPS[platform] if f == field)
        v = getattr(config, env, "") or ""
        if v:
            return v
    return DEFAULTS.get((platform, field), "")


def save(platform: str, values: dict, clear: bool = False) -> dict:
    """Store a chat app's settings (Settings → Chat apps). Secrets are encrypted; a secret left empty keeps the stored one."""
    from . import sso
    allp = dict(stored())
    cur = {} if clear else dict(allp.get(platform) or {})
    for f, _, secret in APPS[platform]:
        if f not in values:
            continue
        v = (values.get(f) or "").strip()
        if secret:
            if v:
                cur[f] = sso.seal(v)
        elif v:
            cur[f] = v[:400]
        else:
            cur.pop(f, None)
    allp[platform] = cur
    db.set_setting("chat_apps", allp)
    _stored.pop(tenancy.key(), None)
    return describe(platform)


def describe(platform: str) -> dict:
    """What Settings shows: per field whether it is set and where from; values of non-secret fields only."""
    mine = stored().get(platform) or {}
    out = {}
    for f, env, secret in APPS[platform]:
        if mine.get(f):
            src = "settings"
        elif not tenancy.multi() and getattr(config, env, ""):
            src = "env"
        else:
            src = ""
        out[f] = {"set": bool(src), "from": src, "value": "" if secret else (setting(platform, f) if src else "")}
    return out


def configured() -> list:
    return [p for p in APPS if all(setting(p, f) for f in REQUIRED[p])]


def _http(url, data=None, headers=None, method=None, form=False):
    body = None if data is None else (urllib.parse.urlencode(data).encode() if form else json.dumps(data, ensure_ascii=False).encode())
    h = {"Content-Type": "application/x-www-form-urlencoded" if form else "application/json; charset=utf-8", **(headers or {})}
    req = urllib.request.Request(url, data=body, headers=h, method=method or ("POST" if data is not None else "GET"))
    with net.urlopen(req, timeout=15) as r:
        raw = r.read()
    return json.loads(raw) if raw[:1] in (b"{", b"[") else {}


def link(platform, external_id, email=None, ref=None):
    """The InfraFlow user behind a chat account (matched once by e-mail, then remembered)."""
    row = db.q1("SELECT * FROM chat_links WHERE platform=? AND external_id=?", platform, str(external_id))
    if row and not email:
        u = db.q1("SELECT * FROM users WHERE id=? AND active=1", row["user_id"])
        if u and ref:
            db.ex("UPDATE chat_links SET ref=? WHERE platform=? AND external_id=?", json.dumps(ref), platform, str(external_id))
        return u
    if not email:
        return None
    u = db.q1("SELECT * FROM users WHERE email=? AND active=1", email.strip().lower())
    if not u:
        return None
    db.ex("INSERT OR REPLACE INTO chat_links(platform, external_id, user_id, ref, created_at) VALUES(?,?,?,?,?)",
          platform, str(external_id), u["id"], json.dumps(ref or {}), db.now_s())
    return u


def full_user(u):
    from . import auth
    return auth.load_user(u["id"])


# ---------------------------------------------------------------- what the bots do
def answer(question: str, user) -> dict:
    """The same answer as Ask AI (sections cited, policy quotes when the AI is off), stored as a question like any other."""
    from .api.ask import ask_prompt, source_list
    from . import followup
    q = question.strip()[:1000]
    root = followup.recent_root(user["id"])
    history = followup.turns(user["id"], root)
    r, query, _ = followup.retrieve(q, history, kb.retrieve, kb.OFFLINE_CONFIDENCE)
    text, provider, model, ms = None, "rules", "", 0
    if ai.active() != "offline":
        try:
            text, provider, ms, model = ai.complete(ask_prompt(q, r["chunks"], history), (), False, 700, user["id"], interactive=True)
        except ai.AIError:
            provider = "fallback"
    if text is None:
        text = kb.extractive_answer(query, r) or kb.not_found()
    found = not kb.NOT_FOUND_RE.search(text)
    sources = source_list(r["chunks"], text, r) if found else []
    db.insert("questions", user_id=user["id"], department_id=user["department_id"], text=q, answer=text,
              sources=json.dumps([{k: s[k] for k in ("ref", "title", "doc", "kind")} for s in sources], ensure_ascii=False),
              topic=(r["topic"] if found and r["topic"] else ("gap" if not found else "other")), found=1 if found else 0,
              provider=model or provider, latency_ms=ms, created_at=db.now_s(), thread_id=root, query=query if query != q else None)
    refs = ", ".join(f"{s['ref']} {s['title']}" for s in sources[:3])
    return {"text": text, "refs": refs, "found": found}


def receipt(data_url: str, user) -> dict:
    """A forwarded receipt: read, checked and saved to the person's receipt inbox."""
    from .api.receipts import read_file
    fields, extra, source, name, h = read_file(data_url, user)
    eid = services.save_expense(user, fields, extra, receipt=name, receipt_hash=h, source=f"{source} · chat"[:80])
    e = db.q1("SELECT * FROM expenses WHERE id=?", eid)
    from . import rules
    checks = rules.localize(db.jload(e["checks"], []))
    probs = [c for c in checks if c["sev"] in ("error", "warn")]
    return {"id": eid, "fields": fields, "problems": [f"{c['text']} ({c['ref']})" for c in probs][:4]}


def open_approval(user_id, rid):
    return db.q1("SELECT * FROM approvals WHERE report_id=? AND approver_id=? AND decision IS NULL ORDER BY id DESC LIMIT 1", rid, user_id)


def approve(user, approval_id, via):
    """One click in a chat app: only the approver the step waits for, only while it waits."""
    a = db.q1("SELECT * FROM approvals WHERE id=?", int(approval_id))
    if not a or a["approver_id"] != user["id"]:
        return "not_yours"
    if a["decision"]:
        return "already"
    r = db.q1("SELECT * FROM reports WHERE id=?", a["report_id"])
    if not r or r["status"] != "submitted":
        return "already"
    services.decide(a, full_user(user), "approve", "")
    db.audit(user["id"], "approve", "report", r["id"], f"step {a['step']} ({a['label']}) via {via}")
    return "ok"


WORDS = {
    "approve": {"en": "Approve", "ko": "승인", "zh": "批准"},
    "open": {"en": "Open in InfraFlow", "ko": "InfraFlow에서 열기", "zh": "在 InfraFlow 中打开"},
    "rec": {"en": "AI recommendation", "ko": "AI 권고", "zh": "AI 建议"},
    "rec_approve": {"en": "approve", "ko": "승인", "zh": "批准"}, "rec_review": {"en": "review", "ko": "검토", "zh": "复核"},
    "rec_return": {"en": "return", "ko": "반려", "zh": "退回"},
    "comment": {"en": "To return or reject, open it: a comment is needed.", "ko": "반려·부결은 앱에서 의견과 함께 하세요.", "zh": "退回或驳回请在应用中填写意见。"},
    "ok": {"en": "Approved ✓ by {name}", "ko": "{name} 승인 완료 ✓", "zh": "{name} 已批准 ✓"},
    "already": {"en": "This step was already decided.", "ko": "이미 처리된 결재입니다.", "zh": "该审批步骤已处理。"},
    "not_yours": {"en": "This approval is not waiting for you.", "ko": "귀하의 결재 차례가 아닙니다.", "zh": "这一步不是由你审批。"},
    "unknown": {"en": "Your chat account is not linked to InfraFlow: the e-mail address here must be the one you sign in with.",
                "ko": "채팅 계정이 InfraFlow와 연결되지 않았습니다: 이곳의 이메일 주소가 로그인 이메일과 같아야 합니다.",
                "zh": "你的聊天账号未与 InfraFlow 关联：这里的邮箱必须与登录邮箱一致。"},
    "sources": {"en": "Sources", "ko": "출처", "zh": "来源"},
    "saved": {"en": "Saved to your receipt inbox: {m} · {d} · {t} {c}.", "ko": "영수증 보관함에 저장: {m} · {d} · {t} {c}.", "zh": "已存入收据箱：{m} · {d} · {t} {c}。"},
    "clean": {"en": "All checks passed.", "ko": "모든 검사를 통과했습니다.", "zh": "全部检查通过。"},
    "ask": {"en": "Ask a policy question", "ko": "질문하기", "zh": "提问"},
    "thinking": {"en": "Looking it up in the policy…", "ko": "정책에서 찾는 중…", "zh": "正在查阅政策…"},
    "file_type": {"en": "Please send the receipt as a photo (JPG, PNG, WebP) or a PDF.", "ko": "영수증은 사진(JPG, PNG, WebP)이나 PDF로 보내 주세요.",
                  "zh": "请以照片（JPG、PNG、WebP）或 PDF 发送收据。"},
}


def w(key, lang, **vals):
    return WORDS[key].get(lang, WORDS[key]["en"]).format(**vals)


def card_for(nid):
    """What a notification says in chat: subject, body, and for an approval the open step and the AI's recommendation."""
    n = db.q1("SELECT * FROM notifications WHERE id=?", nid)
    if not n:
        return None
    u = db.q1("SELECT * FROM users WHERE id=?", n["user_id"])
    lang = (u or {}).get("lang") or "en"
    from . import notify
    subject, body = notify.localized(n["kind"], db.jload(n["vals"], {}) or {}, lang)
    base = tenancy.app_url()
    url = f"{base}/#{n['link']}" if base and n["link"] else ""
    card = {"user": u, "lang": lang, "subject": subject, "body": body, "url": url, "approval": None, "rec": None}
    m = re.match(r"^/reports/(\d+)", n["link"] or "")
    if n["kind"] in ("approval_needed", "escalated", "reminder") and m:
        a = open_approval(n["user_id"], int(m.group(1)))
        r = db.q1("SELECT ai_rec FROM reports WHERE id=?", int(m.group(1)))
        if a:
            card["approval"] = a["id"]
            card["rec"] = w(f"rec_{(r or {}).get('ai_rec') or 'review'}", lang) if r and r.get("ai_rec") else None
    return card


def push(nid):
    """A new notification goes to each chat app the person is linked to (best effort, never raises)."""
    for p in configured():
        try:
            PUSH[p](nid)
        except Exception as e:  # noqa: BLE001
            log.warning("chat push to %s failed: %s", p, e)


def push_async(nid):
    if configured():
        tenancy.spawn(push, nid)


# ================================================================ Slack
def slack_verify(headers, body: bytes) -> bool:
    ts, sig = headers.get("x-slack-request-timestamp", ""), headers.get("x-slack-signature", "")
    if not ts.isdigit() or abs(time.time() - int(ts)) > 300:
        return False
    secret = setting("slack", "signing_secret")
    if not secret:
        return False
    want = "v0=" + hmac.new(secret.encode(), f"v0:{ts}:".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, sig)


def slack(method, data=None, get=False):
    url = f"{config.SLACK_API_URL.rstrip('/')}/{method}"
    h = {"Authorization": f"Bearer {setting('slack', 'bot_token')}"}
    if get:
        return _http(f"{url}?{urllib.parse.urlencode(data or {})}", headers=h)
    return _http(url, data or {}, h)


def slack_user(slack_id):
    u = link("slack", slack_id)
    if u:
        return u
    d = slack("users.info", {"user": slack_id}, get=True)
    email = ((d.get("user") or {}).get("profile") or {}).get("email")
    return link("slack", slack_id, email) if d.get("ok") and email else None


def slack_id_for(user):
    row = db.q1("SELECT external_id FROM chat_links WHERE platform='slack' AND user_id=?", user["id"])
    if row:
        return row["external_id"]
    d = slack("users.lookupByEmail", {"email": user["email"]}, get=True)
    sid = (d.get("user") or {}).get("id") if d.get("ok") else None
    if sid:
        link("slack", sid, user["email"])
    return sid


def slack_answer_blocks(a, lang):
    blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": a["text"][:2900]}}]
    if a["refs"]:
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": f"{w('sources', lang)}: {a['refs']}"}]})
    return blocks


def slack_push(nid):
    c = card_for(nid)
    if not c or not c["user"]:
        return
    sid = slack_id_for(c["user"])
    if not sid:
        return
    blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": f"*{c['subject']}*\n{c['body']}"[:2900]}}]
    if c["rec"]:
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": f"{w('rec', c['lang'])}: *{c['rec']}* · {w('comment', c['lang'])}"}]})
    actions = []
    if c["approval"]:
        actions.append({"type": "button", "style": "primary", "text": {"type": "plain_text", "text": w("approve", c["lang"])},
                        "action_id": "infraflow_approve", "value": f"approve:{c['approval']}"})
    if c["url"]:
        actions.append({"type": "button", "text": {"type": "plain_text", "text": w("open", c["lang"])}, "url": c["url"], "action_id": "infraflow_open"})
    if actions:
        blocks.append({"type": "actions", "elements": actions})
    slack("chat.postMessage", {"channel": sid, "text": c["subject"], "blocks": blocks})


# ================================================================ Microsoft Teams (Bot Framework)
_teams = {"meta": None, "keys": None}          # the Bot Framework's signing keys (the same for every bot)
_tokens: dict = {}                              # (app ID, scope) → (token, expires)


def teams_verify(auth_header: str, activity: dict) -> bool:
    """The Bot Connector's JWT: signed with a key from its OpenID metadata, issuer api.botframework.com, audience = our app ID,
    and the serviceUrl claim equal to the activity's (so a token for one service cannot be replayed to point us elsewhere)."""
    if not auth_header.startswith("Bearer "):
        return False
    token = auth_header[7:]
    try:
        if not _teams["meta"] or time.time() - _teams["meta"]["_at"] > 86400:
            meta = _http(config.TEAMS_OPENID_URL)
            meta["_at"] = time.time()
            _teams["meta"], _teams["keys"] = meta, None
        kid = jwt.get_unverified_header(token).get("kid")
        for attempt in (0, 1):
            if not _teams["keys"] or attempt:
                _teams["keys"] = _http(_teams["meta"]["jwks_uri"]).get("keys", [])
            k = next((x for x in _teams["keys"] if x.get("kid") == kid), None)
            if k:
                break
        if not k:
            return False
        claims = jwt.decode(token, jwt.PyJWK(k).key, algorithms=["RS256"], audience=setting("teams", "app_id"),
                            issuer=config.TEAMS_ISSUER, leeway=300, options={"require": ["exp"]})
        return claims.get("serviceurl", claims.get("serviceUrl")) in (None, activity.get("serviceUrl"))
    except Exception as e:  # noqa: BLE001
        log.warning("Teams token rejected: %s", e)
        return False


def teams_token(scope="https://api.botframework.com/.default"):
    """The bot's access token (client credentials) for the Bot Connector, or for Microsoft Graph when installing."""
    app = setting("teams", "app_id")
    hit = _tokens.get((app, scope))
    if hit and time.time() < hit[1] - 120:
        return hit[0]
    d = _http(config.TEAMS_TOKEN_URL or f"https://login.microsoftonline.com/{setting('teams', 'tenant_id')}/oauth2/v2.0/token",
              {"grant_type": "client_credentials", "client_id": app, "client_secret": setting("teams", "app_password"), "scope": scope}, form=True)
    _tokens[(app, scope)] = (d["access_token"], time.time() + int(d.get("expires_in") or 3600))
    return d["access_token"]


GRAPH_SCOPE = "https://graph.microsoft.com/.default"


def teams_install(email: str) -> str:
    """Install the company's Teams app for one person through Microsoft Graph, so the bot can reach them before they ever
    open a chat with it (Teams then tells the bot, and the conversation is remembered). Needs the app in the company's
    app catalog (its ID: catalog_app_id) and the Graph application permissions TeamsAppInstallation.ReadWriteSelfForUser.All
    and User.Read.All, granted by the company's Microsoft 365 administrator. Returns installed | already | not_found | error."""
    catalog = setting("teams", "catalog_app_id")
    graph = config.TEAMS_GRAPH_URL.rstrip("/")
    body = {"teamsApp@odata.bind": f"{graph}/appCatalogs/teamsApps/{catalog}"}
    req = urllib.request.Request(f"{graph}/users/{urllib.parse.quote(email)}/teamwork/installedApps", method="POST",
                                 data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {teams_token(GRAPH_SCOPE)}"})
    try:
        with net.urlopen(req, timeout=20):
            return "installed"
    except urllib.error.HTTPError as e:
        if e.code == 409:
            return "already"
        if e.code == 404:
            return "not_found"
        log.warning("Teams install for %s: HTTP %s %s", email, e.code, e.read()[:200])
        return "error"
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        log.warning("Teams install for %s: %s", email, e)
        return "error"


def teams_install_all() -> dict:
    """Settings → Chat apps → Teams → Install for everyone: every active person, by their sign-in e-mail."""
    out = {"installed": 0, "already": 0, "not_found": 0, "error": 0}
    for u in db.q("SELECT email FROM users WHERE active=1 ORDER BY id"):
        out[teams_install(u["email"])] += 1
        if out["error"] >= 5 and not out["installed"] and not out["already"]:
            break                                     # the permission is missing: stop instead of failing for everyone
    return out


def teams_send(service_url, conversation_id, activity, reply_to=None):
    base = service_url.rstrip("/") + f"/v3/conversations/{urllib.parse.quote(conversation_id, safe='')}/activities"
    if reply_to:
        base += f"/{urllib.parse.quote(reply_to, safe='')}"
    return _http(base, activity, {"Authorization": f"Bearer {teams_token()}"})


def teams_user(activity):
    frm, conv = activity.get("from") or {}, activity.get("conversation") or {}
    ref = {"serviceUrl": activity.get("serviceUrl"), "conversation": conv.get("id"), "user": frm.get("id")}
    u = link("teams", frm.get("aadObjectId") or frm.get("id"), ref=ref if conv.get("conversationType") in (None, "personal") else None)
    if u:
        return u
    m = _http(activity["serviceUrl"].rstrip("/") + f"/v3/conversations/{urllib.parse.quote(conv['id'], safe='')}/members/{urllib.parse.quote(frm['id'], safe='')}",
              headers={"Authorization": f"Bearer {teams_token()}"})
    email = m.get("email") or m.get("userPrincipalName")
    return link("teams", frm.get("aadObjectId") or frm.get("id"), email, ref) if email else None


def teams_card(c):
    body = [{"type": "TextBlock", "text": c["subject"], "weight": "Bolder", "wrap": True}, {"type": "TextBlock", "text": c["body"], "wrap": True}]
    if c["rec"]:
        body.append({"type": "TextBlock", "text": f"{w('rec', c['lang'])}: **{c['rec']}** · {w('comment', c['lang'])}", "wrap": True, "isSubtle": True})
    actions = []
    if c["approval"]:
        actions.append({"type": "Action.Submit", "title": w("approve", c["lang"]), "style": "positive",
                        "data": {"infraflow": "approve", "approval": c["approval"]}})
    if c["url"]:
        actions.append({"type": "Action.OpenUrl", "title": w("open", c["lang"]), "url": c["url"]})
    return {"type": "message", "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "content": {
        "type": "AdaptiveCard", "version": "1.4", "$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "body": body, "actions": actions}}]}


def teams_push(nid):
    c = card_for(nid)
    if not c or not c["user"]:
        return
    row = db.q1("SELECT ref FROM chat_links WHERE platform='teams' AND user_id=?", c["user"]["id"])
    ref = db.jload(row["ref"], {}) if row else {}
    if not ref.get("serviceUrl") or not ref.get("conversation"):
        return                                           # the person has not opened a chat with the bot yet
    teams_send(ref["serviceUrl"], ref["conversation"], teams_card(c))


def teams_handle(activity):
    """Runs after the 200 reply: answer, save a receipt, or approve (the card's button sends a message with a value)."""
    u = teams_user(activity)
    lang = "en"
    reply = lambda text: teams_send(activity["serviceUrl"], activity["conversation"]["id"], {"type": "message", "text": text}, activity.get("id"))
    if not u:
        return reply(w("unknown", lang))
    lang = u.get("lang") or "en"
    i18n.set_lang(lang)
    v = activity.get("value") or {}
    if v.get("infraflow") == "approve":
        res = approve(u, v.get("approval"), "Microsoft Teams")
        return reply(w("ok", lang, name=u["name"]) if res == "ok" else w(res, lang))
    files = [a for a in activity.get("attachments") or [] if str(a.get("contentType", "")).startswith(("image/", "application/pdf"))
             or a.get("contentType") == "application/vnd.microsoft.teams.file.download.info"]
    if files:
        f = files[0]
        url = (f.get("content") or {}).get("downloadUrl") or f.get("contentUrl")
        ctype, name = f.get("contentType", ""), (f.get("name") or "").lower()
        if "pdf" in ctype or name.endswith(".pdf"):
            mime = "application/pdf"
        elif ctype.startswith("image/"):
            mime = ctype
        else:
            mime = "image/png" if name.endswith(".png") else "image/jpeg"
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {teams_token()}"} if "botframework" in url or "trafficmanager" in url else {})
        with net.urlopen(req, timeout=20) as r:
            raw = r.read(12_000_000)
        rec = receipt(f"data:{mime};base64," + base64.b64encode(raw).decode(), full_user(u))
        f2 = rec["fields"]
        return reply(w("saved", lang, m=f2["merchant"] or "—", d=f2["date"], t=f"{f2['total']:,.0f}", c=f2["currency"]) + "\n\n" +
                     ("\n".join("⚠ " + p for p in rec["problems"]) or w("clean", lang)))
    text = re.sub(r"<at>[^<]*</at>", "", activity.get("text") or "").strip()
    if text:
        a = answer(text, full_user(u))
        return reply(a["text"] + (f"\n\n{w('sources', lang)}: {a['refs']}" if a["refs"] else ""))


# ================================================================ KakaoWork
def kakaowork(method, data=None, get=False):
    url = f"{config.KAKAOWORK_API_URL.rstrip('/')}/v1/{method}"
    h = {"Authorization": f"Bearer {setting('kakaowork', 'app_key')}"}
    if get:
        return _http(f"{url}?{urllib.parse.urlencode(data or {})}", headers=h)
    return _http(url, data or {}, h)


def kakaowork_user(kw_user_id):
    u = link("kakaowork", kw_user_id)
    if u:
        return u
    d = kakaowork("users.info", {"user_id": kw_user_id}, get=True)
    usr = d.get("user") or {}
    emails = usr.get("emails") or ([usr["email"]] if usr.get("email") else [])
    for e in emails:
        u = link("kakaowork", kw_user_id, e)
        if u:
            return u
    return None


def kakaowork_send(email, text, blocks):
    return kakaowork("messages.send_by_email", {"email": email, "text": text[:500], "blocks": blocks})


def kakaowork_blocks(c):
    blocks = [{"type": "header", "text": c["subject"][:60], "style": "blue"}, {"type": "text", "text": c["body"][:1000], "markdown": False}]
    if c["rec"]:
        blocks.append({"type": "description", "term": w("rec", c["lang"]), "content": {"type": "text", "text": c["rec"]}, "accent": True})
    if c["approval"]:
        blocks.append({"type": "button", "text": w("approve", c["lang"]), "style": "primary", "action_type": "submit_action",
                       "action_name": "approve", "value": f"approve:{c['approval']}"})
    if c["url"]:
        blocks.append({"type": "button", "text": w("open", c["lang"]), "style": "default", "action_type": "open_system_browser", "value": c["url"]})
    blocks.append({"type": "button", "text": w("ask", c["lang"]), "style": "default", "action_type": "call_modal", "value": "ask"})
    return blocks


def kakaowork_push(nid):
    c = card_for(nid)
    if not c or not c["user"]:
        return
    kakaowork_send(c["user"]["email"], c["subject"], kakaowork_blocks(c))


# ================================================================ NAVER WORKS (API 2.0)
def naverworks_verify(body: bytes, signature: str, bot_id: str = "") -> bool:
    """X-WORKS-Signature: base64 of the HMAC-SHA256 of the raw body, keyed with the bot secret (and the bot it was sent to)."""
    secret = setting("naverworks", "bot_secret")
    if not secret or not signature or (bot_id and str(bot_id) != str(setting("naverworks", "bot_id"))):
        return False
    want = base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()
    return hmac.compare_digest(want, signature.strip())


def naverworks_token():
    """A service-account token: a JWT (iss = client ID, sub = service account, RS256 with its private key) exchanged at
    the authorization server (JWT bearer grant), kept until shortly before it expires."""
    cid = setting("naverworks", "client_id")
    hit = _tokens.get(("naverworks", cid))
    if hit and time.time() < hit[1] - 120:
        return hit[0]
    now = int(time.time())
    assertion = jwt.encode({"iss": cid, "sub": setting("naverworks", "service_account"), "iat": now, "exp": now + 3600},
                           setting("naverworks", "private_key").replace("\\n", "\n"), algorithm="RS256")
    d = _http(config.NAVERWORKS_AUTH_URL, {"assertion": assertion, "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                           "client_id": cid, "client_secret": setting("naverworks", "client_secret"),
                                           "scope": "bot user.read"}, form=True)
    _tokens[("naverworks", cid)] = (d["access_token"], time.time() + int(d.get("expires_in") or 3600))
    return d["access_token"]


def naverworks(path, data=None):
    return _http(f"{config.NAVERWORKS_API_URL.rstrip('/')}{path}", data, {"Authorization": f"Bearer {naverworks_token()}"})


def naverworks_user(nw_user_id):
    u = link("naverworks", nw_user_id)
    if u:
        return u
    d = naverworks(f"/users/{urllib.parse.quote(str(nw_user_id), safe='')}")
    email = d.get("email")
    return link("naverworks", nw_user_id, email) if email else None


def naverworks_id_for(user):
    row = db.q1("SELECT external_id FROM chat_links WHERE platform='naverworks' AND user_id=?", user["id"])
    if row:
        return row["external_id"]
    try:
        d = naverworks(f"/users/{urllib.parse.quote(user['email'], safe='@')}")   # the directory accepts the sign-in e-mail
    except urllib.error.HTTPError:
        return None
    if d.get("userId"):
        link("naverworks", d["userId"], user["email"])
    return d.get("userId")


def naverworks_send(nw_user_id, content):
    return naverworks(f"/bots/{urllib.parse.quote(str(setting('naverworks', 'bot_id')), safe='')}/users/"
                      f"{urllib.parse.quote(str(nw_user_id), safe='')}/messages", {"content": content})


def naverworks_card(c):
    text = f"{c['subject']}\n{c['body']}" + (f"\n{w('rec', c['lang'])}: {c['rec']} · {w('comment', c['lang'])}" if c["rec"] else "")
    actions = []
    if c["approval"]:
        label = w("approve", c["lang"])
        actions.append({"type": "message", "label": label[:20], "text": label, "postback": f"approve:{c['approval']}"})
    if c["url"]:
        actions.append({"type": "uri", "label": w("open", c["lang"])[:20], "uri": c["url"]})
    return {"type": "button_template", "contentText": text[:1000], "actions": actions} if actions else {"type": "text", "text": text[:2000]}


def naverworks_push(nid):
    c = card_for(nid)
    if not c or not c["user"]:
        return
    uid = naverworks_id_for(c["user"])
    if uid:
        naverworks_send(uid, naverworks_card(c))


def naverworks_handle(ev):
    """A message (text, image, file), a tapped button (the message action's postback) or a postback event."""
    uid = (ev.get("source") or {}).get("userId")
    if not uid:
        return
    u = naverworks_user(uid)
    say = lambda text: naverworks_send(uid, {"type": "text", "text": text[:2000]})
    if not u:
        return say(w("unknown", "en"))
    lang = u.get("lang") or "ko"
    i18n.set_lang(lang)
    content = ev.get("content") or {}
    post = ev.get("data") if ev.get("type") == "postback" else content.get("postback")
    if post and str(post).startswith("approve:"):
        res = approve(u, str(post).split(":", 1)[1], "NAVER WORKS")
        return say(w("ok", lang, name=u["name"]) if res == "ok" else w(res, lang))
    if content.get("type") in ("image", "file") and content.get("fileId"):
        url = (f"{config.NAVERWORKS_API_URL.rstrip('/')}/bots/{urllib.parse.quote(str(setting('naverworks', 'bot_id')), safe='')}"
               f"/attachments/{urllib.parse.quote(content['fileId'], safe='')}")
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {naverworks_token()}"})
        with net.urlopen(req, timeout=20) as r:              # answered with a redirect to the file: followed
            raw = r.read(12_000_000)
        from .api.receipts import image_kind
        kind = "pdf" if raw.startswith(b"%PDF") else image_kind(raw)
        if not kind:
            return say(w("file_type", lang))
        mime = "application/pdf" if kind == "pdf" else f"image/{'jpeg' if kind == 'jpg' else kind}"
        rec = receipt(f"data:{mime};base64," + base64.b64encode(raw).decode(), full_user(u))
        f2 = rec["fields"]
        return say(w("saved", lang, m=f2["merchant"] or "—", d=f2["date"], t=f"{f2['total']:,.0f}", c=f2["currency"]) + "\n" +
                   ("\n".join("⚠ " + p for p in rec["problems"]) or w("clean", lang)))
    text = (content.get("text") or "").strip() if content.get("type") == "text" else ""
    if text:
        a = answer(text, full_user(u))
        return say(a["text"] + (f"\n\n{w('sources', lang)}: {a['refs']}" if a["refs"] else ""))


PUSH = {"slack": slack_push, "teams": teams_push, "kakaowork": kakaowork_push, "naverworks": naverworks_push}
