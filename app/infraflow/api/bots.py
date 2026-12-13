"""Chat app endpoints (chat.py explains what the bots do). Each answers the platform at once and does the work in the
background, because Slack waits 3 seconds and the Bot Framework 15 at most; the answer is posted back when it is ready."""
import base64
import json
import urllib.parse
import urllib.request

from starlette.responses import JSONResponse, Response

from .. import auth, chat, config, i18n, tenancy
from .common import R


def _bg(fn, *a):
    tenancy.spawn(_safe, fn, *a)


def _safe(fn, *a):
    try:
        fn(*a)
    except Exception:  # noqa: BLE001
        chat.log.exception("chat bot work failed")


# ---------------------------------------------------------------- Slack
def _slack_ok(request, body):
    return "slack" in chat.configured() and chat.slack_verify({k.lower(): v for k, v in request.headers.items()}, body)


def _post_json(url, data):
    req = urllib.request.Request(url, data=json.dumps(data, ensure_ascii=False).encode(), headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=15).read()


async def slack_command(request):
    """/infraflow <question> — answered privately (only the asker sees it)."""
    body = await request.body()
    if not _slack_ok(request, body):
        return Response("invalid signature", 401)
    f = dict(urllib.parse.parse_qsl(body.decode()))
    question, url = (f.get("text") or "").strip(), f.get("response_url")

    def work():
        u = chat.slack_user(f.get("user_id"))
        if not u:
            return _post_json(url, {"response_type": "ephemeral", "text": chat.w("unknown", "en")})
        lang = u.get("lang") or "en"
        i18n.set_lang(lang)
        a = chat.answer(question, chat.full_user(u))
        _post_json(url, {"response_type": "ephemeral", "replace_original": True, "text": a["text"][:2900], "blocks": chat.slack_answer_blocks(a, lang)})
    if not question:
        return JSONResponse({"response_type": "ephemeral", "text": "/infraflow What is the hotel limit in Tokyo?"})
    _bg(work)
    return JSONResponse({"response_type": "ephemeral", "text": chat.w("thinking", "en")})


async def slack_events(request):
    """Events API: a direct message or an @mention is answered in its thread; a file in a DM becomes a checked receipt."""
    body = await request.body()
    d = json.loads(body or b"{}")
    if d.get("type") == "url_verification":                       # Slack checks the URL once, signed like any request
        return JSONResponse({"challenge": d.get("challenge")}) if _slack_ok(request, body) else Response("invalid signature", 401)
    if not _slack_ok(request, body):
        return Response("invalid signature", 401)
    if request.headers.get("x-slack-retry-num"):                    # Slack retries when we were slow: the first one is being handled
        return Response("", 200)
    ev = d.get("event") or {}
    if ev.get("bot_id") or ev.get("subtype") in ("bot_message", "message_changed", "message_deleted"):
        return Response("", 200)
    if ev.get("type") == "app_mention" or (ev.get("type") == "message" and ev.get("channel_type") == "im"):
        _bg(_slack_event, ev)
    return Response("", 200)


def _slack_event(ev):
    u = chat.slack_user(ev.get("user"))
    thread = ev.get("thread_ts") or ev.get("ts")
    say = lambda text, blocks=None: chat.slack("chat.postMessage", {"channel": ev["channel"], "thread_ts": thread, "text": text[:2900],
                                                                   **({"blocks": blocks} if blocks else {})})
    if not u:
        return say(chat.w("unknown", "en"))
    lang = u.get("lang") or "en"
    i18n.set_lang(lang)
    files = [f for f in ev.get("files") or [] if str(f.get("mimetype", "")).startswith(("image/", "application/pdf"))]
    if files:
        f = files[0]
        req = urllib.request.Request(f["url_private_download"] if f.get("url_private_download") else f["url_private"],
                                     headers={"Authorization": f"Bearer {chat.setting('slack', 'bot_token')}"})
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read(12_000_000)
        rec = chat.receipt(f"data:{f['mimetype']};base64," + base64.b64encode(raw).decode(), chat.full_user(u))
        fl = rec["fields"]
        return say(chat.w("saved", lang, m=fl["merchant"] or "—", d=fl["date"], t=f"{fl['total']:,.0f}", c=fl["currency"]) + "\n" +
                   ("\n".join("⚠ " + p for p in rec["problems"]) or chat.w("clean", lang)))
    text = " ".join(w for w in (ev.get("text") or "").split() if not (w.startswith("<@") and w.endswith(">"))).strip()
    if text:
        a = chat.answer(text, chat.full_user(u))
        say(a["text"], chat.slack_answer_blocks(a, lang))


async def slack_interactive(request):
    """The Approve button on an approval card."""
    body = await request.body()
    if not _slack_ok(request, body):
        return Response("invalid signature", 401)
    p = json.loads(dict(urllib.parse.parse_qsl(body.decode())).get("payload") or "{}")
    act = next((a for a in p.get("actions") or [] if a.get("action_id") == "infraflow_approve"), None)
    if p.get("type") != "block_actions" or not act:
        return Response("", 200)

    def work():
        u = chat.slack_user((p.get("user") or {}).get("id"))
        lang = (u or {}).get("lang") or "en"
        res = chat.approve(u, act["value"].split(":", 1)[1], "Slack") if u else "unknown"
        text = chat.w("ok", lang, name=u["name"]) if res == "ok" else chat.w(res, lang)
        blocks = [b for b in (p.get("message") or {}).get("blocks") or [] if b.get("type") != "actions"]
        _post_json(p["response_url"], {"replace_original": res == "ok", "text": text,
                                       "blocks": blocks + [{"type": "context", "elements": [{"type": "mrkdwn", "text": text}]}]})
    _bg(work)
    return Response("", 200)


# ---------------------------------------------------------------- Microsoft Teams
async def teams_messages(request):
    if "teams" not in chat.configured():
        return Response("", 404)
    body = await request.body()
    try:
        activity = json.loads(body or b"{}")
    except ValueError:
        return Response("bad request", 400)
    if not chat.teams_verify(request.headers.get("authorization", ""), activity):
        return Response("unauthorized", 401)
    if activity.get("type") == "message":
        _bg(chat.teams_handle, activity)
    elif activity.get("type") in ("conversationUpdate", "installationUpdate"):   # installed (by the person or for everyone):
        _bg(lambda: chat.teams_user(activity))                                     # remember where to reach the person
    return Response("", 200)


# ---------------------------------------------------------------- KakaoWork
def _kw_ok(request):
    tok, want = request.query_params.get("token", ""), chat.setting("kakaowork", "callback_token")
    import hmac
    return "kakaowork" in chat.configured() and bool(want) and hmac.compare_digest(tok, want)


async def kakaowork_request(request):
    """Request URL: the "질문하기" button opens a modal with one question field."""
    if not _kw_ok(request):
        return Response("forbidden", 403)
    return JSONResponse({"view": {"title": "InfraFlow AI", "accept": "보내기", "decline": "취소", "value": "ask",
                                  "blocks": [{"type": "label", "text": "출장·경비 규정에 대해 물어보세요 (한국어, English, 中文).", "markdown": False},
                                             {"type": "input", "name": "question", "required": True, "placeholder": "예: 도쿄 출장 호텔 한도는?"}]}})


async def kakaowork_callback(request):
    """Callback URL: the Approve button (submit_action) and the question modal (submission)."""
    if not _kw_ok(request):
        return Response("forbidden", 403)
    d = json.loads(await request.body() or b"{}")

    def work():
        u = chat.kakaowork_user(d.get("react_user_id"))
        if not u:
            return
        lang = u.get("lang") or "ko"
        i18n.set_lang(lang)
        if d.get("type") == "submit_action" and d.get("action_name") == "approve" and str(d.get("value", "")).startswith("approve:"):
            res = chat.approve(u, d["value"].split(":", 1)[1], "KakaoWork")
            text = chat.w("ok", lang, name=u["name"]) if res == "ok" else chat.w(res, lang)
            chat.kakaowork_send(u["email"], text, [{"type": "text", "text": text, "markdown": False}])
        elif d.get("type") == "submission" and (d.get("actions") or {}).get("question"):
            a = chat.answer(d["actions"]["question"], chat.full_user(u))
            blocks = [{"type": "text", "text": a["text"][:1000], "markdown": False}]
            if a["refs"]:
                blocks.append({"type": "context", "content": {"type": "text", "text": f"{chat.w('sources', lang)}: {a['refs']}"[:300]}})
            chat.kakaowork_send(u["email"], a["text"][:500], blocks)
    _bg(work)
    return JSONResponse({})


# ---------------------------------------------------------------- NAVER WORKS
async def naverworks_callback(request):
    """Callback URL of the bot: messages, files and button taps, signed with the bot secret (X-WORKS-Signature)."""
    if "naverworks" not in chat.configured():
        return Response("", 404)
    body = await request.body()
    if not chat.naverworks_verify(body, request.headers.get("x-works-signature", ""), request.headers.get("x-works-botid", "")):
        return Response("invalid signature", 401)
    try:
        ev = json.loads(body or b"{}")
    except ValueError:
        return Response("bad request", 400)
    if ev.get("type") in ("message", "postback"):
        _bg(chat.naverworks_handle, ev)
    return Response("", 200)


from .common import HTTPError, api, body as read_body, no_demo  # noqa: E402


@api(auth.IT)
async def chat_status(request, user):
    """Settings → Chat apps: which are connected and the addresses to register in each platform's admin console."""
    from .. import db
    if request.method == "PUT":
        no_demo()
        b = await read_body(request)
        if b.get("platform") not in chat.APPS:
            raise HTTPError(400, "Unknown chat app.")
        chat.save(b["platform"], b.get("values") or {}, clear=bool(b.get("clear")))
        db.audit(user["id"], "settings", "chat_app", None, f"{b['platform']}: {'removed' if b.get('clear') else 'settings saved'}")
    host = tenancy.app_url() or f"{request.url.scheme}://{request.headers.get('host')}"
    on = chat.configured()
    linked = {r["platform"]: r["n"] for r in db.q("SELECT platform, COUNT(*) AS n FROM chat_links GROUP BY platform")}
    tok = "?token=…" if chat.setting("kakaowork", "callback_token") else "?token=<callback token>"
    urls = {
        "slack": {"Slash command /infraflow": f"{host}/api/bots/slack/commands", "Event subscriptions": f"{host}/api/bots/slack/events",
                  "Interactivity": f"{host}/api/bots/slack/interactive"},
        "teams": {"Messaging endpoint (Azure Bot)": f"{host}/api/bots/teams/messages"},
        "kakaowork": {"Request URL": f"{host}/api/bots/kakaowork/request{tok}", "Callback URL": f"{host}/api/bots/kakaowork/callback{tok}"},
        "naverworks": {"Callback URL": f"{host}/api/bots/naverworks/callback"},
    }
    names = {"slack": "Slack", "teams": "Microsoft Teams", "kakaowork": "KakaoWork", "naverworks": "NAVER WORKS"}
    return {"platforms": [{"id": p, "name": names[p], "on": p in on, "linked": linked.get(p, 0), "urls": urls[p],
                           "fields": chat.describe(p), "secrets": [f for f, _, sec in chat.APPS[p] if sec],
                           "install": p == "teams" and p in on and bool(chat.setting("teams", "catalog_app_id"))} for p in chat.APPS],
            "editable": not config.DEMO_MODE}


@api(auth.IT)
async def teams_install_all(request, user):
    """Install the company's Teams app for everyone (Microsoft Graph), so approval cards reach people who never opened the bot."""
    no_demo()
    if "teams" not in chat.configured() or not chat.setting("teams", "catalog_app_id"):
        raise HTTPError(400, "Set the Teams app's catalog ID first.")
    from starlette.concurrency import run_in_threadpool
    out = await run_in_threadpool(chat.teams_install_all)
    from .. import db
    db.audit(user["id"], "settings", "chat_app", None, f"Teams app installed for everyone: {out}")
    return out


routes = [
    R("/api/admin/chat", chat_status, ["GET", "PUT"]),
    R("/api/admin/chat/teams/install", teams_install_all, ["POST"]),
    R("/api/bots/naverworks/callback", naverworks_callback, ["POST"]),
    R("/api/bots/slack/commands", slack_command, ["POST"]),
    R("/api/bots/slack/events", slack_events, ["POST"]),
    R("/api/bots/slack/interactive", slack_interactive, ["POST"]),
    R("/api/bots/teams/messages", teams_messages, ["POST"]),
    R("/api/bots/kakaowork/request", kakaowork_request, ["POST"]),
    R("/api/bots/kakaowork/callback", kakaowork_callback, ["POST"]),
]
