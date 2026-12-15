"""Request language (English / Korean / Chinese) for server-generated text: rule checks, stages, summaries.

The browser sends `X-Lang: en|ko|zh`; the API wrapper stores it in a context variable for the request.
Stored data keeps message keys + values, so the same check reads correctly in any language later."""
import contextvars

LANGS = ("en", "ko", "zh")
_LANG = contextvars.ContextVar("lang", default="en")


def set_lang(value: str):
    _LANG.set(value if value in LANGS else "en")


def lang() -> str:
    return _LANG.get()


def pick(d: dict) -> str:
    return d.get(lang()) or d["en"]


def fmt(template: dict, **vals) -> str:
    return pick(template).format(**vals)


# shared vocabulary
WORDS = {
    "Card slip": {"ko": "카드 매출전표", "zh": "刷卡单"}, "Cash receipt for business use": {"ko": "현금영수증 (지출증빙용)", "zh": "现金收据（业务用）"},
    "Cash receipt for income deduction": {"ko": "현금영수증 (소득공제용)", "zh": "现金收据（个人所得扣除用）"}, "Tax invoice": {"ko": "세금계산서", "zh": "税务发票"},
    "Simple receipt": {"ko": "간이영수증", "zh": "简易收据"}, "receipt threshold": {"ko": "영수증 제출 기준", "zh": "收据门槛"},
    "corporate-card rule for client entertainment": {"ko": "접대비 법인카드 기준", "zh": "客户招待须用公司卡的门槛"},
    "simple-receipt limit": {"ko": "간이영수증 한도", "zh": "简易收据上限"},
    "at night": {"ko": "심야에", "zh": "深夜"}, "on a weekend": {"ko": "주말에", "zh": "周末"}, "on a public holiday": {"ko": "공휴일에", "zh": "公休日"}, "Minibar": {"ko": "미니바", "zh": "迷你吧"}, "In-room movie": {"ko": "객실 유료 영화", "zh": "客房付费电影"}, "Spa / fitness": {"ko": "스파·피트니스", "zh": "水疗/健身"}, "Laundry": {"ko": "세탁", "zh": "洗衣"}, "Room upgrade": {"ko": "객실 업그레이드", "zh": "房型升级"}, "Not reimbursable": {"ko": "지급 제외 항목", "zh": "不予报销项目"},
    "The AI is busy or the usage limit was reached. Please try again in a moment.": {"ko": "AI가 바쁘거나 사용 한도에 도달했습니다. 잠시 후 다시 시도하세요.", "zh": "AI 正忙或已达到使用上限，请稍后再试。"},
    "The AI model is overloaded right now (Google side).": {"ko": "지금 AI 모델이 과부하 상태입니다 (Google 측).", "zh": "AI 模型当前负载过高（Google 侧）。"},
    "No AI model is configured on the server.": {"ko": "서버에 AI 모델이 설정되어 있지 않습니다.", "zh": "服务器上没有配置 AI 模型。"},
    "The AI is not available right now. Please try again.": {"ko": "지금은 AI를 사용할 수 없습니다. 다시 시도하세요.", "zh": "AI 暂时不可用，请重试。"},
    "Showing the matching policy text instead.": {"ko": "대신 관련 규정 원문을 보여 드립니다.", "zh": "改为显示相关的政策原文。"},
    "The AI provider does not serve this server's region.": {"ko": "AI 제공자가 이 서버의 지역을 지원하지 않습니다.", "zh": "AI 服务商不支持该服务器所在地区。"},
    "The AI server could not be reached.": {"ko": "AI 서버에 연결할 수 없습니다.", "zh": "无法连接 AI 服务器。"},
    "Sales": {"ko": "영업", "zh": "销售部"},
    "Marketing": {"ko": "마케팅", "zh": "市场部"},
    "IT": {"ko": "IT", "zh": "IT"},
    "Operations": {"ko": "운영", "zh": "运营部"},
    "Finance & General Affairs": {"ko": "재무·총무", "zh": "财务与总务"},
    "Cost Center Code missing or wrong format (§11)": {"ko": "코스트 센터 코드 누락 또는 형식 오류 (§11)", "zh": "成本中心代码缺失或格式错误（§11）"},
    "Submitted more than 30 days after the trip (§10)": {"ko": "출장 후 30일이 지나 제출 (§10)", "zh": "出差结束超过 30 天才提交（§10）"},
    "Pre-Approval Number missing (§2)": {"ko": "사전 승인 번호 누락 (§2)", "zh": "缺少事前审批编号（§2）"},
    "Hotel above the nightly cap (§5)": {"ko": "1박 한도를 넘는 호텔 (§5)", "zh": "酒店超过每晚上限（§5）"},
    "Taxi without a valid reason (§7.2)": {"ko": "정당한 사유 없는 택시 (§7.2)", "zh": "无正当理由乘坐出租车（§7.2）"},
    "Client entertainment without attendees / purpose (§8.1)": {"ko": "참석자·목적이 없는 거래처 접대 (§8.1)", "zh": "客户招待缺少参加者或目的（§8.1）"},
    "Client entertainment above 50,000 KRW per person (§8.2)": {"ko": "1인당 50,000원을 넘는 거래처 접대 (§8.2)", "zh": "客户招待每人超过 50,000 韩元（§8.2）"},
    "Personal meal claimed separately (per diem, §6.2)": {"ko": "개인 식대 별도 청구 (일비에 포함, §6.2)", "zh": "个人餐费单独报销（已含在日补贴中，§6.2）"},
    "Unsupported currency (§9.2)": {"ko": "지원하지 않는 통화 (§9.2)", "zh": "不支持的币种（§9.2）"},
    "Receipt missing for 30,000 KRW or more (§9.1)": {"ko": "30,000원 이상인데 영수증 없음 (§9.1)", "zh": "30,000 韩元及以上却缺少收据（§9.1）"},
    "Possible duplicate receipt": {"ko": "중복 영수증 의심", "zh": "可能重复的收据"},
    "Business class without approval (§4.2)": {"ko": "승인 없는 비즈니스석 (§4.2)", "zh": "未经批准的商务舱（§4.2）"},
    "Expense date outside the trip dates (§1.2)": {"ko": "출장 기간 밖의 지출일 (§1.2)", "zh": "费用日期不在出差期间内（§1.2）"},
    "Required report fields missing (§11)": {"ko": "보고서 필수 항목 누락 (§11)", "zh": "报告缺少必填项（§11）"},
    "Direct Manager": {"ko": "직속 상사", "zh": "直属上级"},
    "Cost Center Owner": {"ko": "코스트 센터 책임자", "zh": "成本中心负责人"},
    "Department Head": {"ko": "부서장", "zh": "部门负责人"},
    "Finance Director": {"ko": "재무 이사", "zh": "财务总监"},
    "Seoul": {"ko": "서울", "zh": "首尔"},
    "Other Korea": {"ko": "기타 국내 지역", "zh": "韩国其他地区"},
    "Overseas Tier A": {"ko": "해외 A등급 도시", "zh": "海外A级城市"},
    "Overseas Other": {"ko": "기타 해외 지역", "zh": "海外其他城市"},
    "Carrying equipment or samples": {"ko": "장비 또는 샘플 운반", "zh": "携带设备或样品"},
    "No public transport available": {"ko": "이용 가능한 대중교통 없음", "zh": "没有可用的公共交通"},
    "trip purpose": {"ko": "출장 목적", "zh": "出差目的"},
    "destination": {"ko": "출장지", "zh": "目的地"},
    "start date": {"ko": "시작일", "zh": "开始日期"},
    "end date": {"ko": "종료일", "zh": "结束日期"},
    "overseas": {"ko": "해외", "zh": "海外"},
    "domestic": {"ko": "국내", "zh": "国内"},
}


def w(word: str) -> str:
    """Translate a fixed word/phrase; unknown words pass through."""
    return WORDS.get(word, {}).get(lang(), word)


def money(amount_str: str, unit="KRW") -> str:
    """'180,000 KRW' style amounts read naturally in each language."""
    if unit != "KRW":
        return f"{amount_str} {unit}"
    return {"ko": f"{amount_str}원", "zh": f"{amount_str}韩元"}.get(lang(), f"{amount_str} KRW")


def dept(name: str) -> str:
    """'Sales and Marketing' → '영업 및 마케팅' / '销售部和市场部'."""
    parts = [w(p) for p in (name or "").split(" and ")]
    return {"ko": " 및 ", "zh": "和"}.get(lang(), " and ").join(parts)


def join(items) -> str:
    return ("、" if lang() == "zh" else ", ").join(items)
