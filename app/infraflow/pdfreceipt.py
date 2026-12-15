"""PDF e-receipts: hotel folios, e-tickets and electronic invoices arrive as PDF, not as photos.

The text layer is read with pypdf. With an AI model the text goes through the same OCR prompt as a photo; a scanned PDF
(no text) goes to Gemini or Claude as a document. Without a model — or when the model fails — the rules below read the
fields from the text, so a PDF is never just "manual entry". Charges the policy never reimburses (minibar, in-room
movies, spa, laundry, upgrades — §5.3, §20.1) are listed so the employee can take them out of the claim.
"""
import io
import re

from . import fx, rules

MAX_PAGES = 4
TOTAL_RE = re.compile(r"grand total|total amount|amount due|amount paid|total|합\s*계|총\s*액|결제\s*금액|合計|总计|总额|金額", re.I)
SUBTOTAL_RE = re.compile(r"sub-?total|소계|小計|小计", re.I)
NUM_RE = re.compile(r"(?<![\d.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d{1,2})?(?![\d,])")
DATE_RES = [
    (re.compile(r"(20\d{2})[-./](\d{1,2})[-./](\d{1,2})"), lambda m: (m.group(1), m.group(2), m.group(3))),
    (re.compile(r"(20\d{2})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일"), lambda m: (m.group(1), m.group(2), m.group(3))),
    (re.compile(r"(20\d{2})年\s*(\d{1,2})月\s*(\d{1,2})日"), lambda m: (m.group(1), m.group(2), m.group(3))),
]
SYMBOLS = [("₩", "KRW"), ("원", "KRW"), ("円", "JPY"), ("¥", "JPY"), ("€", "EUR"), ("£", "GBP"), ("US$", "USD"), ("$", "USD"), ("元", "CNY")]
CATEGORY = [("Hotel", r"\bhotel\b|folio|room charge|check-?out|호텔|숙박|ホテル|酒店"),
            ("Airfare", r"e-?ticket|itinerary|airline|\bflight\b|boarding|항공|탑승|航空"),
            ("Change or Cancellation", r"cancell?ation fee|change fee|no-?show|취소\s*수수료|변경\s*수수료|キャンセル料|取消费"),
            ("Conference Fee", r"registration fee|conference|summit|expo\b|seminar|등록비|컨퍼런스|세미나|参会费|会议注册"),
            ("Public Transport", r"\bktx\b|\bsrt\b|\btrain\b|\brail|승차권|열차|鉄道|火车"),
            ("Taxi", r"\btaxi\b|택시|タクシー|出租"),
            ("Meal", r"restaurant|\bcafe\b|식당|레스토랑|レストラン|餐厅")]
EXCLUDED = [("Minibar", r"mini-?\s?bar|미니바|ミニバー|迷你吧"), ("In-room movie", r"in-room movie|pay[- ]?tv|movie|유료\s*영화"),
            ("Spa / fitness", r"\bspa\b|fitness|\bgym\b|스파|피트니스"), ("Laundry", r"laundry|dry clean|세탁|ランドリー|洗衣"),
            ("Room upgrade", r"upgrade|업그레이드")]


def extract_text(data: bytes) -> str:
    from pypdf import PdfReader
    r = PdfReader(io.BytesIO(data))
    return "\n".join((p.extract_text() or "") for p in r.pages[:MAX_PAGES]).strip()


def _amount(line):
    nums = [m for m in NUM_RE.finditer(line) if not re.match(r"\d{4}$", m.group(1)) or "," in m.group(1)]
    if not nums:
        return None
    m = nums[-1]
    return float(m.group(1).replace(",", "") + (m.group(2) or ""))


def _currency(text):
    codes = set(fx.currencies()) | {"KRW"}
    for line in text.splitlines():
        if TOTAL_RE.search(line) and not SUBTOTAL_RE.search(line):
            for c in re.findall(r"\b([A-Z]{3})\b", line):
                if c in codes:
                    return c
    for c in re.findall(r"\b([A-Z]{3})\b", text):
        if c in codes:
            return c
    for sym, code in SYMBOLS:
        if sym in text:
            return code
    return "KRW"


def _dates(text):
    out = []
    for rx, parts in DATE_RES:
        for m in rx.finditer(text):
            y, mo, d = parts(m)
            try:
                out.append((m.start(), f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"))
            except ValueError:
                continue
    return [d for _, d in sorted(out)]


def parse(text: str) -> dict:
    """Receipt fields from the text of a PDF, in the shape the OCR model returns."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    low = text.lower()
    category = next((c for c, rx in CATEGORY if re.search(rx, low, re.I)), "Other")
    total = None
    for line in lines:                                   # the last "total" line that is not a subtotal
        if TOTAL_RE.search(line) and not SUBTOTAL_RE.search(line):
            total = _amount(line) or total
    issue_line = next((l for l in lines if re.search(r"issue|issued|발행|거래일|請求|开票|date", l, re.I) and _dates(l)), None)
    dates = _dates(text)
    date = (_dates(issue_line) or [None])[0] if issue_line else (dates[0] if dates else None)
    tm = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", issue_line or "")
    used = None
    if category == "Hotel":
        dep = re.search(r"(departure|check-?out|퇴실)\D{0,12}(20\d{2}[-./]\d{1,2}[-./]\d{1,2})", text, re.I)
        used = _dates(dep.group(2))[0] if dep else None
    elif category in ("Airfare", "Public Transport"):
        seg = next((l for l in lines if "->" in l or "→" in l), None)
        used = (_dates(seg) or [None])[0] if seg else None
    city = ""
    seg = next((l for l in lines if "->" in l or "→" in l), None)
    if seg:
        dest = re.split(r"->|→", seg, maxsplit=1)[1]
        m = re.search(r"([A-Z][a-z]+)", dest)
        city = m.group(1) if m else ""
    if not city:
        places = [p.title() for p in rules.TIER_A + rules.KOREA if p.isascii() and len(p) > 3]
        city = next((p for p in places if re.search(r"\b" + re.escape(p) + r"\b", text, re.I)), "")
    nights = re.search(r"(\d+)\s*(?:nights?|박|泊|晚)", text, re.I)
    merchant = next((l for l in lines if re.search(r"[A-Za-z가-힣ぁ-んァ-ン一-龥]{3}", l)), "")
    merchant = re.sub(r"\s*\((?:fictional[^)]*)\)", "", merchant)[:120]
    return {"merchant": merchant, "date": date, "time": f"{int(tm.group(1)):02d}:{tm.group(2)}" if tm else None,
            "used_date": used, "total": total, "currency": _currency(text), "category": category, "city": city,
            "nights": int(nights.group(1)) if nights and category == "Hotel" else 0, "persons": 1, "excluded": excluded(lines),
            "proof": proof(text)}


def proof(text: str):
    """§9.4: the kind of Korean proof of payment the document says it is, or None."""
    if re.search(r"세금\s*계산서|tax invoice", text, re.I):
        return "tax_invoice"
    if re.search(r"현금\s*영수증|cash receipt", text, re.I):
        return "cash_personal" if re.search(r"소득\s*공제|income deduction", text, re.I) else "cash_business"
    if re.search(r"간이\s*영수증|simple receipt", text, re.I):
        return "simple"
    if re.search(r"카드\s*(매출|승인)|승인\s*번호|card (slip|approval)|approval no", text, re.I):
        return "card"
    return None


def excluded(lines):
    """Charges on the bill that the policy does not reimburse (§5.3, §20.1)."""
    out = []
    for line in lines:
        if TOTAL_RE.search(line):
            continue
        for label, rx in EXCLUDED:
            if re.search(rx, line, re.I):
                amt = _amount(line)
                if amt:
                    out.append({"item": label, "amount": amt})
                break
    return out


def clean_excluded(items):
    """The list the model returned, kept to known shapes."""
    out = []
    for x in items or []:
        try:
            amt = float(re.sub(r"[^\d.]", "", str(x.get("amount", ""))) or 0)
        except (AttributeError, ValueError):
            continue
        if amt > 0:
            out.append({"item": str(x.get("item") or "")[:60] or "Not reimbursable", "amount": amt})
    return out[:10]
