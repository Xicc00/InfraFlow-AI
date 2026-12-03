"""Korean / Chinese → English term map for retrieval.

The company documents are written in English, but employees ask in Korean and Chinese too. Keyword search cannot
match "호텔 한도" against "Accommodation … cap", so every Korean or Chinese term below is mapped to the English words the
documents use. It works offline and instantly; when an embedding model is configured, semantic search adds the
meaning-based matches on top (see embed.py).

Longer terms win: "회의실" (meeting room) is matched before "회의" (meeting), and a matched term is removed from the
question so that its parts are not matched again.
"""

# (Korean terms, Chinese terms — separated by |, English words used in the documents)
GROUPS = [
    # ---- accommodation, limits ----
    ("호텔|숙박|숙소|객실|방값|숙박비", "酒店|住宿|宾馆|饭店|房费|客房|住宿费", "hotel accommodation night"),
    ("한도|상한|상한액|최대|얼마까지", "上限|限额|标准|最多|最高", "cap maximum"),
    ("조식|아침", "早餐|早饭", "breakfast"),
    ("체크인|체크아웃", "入住|退房", "check-in check-out"),
    ("서비스드 레지던스|장기 숙박", "长住|服务式公寓", "serviced apartment nights"),
    ("미니바|룸서비스|스파|헬스장", "迷你吧|客房服务|水疗|健身房", "minibar spa fitness"),
    # ---- air ----
    ("항공권|비행기|항공편|항공|국내선|국제선|비행", "机票|航班|飞机|坐飞机|国内航班|国际航班", "air flight fare airline"),
    ("비즈니스석|비즈니스 클래스", "商务舱", "business class"),
    ("이코노미|일반석", "经济舱", "economy class"),
    ("수하물|위탁|수화물|짐", "行李|托运", "baggage checked bag"),
    ("좌석 지정|업그레이드|라운지", "选座|升舱|贵宾室|休息室", "seat upgrade lounge"),
    ("마일리지", "里程|积分", "miles frequent-flyer"),
    ("여행사", "旅行社", "travel agency"),
    # ---- ground transport ----
    ("택시|카카오택시", "出租车|打车|的士|网约车", "taxi"),
    ("지하철|버스|대중교통", "地铁|公交|公交车|公共交通", "public transportation subway bus"),
    ("공항|리무진", "机场|机场大巴", "airport transfer limousine railroad"),
    ("기차|열차|고속철도|특실|일반실|새마을", "火车|高铁|动车|一等座|特等座|商务座|二等座", "rail ktx srt first class standard"),
    ("렌터카|렌트카|차량|렌트", "租车", "rental car"),
    ("자가용|개인 차량|개인차|자차|내 차|유류비|기름값|주유", "私家车|自己的车|自驾|开车|油费|加油", "personal car km fuel"),
    ("통행료|톨게이트|하이패스", "过路费|高速费", "tolls"),
    ("주차", "停车", "parking"),
    ("과태료|벌금|주차위반|딱지|견인", "罚款|罚单|违章|拖车", "fines traffic parking tickets towing"),
    # ---- per diem, meals ----
    ("일비|출장비|식비|식대|밥값|출장수당", "日补贴|出差补贴|补贴|餐补|伙食费|餐费|饭钱|出差津贴", "per diem daily allowance meal"),
    ("회식|팀 식사|동료", "聚餐|团队聚餐|同事吃饭", "colleagues team dinners"),
    # ---- client entertainment ----
    ("접대|거래처|고객|손님|클라이언트", "招待|客户|请客|应酬", "client entertainment"),
    ("술값|주류|맥주|와인|소주|음주", "酒水|喝酒|啤酒|红酒|白酒", "alcohol"),
    ("선물|기프트", "礼物|礼品|送礼", "gift"),
    ("상품권", "购物卡|礼品卡|代金券", "gift certificates"),
    ("공무원|김영란법|청탁금지법|기자|교사", "公务员|记者|老师|教师", "public official graft act journalist teacher"),
    ("노래방|술집|클럽|유흥", "KTV|酒吧|夜店|卡拉OK", "bars clubs karaoke"),
    # ---- receipts ----
    ("영수증|증빙|전표|카드전표", "收据|发票|凭证|小票|单据", "receipt itemized proof"),
    ("분실|잃어버", "丢了|丢失|遗失|弄丢", "lost"),
    ("현금영수증|지출증빙", "现金收据", "cash receipt business use"),
    ("세금계산서", "税务发票|增值税发票|专票", "tax invoice"),
    ("간이영수증", "手写收据", "simple receipt"),
    ("팁", "小费", "tips"),
    ("환율|외화|달러|엔화|환전|원화", "汇率|外币|美元|日元|换汇|韩元", "currency exchange rate foreign"),
    # ---- deadlines, approval, payment ----
    ("마감|기한|언제까지|며칠|제출", "截止|期限|多久|几天|提交", "submission deadline submit days"),
    ("결재|승인|결재자|결재라인|결재 라인", "审批|批准|审批人|审批链|审批流程", "approval approver chain"),
    ("사전승인|사전 승인|품의|출장신청|출장 신청", "事前审批|事先审批|预审批|出差申请", "pre-approval number request"),
    ("대결|부재", "代批|代理审批", "delegate leave"),
    ("반려", "退回|驳回", "returned report"),
    ("지급|입금|정산|환급|언제 받|돈", "到账|打款|发放|报销款|什么时候|钱", "reimbursement payroll paid"),
    ("코스트센터|코스트 센터|비용센터", "成本中心", "cost center code"),
    # department words from the glossary (§22) — mapped to the department word itself, so the glossary explains it
    ("예산코드|예산 코드", "预算代码|预算编码", "budget code"),
    ("프로젝트 코드|프로젝트코드", "项目代码|项目编号", "project code"),
    ("캠페인 코드", "活动代码", "campaign code"),
    ("일당|데일리 수당", "每日津贴", "daily allowance"),
    ("경비 보고서|경비보고서|출장보고서|정산서", "报销单|费用报告|报销表", "expense report"),
    ("필수|항목|기입", "必填|填写|字段", "required fields"),
    # ---- corporate card, advance ----
    ("법인카드|법카|회사카드|회사 카드", "公司卡|企业卡|法人卡|公务卡", "corporate card"),
    ("개인카드|개인 카드", "个人卡|自己的卡|私人卡", "personal credit card"),
    ("가지급금|선급금|가불|선지급", "预支|借款|备用金|预付款", "travel advance"),
    ("현금 인출", "取现|提现", "cash withdrawals"),
    # ---- cancellations, conferences ----
    ("취소|노쇼|일정 변경|변경|수수료|위약금", "取消|改签|变更|退票|爽约|手续费|违约金", "cancellation change fee no-show"),
    ("학회|컨퍼런스|세미나|전시회|박람회|등록비|참가비", "会议|展会|研讨会|学会|报名费|注册费|参会", "conference trade show seminar registration fee"),
    ("자격증|교육|시험", "证书|培训|考试", "certificate training exam"),
    # ---- safety, insurance, personal days ----
    ("안전|위험|여행경보|여행 경보|비상|응급|사고|재난|파업", "安全|危险|紧急|事故|灾害|罢工|旅行警告", "safety emergency disruption"),
    ("아프|병원|의료|질병|다쳤", "生病|医院|医疗|看病|受伤", "illness medical insurance"),
    ("보험", "保险", "insurance"),
    ("비자", "签证", "visa"),
    ("개인 일정|휴가|연차|주말|연장", "私人|休假|年假|周末|延长|顺便旅游", "personal days leave weekend"),
    ("가족|동반|친구|배우자", "家人|同行|朋友|家属|配偶", "companion family friends"),
    ("같이|함께|여러 명|팀원|단체", "一起|多人|同事|团队出差", "group several employees together shared"),
    ("나눠|분할|쪼개", "拆单|分开报|拆分", "split bill"),
    ("감사|부정|허위", "审计|虚报|违规", "audits misuse"),
    # ---- places ----
    ("해외|외국|출국", "海外|国外|出国|境外", "overseas"),
    ("국내", "国内", "domestic"),
    ("서울", "首尔", "seoul"), ("도쿄", "东京", "tokyo"), ("뉴욕", "纽约", "new york"), ("런던", "伦敦", "london"),
    ("싱가포르", "新加坡", "singapore"), ("홍콩", "香港", "hong kong"), ("파리", "巴黎", "paris"), ("제주", "济州", "jeju"),
    # ---- General Affairs ----
    ("사무용품|비품|문구|볼펜|복사용지|토너", "办公用品|文具|打印纸|墨盒", "office supplies"),
    ("명함", "名片", "business cards"),
    ("회의실", "会议室", "meeting rooms"),
    ("다과|간식|케이터링|커피", "茶点|零食|咖啡", "catering"),
    ("방문객|방문자|외부 손님", "访客|来访|外部客人", "visitors"),
    ("출입증|출입카드|사원증", "门禁卡|工牌|员工卡", "access card"),
    ("경조사|결혼|결혼식|부고|장례|조의금|축의금|출산|돌아가", "婚礼|结婚|丧事|葬礼|去世|生孩子|慰问金|礼金|出生", "congratulatory condolence wedding death birth funeral"),
    ("택배|우편|퀵|소포", "快递|邮寄|寄件|包裹", "courier mail parcels"),
    ("고장|수리|에어컨", "坏了|维修|报修|空调", "broken repairs"),
    ("분실물|습득물", "失物招领", "lost found"),
    ("노트북|모니터|소프트웨어", "笔记本电脑|显示器|软件", "laptops monitors software"),
    ("총무", "总务|行政", "general affairs"),
]

TERMS = sorted(((term, english) for ko, zh, english in GROUPS for term in (ko.split("|") + zh.split("|")) if term),
               key=lambda x: -len(x[0]))


def translate(question: str):
    """→ (english words, [{"term": "호텔", "to": "hotel accommodation night"}])"""
    s = question
    words, hits = [], []
    for term, english in TERMS:
        if term.isascii():      # KTV etc. are matched case-insensitively
            idx = s.lower().find(term.lower())
        else:
            idx = s.find(term)
        if idx < 0:
            continue
        s = s[:idx] + " " * len(term) + s[idx + len(term):]
        words += english.split()
        hits.append({"term": term, "to": english})
    return words, hits
