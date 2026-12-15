"""Deterministic policy engine. Money rules are code, not AI: every flag cites a policy section.

The AI reads receipts and explains; these rules decide what is within policy.
"""
import contextlib
import contextvars
import datetime as dt
import re

from . import fx, holidays, i18n, limits

CATS = ["Hotel", "Taxi", "Public Transport", "Airfare", "Meal", "Client Entertainment", "Personal Car", "Conference Fee", "Change or Cancellation", "Other"]
# §9.4: the kind of proof of payment on a Korean receipt
PROOFS = {"card": "Card slip", "cash_business": "Cash receipt for business use", "cash_personal": "Cash receipt for income deduction",
          "tax_invoice": "Tax invoice", "simple": "Simple receipt"}
CHANGE_REASONS = ("business", "disruption", "personal", "no_show")         # §15: why a trip was changed or cancelled
LOCAL_CATS = ("Taxi", "Public Transport", "Meal", "Personal Car", "Other", "Client Entertainment")   # spent on the spot (§18.3)
TRANSFER_CATS = ("Taxi", "Public Transport", "Personal Car")                # to / from the airport on a travel day
# Tier A = the "Grade 가" cities of the Korean public overseas-travel table (Moscow left out: special travel advisory, §17.1)
TIER_A = ["tokyo", "new york", "los angeles", "san francisco", "washington", "london", "paris", "geneva", "hong kong", "singapore",
          "도쿄", "뉴욕", "로스앤젤레스", "샌프란시스코", "워싱턴", "런던", "파리", "제네바", "홍콩", "싱가포르",
          "东京", "纽约", "洛杉矶", "旧金山", "华盛顿", "伦敦", "巴黎", "日内瓦", "香港", "新加坡"]
# §6.1 overseas per diem by city tier, §5 hotel caps … — the amounts come from limits.py (Settings → Policy limits)
PER_DIEM_KEY = {"A": "per_diem_tier_a", "other": "per_diem_overseas"}
KOREA = ["seoul", "busan", "incheon", "daejeon", "daegu", "gwangju", "ulsan", "suwon", "sejong", "jeju", "seongnam",
         "goyang", "changwon", "pohang", "jeonju", "cheongju", "gangneung", "yeosu", "gyeongju", "korea", "서울", "부산", "대전"]
CAP_KEY = {"Seoul": ("hotel_seoul", "KRW"), "Other Korea": ("hotel_korea", "KRW"), "Overseas Tier A": ("hotel_tier_a", "USD"),
           "Overseas Other": ("hotel_overseas", "USD")}
USD_FALLBACK = 1400
# §13.3: merchant types the corporate card must not be used for (most are blocked by the card company anyway)
# Latin words match whole words only ("Barcelona", "Republic", "Clubhouse Hotel" are not bars or pubs); Korean words match anywhere.
CARD_BLOCKED_WORDS = re.compile(r"\b(karaoke|noraebang|bars?|pubs?|night ?clubs?|clubs?|golf|casinos?|lottery|saunas?|massages?|beauty|"
                                r"gift ?cards?|gift ?certificates?|cash advance)\b", re.I)
CARD_BLOCKED_KO = ["노래방", "노래연습장", "주점", "클럽", "유흥", "골프", "카지노", "로또", "복권", "사우나", "찜질방", "마사지", "미용", "상품권", "현금서비스"]
PAYMENTS = ("personal", "corporate")


def usd_rate(on=None):
    return fx.rate("USD", on) or USD_FALLBACK


def cap_of(loc):
    """(amount, shown as, unit) of the §5 nightly cap for a location."""
    key, unit = CAP_KEY[loc]
    amount = limits.get(key)
    return amount, fmt(amount), unit


def per_diem_usd(tier):
    return limits.get(PER_DIEM_KEY.get(tier or "other", "per_diem_overseas"))


def cap_krw(loc, on=None):
    amount, _, unit = cap_of(loc)
    return amount if unit == "KRW" else amount * usd_rate(on)
TAXI_REASONS = ["Carrying equipment or samples", "No public transport available"]
ISSUE_LABEL = {
    "COST_CENTER": "Cost Center Code missing or wrong format (§11)", "LATE": "Submitted more than 30 days after the trip (§10)",
    "PREAPPROVAL": "Pre-Approval Number missing (§2)", "PA_UNKNOWN": "Pre-Approval Number not issued, not approved or another employee's (§2)",
    "PA_OVER": "Claim more than 20% above the pre-approved estimate (§2.5)", "PA_DATES": "Dates or destination differ from the pre-approval (§2.5)",
    "HOTEL_CAP": "Hotel above the nightly cap (§5)", "NON_REIMB": "Minibar, movies or other non-reimbursable charges on the bill (§5.3, §20)",
    "TAXI_REASON": "Taxi without a valid reason (§7.2)", "ENT_ATTENDEES": "Client entertainment without attendees / purpose (§8.1)",
    "ENT_PER_PERSON": "Client entertainment above the per-person limit (§8.2)",
    "MEAL_PER_DIEM": "Personal meal claimed separately (per diem, §6.2)", "CURRENCY": "No exchange rate for the currency (§9.2)",
    "ENT_CARD": "Client entertainment above the card threshold not on the corporate card (§8.8)", "CARD_HOURS": "Corporate card at night, on a weekend or holiday without a reason (§13.7)",
    "CARD_BLOCKED": "Corporate card at a blocked merchant type (§13.3)",
    "RECEIPT_MISSING": "Receipt missing above the receipt threshold (§9.1)", "DUPLICATE": "Possible duplicate receipt",
    "AIR_CLASS": "Business class without approval (§4.2)", "OUTSIDE_TRIP": "Expense date outside the trip dates (§1.2)",
    "FIELDS": "Required report fields missing (§11)",
    "EDITED_UP": "Amount raised after the receipt was read (§21.2)",
    "CARD_AMOUNT": "Amount differs from the corporate-card statement (§13)", "CARD_PERSONAL": "Corporate-card payment claimed as personal (§12.3)",
    "CARD_MISSING": "No matching payment in the corporate-card statement (§13)", "BIZNO_INVALID": "Business number fails its check digit (§9)",
    "BIZNO_CLOSED": "Receipt from a closed or unregistered business (§9)",
    "CAR_ROUTE": "Personal car without route and distance (§7.7)", "CAR_AMOUNT": "Personal car claim differs from distance × per-km rate (§7.3)",
    "CAR_ALLOWANCE": "Fuel in the employee's own city with a car allowance (§7.3)",
    "PROOF_SIMPLE": "Simple receipt above the tax-law threshold (§9.4)", "PROOF_CASH": "Cash receipt issued for income deduction, not business use (§9.4)",
    "SPLIT": "One bill split into several lines (§19.3)", "SPLIT_SHARED": "One bill claimed by several colleagues (§19.1, §19.3)",
    "PERSONAL_NIGHTS": "Hotel nights on personal days (§18.3)", "PERSONAL_DAY": "Expense on a personal day (§18.3)",
    "AIR_PERSONAL": "Airfare above the business-dates fare (§18.2)",
    "CHANGE_REASON": "Change or cancellation fee without a business reason (§15)", "CONF_APPROVAL": "Registration fee not approved before registering (§16.1)",
}


def fmt(n) -> str:
    return f"{round(n or 0):,}"


def parse_date(s):
    try:
        return dt.date.fromisoformat(str(s)[:10])
    except (ValueError, TypeError):
        return None


def to_krw(amount, currency, on=None):
    """KRW at the exchange rate valid on the expense date (§9.2); None when the currency has no rate."""
    return fx.to_krw(amount, currency, on)


def normalize(v: dict, today: dt.date) -> dict:
    cur = str(v.get("currency") or "KRW").upper()[:3]
    date = v.get("date") if re.match(r"^\d{4}-\d{2}-\d{2}$", str(v.get("date") or "")) else today.isoformat()
    tm = str(v.get("time") or "")
    tm = tm[:5].zfill(5) if re.match(r"^\d{1,2}:\d{2}", tm) else ""
    try:
        total = float(re.sub(r"[^\d.]", "", str(v.get("total", v.get("amount", 0)) or 0)) or 0)
    except ValueError:
        total = 0.0
    def to_int(x, lo):
        try:
            return max(lo, int(float(x)))
        except (TypeError, ValueError):
            return lo
    return {"merchant": str(v.get("merchant") or "")[:120], "date": date, "time": tm, "total": total, "currency": cur,
            "category": v.get("category") if v.get("category") in CATS else "Other", "city": str(v.get("city") or "")[:60],
            "nights": to_int(v.get("nights"), 0), "persons": to_int(v.get("persons"), 1)}


def used_on(raw: dict, f: dict) -> dict:
    """When the service was used (travel date, boarding time) — kept apart from the receipt's transaction date."""
    out = {}
    ud, ut = str(raw.get("used_date") or ""), str(raw.get("used_time") or "")
    if re.match(r"^\d{4}-\d{2}-\d{2}$", ud) and ud != f["date"]:
        out["usedDate"] = ud
    if re.match(r"^\d{1,2}:\d{2}", ut) and ut[:5].zfill(5) != f["time"]:
        out["usedTime"] = ut[:5].zfill(5)
    return out


def loc_info(f):
    city = (f.get("city") or "").lower().strip()
    korea = any(k in city for k in KOREA) or (not city and f.get("currency") == "KRW")
    tier_a = any(k in city for k in TIER_A)
    loc = ("Seoul" if ("seoul" in city or "서울" in city) else "Other Korea") if korea else ("Overseas Tier A" if tier_a else "Overseas Other")
    return korea, loc



# Every rule result is stored as {id, sev, key, vals, ref}; `text` is rendered for the viewer's language (see localize).
MSG = {
    "edited_up": {"en": "The amount was raised after the receipt was read: {read} → {entered} {cur}. Check the receipt image (§21.2: inflated amounts are repaid).",
                  "ko": "영수증을 읽은 뒤 금액이 올라갔습니다: {read} → {entered} {cur}. 영수증 이미지를 확인하세요 (§21.2: 부풀린 금액은 환수).",
                  "zh": "收据识别后金额被调高：{read} → {entered} {cur}。请核对收据图片（§21.2：虚报金额须退还）。"},
    "edited_down": {"en": "The amount was lowered after the receipt was read: {read} → {entered} {cur} (for example a non-reimbursable item taken out).",
                    "ko": "영수증을 읽은 뒤 금액이 낮아졌습니다: {read} → {entered} {cur} (예: 지급 제외 항목을 뺀 경우).",
                    "zh": "收据识别后金额被调低：{read} → {entered} {cur}（例如剔除了不予报销的项目）。"},
    "edited_fields": {"en": "Changed after the receipt was read: {changes}.",
                      "ko": "영수증을 읽은 뒤 바뀐 항목: {changes}.",
                      "zh": "收据识别后被修改的项目：{changes}。"},
    "currency": {"en": "There is no exchange rate for {cur} — ask Finance to add it (Accounting setup → Exchange rates) or correct the currency. Until then the line counts as 0 KRW and the report cannot be submitted.",
                 "ko": "{cur} 환율이 없습니다 — 재무팀에 추가를 요청하거나(회계 설정 → 환율) 통화를 고치세요. 그전까지 이 항목은 0원으로 계산되며 보고서를 제출할 수 없습니다.",
                 "zh": "没有 {cur} 的汇率——请财务添加（会计设置 → 汇率），或更正币种。在此之前该明细按 0 韩元计算，报销单无法提交。"},
    "receipt_ok_req": {"en": "Itemized receipt attached (required at {rmin} KRW or more).", "ko": "상세 영수증 첨부됨 ({rmin}원 이상은 필수).", "zh": "已附明细收据（{rmin}韩元以上必须提供）。"},
    "receipt_ok": {"en": "Itemized receipt attached.", "ko": "상세 영수증 첨부됨.", "zh": "已附明细收据。"},
    "receipt_decl": {"en": "No receipt — a Missing Receipt Declaration signed by your Direct Manager is attached (max. 2 per year).",
                     "ko": "영수증 없음 — 직속 상사가 서명한 영수증 분실 확인서를 첨부했습니다 (연 2회까지).", "zh": "无收据——已附直属上级签字的收据遗失声明（每年最多2次）。"},
    "receipt_missing": {"en": "A receipt is required for {amt} KRW ({rmin} KRW or more). Attach it, or use a Missing Receipt Declaration.",
                        "ko": "{amt}원은 영수증이 필요합니다 ({rmin}원 이상). 영수증을 첨부하거나 영수증 분실 확인서를 사용하세요.",
                        "zh": "{amt}韩元需要收据（{rmin}韩元以上）。请附上收据，或使用收据遗失声明。"},
    "outside_trip": {"en": "Used on {date}, outside the trip ({start} – {end}). Only the business portion is paid.",
                     "ko": "{date} 사용 — 출장 기간({start} – {end}) 밖입니다. 업무 관련 부분만 지급됩니다.", "zh": "使用日期 {date} 不在出差期间（{start} – {end}）内，只报销公务部分。"},
    "overseas": {"en": "Overseas expense — the report needs a Pre-Approval Number (PA-YYYY-NNN).",
                 "ko": "해외 경비 — 보고서에 사전 승인 번호(PA-YYYY-NNN)가 필요합니다.", "zh": "海外费用——报销单需要事前审批编号（PA-YYYY-NNN）。"},
    "hotel_ok": {"en": "{per} KRW per night — within the {cap} cap for {loc}.", "ko": "1박 {per}원 — {loc} 한도 {cap} 이내입니다.", "zh": "每晚 {per} 韩元——在{loc}上限 {cap} 以内。"},
    "hotel_cap": {"en": "{per} KRW per night is {over} KRW above the {cap} cap for {loc} ({n} night(s)). You pay the difference unless your Department Head approved an exception before booking.",
                  "ko": "1박 {per}원으로 {loc} 한도 {cap}보다 {over}원 많습니다 ({n}박). 예약 전에 부서장의 예외 승인을 받지 않았다면 차액은 본인 부담입니다.",
                  "zh": "每晚 {per} 韩元，超出{loc}上限 {cap} 共 {over} 韩元（{n} 晚）。除非预订前已获部门负责人特批，差额由本人承担。"},
    "taxi_night": {"en": "Taxi at {time} — late-night taxis (22:00–06:00) are allowed.", "ko": "{time} 택시 — 심야(22:00–06:00) 택시는 허용됩니다.", "zh": "{time} 的出租车——深夜（22:00–06:00）出租车可以报销。"},
    "taxi_reason_ok": {"en": "Taxi reason: {reason}.", "ko": "택시 사유: {reason}.", "zh": "出租车理由：{reason}。"},
    "taxi_reason": {"en": "Taxi at {time} is outside 22:00–06:00. Choose a valid reason, or use public transport.",
                    "ko": "{time} 택시는 22:00–06:00 밖입니다. 유효한 사유를 선택하거나 대중교통을 이용하세요.", "zh": "{time} 的出租车不在 22:00–06:00 之间。请选择有效理由，或改用公共交通。"},
    "meal_group": {"en": "A meal for {n} people — if it was a client meal, change the category to Client Entertainment. Your own meals are covered by the per diem.",
                   "ko": "{n}명 식사입니다 — 고객 식사였다면 카테고리를 '고객 접대'로 바꾸세요. 본인 식사는 일비로 처리됩니다.",
                   "zh": "{n}人用餐——如果是招待客户，请把类别改为“客户招待”。本人餐费已包含在每日补贴中。"},
    "meal_self": {"en": "Your own meals are covered by the per diem — don't claim them separately.", "ko": "본인 식사는 일비에 포함됩니다 — 따로 청구하지 마세요.", "zh": "本人餐费已包含在每日补贴中，请勿单独报销。"},
    "ent_pp_ok": {"en": "{per} KRW per person — within {epp} KRW.", "ko": "1인당 {per}원 — {epp}원 이내입니다.", "zh": "人均 {per} 韩元——在 {epp} 韩元以内。"},
    "ent_per_person": {"en": "{per} KRW per person for {n} people is above the {epp} KRW limit ({over} KRW over).",
                       "ko": "{n}명 기준 1인당 {per}원으로 한도 {epp}원을 넘습니다 ({over}원 초과).", "zh": "{n} 人人均 {per} 韩元，超过 {epp} 韩元上限（超出 {over} 韩元）。"},
    "ent_ok": {"en": "Business purpose and {n} attendees listed.", "ko": "업무 목적과 참석자 {n}명이 기재되어 있습니다.", "zh": "已填写业务目的和 {n} 位参加者。"},
    "ent_attendees": {"en": "Add the business purpose and the attendees (name and company).", "ko": "업무 목적과 참석자(이름, 회사)를 입력하세요.", "zh": "请填写业务目的和参加者（姓名和公司）。"},
    "air_class": {"en": "Business class needs a flight over 8 hours and Director level, or written Department Head approval.",
                  "ko": "비즈니스석은 8시간 넘는 비행과 이사급 이상이거나, 부서장의 서면 승인이 필요합니다.", "zh": "商务舱需要飞行超过 8 小时且为总监级以上，或有部门负责人的书面批准。"},
    "air_ok": {"en": "Economy class (default).", "ko": "이코노미석 (기본).", "zh": "经济舱（默认）。"},
    "ent_card_ok": {"en": "Paid with the corporate card (required above {ecard} KRW).", "ko": "법인카드로 결제했습니다 ({ecard}원 초과 시 필수).", "zh": "已用公司卡支付（超过 {ecard} 韩元时必须）。"},
    "ent_card": {"en": "Client entertainment of {amt} KRW must be paid with the corporate card — tax law does not accept a personal card above {ecard} KRW. If it was paid with a corporate card (your own or the department's shared card, §13.1), choose it under Paid with.",
                 "ko": "{amt}원 접대비는 법인카드로 결제해야 합니다 — {ecard}원을 넘으면 세법상 개인카드는 증빙으로 인정되지 않습니다. 법인카드(본인 카드 또는 부서 공용카드, §13.1)로 결제했다면 '결제 수단'에서 선택하세요.",
                 "zh": "{amt} 韩元的客户招待必须用公司卡支付——超过 {ecard} 韩元时，税法不认可个人卡凭证。如果是用公司卡（本人的或部门共用卡，§13.1）支付的，请在“支付方式”中选择。"},
    "card_blocked": {"en": "\"{merchant}\" looks like a merchant type the corporate card must not be used for (bars, karaoke, golf, saunas, gift certificates…). Explain or repay it to Finance.",
                     "ko": "\"{merchant}\"은(는) 법인카드 사용 제한 업종(주점, 노래방, 골프장, 사우나, 상품권 등)으로 보입니다. 사유를 적거나 재무팀에 반납하세요.",
                     "zh": "“{merchant}”看起来属于公司卡禁止使用的商户类型（酒吧、KTV、高尔夫、桑拿、礼品券等）。请说明理由，或退还给财务。"},
    "card_hours": {"en": "Corporate card used {when} — write the business reason.", "ko": "법인카드를 {when} 사용했습니다 — 업무 사유를 적으세요.", "zh": "公司卡在{when}使用——请填写业务理由。"},
    "advance_deducted": {"en": "Travel advance of {adv} KRW is deducted from the reimbursement.", "ko": "출장 가지급금 {adv}원이 지급액에서 차감됩니다.", "zh": "出差预支款 {adv} 韩元将从报销额中扣除。"},
    "advance_owed": {"en": "Travel advance of {adv} KRW is more than the claim — repay {owed} KRW to the company within 10 business days.",
                     "ko": "출장 가지급금 {adv}원이 청구액보다 많습니다 — {owed}원을 10영업일 이내에 회사에 반납하세요.", "zh": "出差预支款 {adv} 韩元超过报销额——请在 10 个工作日内向公司退还 {owed} 韩元。"},
    "dup_image": {"en": "This receipt image was already submitted (expense #{id}).", "ko": "이 영수증 이미지는 이미 제출되었습니다 (경비 #{id}).", "zh": "这张收据图片已经提交过（费用 #{id}）。"},
    "dup_same": {"en": "Same merchant, date and amount as expense #{id} — possible duplicate.", "ko": "경비 #{id}와 가맹점·날짜·금액이 같습니다 — 중복 가능성이 있습니다.", "zh": "与费用 #{id} 的商户、日期、金额相同——可能重复报销。"},
    "fields": {"en": "Fill in: {fields}.", "ko": "입력하세요: {fields}.", "zh": "请填写：{fields}。"},
    "cc_ok": {"en": "Cost Center Code {cc}.", "ko": "코스트 센터 코드 {cc}.", "zh": "成本中心代码 {cc}。"},
    "card_ok": {"en": "Matches the corporate-card payment of {date} (card …{card}, approval {appr}).",
                "ko": "{date} 법인카드 결제와 일치합니다 (카드 …{card}, 승인번호 {appr}).",
                "zh": "与 {date} 的公司卡付款一致（卡号 …{card}，授权号 {appr}）。"},
    "card_amount": {"en": "The card statement shows {tx} {cur} at this merchant on {date}, not {amt} {cur}: the claim must equal the card payment (§13).",
                    "ko": "카드 명세서에는 {date} 이 가맹점에서 {tx} {cur}로 나옵니다 ({amt} {cur} 아님): 청구액은 카드 결제액과 같아야 합니다 (§13).",
                    "zh": "信用卡账单显示 {date} 在该商户付款 {tx} {cur}，而不是 {amt} {cur}：报销金额必须与刷卡金额一致（§13）。"},
    "card_personal": {"en": "This matches a corporate-card payment (card …{card}, {date}, {tx} {cur}) but is claimed as paid personally: it would be paid twice (§12.3, §13).",
                      "ko": "법인카드 결제(카드 …{card}, {date}, {tx} {cur})와 일치하는데 개인 결제로 청구되었습니다: 이중 지급이 됩니다 (§12.3, §13).",
                      "zh": "这与一笔公司卡付款（卡号 …{card}，{date}，{tx} {cur}）一致，却按个人垫付报销：会重复支付（§12.3、§13）。"},
    "card_missing": {"en": "The corporate-card statement for {date} has no payment that fits this line (§13): check the amount, the date or how it was paid.",
                     "ko": "{date} 법인카드 명세서에 이 항목과 맞는 결제가 없습니다 (§13): 금액, 날짜, 결제 수단을 확인하세요.",
                     "zh": "{date} 的公司卡账单中没有与此行相符的付款（§13）：请核对金额、日期或付款方式。"},
    "bizno_invalid": {"en": "The business registration number {no} fails its check digit: misread, or not a genuine receipt (§9).",
                      "ko": "사업자등록번호 {no}의 검증번호가 맞지 않습니다: 잘못 읽었거나 진짜 영수증이 아닙니다 (§9).",
                      "zh": "营业登记号 {no} 校验位不符：可能识别错误，或不是真实收据（§9）。"},
    "bizno_closed": {"en": "The National Tax Service lists {no} as closed{since}: check this receipt (§9).",
                     "ko": "국세청에 {no}는 폐업자로 등록되어 있습니다{since}: 이 영수증을 확인하세요 (§9).",
                     "zh": "国税厅登记 {no} 为已注销（停业）{since}：请核实这张收据（§9）。"},
    "bizno_suspended": {"en": "The National Tax Service lists {no} as suspended (temporarily closed): check this receipt (§9).",
                        "ko": "국세청에 {no}는 휴업자로 등록되어 있습니다: 이 영수증을 확인하세요 (§9).",
                        "zh": "国税厅登记 {no} 为暂停营业：请核实这张收据（§9）。"},
    "bizno_unregistered": {"en": "The National Tax Service has no business registered under {no}: check this receipt (§9).",
                           "ko": "국세청에 {no}로 등록된 사업자가 없습니다: 이 영수증을 확인하세요 (§9).",
                           "zh": "国税厅没有以 {no} 登记的企业：请核实这张收据（§9）。"},
    "vat_split": {"en": "Business number {no}: VAT {vat} KRW is deductible input tax, booked at the supply value {supply} KRW.",
                  "ko": "사업자번호 {no}: 부가세 {vat}원은 매입세액 공제 대상이며, 공급가액 {supply}원으로 회계 처리합니다.",
                  "zh": "营业登记号 {no}：增值税 {vat} 韩元可抵扣进项税，按不含税金额 {supply} 韩元入账。"},
    "cc_cosign": {"en": "{cc} belongs to {unit}, not to the employee's department: {owner} co-signs as the cost center owner.",
                  "ko": "{cc}는 직원 소속 부서가 아닌 {unit}의 코스트 센터입니다: 코스트 센터 책임자 {owner}님이 협조 결재합니다.",
                  "zh": "{cc} 属于 {unit}，不是员工所在部门的成本中心：由成本中心负责人 {owner} 会签。"},
    "cost_center": {"en": "Cost Center Code must be CC- plus 4 digits (Marketing may call it a budget code, IT a project code).",
                    "ko": "코스트 센터 코드는 CC- 뒤에 숫자 4자리입니다 (마케팅팀은 '예산 코드', IT팀은 '프로젝트 코드'라고도 부릅니다).",
                    "zh": "成本中心代码是 CC- 加 4 位数字（市场部可能叫“预算代码”，IT 部叫“项目代码”）。"},
    "non_reimb": {"en": "The bill includes {items} ({amt} {cur}) that the policy does not reimburse (§5.3, §20.1) — claim the total without it.",
                  "ko": "청구서에 규정상 지급되지 않는 항목 {items}({amt} {cur})이(가) 포함되어 있습니다 (§5.3, §20.1) — 이 금액을 빼고 청구하세요.",
                  "zh": "账单中含有政策不予报销的项目 {items}（{amt} {cur}）（§5.3、§20.1）——请扣除后再报销。"},
    "non_reimb_ok": {"en": "{items} ({amt} {cur}) taken out of the claim (§5.3, §20.1).", "ko": "{items}({amt} {cur})을(를) 청구액에서 뺐습니다 (§5.3, §20.1).",
                     "zh": "已从报销金额中扣除 {items}（{amt} {cur}）（§5.3、§20.1）。"},
    "pa_ok": {"en": "Pre-Approval {pa}.", "ko": "사전 승인 {pa}.", "zh": "事前审批 {pa}。"},
    "pa_unknown": {"en": "{pa} is not a Pre-Approval Number issued by the system. Request the trip under Reports → Trip pre-approval, or correct the number.",
                   "ko": "{pa}은(는) 시스템이 발급한 사전 승인 번호가 아닙니다. 보고서 → 출장 사전 승인에서 신청하거나 번호를 고치세요.",
                   "zh": "{pa} 不是系统签发的事前审批编号。请在“报销单 → 出差事前审批”中申请，或更正编号。"},
    "pa_pending": {"en": "Pre-approval {pa} is still waiting for your manager's approval.", "ko": "사전 승인 {pa}이(가) 아직 상사의 승인을 기다리고 있습니다.",
                   "zh": "事前审批 {pa} 仍在等待上级批准。"},
    "pa_closed": {"en": "Pre-approval {pa} was not approved or was cancelled.", "ko": "사전 승인 {pa}은(는) 승인되지 않았거나 취소되었습니다.",
                  "zh": "事前审批 {pa} 未获批准或已取消。"},
    "pa_other": {"en": "Pre-approval {pa} was issued to another employee.", "ko": "사전 승인 {pa}은(는) 다른 직원에게 발급된 번호입니다.",
                 "zh": "事前审批 {pa} 是签发给其他员工的。"},
    "pa_over": {"en": "The claim is {pct}% above the pre-approved estimate of {est} KRW — update the pre-approval (§2.5).",
                "ko": "청구액이 사전 승인 예상액 {est}원보다 {pct}% 많습니다 — 사전 승인을 변경하세요 (§2.5).",
                "zh": "报销金额比事前审批的预计 {est} 韩元高 {pct}%——请更新事前审批（§2.5）。"},
    "pa_dates": {"en": "Dates or destination differ from pre-approval {pa} — update the request (§2.5).",
                 "ko": "날짜 또는 목적지가 사전 승인 {pa}과(와) 다릅니다 — 신청 내용을 변경하세요 (§2.5).",
                 "zh": "日期或目的地与事前审批 {pa} 不一致——请更新申请（§2.5）。"},
    "pa_overseas": {"en": "Overseas trips need a Pre-Approval Number (PA-YYYY-NNN), requested 10 business days before departure.",
                    "ko": "해외 출장은 출발 10영업일 전에 신청한 사전 승인 번호(PA-YYYY-NNN)가 필요합니다.", "zh": "海外出差需要事前审批编号（PA-YYYY-NNN），须在出发前 10 个工作日申请。"},
    "pa_domestic": {"en": "Domestic trip over {pad} KRW ({total} KRW) needs a Pre-Approval Number.",
                    "ko": "{pad}원을 넘는 국내 출장({total}원)은 사전 승인 번호가 필요합니다.", "zh": "超过 {pad} 韩元的国内出差（{total} 韩元）需要事前审批编号。"},
    "late_90": {"en": "{age} days after the trip — reports after 90 days are not reimbursed.", "ko": "출장 후 {age}일 — 90일이 지난 보고서는 지급되지 않습니다.", "zh": "出差结束已 {age} 天——超过 90 天的报销单不予报销。"},
    "late_30": {"en": "{age} days after the trip — needs Department Head approval (added to the approval chain).",
                "ko": "출장 후 {age}일 — 부서장 승인이 필요합니다 (결재선에 추가됨).", "zh": "出差结束已 {age} 天——需要部门负责人批准（已加入审批流程）。"},
    "deadline_left": {"en": "Within the 30-day deadline ({left} days left).", "ko": "30일 기한 이내입니다 ({left}일 남음).", "zh": "在 30 天期限内（还剩 {left} 天）。"},
    "deadline_ok": {"en": "Submitted within 30 days.", "ko": "30일 이내에 제출되었습니다.", "zh": "已在 30 天内提交。"},
    "no_lines": {"en": "No expense lines yet — add receipts from your inbox (the per diem is added automatically).",
                 "ko": "아직 경비 항목이 없습니다 — 영수증함에서 추가하세요 (일비는 자동으로 추가됩니다).", "zh": "还没有费用明细——请从收据箱添加（每日补贴会自动加上）。"},
    "car_ok": {"en": "{km} km × {rate} KRW per km = {due} KRW (this month's rate).", "ko": "{km}km × km당 {rate}원 = {due}원 (이번 달 단가).",
               "zh": "{km} 公里 × 每公里 {rate} 韩元 = {due} 韩元（本月单价）。"},
    "car_route": {"en": "Write the route (from → to) and the distance in km — a map screenshot is enough as proof.",
                  "ko": "경로(출발 → 도착)와 거리(km)를 적으세요 — 지도 캡처면 증빙으로 충분합니다.", "zh": "请填写路线（起点 → 终点）和公里数——地图截图即可作为证明。"},
    "car_amount": {"en": "{km} km × {rate} KRW per km is {due} KRW, not {amt} KRW: fuel is paid by distance at Finance's monthly rate; tolls and parking go on their own lines.",
                   "ko": "{km}km × km당 {rate}원은 {due}원이며 {amt}원이 아닙니다: 유류비는 재무팀이 매월 정하는 단가로 거리만큼 지급되고, 통행료와 주차비는 별도 항목으로 청구합니다.",
                   "zh": "{km} 公里 × 每公里 {rate} 韩元应为 {due} 韩元，而不是 {amt} 韩元：油费按财务每月公布的单价按里程支付；过路费和停车费另列明细。"},
    "car_allowance": {"en": "You receive the monthly car allowance (자가운전보조금): fuel for trips in your own city is not claimed separately.",
                      "ko": "매월 자가운전보조금을 받고 있으므로 거주 도시 안의 이동 유류비는 따로 청구할 수 없습니다.",
                      "zh": "你每月领取用车补贴（자가운전보조금）：本市内出行的油费不能另行报销。"},
    "car_map": {"en": "No map attached — a map screenshot of the route is enough as proof if Finance asks.", "ko": "지도가 첨부되지 않았습니다 — 재무팀이 요청하면 경로의 지도 캡처면 충분합니다.",
                "zh": "未附地图——如财务要求，提供路线的地图截图即可。"},
    "proof_ok": {"en": "Proof of payment: {kind}.", "ko": "증빙: {kind}.", "zh": "付款凭证：{kind}。"},
    "proof_simple": {"en": "A simple receipt (간이영수증) is accepted only up to {smax} KRW — this one is {amt} KRW. Ask the shop for a cash receipt for business use (지출증빙용) or a tax invoice, or pay by card.",
                     "ko": "간이영수증은 {smax}원까지만 인정됩니다 — 이 영수증은 {amt}원입니다. 가게에 지출증빙용 현금영수증이나 세금계산서를 요청하거나 카드로 결제하세요.",
                     "zh": "简易收据（간이영수증）只在 {smax} 韩元以内有效——这张是 {amt} 韩元。请向商家索要业务用现金收据（지출증빙용）或税务发票，或改用银行卡支付。"},
    "proof_cash": {"en": "The cash receipt was issued for income deduction (소득공제용). Ask the shop to reissue it for business use (지출증빙용) with the company registration number.",
                   "ko": "현금영수증이 소득공제용으로 발급되었습니다. 회사 사업자등록번호로 지출증빙용으로 다시 발급해 달라고 요청하세요.",
                   "zh": "这张现金收据是按个人所得扣除（소득공제용）开具的。请让商家用公司营业登记号重新开具业务用（지출증빙용）现金收据。"},
    "split": {"en": "Same merchant and date as expense {ids}: together {total} KRW reach the {limit} ({lim} KRW) while each line stays below. One bill must not be split to stay under a limit (§19.3).",
              "ko": "경비 {ids}와 가맹점·날짜가 같습니다: 합계 {total}원은 {limit}({lim}원)에 해당하지만 각 항목은 그 아래입니다. 한도를 피하려고 한 건을 나누어 청구하면 안 됩니다 (§19.3).",
              "zh": "与费用 {ids} 的商户和日期相同：合计 {total} 韩元达到{limit}（{lim} 韩元），而每一行都低于该限额。不得为规避限额拆分同一张账单（§19.3）。"},
    "split_shared": {"en": "{names} also claimed {merchant} on {date} at about the same time ({total} KRW together). If it was one shared bill, the most senior colleague pays and claims it once, listing who was present (§19.1, §19.3).",
                     "ko": "{names}님도 비슷한 시간에 {date} {merchant}을(를) 청구했습니다 (합계 {total}원). 하나의 공동 계산서라면 가장 직급이 높은 직원이 한 번 결제·청구하고 참석자를 적습니다 (§19.1, §19.3).",
                     "zh": "{names} 也报销了 {date} 大致同一时间在 {merchant} 的费用（合计 {total} 韩元）。如果是同一张共同账单，应由级别最高的同事一次支付并报销，并列出在场人员（§19.1、§19.3）。"},
    "personal_nights": {"en": "{k} of {n} night(s) ({nights}) fall on personal days: with personal days added, the company pays the nights from the evening before the first business day to the night before the last. Claim only the business nights (§18.3).",
                        "ko": "{n}박 중 {k}박({nights})이 개인 일정입니다: 개인 일정을 붙이면 회사는 첫 업무일 전날 밤부터 마지막 업무일 전날 밤까지의 숙박만 지급합니다. 업무 숙박만 청구하세요 (§18.3).",
                        "zh": "{n} 晚中有 {k} 晚（{nights}）属于私人日程：附加私人日程时，公司只支付第一个工作日前一晚到最后一个工作日前一晚的住宿。请只报销公务住宿（§18.3）。"},
    "personal_day": {"en": "{date} is a personal day of this trip: local transport, meals and other costs on personal days are yours (§18.3).",
                     "ko": "{date}은(는) 이번 출장의 개인 일정입니다: 개인 일정의 현지 교통비, 식비 등은 본인 부담입니다 (§18.3).",
                     "zh": "{date} 是本次出差的私人日程：私人日程的当地交通、餐费等由本人承担（§18.3）。"},
    "air_personal_quote": {"en": "This trip has personal days: airfare is paid up to the fare for the business dates. Enter that fare from the quote you made when booking (§18.2).",
                           "ko": "이번 출장에는 개인 일정이 있습니다: 항공료는 업무 일정 기준 운임까지 지급됩니다. 예약할 때 받은 견적의 운임을 입력하세요 (§18.2).",
                           "zh": "本次出差含私人日程：机票按公务日期的票价报销。请填写预订时所做报价中的票价（§18.2）。"},
    "air_personal_over": {"en": "The ticket costs {amt} {cur}, the business-dates fare {fare} {cur}: claim {fare} {cur} and pay the difference yourself (§18.2).",
                          "ko": "항공권은 {amt} {cur}, 업무 일정 기준 운임은 {fare} {cur}입니다: {fare} {cur}만 청구하고 차액은 본인이 부담하세요 (§18.2).",
                          "zh": "机票为 {amt} {cur}，公务日期的票价为 {fare} {cur}：请只报销 {fare} {cur}，差额自付（§18.2）。"},
    "air_personal_ok": {"en": "Claimed up to the business-dates fare ({fare} {cur}).", "ko": "업무 일정 기준 운임({fare} {cur}) 이내로 청구했습니다.",
                        "zh": "按公务日期票价（{fare} {cur}）以内报销。"},
    "change_ok": {"en": "Changed or cancelled for a business reason: {note}.", "ko": "업무상 사유로 변경·취소: {note}.", "zh": "因公务原因变更或取消：{note}。"},
    "change_reason": {"en": "Choose why the trip was changed or cancelled and write the reason: the company pays fees caused by business reasons (§15.1) or by illness, disasters and other disruptions (§17.4).",
                      "ko": "출장이 변경·취소된 이유를 고르고 사유를 적으세요: 업무상 사유(§15.1)나 질병·재해 등 불가피한 사정(§17.4)으로 생긴 수수료는 회사가 부담합니다.",
                      "zh": "请选择出差变更或取消的原因并写明理由：因公务原因（§15.1）或疾病、灾害等不可抗力（§17.4）产生的费用由公司承担。"},
    "change_personal": {"en": "Change or cancellation fees caused by personal reasons are paid by the employee (§15.2).", "ko": "개인 사유로 생긴 변경·취소 수수료는 본인 부담입니다 (§15.2).",
                        "zh": "因个人原因产生的变更或取消费用由员工本人承担（§15.2）。"},
    "change_noshow": {"en": "No-show charges are paid by the employee, unless a business emergency or a travel disruption caused them — then choose that reason (§15.3).",
                      "ko": "노쇼 수수료는 본인 부담입니다. 업무상 긴급 상황이나 교통 차질 때문이었다면 그 사유를 선택하세요 (§15.3).",
                      "zh": "未入住（no-show）费用由本人承担；如果是业务紧急情况或交通中断造成的，请选择相应原因（§15.3）。"},
    "conf_ok": {"en": "Registration included in the pre-approval or approved by the Direct Manager before registering.", "ko": "등록비가 사전 승인에 포함되었거나 등록 전에 직속 상사의 승인을 받았습니다.",
                "zh": "报名费已包含在事前审批中，或报名前已获直属上级批准。"},
    "conf_approval": {"en": "Registration fees are reimbursed when they were in the pre-approval or the Direct Manager approved them before registering (§16.1).",
                      "ko": "등록비는 사전 승인에 포함되었거나 등록 전에 직속 상사가 승인한 경우에만 지급됩니다 (§16.1).",
                      "zh": "报名费只有在事前审批中列出，或报名前已获直属上级批准时才能报销（§16.1）。"},
    "conf_meals": {"en": "Meals included in the registration reduce the per diem: enter them under Meals provided on the report (§16.3).",
                   "ko": "등록비에 포함된 식사는 일비를 줄입니다: 보고서의 '제공된 식사'에 입력하세요 (§16.3).", "zh": "报名费中包含的餐食会减少每日补贴：请在报销单的“提供的餐食”中填写（§16.3）。"},
    "personal_days": {"en": "Personal days {days}: hotel, per diem and local transport on those days are the employee's; airfare up to the business-dates fare; the travel insurance covers business days only (§18).",
                      "ko": "개인 일정 {days}: 이 기간의 숙박·일비·현지 교통비는 직원 부담이고, 항공료는 업무 일정 기준 운임까지이며, 출장자 보험은 업무 일정만 보장합니다 (§18).",
                      "zh": "私人日程 {days}：这几天的住宿、每日补贴和当地交通由员工承担；机票按公务日期票价报销；差旅保险只覆盖公务日程（§18）。"},
    "per_diem": {"en": "{days} day(s) × {rate}", "ko": "{days}일 × {rate}", "zh": "{days} 天 × {rate}"},
    "per_diem_meals": {"en": " − {mred}% on {m} day(s) with meals provided", "ko": " − 식사 제공 {m}일 {mred}% 차감", "zh": "，提供餐食的 {m} 天减 {mred}%"},
}
TRANSLATED_VALS = ("loc", "reason", "when", "kind", "limit")


def limit_vals():
    """Current limits for message placeholders ({rmin} KRW receipt threshold …)."""
    return {"rmin": fmt(limits.get("receipt_min")), "epp": fmt(limits.get("ent_per_person")), "ecard": fmt(limits.get("ent_card_min")),
            "pad": fmt(limits.get("pa_domestic")), "mred": fmt(limits.get("meal_reduction")), "smax": fmt(limits.get("simple_receipt_max"))}


# The same check read by an approver or by Finance: the texts that talk to the employee ("you pay the difference")
# are told about the employee instead. report_out() and the approvals list switch the voice for the viewer.
MSG_APPROVER = {
    "receipt_decl": {"en": "No receipt — a Missing Receipt Declaration signed by the employee's Direct Manager is attached (max. 2 per year).",
                     "ko": "영수증 없음 — 직속 상사가 서명한 영수증 분실 확인서가 첨부되어 있습니다 (연 2회까지).",
                     "zh": "无收据——已附员工直属上级签字的收据遗失声明（每年最多2次）。"},
    "hotel_cap": {"en": "{per} KRW per night is {over} KRW above the {cap} cap for {loc} ({n} night(s)). The employee pays the difference unless the Department Head approved an exception before booking.",
                  "ko": "1박 {per}원으로 {loc} 한도 {cap}보다 {over}원 많습니다 ({n}박). 예약 전에 부서장의 예외 승인이 없었다면 차액은 직원 본인 부담입니다.",
                  "zh": "每晚 {per} 韩元，超出{loc}上限 {cap} 共 {over} 韩元（{n} 晚）。除非预订前已获部门负责人特批，差额由员工本人承担。"},
    "meal_group": {"en": "A meal for {n} people — if it was a client meal, the category should be Client Entertainment. The employee's own meals are covered by the per diem.",
                   "ko": "{n}명 식사입니다 — 고객 식사였다면 카테고리가 '고객 접대'여야 합니다. 직원 본인 식사는 일비로 처리됩니다.",
                   "zh": "{n}人用餐——如果是招待客户，类别应为“客户招待”。员工本人餐费已包含在每日补贴中。"},
    "meal_self": {"en": "The employee's own meals are covered by the per diem and should not be claimed separately.",
                  "ko": "직원 본인 식사는 일비에 포함되므로 따로 청구할 수 없습니다.",
                  "zh": "员工本人餐费已包含在每日补贴中，不应单独报销。"},
    "ent_card": {"en": "Client entertainment of {amt} KRW must be paid with the corporate card — tax law does not accept a personal card above {ecard} KRW. Check whether it went on a corporate card (the employee's own or the department's shared card, §13.1).",
                 "ko": "{amt}원 접대비는 법인카드로 결제해야 합니다 — {ecard}원을 넘으면 세법상 개인카드는 증빙으로 인정되지 않습니다. 법인카드(직원 본인 카드 또는 부서 공용카드, §13.1)로 결제했는지 확인하세요.",
                 "zh": "{amt} 韩元的客户招待必须用公司卡支付——超过 {ecard} 韩元时，税法不认可个人卡凭证。请核实是否用公司卡（员工本人的或部门共用卡，§13.1）支付。"},
    "pa_pending": {"en": "Pre-approval {pa} is still waiting for the manager's approval.",
                   "ko": "사전 승인 {pa}이(가) 아직 상사의 승인을 기다리고 있습니다.",
                   "zh": "事前审批 {pa} 仍在等待上级批准。"},
    "no_lines": {"en": "No expense lines yet (the per diem is added automatically).",
                 "ko": "아직 경비 항목이 없습니다 (일비는 자동으로 추가됩니다).",
                 "zh": "还没有费用明细（每日补贴会自动加上）。"},
}
_VOICE = contextvars.ContextVar("rules_voice", default="employee")


@contextlib.contextmanager
def voice(who: str):
    """with rules.voice("approver"): … — check texts rendered inside speak about the employee, not to them."""
    token = _VOICE.set(who)
    try:
        yield
    finally:
        _VOICE.reset(token)


def render(key: str, vals: dict) -> str:
    v = {**limit_vals(), **(vals or {})}
    for k in TRANSLATED_VALS:
        if k in v:
            v[k] = i18n.w(v[k])
    if "cap_num" in v:
        v["cap"] = i18n.money(v.pop("cap_num"), v.pop("cap_unit", "KRW"))
    if "fields" in v:
        v["fields"] = i18n.join(i18n.w(f) for f in v["fields"])
    if isinstance(v.get("items"), list):
        v["items"] = i18n.join(i18n.w(x) for x in v["items"])
    return i18n.pick((_VOICE.get() == "approver" and MSG_APPROVER.get(key)) or MSG[key]).format(**v)


def localize(items):
    """Re-render stored rule results in the current request language (items without a key keep their text)."""
    out = []
    for it in items or []:
        it = dict(it)
        if it.get("key") in MSG:
            try:
                it["text"] = (it.get("prefix", "") + render(it["key"], it.get("vals"))) if it.get("prefix") else render(it["key"], it.get("vals"))
            except (KeyError, IndexError, ValueError):
                pass
        out.append(it)
    return out


def _item(i, sev, key, ref, inp=None, **vals):  # noqa: D401 — text is stored in English for search/AI prompts
    with_lang = i18n.lang()
    i18n.set_lang("en")
    text = render(key, vals)
    i18n.set_lang(with_lang)
    return {"id": i, "sev": sev, "key": key, "vals": vals, "text": text, "ref": ref, **({"input": inp} if inp else {})}


def _amount(n, cur):
    return fmt(n) if cur in ("KRW", "JPY") else f"{float(n or 0):,.2f}"


def edit_checks(f: dict, read: dict, add):
    """What the employee changed after the AI (or the PDF text) read the receipt: a raised amount is a warning for the
    approver and Finance (§21.2), a lowered amount and changed merchant, date or currency are shown as information."""
    try:
        rt = float(read.get("total") or 0)
    except (TypeError, ValueError):
        return
    same_cur = (read.get("currency") or "").upper() == (f.get("currency") or "").upper()
    if same_cur and rt > 0:
        entered = float(f.get("total") or 0)
        if entered > rt * 1.01 + 1:
            add("EDITED_UP", "warn", "edited_up", "§21.2", read=_amount(rt, f["currency"]), entered=_amount(entered, f["currency"]), cur=f["currency"])
        elif entered < rt * 0.99 - 1:
            add("EDITED_DOWN", "info", "edited_down", "§21.2", read=_amount(rt, f["currency"]), entered=_amount(entered, f["currency"]), cur=f["currency"])
    changes = []
    if read.get("merchant") and (read["merchant"] or "").strip().lower() != (f.get("merchant") or "").strip().lower():
        changes.append(f"{read['merchant']} → {f.get('merchant') or '—'}")
    if read.get("date") and read["date"] != f.get("date"):
        changes.append(f"{read['date']} → {f.get('date') or '—'}")
    if not same_cur and read.get("currency"):
        changes.append(f"{_amount(rt, read['currency'])} {read['currency']} → {_amount(f.get('total') or 0, f.get('currency'))} {f.get('currency')}")
    if changes:
        add("EDITED_FIELDS", "info", "edited_fields", "§21.2", changes="; ".join(changes))


def card_item(kind, tx, f):
    """The receipt check for the card statement match (cards.match)."""
    if not kind:
        return None
    vals = {"card": (tx or {}).get("last4", ""), "date": (tx or {}).get("tx_date") or f.get("date"), "appr": (tx or {}).get("approval_no") or "—",
            "tx": fmt((tx or {}).get("amount") or 0), "amt": fmt(f.get("total") or 0), "cur": f.get("currency") or "KRW"}
    sev, key, iid = {"ok": ("ok", "card_ok", "CARD_OK"), "amount": ("error", "card_amount", "CARD_AMOUNT"),
                     "personal": ("error", "card_personal", "CARD_PERSONAL"), "missing": ("warn", "card_missing", "CARD_MISSING")}[kind]
    return _item(iid, sev, key, "§13" if kind != "personal" else "§12.3, §13", "payment" if kind == "personal" else None, **vals)


def biz_items(no, valid, status, vat):
    """Checks for the business registration number on a KRW receipt (biz.py)."""
    out = []
    if not no:
        return out
    from . import biz as _biz
    if not valid:
        out.append(_item("BIZNO_INVALID", "warn", "bizno_invalid", "§9", None, no=_biz.pretty(no)))
        return out
    if status and status.get("status") in ("closed", "suspended", "unregistered"):
        since = f" ({status['closed_on']})" if status.get("closed_on") else ""
        out.append(_item("BIZNO_CLOSED", "warn", f"bizno_{status['status']}", "§9", None, no=_biz.pretty(no), since=since))
    if vat and vat[1]:
        out.append(_item("VAT_SPLIT", "info", "vat_split", "§9", None, no=_biz.pretty(no), vat=fmt(vat[1]), supply=fmt(vat[0])))
    return out


def check_expense(f: dict, extra: dict, today: dt.date, has_receipt=True, others=(), receipt_hash=None, trip=None, payment="personal",
                  read=None, person=None, colleagues=()):
    """Checks for one expense line. Returns a list of {id, sev: error|warn|ok|info, key, vals, text, ref, input?}.
    read: the fields as the receipt reader saw them (AI OCR or the PDF text), to show what the employee changed.
    trip: {start, end} business dates, and travel_start / travel_end when personal days are added (§18).
    person: {car_allowance}; others: the employee's other lines; colleagues: other employees' lines at the same merchant and date."""
    out = []
    def add(i, sev, key, ref, inp=None, **vals):
        out.append(_item(i, sev, key, ref, inp, **vals))
    if read:
        edit_checks(f, read, add)
    krw = to_krw(f["total"], f["currency"], f["date"])
    if krw is None:
        add("CURRENCY", "error", "currency", "§9.2", cur=f["currency"])
        krw = 0
    korea, loc = loc_info(f)
    cat = f["category"]
    if cat == "Personal Car":                       # no receipt: distance × rate, a map screenshot as proof (§7.7)
        if not has_receipt:
            add("CAR_MAP", "info", "car_map", "§7.7")
    elif has_receipt:
        add("RECEIPT_OK", "ok", "receipt_ok_req" if krw >= limits.get("receipt_min") else "receipt_ok", "§9.1")
    elif krw >= limits.get("receipt_min"):
        if extra.get("missingDeclaration"):
            add("RECEIPT_MISSING", "warn", "receipt_decl", "§9.3")
        else:
            add("RECEIPT_MISSING", "error", "receipt_missing", "§9.1, §9.3", "missing", amt=fmt(krw))
    d = parse_date(extra.get("usedDate") or f["date"])
    if trip and d and trip.get("start") and trip.get("end"):
        t0, t1 = trip.get("travel_start") or trip["start"], trip.get("travel_end") or trip["end"]
        if d < t0 - dt.timedelta(days=1) or d > t1 + dt.timedelta(days=1):
            add("OUTSIDE_TRIP", "warn", "outside_trip", "§1.2", date=d.isoformat(), start=str(t0), end=str(t1))
        elif personal_days(trip) and cat != "Hotel":
            personal_day_checks(f, extra, d, trip, add)
    if trip and cat == "Hotel" and personal_days(trip):
        hotel_personal_nights(f, extra, trip, add)
    if not korea:
        add("OVERSEAS", "info", "overseas", "§2.1")
    excl = [x for x in (extra.get("excluded") or []) if isinstance(x, dict) and x.get("amount")]
    if excl:
        items = [str(x.get("item") or "") for x in excl]          # stored in English, translated when shown (render)
        amt = sum(float(x["amount"]) for x in excl)
        shown = fmt(amt) if f["currency"] in ("KRW", "JPY") else f"{amt:,.2f}"
        if extra.get("excludedApplied"):
            add("NON_REIMB_OK", "ok", "non_reimb_ok", "§5.3, §20.1", items=items, amt=shown, cur=f["currency"])
        else:
            add("NON_REIMB", "warn", "non_reimb", "§5.3, §20.1", "excluded", items=items, amt=shown, cur=f["currency"])
    if cat == "Hotel":
        n = max(1, f.get("nights") or 1)
        per = krw / n
        cap = (cap_krw(loc, f["date"]),) + cap_of(loc)[1:]
        if per <= cap[0]:
            add("HOTEL_OK", "ok", "hotel_ok", "§5", per=fmt(per), cap_num=cap[1], cap_unit=cap[2], loc=loc)
        else:
            add("HOTEL_CAP", "warn", "hotel_cap", "§5, §5.1", per=fmt(per), over=fmt(per - cap[0]), cap_num=cap[1], cap_unit=cap[2], loc=loc, n=n)
    elif cat == "Taxi":
        tm = extra.get("usedTime") or f.get("time") or ""
        try:
            h = int(tm.split(":")[0])
        except ValueError:
            h = None
        if h is not None and (h >= 22 or h < 6):
            add("TAXI_OK", "ok", "taxi_night", "§7.2", time=tm)
        elif extra.get("taxiReason") in TAXI_REASONS:
            add("TAXI_OK", "ok", "taxi_reason_ok", "§7.2", reason=extra["taxiReason"])
        else:
            add("TAXI_REASON", "warn", "taxi_reason", "§7.2", "taxi", time=tm or "—")
    elif cat == "Meal":
        if f.get("persons", 1) > 1:
            add("MEAL_PER_DIEM", "warn", "meal_group", "§6.2, §8", "category", n=f["persons"])
        else:
            add("MEAL_PER_DIEM", "warn", "meal_self", "§6.2")
    elif cat == "Client Entertainment":
        n = max(1, f.get("persons") or 1)
        per = krw / n
        epp = limits.get("ent_per_person")
        if per <= epp:
            add("ENT_PP_OK", "ok", "ent_pp_ok", "§8.2", per=fmt(per))
        else:
            add("ENT_PER_PERSON", "warn", "ent_per_person", "§8.2", per=fmt(per), n=n, over=fmt(krw - epp * n))
        names = [x for x in (extra.get("attendees") or "").split(",") if x.strip()]
        if len(names) >= 2 and len((extra.get("purpose") or "").strip()) >= 5:
            add("ENT_OK", "ok", "ent_ok", "§8.1", n=len(names))
        else:
            add("ENT_ATTENDEES", "error", "ent_attendees", "§8.1", "ent")
        if krw > limits.get("ent_card_min"):
            if payment == "corporate":
                add("ENT_CARD_OK", "ok", "ent_card_ok", "§8.8")
            else:
                add("ENT_CARD", "error", "ent_card", "§8.8, §13", "payment", amt=fmt(krw))
    elif cat == "Airfare":
        if extra.get("cabin") == "Business":
            add("AIR_CLASS", "warn", "air_class", "§4.2", "cabin")
        else:
            add("AIR_OK", "ok", "air_ok", "§4.1", "cabin")
    elif cat == "Personal Car":
        car_checks(f, extra, krw, person or {}, add)
    elif cat == "Change or Cancellation":
        reason, note = extra.get("changeReason"), (extra.get("changeNote") or "").strip()
        if reason == "personal":
            add("CHANGE_REASON", "error", "change_personal", "§15.2", "change")
        elif reason == "no_show":
            add("CHANGE_REASON", "error", "change_noshow", "§15.3", "change")
        elif reason in ("business", "disruption") and len(note) >= 5:
            add("CHANGE_OK", "ok", "change_ok", "§15.1" if reason == "business" else "§15.3, §17.4", note=note[:120])
        else:
            add("CHANGE_REASON", "error", "change_reason", "§15.1, §17.4", "change")
    elif cat == "Conference Fee":
        if extra.get("registrationApproved"):
            add("CONF_OK", "ok", "conf_ok", "§16.1")
        else:
            add("CONF_APPROVAL", "error", "conf_approval", "§16.1", "conf")
        add("CONF_MEALS", "info", "conf_meals", "§16.3")
    if korea and f["currency"] == "KRW" and cat != "Personal Car" and has_receipt and payment != "corporate":
        proof_checks(extra.get("proof"), krw, add)
    if payment == "corporate":
        merchant = f.get("merchant") or ""
        if CARD_BLOCKED_WORDS.search(merchant) or any(k in merchant for k in CARD_BLOCKED_KO):
            add("CARD_BLOCKED", "warn", "card_blocked", "§13.3", merchant=f.get("merchant") or "")
        tm = f.get("time") or ""
        try:
            night = int(tm.split(":")[0]) >= 23 or int(tm.split(":")[0]) < 6
        except ValueError:
            night = False
        day = parse_date(f["date"])
        weekend = bool(day and day.weekday() >= 5)
        holiday = bool(day and holidays.is_holiday(day))
        if (night or weekend or holiday) and len((extra.get("cardReason") or "").strip()) < 5:
            add("CARD_HOURS", "warn", "card_hours", "§13.7", "cardReason",
                when="at night" if night else "on a public holiday" if holiday else "on a weekend")
    duplicate = False
    for o in others:
        if receipt_hash and o.get("receipt_hash") == receipt_hash:
            add("DUPLICATE", "error", "dup_image", "§9.1", id=o["id"])
            duplicate = True
            break
        if (o.get("merchant") or "").strip().lower() == f["merchant"].strip().lower() and f["merchant"] and o.get("date") == f["date"] \
                and abs((o.get("amount") or 0) - f["total"]) < 0.01:
            add("DUPLICATE", "warn", "dup_same", "§9.1", id=o["id"])
            duplicate = True
            break
    if not duplicate:
        split_checks(f, extra, krw, others, colleagues, payment, add)
    return out


def personal_days(trip) -> list:
    """The days of a trip outside its business dates (§18), or []."""
    s, e = trip.get("start"), trip.get("end")
    t0, t1 = trip.get("travel_start") or s, trip.get("travel_end") or e
    if not (s and e and t0 and t1) or (t0 >= s and t1 <= e):
        return []
    days, d = [], t0
    while d <= t1:
        if d < s or d > e:
            days.append(d)
        d += dt.timedelta(days=1)
    return days


def personal_day_checks(f, extra, d, trip, add):
    """§18.3: local costs on a personal day are the employee's; §18.2: airfare up to the business-dates fare."""
    cat = f["category"]
    if cat == "Airfare":
        try:
            fare = float(extra.get("businessFare") or 0)
        except (TypeError, ValueError):
            fare = 0
        if fare <= 0:
            add("AIR_PERSONAL", "error", "air_personal_quote", "§18.2", "fare")
        elif f["total"] > fare + 0.5:
            add("AIR_PERSONAL", "error", "air_personal_over", "§18.2", "fare", amt=_amount(f["total"], f["currency"]), fare=_amount(fare, f["currency"]),
                cur=f["currency"])
        else:
            add("AIR_PERSONAL_OK", "ok", "air_personal_ok", "§18.2", fare=_amount(fare, f["currency"]), cur=f["currency"])
        return
    if cat not in LOCAL_CATS or d not in personal_days(trip):
        return
    t0, t1 = trip.get("travel_start") or trip["start"], trip.get("travel_end") or trip["end"]
    if cat in TRANSFER_CATS and d in (t0, t1):     # to or from the airport on the day of the flight
        return
    add("PERSONAL_DAY", "error", "personal_day", "§18.3", date=d.isoformat())


def hotel_personal_nights(f, extra, trip, add):
    """§18.3: with personal days added, the nights from the evening before the first business day to the night before the
    last business day are paid. A hotel line covers the n nights before its check-out date."""
    out_day = parse_date(extra.get("usedDate") or f["date"])
    n = max(1, f.get("nights") or 1)
    if not out_day:
        return
    first, last = trip["start"] - dt.timedelta(days=1), trip["end"] - dt.timedelta(days=1)
    nights = [out_day - dt.timedelta(days=k) for k in range(n, 0, -1)]
    private = [x for x in nights if x < first or x > last]
    if private:
        add("PERSONAL_NIGHTS", "error", "personal_nights", "§18.3", "nights", k=len(private), n=n, nights=", ".join(x.strftime("%m-%d") for x in private))


def car_checks(f, extra, krw, person, add):
    """§7.3 / §7.7: fuel = distance × Finance's per-km rate; route and distance written; no fuel in the own city with a car allowance."""
    try:
        km = float(extra.get("km") or 0)
    except (TypeError, ValueError):
        km = 0
    route = (extra.get("route") or "").strip()
    if km <= 0 or len(route) < 3:
        add("CAR_ROUTE", "error", "car_route", "§7.7", "car")
    else:
        rate = limits.get("car_km_rate")
        due = round(km * rate)
        shown = f"{km:,.1f}".rstrip("0").rstrip(".")
        if f["currency"] != "KRW" or abs(krw - due) > max(10, due * 0.01):
            add("CAR_AMOUNT", "error", "car_amount", "§7.3", "carAmount", km=shown, rate=fmt(rate), due=fmt(due), amt=fmt(krw))
        else:
            add("CAR_OK", "ok", "car_ok", "§7.3", km=shown, rate=fmt(rate), due=fmt(due))
    if extra.get("ownCity") and person.get("car_allowance"):
        add("CAR_ALLOWANCE", "error", "car_allowance", "§7.3", "car")


def proof_checks(proof, krw, add):
    """§9.4: the kind of proof of payment on a Korean receipt (read from the receipt, or chosen by the employee)."""
    if proof == "simple" and krw > limits.get("simple_receipt_max"):
        add("PROOF_SIMPLE", "error", "proof_simple", "§9.4", "proof", amt=fmt(krw))
    elif proof == "cash_personal":
        add("PROOF_CASH", "warn", "proof_cash", "§9.4", "proof")
    elif proof in PROOFS:
        add("PROOF_OK", "ok", "proof_ok", "§9.4", "proof", kind=PROOFS[proof])


SPLIT_CATS = ("Meal", "Client Entertainment", "Hotel", "Conference Fee", "Other")   # rides and car trips are separate bills by nature


def near_in_time(a, b, minutes=90):
    """Two receipt times close enough to be one sitting (unknown time: assume they could be)."""
    ta, tb = clock(a), clock(b)
    if ta is None or tb is None:
        return True
    return abs(ta - tb) <= minutes


def clock(v):
    m = re.match(r"^(\d{1,2}):(\d{2})", str(v or ""))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


SPLIT_LIMITS = (   # what one bill could be split to stay under: (limit, label, applies to)
    ("receipt_min", "receipt threshold", None),
    ("ent_card_min", "corporate-card rule for client entertainment", ("Client Entertainment",)),
    ("simple_receipt_max", "simple-receipt limit", "simple"),
)


def split_checks(f, extra, krw, others, colleagues, payment, add):
    """§19.3: one bill split into several lines (by the same employee) to stay under a limit; §19.1: one shared bill claimed
    by several colleagues instead of once by the most senior."""
    m = (f.get("merchant") or "").strip().lower()
    if not m or not krw or f["category"] not in SPLIT_CATS:
        return
    same = [o for o in others if (o.get("merchant") or "").strip().lower() == m and o.get("date") == f["date"] and o.get("amount_krw")
            and o.get("category", f["category"]) == f["category"] and near_in_time(o.get("time"), f.get("time"))]
    if same:
        lines = [krw] + [int(o["amount_krw"]) for o in same]
        total = sum(lines)
        for key, label, scope in SPLIT_LIMITS:
            if scope == "simple" and extra.get("proof") != "simple":
                continue
            if isinstance(scope, tuple) and f["category"] not in scope:
                continue
            lim = limits.get(key)
            if max(lines) < lim <= total:
                add("SPLIT", "warn", "split", "§19.3", ids=", ".join(f"#{o['id']}" for o in same), total=fmt(total), limit=label, lim=fmt(lim))
                break
    shared = [c for c in colleagues if f["category"] in ("Meal", "Client Entertainment") and near_in_time(c.get("time"), f.get("time"))]
    if shared:
        names = sorted({c.get("name") or "?" for c in shared})
        add("SPLIT_SHARED", "warn", "split_shared", "§19.1, §19.3", names=", ".join(names), merchant=f.get("merchant") or "", date=f["date"],
            total=fmt(krw + sum(int(c.get("amount_krw") or 0) for c in shared)))


def verdict(items):
    errs = sum(1 for i in items if i["sev"] == "error")
    warns = sum(1 for i in items if i["sev"] == "warn")
    return "error" if errs else ("warn" if warns else "ok"), errs, warns


def per_diem(report) -> dict:
    s, e = parse_date(report.get("start_date")), parse_date(report.get("end_date"))
    if not s or not e or e < s:
        return {"days": 0, "rate_krw": 0, "total_krw": 0, "label": ""}
    days = (e - s).days + 1
    overseas = bool(report.get("overseas"))
    tier = ("A" if is_tier_a(report.get("destination")) else "other") if overseas else ""
    rate = per_diem_usd(tier) * usd_rate(report.get("start_date")) if overseas else limits.get("per_diem_domestic")
    meals = min(days, max(0, int(report.get("meals_provided") or 0)))
    total = round(rate * days - rate * limits.get("meal_reduction") / 100 * meals)
    return {"days": days, "rate_krw": rate, "total_krw": total, "meals": meals, "overseas": overseas, "tier": tier,
            "label": per_diem_label(days, meals, overseas, tier)}


def is_tier_a(place) -> bool:
    low = (place or "").lower()
    return any(k in low for k in TIER_A)


def per_diem_label(days, meals, overseas, tier="other"):
    rate = i18n.money(fmt(per_diem_usd(tier)), "USD") if overseas else i18n.money(fmt(limits.get("per_diem_domestic")))
    return render("per_diem", {"days": days, "rate": rate}) + (render("per_diem_meals", {"m": meals}) if meals else "")


def chain_for(total_krw: int, late=False):
    steps = [("Direct Manager", "manager")]
    if total_krw > limits.get("chain_head") or late:
        steps.append(("Department Head", "head"))
    if total_krw > limits.get("chain_fd"):
        steps.append(("Finance Director", "finance"))
    return steps


def check_report(report: dict, expenses: list, today: dt.date, submitted_on=None, trip=None, cosign=None):
    """Report-level pre-check (what the approver will see). Returns items, totals and the approval chain.
    cosign: the owner of another department's or a project's cost center the report is charged to (services.cost_center_owner)."""
    items = []
    def add(i, sev, key, ref, **vals):
        items.append(_item(i, sev, key, ref, None, **vals))
    names = (("purpose", "trip purpose"), ("destination", "destination"), ("start_date", "start date"), ("end_date", "end date"))
    missing = [lbl for k, lbl in names if not (report.get(k) or "").strip()]
    if missing:
        add("FIELDS", "error", "fields", "§11", fields=missing)
    if re.match(r"^CC-\d{4}$", (report.get("cost_center") or "").strip()):
        add("CC_OK", "ok", "cc_ok", "§11", cc=report["cost_center"])
        if cosign and cosign.get("owner_id") != report.get("user_id"):
            add("CC_COSIGN", "info", "cc_cosign", "§11", cc=cosign["code"], unit=cosign["unit"], owner=cosign["owner"])
    else:
        add("COST_CENTER", "error", "cost_center", "§11, §13")
    pdiem = per_diem(report)
    exp_total = sum(e.get("amount_krw") or 0 for e in expenses)
    total = exp_total + pdiem["total_krw"]
    corporate = sum(e.get("amount_krw") or 0 for e in expenses if (e.get("payment") or "personal") == "corporate")
    advance = int(report.get("advance_krw") or 0) if report.get("advance_status") in ("paid", "settled") else 0
    payout = total - corporate - advance          # §12.3 corporate card lines are not reimbursed; §12.4 / §14.3 advance first
    pa = (report.get("preapproval") or "").strip().upper()
    pa_ref = "§2.1" if report.get("overseas") else "§2.2"
    if re.match(r"^PA-\d{4}-\d{3,6}$", pa):
        # the number must be one the system issued (trip pre-approval), approved, for this employee
        if not trip:
            add("PA_UNKNOWN", "error", "pa_unknown", pa_ref, pa=pa)
        elif trip["status"] == "submitted":
            add("PA_UNKNOWN", "error", "pa_pending", pa_ref, pa=pa)
        elif trip["status"] != "approved":
            add("PA_UNKNOWN", "error", "pa_closed", pa_ref, pa=pa)
        elif trip["user_id"] != report.get("user_id") and trip.get("est_total"):
            add("PA_UNKNOWN", "error", "pa_other", pa_ref, pa=pa)
        else:
            add("PA_OK", "ok", "pa_ok", pa_ref, pa=pa)
            est = int(trip.get("est_total") or 0)
            if est and total > est * 1.2:
                add("PA_OVER", "warn", "pa_over", "§2.5", pct=round((total - est) * 100 / est), est=fmt(est))
            s_, e_ = parse_date(report.get("start_date")), parse_date(report.get("end_date"))
            ts_, te_ = parse_date(trip.get("start_date")), parse_date(trip.get("end_date"))
            other_place = (trip.get("destination") or "").strip().lower() not in (report.get("destination") or "").strip().lower()
            if est and ((s_ and ts_ and s_ < ts_) or (e_ and te_ and e_ > te_) or other_place):
                add("PA_DATES", "warn", "pa_dates", "§2.5", pa=pa)
    elif report.get("overseas"):
        add("PREAPPROVAL", "error", "pa_overseas", "§2.1")
    elif total > limits.get("pa_domestic"):
        add("PREAPPROVAL", "error", "pa_domestic", "§2.2", total=fmt(total))
    end = parse_date(report.get("end_date"))
    late = False
    ref_day = submitted_on or today
    if end:
        age = (ref_day - end).days
        if age > 90:
            add("LATE", "error", "late_90", "§10.2", age=age)
        elif age > 30:
            late = True
            add("LATE", "warn", "late_30", "§10.2", age=age)
        elif submitted_on:
            add("DEADLINE_OK", "ok", "deadline_ok", "§10.1")
        else:
            add("DEADLINE_OK", "ok", "deadline_left", "§10.1", left=max(0, 30 - age))
    if not expenses:
        add("NO_LINES", "warn", "no_lines", "§11")
    pdays = personal_days({"start": parse_date(report.get("start_date")), "end": parse_date(report.get("end_date")),
                           "travel_start": parse_date(report.get("travel_start")), "travel_end": parse_date(report.get("travel_end"))})
    if pdays:
        add("PERSONAL_DAYS", "info", "personal_days", "§18", days=", ".join(x.strftime("%m-%d") for x in pdays))
    if advance:
        add("ADVANCE", "info", "advance_owed" if payout < 0 else "advance_deducted", "§12.4, §14.3", adv=fmt(advance), owed=fmt(-payout))
    for e in expenses:
        for c in (e.get("checks") or []):
            if c["sev"] in ("error", "warn") and c["id"] not in ("OVERSEAS",):
                prefix = f"{e.get('merchant') or e.get('category')}: "
                items.append({**c, "expense_id": e["id"], "prefix": prefix, "text": prefix + c["text"]})
    chain = chain_for(total, late)
    if cosign and cosign.get("owner_id") != report.get("user_id"):
        chain.insert(1, ("Cost Center Owner", "cc_owner"))      # charged to someone else's budget: its owner co-signs
    v, errs, warns = verdict(items)
    return {"items": items, "verdict": v, "errors": errs, "warnings": warns, "per_diem": pdiem, "expenses_krw": exp_total,
            "total_krw": total, "corporate_krw": corporate, "advance_krw": advance, "payout_krw": payout,
            "chain": [s[0] for s in chain], "chain_roles": [s[1] for s in chain]}


def localize_pre(pre: dict) -> dict:
    """A stored pre-check, rendered in the current request language."""
    if not pre:
        return pre
    pre = dict(pre)
    pre["items"] = localize(pre.get("items"))
    pd = pre.get("per_diem") or {}
    if pd.get("days"):
        overseas = pd.get("overseas", pd.get("rate_krw", 0) > limits.get("per_diem_domestic"))
        tier = pd.get("tier") or ("A" if pd.get("rate_krw", 0) >= per_diem_usd("A") * USD_FALLBACK else "other")
        pre["per_diem"] = {**pd, "label": per_diem_label(pd["days"], pd.get("meals", 0), overseas, tier)}
    pre["chain_labels"] = [i18n.w(c) for c in pre.get("chain", [])]
    return pre


def recommendation(pre: dict) -> str:
    """Approver recommendation: errors → return, warnings → review, clean → approve."""
    return {"error": "return", "warn": "review", "ok": "approve"}[pre["verdict"]]


def expected_payment(approved: dt.date) -> dt.date:
    """§12.1: paid with payroll on the 25th; fully approved after the 15th → next month. When the 25th is a weekend or
    public holiday, payroll (and the reimbursement) goes out on the business day before."""
    y, m = approved.year, approved.month
    if approved.day > 15:
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return holidays.previous_business_day(dt.date(y, m, 25))


def business_days_between(a: dt.datetime, b: dt.datetime) -> int:
    """Business days (§1.3: Monday–Friday except Korean public holidays) after a, up to b."""
    return holidays.business_days_between(a.date(), b.date())
