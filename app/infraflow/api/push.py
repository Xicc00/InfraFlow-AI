"""Push notifications: the browser subscribes with the server's public key; the subscription is kept per person and device."""
import hashlib

from .. import config, db, i18n, webpush
from .common import HTTPError, R, api, body

MAX_DEVICES = 10


def ep_hash(endpoint: str) -> str:
    return hashlib.sha256(endpoint.encode()).hexdigest()


@api("any")
async def push_key(request, user):
    n = db.val("SELECT COUNT(*) FROM push_subscriptions WHERE user_id=?", user["id"]) or 0
    return {"enabled": config.WEB_PUSH, "key": webpush.public_key() if config.WEB_PUSH else None, "devices": n}


@api("any")
async def push_subscribe(request, user):
    if not config.WEB_PUSH:
        raise HTTPError(400, "Push notifications are switched off on this server.")
    b = await body(request)
    endpoint = str(b.get("endpoint") or "").strip()
    keys = b.get("keys") or {}
    p256dh, auth = str(keys.get("p256dh") or ""), str(keys.get("auth") or "")
    if not webpush.endpoint_ok(endpoint):
        raise HTTPError(400, "This browser's push service is not supported.")
    try:
        if len(webpush.unb64u(p256dh)) != 65 or len(webpush.unb64u(auth)) != 16:
            raise ValueError
    except ValueError:
        raise HTTPError(400, "Invalid push subscription.")
    h = ep_hash(endpoint)
    db.ex("DELETE FROM push_subscriptions WHERE endpoint_hash=?", h)               # a browser moves to whoever signs in on it
    db.insert("push_subscriptions", user_id=user["id"], endpoint=endpoint, endpoint_hash=h, p256dh=p256dh, auth=auth,
              agent=(request.headers.get("user-agent") or "")[:200], created_at=db.now_s(), failures=0)
    extra = db.q("SELECT id FROM push_subscriptions WHERE user_id=? ORDER BY id DESC", user["id"])[MAX_DEVICES:]
    for x in extra:
        db.ex("DELETE FROM push_subscriptions WHERE id=?", x["id"])
    db.audit(user["id"], "push_on", "user", user["id"], (request.headers.get("user-agent") or "")[:80])
    return {"ok": True}


@api("any")
async def push_unsubscribe(request, user):
    b = await body(request)
    db.ex("DELETE FROM push_subscriptions WHERE endpoint_hash=? AND user_id=?", ep_hash(str(b.get("endpoint") or "")), user["id"])
    return {"ok": True}


@api("any")
async def push_test(request, user):
    if not db.val("SELECT COUNT(*) FROM push_subscriptions WHERE user_id=?", user["id"]):
        raise HTTPError(400, "Turn on notifications on this device first.")
    webpush.send_to_user(user["id"], "InfraFlow AI", i18n.pick({"en": "Notifications work on this device.", "ko": "이 기기에서 알림이 작동합니다.",
                                                                 "zh": "此设备可以正常接收通知。"}), "/home", "test")
    return {"ok": True}


routes = [
    R("/api/push/key", push_key),
    R("/api/push/subscribe", push_subscribe, ["POST"]),
    R("/api/push/unsubscribe", push_unsubscribe, ["POST"]),
    R("/api/push/test", push_test, ["POST"]),
]
