# Where every rule comes from — basis and sources for the demo knowledge base

> Companion to **Business Travel & Expense Policy v2.1** (`policy.md`) and **General Affairs Guide v1.1** (`ga_guide.md`).
> Both documents are fictional samples for the InfraFlow AI pilot, but every amount and rule below is traced to a law, a public
> benchmark, market data or a documented company decision. Checked on 2026-12-03. This file is **not** given to the AI as
> policy — it explains the policy to the people who review it.

**Basis types**

| Type | Meaning |
| --- | --- |
| LAW | Korean law or regulation that every company must follow |
| PUBLIC | Rule for civil servants or public institutions, used as a benchmark (not binding for a private company) |
| MARKET | Market data (prices, rates) |
| PRACTICE | Common practice in other organisations' published rules |
| COMPANY | Decision of the demo company — reasonable, but to be validated with the customer during the pilot |

Main public benchmark: the Regulations on Travel Expenses for Public Officials (공무원 여비 규정, in force 2026-07-01,
[current text](https://www.nepla.ai/law/%EA%B3%B5%EB%AC%B4%EC%9B%90%20%EC%97%AC%EB%B9%84%20%EA%B7%9C%EC%A0%95/20260701),
[official site](https://www.law.go.kr/법령/공무원여비규정)).

## §1 Scope and Definitions

- **Job levels Staff / Manager / Director** — mirrors the public rule, which splits travellers into two groups (director-general level and above vs. everyone else) for rail class and hotel caps. [Summary of 별표 1·2](https://gongmuwon.studygov.kr/wiki/travel-allowance/) *(PUBLIC → COMPANY: three levels instead of two)*
- **Business day excludes Korean public holidays** — standard definition. *(COMPANY)*

## §2 Pre-Approval

- **Overseas: 10 business days before departure** — public bodies ask for more (e.g. the Korea Customs Service wants overseas-trip review requests at least 30 days ahead, [훈령](https://www.law.go.kr/LSW/flDownload.do?flSeq=139290927)); a company needs less review but enough time to book flights 14 days ahead (§4.4). *(PUBLIC benchmark → COMPANY)*
- **Domestic only above 1,000,000 KRW**, **update when the estimate rises > 20%** — internal-control thresholds. *(COMPANY)*

## §3 Approval Chain (by total claim amount)

- **1,000,000 / 5,000,000 KRW thresholds and 3 business days per approver** — typical delegation-of-authority (위임전결) design; the 3-day target is measured on the Insights page. *(COMPANY — validate with the customer's 전결 rules)*
- **Delegate approval (대결) while on leave** — standard Korean approval practice. *(PRACTICE)*

## §4 Air Travel

- **Business class only for > 8 h flights and Director level, or with written approval** — no public benchmark found for the 8-hour threshold; public rules tie the travel class (e.g. rail 특실) to the traveller's grade. *(COMPANY — validate)*
- **Employees keep personal miles** — differs on purpose from civil servants, who must use "public mileage" on official trips ([인사혁신처](https://www.mpm.go.kr/mpm/info/resultPay/bizPay04)); tracking miles costs more than it saves for a 500-person company. *(PUBLIC contrast → COMPANY)*
- **One checked bag; no paid seats, lounges or upgrades** *(COMPANY)*

## §5 Accommodation (maximum per night, taxes included)

- **Seoul 180,000 KRW** — public cap for Seoul is 100,000 KRW, other metropolitan cities 80,000 KRW, elsewhere 70,000 KRW ([별표 2 summary](https://gongmuwon.studygov.kr/wiki/travel-allowance/); confirmed by the 2026 amendment notice, [정책브리핑](https://dazabi.com/insurance_magazine/article.php?id=28207)). Market: Seoul hotels averaged about 248,000 KRW per night in 2025 ([CBRE via 한국경제](https://landvalueup.hankyung.com/?p=14975)), 4–5-star hotels about 338,000 KRW ([문화체육관광부 via 한국경제](https://www.hankyung.com/amp/2026062608301)). The cap sits between the public cap and the market average, which includes luxury hotels; it covers weekday business hotels. *(PUBLIC + MARKET → COMPANY)*
- **Other Korean cities 120,000 KRW** — 1.5× the public caps of 70,000–80,000 KRW. *(PUBLIC → COMPANY)*
- **Tier A cities = the "Grade 가" cities** of the public overseas-travel table (Tokyo, New York, Los Angeles, San Francisco, Washington D.C., London, Paris, Geneva, Hong Kong, Singapore; Moscow left out because of the special travel advisory). [KAIST 국외여비 지급표, 2023](https://rule.kaist.ac.kr/lmxdata/attach/2023/12/upload_895887798470797739_p8.pdf) *(PUBLIC)*
- **Tier A 250 USD** — public-institution caps for Grade 가 are 176–223 USD for staff and 389 USD for executives ([KAIST, 2023](https://rule.kaist.ac.kr/lmxdata/attach/2023/12/upload_895887798470797739_p8.pdf)); the US government allows 360 USD for Tokyo ([State Department rate via PerDiem101](https://www.perdiem101.com/oconus/2025/tokyo-city-japan-rate)). 250 USD is above the Korean staff level and below the US rate. *(PUBLIC + MARKET → COMPANY)*
- **Other overseas 180 USD** — public-institution caps for Grade 나 are 137–160 USD for staff; 180 USD leaves room for Grade 나 capitals with high prices (e.g. Germany, Canada, Australia). *(PUBLIC → COMPANY)*
- **Exceptions at most +30% in Korea and +50% overseas** — the same margins the public rule allows for unavoidable overspending (공무원 여비 규정 제16조 ①). [text](https://www.nepla.ai/law/%EA%B3%B5%EB%AC%B4%EC%9B%90%20%EC%97%AC%EB%B9%84%20%EA%B7%9C%EC%A0%95/20260102) *(PUBLIC)*
- **Staying with friends or family: 20,000 KRW per night** — same amount as the public practice for nights spent at a relative's home. [법제처 해석례](https://opinion.lawmaking.go.kr/nl4lo/ls/example/suggest/2021000402?yType=O) *(PUBLIC)*

## §6 Daily Allowance (Per Diem)

- **Domestic 50,000 KRW = 25,000 meals + 25,000 incidentals** — exactly the public daily allowance (일비 25,000 + 식비 25,000 KRW). [summary](https://gongmuwon.studygov.kr/wiki/travel-allowance/) *(PUBLIC)*
- **Overseas 100 USD in Tier A, 70 USD elsewhere** — public-institution staff rates (일비 + 식비) are 111 USD for Grade 가, 89 USD for 나 and 74 USD for 다 ([KAIST, 2023](https://rule.kaist.ac.kr/lmxdata/attach/2023/12/upload_895887798470797739_p8.pdf)); the US government pays 126 USD for meals and incidentals in Tokyo ([PerDiem101](https://www.perdiem101.com/oconus/2025/tokyo-city-japan-rate)). *(PUBLIC + MARKET → COMPANY)*
- **−30% for a day with a provided meal** — simplified version of the public practice of deducting provided meals from the meal allowance. *(PUBLIC → COMPANY)*
- **Departure and return days count as full days** — keeps the calculation simple; the receipt checker computes it this way. *(COMPANY)*

## §7 Ground Transportation (Taxis, Rail and Cars)

- **Taxi 22:00–06:00** — Seoul's night taxi surcharge starts at 22:00 (22:00–04:00) ([서울시](https://news.seoul.go.kr/traffic/archives/1659)); the window runs to 06:00 to cover early departures before public transport is a realistic option. *(MARKET → COMPANY)*
- **Personal car = distance × (gasoline price ÷ 10 km/L) + tolls + parking** — common corporate formula ([guide](https://glasswallet.com/calculate/fuel-cost/business-expense)); public rules pay rail/bus fare and allow fuel only when the car was unavoidable ([교육훈련여비 기준 비고](https://www.law.go.kr/LSW/flDownload.do?flSeq=170649721)). Gasoline averaged 1,854.7 KRW/L in the third week of November 2026 (Opinet, [연합뉴스](https://www.koreancenter.or.kr/news/articleView.html?idxno=1442990)) → about 185 KRW/km. *(PRACTICE + MARKET)*
- **No double claim with the monthly car allowance (자가운전보조금)** — paying both can make the fuel money taxable salary. [guide](https://glasswallet.com/calculate/fuel-cost/business-expense) *(LAW, tax treatment)*
- **Only the driver claims when colleagues share a car** — same rule as POSTECH's travel regulation. [POSTECH](https://postech.ac.kr/app/board/regulations/pdf/reg_3170.do) *(PRACTICE)*
- **KTX first class for Director level** — public rule: rail first class (특실) for director-general level and above, standard class for others. [한국교육신문](https://hangyo.com/news/article.html?no=23603) *(PUBLIC)*

## §8 Client Entertainment

- **50,000 KRW per person; gifts up to 50,000 KRW** — the same numbers as the Improper Solicitation and Graft Act, so one limit works for every guest: meals were raised from 30,000 to 50,000 KRW on 2024-08-27 ([SBS Biz](https://biz.sbs.co.kr/amp/article/20000188709)); congratulatory/condolence money 50,000 KRW and agricultural/livestock/fishery gifts 150,000 KRW ([데일리안](https://m.dailian.co.kr/news/view/1401419)). *(LAW)*
- **Over 30,000 KRW: corporate card only (8.8)** — entertainment (기업업무추진비) above 30,000 KRW per payment needs qualified proof, and an employee's personal card does not count; otherwise the whole amount is not deductible. [택스넷](https://www.taxnet.co.kr/contents/practicelecture/practicelecture-list?page=1) *(LAW)*
- **Client congratulatory/condolence money up to 100,000 KRW (8.9)** — tax law accepts up to 200,000 KRW per event with the invitation or notice as proof ([enjoytax](https://enjoytax.net/blog/entertainment-expense-limit-guide)); 100,000 KRW matches what people actually give (average wedding gift 97,900 KRW in a 2026 survey of 1,500 people, [조선일보 via Daum](https://v.daum.net/v/9pKHS94qHE)). *(LAW + MARKET → COMPANY)*
- **No bars, clubs or karaoke** — the same venues public "clean cards" block. [보조사업비 카드 사용제한 업종](https://www.law.go.kr/LSW/flDownload.do?flSeq=160488937) *(PUBLIC)*

## §9 Receipts and Documentation

- **Qualified proof above 30,000 KRW; simple receipts only up to 30,000 KRW** — Corporate Tax Act Art. 116 and its decree Art. 158: card slips, cash receipts and (electronic) tax invoices are required above 30,000 KRW per transaction; missing proof costs a 2% penalty. [braindetox](https://braindetox.kr/posts/simple_receipt_qualified_evidence_30000.html), [watax](https://www.watax.kr/penalties/proper-receipt-penalty) *(LAW)*
- **Itemized receipt for every line of 30,000 KRW or more** — 1 KRW stricter than the tax threshold so the rule reads simply. *(COMPANY)*
- **Lost receipts: two declarations per year** *(COMPANY)*
- **Tips up to 15%** — customary rate for restaurants and taxis in the United States. *(PRACTICE)*

## §10 Submission Deadline

- **30 days; Department Head after 30; nothing after 90** — civil servants claiming extra costs must settle within 1 week (domestic) or 2 weeks (overseas) ([제16조 ②](https://www.nepla.ai/law/%EA%B3%B5%EB%AC%B4%EC%9B%90%20%EC%97%AC%EB%B9%84%20%EA%B7%9C%EC%A0%95/20260701)); a public agency allows 2 weeks / 30 days ([한국콘텐츠진흥원](https://www.kocca.kr/about/laws/rule/20260721_23.pdf)); the US tax "safe harbour" is 60 days ([26 CFR 1.62-2](https://www.law.cornell.edu/cfr/text/26/1.62-2)). 30 days fits one payroll cycle. *(PUBLIC + LAW abroad → COMPANY)*
- **Card matching by the 5th business day** — month-end closing practice. *(COMPANY)*

## §11 Required Fields on the Travel Expense Report

- The list is what Finance needs to post the cost (cost center), check the rules (dates, trip type, pre-approval) and prove the expense (receipt yes/no, card yes/no). *(COMPANY)*

## §12 Reimbursement Timing

- **Paid with payroll on the 25th; approved after the 15th → next month** — assumption about the customer's payroll calendar. *(COMPANY — validate)*
- **Business day before when the 25th is a weekend or holiday** — Korean payroll practice: wages must be paid at least once a month on a fixed day (근로기준법 제43조), and companies pay on the preceding business day when that day is a holiday, so pay is not late. [근로기준법 제43조](https://www.law.go.kr/법령/근로기준법) *(LAW + PRACTICE)*

## §13 Corporate Card (법인카드)

- **Blocked merchants** — the public clean-card list: entertainment bars (유흥주점, 단란주점), karaoke, golf courses, casinos and lottery, saunas, massage and beauty services ([보조사업비 카드 사용제한 업종](https://www.law.go.kr/LSW/flDownload.do?flSeq=160488937)); card companies offer this blocking as a service ([BC카드 클린카드](https://docs.channel.io/gowid-guide/ko/articles/%EB%B9%84%EC%94%A8-%EC%97%85%EC%A2%85-%EC%A0%9C%ED%95%9C%ED%81%B4%EB%A6%B0-%EC%84%9C%EB%B9%84%EC%8A%A4-%EC%84%A4%EC%A0%95--6030fbc2)). *(PUBLIC + PRACTICE)*
- **Reason needed for use 23:00–06:00, weekends and holidays** — public agencies limit business-promotion spending to 06:00–23:00 on working days and require a written reason otherwise. [한국콘텐츠진흥원 업무추진비 지침](https://www.kocca.kr/about/laws/rule/20260721_59.pdf) *(PUBLIC)*
- **Entertainment must go on the corporate card** — see §8.8. *(LAW)*
- **Shared department card for staff without their own card** — common Korean practice (부서 공용 법인카드), so the §8.8 rule can be met by everyone; the user matches the transactions as with a personal card. *(PRACTICE)*
- **Business days and holidays** — public holidays and substitute holidays follow the government almanac (월력요항, Korea AeroSpace Administration); Labor Day and Constitution Day are public holidays from 2026. *(LAW)*

## §14 Travel Advance (출장 가지급금)

- **Up to 70%, requested at least 5 business days before departure, settled within 30 days; only for staff without a personal card** — stricter than the US "accountable plan" safe harbour (advance ≤ 30 days before the expense, account within 60 days, return the excess within 120 days, [Kent State summary](https://www.kent.edu/tax/expense-reimbursement-accountable-vs-non-accountable-plan)). An unsettled advance is money the company lent to an employee, so it is collected through payroll. *(LAW abroad → COMPANY)*

## §15 Cancellations, Changes and No-shows

- **Business reason → company pays; personal reason → employee pays; refundable fares up to +20% with approval** *(COMPANY)*

## §16 Conferences, Trade Shows and Training Events

- **Registration fees need pre-approval; provided meals reduce the per diem (§6.3)** *(COMPANY)*
- **Certificate exams and long courses follow the HR training policy** — public rules also keep training travel separate (교육훈련여비). [기준](https://www.law.go.kr/LSW/flDownload.do?flSeq=170649721) *(PUBLIC)*

## §17 Safety, Illness and Emergencies

- **Travel alert levels** — the Ministry of Foreign Affairs uses level 1 (be careful), 2 (avoid non-essential travel), 3 (departure recommended: cancel or postpone), 4 (travel ban), plus a special travel advisory (cancel or postpone unless urgent). [외교부](https://www.mofa.go.kr/www/brd/m_4076/view.do?seq=371465&page=1) *(LAW / PUBLIC)*
- **Consular call center +82-2-3210-0404, 24 hours** [해외안전여행 안내](https://www.yugacrew.com/crewletter/travel-alert-levels) *(PUBLIC)*
- **Medical costs through the group travel insurance, not the expense report** *(COMPANY — matches FAQ-2)*

## §18 Adding Personal Days to a Business Trip

- **Airfare only up to the business-dates fare, with a quote** — the public rule likewise calculates travel costs by the regular route and method (공무원 여비 규정 제4조). [text](https://ko.wikisource.org/wiki/%EA%B3%B5%EB%AC%B4%EC%9B%90_%EC%97%AC%EB%B9%84_%EA%B7%9C%EC%A0%95) *(PUBLIC → COMPANY)*

## §19 Group Travel and Shared Costs

- **Senior employee pays shared costs; no bill splitting; two Directors not on one flight** — internal control and business continuity. *(COMPANY)*

## §20 Expenses That Are Not Reimbursed

- The list matches the clean-card categories (§13) and items that are personal by nature. *(PUBLIC + COMPANY)*

## §21 Audits and Misuse

- **Keep records 5 years after the tax filing deadline** — Framework Act on National Taxes Art. 85-3 (7 years for cross-border transactions). [국세청 가이드북](https://www.nts.go.kr/upload/guide/2016%EB%85%84%EC%9E%AC%EC%82%B0%EC%A0%9C%EC%84%B8%EC%84%B8%EB%AC%B4%EC%A1%B0%EC%82%AC%EA%B0%80%EC%9D%B4%EB%93%9C%EB%B6%81(%EC%82%AC%EC%A0%84%ED%86%B5%EC%A7%80%EC%83%9D%EB%9E%B5).pdf), [정리](https://thecheck.co.kr/tax-books-evidence-retention-five-years/) *(LAW)*
- **Monthly sample audit; honest mistakes not punished** *(COMPANY)*

## §22 Cross-Department Glossary (same meaning, different words)

- Built from how the pilot departments actually ask (Marketing "budget code", IT "project code" for the Cost Center Code); 9 of the 61 simulated pilot questions (15%) used a department word, all from Marketing and IT. *(Pilot data, simulated)*

## GA-1 How to Ask for General Affairs Support

- **Answer within 1 business day** — service target for the Admin desk; measured on the Tickets page. *(COMPANY)*

## GA-2 Office Supplies

- **100,000 KRW team-lead threshold; supplies not claimed as travel expenses** — keeps purchases inside the purchasing process. *(COMPANY)*

## GA-3 Business Cards

- **200 cards, 5 business days** — typical print run and lead time. *(COMPANY)*

## GA-4 Meeting Rooms

- **2-hour limit for large rooms, auto-release after 15 minutes** — common room-booking policy. *(PRACTICE)*

## GA-5 Visitors, Access Cards and Parking

- **Visitor registration one day ahead; 10,000 KRW replacement card; 2-hour visitor parking** *(COMPANY)*

## GA-6 Congratulatory and Condolence Support (경조사)

- **No legal amount exists** — the law sets no amount for company support to employees; the 5-day leave and 50,000 KRW figures people quote come from civil-servant rules and the Graft Act. [비즈폼](https://www.bizforms.co.kr/businessmap/relationship/congrats-money) *(LAW context)*
- **Tax** — support within socially accepted amounts is not taxable salary ([enjoytax](https://enjoytax.net/blog/employee-condolence-holiday-gift-tax)), and a written rule that applies to everyone is what makes it defensible ([국세청 해석 요약](https://albup.co.kr/page/interpretation_detail.php?com_idx=19060)). *(LAW)*
- **Amounts (500,000 / 300,000 / 200,000 KRW)** — about 3–5 times what an individual colleague gives (average 97,900 KRW for weddings and 95,300 KRW for funerals in a 2026 survey, [조선일보 via Daum](https://v.daum.net/v/9pKHS94qHE)). *(MARKET → COMPANY)*

## GA-7 Mail and Courier

- **15:00 cut-off for same-day pickup** — typical courier pickup schedule. *(COMPANY)*

## GA-8 Office Equipment, Repairs and Lost Items

- **IT equipment goes to the IT help desk; lost items kept 30 days** *(COMPANY)*

## Deliberately not covered

- **Mobile roaming** and **laundry on long trips** are left out of both documents so the demo can show the gap loop:
  question → "not found" → Admin desk → answer published as an FAQ.
