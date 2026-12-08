"""⑤ Insights: pilot KPIs, department heatmap and the AI-written summary."""
import json

from starlette.concurrency import run_in_threadpool

from .. import ai, analytics, db, i18n, rules
from ..config import COMPANY
from .common import api, body, R


@api("admin", "executive", "manager", "auditor", "finance")
async def insights(request, user):
    return analytics.compute()


LANG_NAME = {"en": "English", "ko": "Korean", "zh": "Simplified Chinese"}


@api("admin", "executive")
async def insights_ai(request, user):
    d = analytics.compute()
    data = {"departments": [{k: x[k] for k in ("name", "users", "questions", "resolved_pct", "gaps", "csat")} |
                            {"top_topics": sorted(((t, n) for t, n in x["topics"].items() if t != "gap"), key=lambda z: -z[1])[:3]} for x in d["departments"]],
            "unanswered": [{k: g[k] for k in ("question", "count", "departments", "status")} for g in d["gaps"]],
            "receipt_issues": {i["label"]: i["count"] for i in d["issues"]}, "kpis": d["kpis"], "approvals": d["approvals"]}
    if ai.active() == "offline":
        top = d["departments"][0] if d["departments"] else None
        gap = d["gaps"][0] if d["gaps"] else None
        iss = d["issues"][0] if d["issues"] else None
        L = {"gap": {"en": "1. Answer \"{q}\" in the FAQ ({n}× unanswered, {d}).", "ko": "1. FAQ에 \"{q}\" 답변을 추가하세요 ({n}회 미답변, {d}).",
                     "zh": "1. 在 FAQ 中回答“{q}”（{n} 次未能回答，{d}）。"},
             "iss": {"en": "2. Brief employees on \"{l}\" — the most common receipt issue ({n}× caught before Finance).",
                     "ko": "2. 가장 흔한 영수증 문제 \"{l}\"에 대해 직원들에게 안내하세요 (재무팀 전에 {n}회 발견).",
                     "zh": "2. 向员工说明“{l}”——这是最常见的收据问题（在财务审核前发现 {n} 次）。"},
             "top": {"en": "3. {name} asks the most questions ({n}); show them the glossary and top answers.",
                     "ko": "3. {name}에서 질문이 가장 많습니다 ({n}건). 용어집과 자주 묻는 답변을 공유하세요.",
                     "zh": "3. {name}提问最多（{n} 个），请向他们介绍术语表和常见回答。"},
             "next": {"en": "Next department to onboard: {d} — the heaviest question load.", "ko": "다음 도입 부서: {d} — 질문 부담이 가장 큽니다.",
                      "zh": "下一个上线的部门：{d}——提问负担最重。"},
             "exec": {"en": "For executives: CSAT {c}%, accuracy {a}%, repeat questions to Admin −{r}%.", "ko": "경영진 요약: 만족도 {c}%, 정확도 {a}%, 관리부서 반복 문의 −{r}%.",
                      "zh": "给管理层：满意度 {c}%，准确率 {a}%，行政部门重复提问 −{r}%。"}}
        lines = []
        if gap:
            lines.append(i18n.fmt(L["gap"], q=gap["question"], n=gap["count"], d=i18n.join([i18n.w(x) for x in gap["departments"]])))
        if iss:
            lines.append(i18n.fmt(L["iss"], l=i18n.w(iss["label"]), n=iss["count"]))
        if top:
            lines.append(i18n.fmt(L["top"], name=i18n.w(top["name"]), n=top["questions"]))
        lines.append(i18n.fmt(L["next"], d=i18n.dept(d["first_department"])))
        lines.append(i18n.fmt(L["exec"], c=d["kpis"]["csat"], a=d["kpis"]["accuracy"], r=d["kpis"]["tally_reduction"]))
        return {"text": "\n".join(lines), "mode": "rules"}
    prompt = f"""You are an analyst helping the Admin and Finance team of {COMPANY}, using data from InfraFlow AI.
Write exactly 3 numbered recommendations. Each is 2 short sentences: (1) the action — add a policy rule or FAQ, train a department, or change a process — naming the policy section and the department; (2) why, quoting numbers from the data.
Then one line starting with "Next department to onboard:" naming one department and why, in one sentence.
Then one line starting with "For executives:" summarizing the result in one sentence.
Use only the data below. No headings, under 170 words. Write in {LANG_NAME[i18n.lang()]} (keep the two line prefixes translated naturally).

Data (JSON):
{json.dumps(data, ensure_ascii=False, default=str)}"""
    text, prov, _, model = await run_in_threadpool(ai.complete, prompt, (), False, 600, user["id"])
    return {"text": text, "mode": model}


@api("admin")
async def set_tally(request, user):
    b = await body(request)
    t = {k: max(0, int(b.get(k) or 0)) for k in ("base", "w1", "w2", "w3")}
    db.set_setting("tally", t)
    return t


routes = [
    R("/api/insights", insights),
    R("/api/insights/ai", insights_ai, ["POST"]),
    R("/api/insights/tally", set_tally, ["PUT"]),
]
