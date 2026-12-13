"""Enterprise AI endpoints: the same models under a company's own cloud contract — data processing agreement, zero data
retention, and a region the company chooses (Seoul for Korean personal information, PIPA Art. 28-8).

  azure   – Azure OpenAI Service: https://<resource>.openai.azure.com, a deployment of GPT-4o / GPT-4.1 / o-series, api-key
  vertex  – Google Vertex AI: Gemini in a Google Cloud project and region (asia-northeast3 = Seoul), service-account login
  bedrock – AWS Bedrock: Claude, Llama, Nova … in an AWS region (ap-northeast-2 = Seoul), signed with AWS Signature V4

Each engine takes (prompt, images, json_mode, max_tokens) and returns (text, model) like the engines in ai.py, and has a
streaming variant that yields text pieces as they arrive.
"""
import base64
import json
import time
import urllib.parse
import urllib.request

from . import config

# --------------------------------------------------------------------------------------------------- Azure OpenAI
def azure_url() -> str:
    return (f"{config.AZURE_OPENAI_ENDPOINT.rstrip('/')}/openai/deployments/{urllib.parse.quote(config.AZURE_OPENAI_DEPLOYMENT)}"
            f"/chat/completions?api-version={config.AZURE_OPENAI_API_VERSION}")


def azure_headers() -> dict:
    return {"api-key": config.AZURE_OPENAI_API_KEY}


# --------------------------------------------------------------------------------------------------- Vertex AI
_token = {"value": "", "exp": 0.0}


def _credentials() -> dict:
    raw = config.VERTEX_CREDENTIALS.strip()
    if not raw:
        return {}
    if raw.startswith("{"):
        return json.loads(raw)
    with open(raw, encoding="utf-8") as f:
        return json.load(f)


def _b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def service_account_jwt(cred: dict, now=None) -> str:
    """The signed assertion a service account exchanges for an access token (RFC 7523, RS256)."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    now = int(now or time.time())
    head = _b64url(json.dumps({"alg": "RS256", "typ": "JWT", "kid": cred.get("private_key_id", "")}).encode())
    claims = _b64url(json.dumps({"iss": cred["client_email"], "scope": "https://www.googleapis.com/auth/cloud-platform",
                                 "aud": cred.get("token_uri") or "https://oauth2.googleapis.com/token", "iat": now, "exp": now + 3600}).encode())
    key = serialization.load_pem_private_key(cred["private_key"].encode(), password=None)
    sig = key.sign(f"{head}.{claims}".encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{head}.{claims}.{_b64url(sig)}"


def vertex_token() -> str:
    """An OAuth access token: from the service-account key (VERTEX_CREDENTIALS), or from the metadata server when the app
    runs on Google Cloud. Cached until five minutes before it expires."""
    if _token["value"] and time.time() < _token["exp"] - 300:
        return _token["value"]
    cred = _credentials()
    if cred:
        data = urllib.parse.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": service_account_jwt(cred)}).encode()
        req = urllib.request.Request(cred.get("token_uri") or "https://oauth2.googleapis.com/token", data=data,
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
    else:
        req = urllib.request.Request("http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token",
                                     headers={"Metadata-Flavor": "Google"})
    with urllib.request.urlopen(req, timeout=15) as r:
        d = json.loads(r.read())
    _token.update(value=d["access_token"], exp=time.time() + int(d.get("expires_in") or 3600))
    return _token["value"]


def vertex_base() -> str:
    if config.VERTEX_BASE_URL:
        return config.VERTEX_BASE_URL.rstrip("/")
    host = "aiplatform.googleapis.com" if config.VERTEX_LOCATION == "global" else f"{config.VERTEX_LOCATION}-aiplatform.googleapis.com"
    return f"https://{host}"


def vertex_url(model: str, stream=False) -> str:
    verb = "streamGenerateContent?alt=sse" if stream else "generateContent"
    return (f"{vertex_base()}/v1/projects/{config.VERTEX_PROJECT}/locations/{config.VERTEX_LOCATION}"
            f"/publishers/google/models/{model}:{verb}")


def vertex_headers() -> dict:
    return {"Authorization": f"Bearer {vertex_token()}"}


# --------------------------------------------------------------------------------------------------- AWS Bedrock
def bedrock_url(stream=False) -> str:
    base = config.BEDROCK_BASE_URL.rstrip("/") if config.BEDROCK_BASE_URL else f"https://bedrock-runtime.{config.BEDROCK_REGION}.amazonaws.com"
    return f"{base}/model/{urllib.parse.quote(config.BEDROCK_MODEL, safe='')}/{'converse-stream' if stream else 'converse'}"


def bedrock_body(prompt, images, json_mode, max_tokens) -> dict:
    content = []
    for u in images:
        mime, data = u.split(";base64,", 1)
        mime = mime.replace("data:", "")
        if mime == "application/pdf":
            content.append({"document": {"format": "pdf", "name": "receipt", "source": {"bytes": data}}})
        else:
            content.append({"image": {"format": mime.split("/")[-1].replace("jpg", "jpeg"), "source": {"bytes": data}}})
    content.append({"text": prompt + ("\nReturn only valid JSON." if json_mode else "")})
    return {"messages": [{"role": "user", "content": content}], "inferenceConfig": {"maxTokens": max_tokens, "temperature": 0.2}}


def bedrock_signed(url: str, body: bytes) -> dict:
    from .offsite import sign
    extra = {"content-type": "application/json"}
    if config.AWS_SESSION_TOKEN:
        extra["x-amz-security-token"] = config.AWS_SESSION_TOKEN
    h = sign("POST", url, config.BEDROCK_REGION, config.AWS_ACCESS_KEY_ID, config.AWS_SECRET_ACCESS_KEY, body, extra, service="bedrock")
    h.pop("host", None)
    return h


def bedrock_text(d: dict) -> str:
    return "".join(b.get("text", "") for b in (((d.get("output") or {}).get("message") or {}).get("content") or []))


# ---------------------------------------------------------------- AWS event stream (Bedrock ConverseStream)
class EventStreamError(Exception):
    pass


def _es_headers(buf: bytes) -> dict:
    """The headers of one event-stream message: name, a type byte, then the value (strings, numbers, bytes, uuid…)."""
    out, i = {}, 0
    while i < len(buf):
        n = buf[i]
        name = buf[i + 1:i + 1 + n].decode()
        i += 1 + n
        kind = buf[i]
        i += 1
        if kind in (0, 1):
            val = kind == 0
        elif kind in (2, 3, 4, 5, 8):
            size = {2: 1, 3: 2, 4: 4, 5: 8, 8: 8}[kind]
            val = int.from_bytes(buf[i:i + size], "big", signed=True)
            i += size
        elif kind in (6, 7):
            size = int.from_bytes(buf[i:i + 2], "big")
            raw = buf[i + 2:i + 2 + size]
            val = raw.decode("utf-8", "replace") if kind == 7 else raw
            i += 2 + size
        elif kind == 9:
            val = buf[i:i + 16].hex()
            i += 16
        else:
            raise EventStreamError(f"header type {kind}")
        out[name] = val
    return out


def event_stream(read):
    """Messages of an AWS event stream (application/vnd.amazon.eventstream) as (headers, payload bytes), read with
    read(n). Each message: total length, headers length, a CRC32 of those 8 bytes, the headers, the payload, and a CRC32
    of everything before it — both checked, so a cut or damaged stream stops instead of yielding garbage."""
    import zlib

    def exactly(n, start=False):
        out = b""
        while len(out) < n:
            piece = read(n - len(out))
            if not piece:
                if start and not out:
                    return None                        # the stream ended between two messages: done
                raise EventStreamError("the stream ended inside a message")
            out += piece
        return out
    while True:
        prelude = exactly(12, start=True)
        if prelude is None:
            return
        total, hlen = int.from_bytes(prelude[:4], "big"), int.from_bytes(prelude[4:8], "big")
        if zlib.crc32(prelude[:8]) != int.from_bytes(prelude[8:12], "big") or total < 16 or hlen > total - 16:
            raise EventStreamError("prelude checksum")
        rest = exactly(total - 12)
        if zlib.crc32(prelude + rest[:-4]) != int.from_bytes(rest[-4:], "big"):
            raise EventStreamError("message checksum")
        yield _es_headers(rest[:hlen]), rest[hlen:-4]


def event_message(headers: dict, payload: bytes) -> bytes:
    """One event-stream message (tests, and the fake Bedrock): string headers only."""
    import zlib
    hb = b"".join(bytes([len(k)]) + k.encode() + b"\x07" + len(v.encode()).to_bytes(2, "big") + v.encode() for k, v in headers.items())
    total = 16 + len(hb) + len(payload)
    prelude = total.to_bytes(4, "big") + len(hb).to_bytes(4, "big")
    prelude += zlib.crc32(prelude).to_bytes(4, "big")
    body = prelude + hb + payload
    return body + zlib.crc32(body).to_bytes(4, "big")
