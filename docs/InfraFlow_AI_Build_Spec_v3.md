# InfraFlow AI — MVP Build Specification (v3)

> **How to use this file.** Paste the whole file into **Google AI Studio → Build** and run it. It is written as instructions for the AI app builder. Everything the app needs — including the knowledge base (Appendix A) — is in this one file.
>
> Prepared by: OUYUANHUA · Source: Business Model Canvas + Lean Canvas v3 · Version 3.0 (after consultation feedback: department pricing, simplified receipt check with OCR, satisfaction and staffing KPIs)

---

## 0. Instructions to the AI app builder

Build a **working single-page web app** called **InfraFlow AI** exactly as specified below.

- Use **React + TypeScript + Tailwind CSS**. Call the **Gemini API** with the `@google/genai` SDK, using the default Gemini Flash model in AI Studio. Use Gemini's **image input** for receipt OCR and **JSON mode** (`responseMimeType: "application/json"` with a `responseSchema`) wherever this spec asks for JSON.
- No backend, no login. Save app data in `localStorage`. Load the seed and simulated data in §9 on first run.
- Store the knowledge base in **Appendix A** as a constant (`src/data/policy.ts`). Do not change it.
- The app must work immediately, with sample data, so it can be demonstrated in class.
- Where this spec gives a rule, formula, prompt or JSON schema, follow it exactly. Where it is silent, choose the simplest option.
- Demo exchange rates: **1 USD = 1,400 KRW, 1 JPY = 9.5 KRW**. Assumed Admin time per resolved question: **8 minutes**.

## 1. Product summary

| Item | Description |
| --- | --- |
| Product | InfraFlow AI — the AI admin desk for every department |
| Pitch | "Ask, snap and check — grounded in your own company rules." |
| MVP scope | One document: the Business Travel & Expense Policy (Appendix A) |
| Business model | B2B subscription priced **per department** (the company pays). Pilot free for 3 weeks → Department Plan ₩300,000 per department per month → Company Package ₩30M per year |
| Pilot | 8 users in 4 departments (Sales, Marketing, IT, Operations) for 3 weeks |

## 2. Users

| Persona | Need | Where in the app |
| --- | --- | --- |
| Kim Minji — Marketing employee | Understand Finance words, submit receipts that pass | ① Ask, ② Receipt Snap |
| Mr. Park — Admin / Finance staff | Fewer repeat questions; know which rules confuse whom | ⑤ Department Insights |
| Director Lee — department head / executive (buyer) | Evidence before paying; staff capacity | ④ Executive KPIs |

## 3. App layout

Header: logo, "InfraFlow AI", subtitle "AI Admin Desk for every department — Pilot: Business Travel & Expense", a chip "Knowledge base: Travel & Expense Policy v1.0", and an AI-status chip (green "AI: Gemini" or amber "AI: offline (rules only)").

Five tabs, each with a small phase tag:

1. **① Ask** — tag "MVP core" (default tab)
2. **② Receipt Snap** — tag "MVP"
3. **③ Track** — tag "Phase 2" (amber)
4. **④ Executive KPIs**
5. **⑤ Department Insights**

Style: white cards on a light gray-blue background (#F6F8FB); navy #1E3A5F as the main color; teal #0F9F8F for success; amber #B7791F for warnings; red #C53030 for errors; chart blue #257DE0. Body text 15 px. Footer on every tab: "Demo with a fictional policy, people and receipts. Do not enter real personal or financial data. · The AI explains and checks; people approve."

---

## 4. ① Ask — Smart Policy Helper (RAG Q&A)

### 4.1 Retrieval
1. Split Appendix A into one chunk per section (headings starting with `## §`), keeping number and title.
2. Score each chunk by keyword overlap with the question (lower-case, ignore stop words; +1 if the word is in the text, +2 if in the title). Expand the question with the glossary (§13): if it contains any term from the table, add the Finance term. Also add simple synonyms (hotel→accommodation, flight→air/airfare, deadline→submission, meal→per diem, dinner→entertainment, money/paid→reimbursement/payroll, lost→missing).
3. Send the **top 4 chunks + §13** to Gemini. If no chunk scores above 0 (e.g. a Korean or Chinese question), send all sections.
4. Under each answer show a collapsible "Sources used (n)" list.

### 4.2 Prompt (use exactly)
```text
You are InfraFlow AI, a policy assistant for InfraFlow Demo Corp employees.
Answer ONLY from the policy excerpts provided below. Do not use outside knowledge.

Rules:
1. Start with a direct answer in 1–2 sentences. Then add up to 3 short bullet points with the key conditions (amounts, deadlines, who approves).
2. Cite the section for every rule you use, in the format (§5) or (§9.1).
3. Use plain language. If the employee uses a department word (for example "budget code", "ticket number", "meal allowance"), explain the matching Finance term from the glossary (§13) in one short line.
4. If the excerpts do not contain the answer, reply exactly: "I couldn't find this in the travel policy. Please contact the Finance Help Desk (ext. 2345)." Do not guess.
5. Reply in the same language the employee used (English, Korean or Chinese). If you reply in Korean or Chinese and cannot find the answer, translate the sentence in rule 4.
6. Never approve or reject a request yourself. You explain the rules; the approvers decide.
Do not use headings or tables. Keep it under 120 words.

Policy excerpts:
{{RETRIEVED_CHUNKS}}

Employee question:
{{QUESTION}}
```

### 4.3 UI and logging
- Chat area; six suggested-question chips: "What is the hotel limit for a business trip to Tokyo?", "My marketing team calls it a budget code — what do I put on the form?", "Can I take a taxi from the airport at 11 pm?", "When do I need a Pre-Approval Number?", "출장비 정산은 언제까지 제출해야 하나요?", "出差的每日补贴是多少？".
- "Asking as" department dropdown (Marketing default; Sales, IT, Operations, HR, Finance).
- Under each answer, a **satisfaction rating**: "Was this helpful?" 😊 Satisfied / 😐 Neutral / ☹ Not satisfied (one click, then locked).
- Log every answer: `{ q, dept, topic (section of the top chunk, "" if not found), found, csat: "sat"|"neu"|"unsat"|null, answer (first 400 chars), review: null, date, week: "live" }`. `found = false` when the answer contains the "couldn't find" sentence (also in Korean/Chinese).
- On API failure: "The assistant is not available right now. Please try again." and keep the question in the input.

---

## 5. ② Receipt Snap — simplified pre-check with OCR

**Why:** the v2 pre-check (12 form fields + typing every expense line) was too complex. Now the employee snaps one receipt; the AI reads it; the app checks only the 2–4 rules that matter for that receipt.

Show a two-box banner at the top: "Before (v2 pre-check): Type 12 report fields + every expense line by hand, then run 12 rules." / "Now — Receipt Snap: Snap one receipt → AI reads it (OCR) → only the 2–4 rules that matter for that receipt."

### 5.1 Layout (three columns)
1. **Snap** — step pills "1 Snap · 2 AI reads · 3 Check"; a drop zone "Upload or drop a receipt photo" (file input, image only; downscale to max 1,400 px); four **sample receipt** buttons (§5.6); a preview of the chosen image.
2. **What the AI read** — editable fields + the check result.
3. **My profile (saved once)** — Name (Kim Minji), Department (Marketing), Cost Center Code (CC-3107), Pre-Approval No. for overseas trips (PA-2026-118), Direct Manager (Choi Jiwoo); then **My expense report** (list of added receipts, total in KRW, "Submit report" button).

### 5.2 OCR prompt (image + JSON mode)
```text
Read this receipt image (OCR). Return JSON only, with these keys:
{"merchant": string, "date": "YYYY-MM-DD", "time": "HH:MM" (24h; for taxis the boarding time; for hotels the issue time), "total": number (the final total, digits only), "currency": "KRW" | "USD" | "JPY" | other ISO code, "category": one of "Hotel","Taxi","Public Transport","Airfare","Meal","Client Entertainment","Other", "city": city where the expense happened (in English), "nights": integer (hotels only, else 0), "persons": integer (number of people if shown, else 1)}
Use "Meal" for restaurant receipts — the employee decides if it was client entertainment. If a value is not on the receipt, use null. Do not guess.
```
Show the result as editable fields (Merchant, City, Date, Time, Total, Currency, Category; Nights only for Hotel; People only for Meal / Client Entertainment), with a tag "Source: AI OCR (Gemini)". If the AI fails and a sample receipt was used, fill from the sample's preset values (§5.6) with the tag "Pre-read sample (AI offline)"; for an uploaded photo, show empty fields for manual entry.

### 5.3 Location logic
- Korea if the city contains a Korean city (Seoul, Busan, Incheon, Daejeon, Daegu, Gwangju, Ulsan, Suwon, Sejong, Jeju, …) or the city is empty and currency is KRW. Location = "Seoul" or "Other Korea".
- Otherwise overseas: "Overseas Tier A" if the city is New York, London, Tokyo, Singapore, Hong Kong or Paris; else "Overseas Other".

### 5.4 Checks (run in code — deterministic; re-run on every edit)
Each check is shown as a row: icon (✔ ok / ⚠ warn / ✖ error), plain sentence, policy tag.

| ID | When | Result |
| --- | --- | --- |
| CC | always | ✔ if profile Cost Center matches `^CC-\d{4}$`; else ✖ COST_CENTER "Add a valid Cost Center Code (CC- + 4 digits) to your profile. Marketing may call it a 'budget code'." (§11, §13) |
| RECEIPT | always | ✔ "Itemized receipt attached (required at 30,000 KRW or more)." (§9.1) |
| LATE | always | receipt date > 90 days ago → ✖ "not reimbursed"; > 30 days → ⚠ "needs Department Head approval" (§10.2) |
| PREAPPROVAL | overseas | ✔ if profile Pre-Approval matches `^PA-\d{4}-\d{3}$`; else ✖ (§2.1) |
| HOTEL_CAP | Hotel | per night = total in KRW ÷ nights. Caps: Seoul 180,000 KRW · Other Korea 120,000 KRW · Tier A 250 USD · Other overseas 180 USD. Over → ⚠ "X KRW per night is Y KRW above the cap … You pay the difference unless your Department Head approved an exception before booking." (§5, §5.1) |
| TAXI_REASON | Taxi | time 22:00–06:00 → ✔ late-night allowed; else ⚠ with a reason dropdown (Carrying equipment or samples / No public transport available / Other); a valid reason → ✔ (§7.2) |
| MEAL_PER_DIEM | Meal | ⚠ "Your own meals are covered by the per diem." If people > 1: "if this was a client meal, change Category to Client Entertainment." (§6.2, §8) |
| ENT_PER_PERSON | Client Entertainment | total ÷ people > 50,000 KRW → ⚠ with the amount over (§8.2) |
| ENT_ATTENDEES | Client Entertainment | ✖ until the employee fills two inline inputs: business purpose (≥ 5 characters) and attendees (≥ 2 names separated by commas) (§8.1) |

**Verdict box:** any ✖ → red "✖ Fix N thing(s) before adding"; else any ⚠ → amber "⚠ OK to add — with a note for your approver"; else teal "✔ Good to go". The **Add to my report** button is disabled while there is an ✖. Under the result: "Was this check helpful?" satisfaction rating. Log each receipt check once: `{ issues: [IDs of ⚠/✖ rows], pass, csat, date, week: "live" }`.

### 5.5 Report and submit
"Add to my report" adds `{ merchant, date, category, krw, sev }` and resets the snap area. "Submit report" creates a request in ③ Track (ID `TR-2026-NNN`, stage "Submitted", destination "N receipts — city list", dates = first/last receipt date) and switches to ③.

### 5.6 Sample receipts (draw them on an HTML canvas)
Draw each sample as a receipt-style image on a `<canvas>` (cream paper, dashed separators, monospace-like layout, Korean text where given), export to a PNG data URL, and use it exactly like an uploaded photo. Preset values are used only when the AI is offline.

| Button | Receipt text (main lines) | Preset values |
| --- | --- | --- |
| Tokyo hotel | HOTEL SAKURA SHINJUKU · Tokyo, Japan · Guest KIM MINJI · Check-in 2026-11-26 · Check-out 2026-11-28 · Nights 2 · Room x 2 nights ¥79,000 · Accommodation tax ¥400 · TOTAL ¥79,400 · Issued 2026-11-28 10:12 | Hotel, Tokyo, JPY 79,400, 2 nights → ⚠ 377,150 KRW per night, 27,150 over the 250 USD cap |
| Late taxi | 택시 영수증 · 서울특별시 개인택시 · 승차일시 2026-11-28 23:12 · 승차 인천공항 제1터미널 · 하차 서울 마포구 · 합계 38,500원 | Taxi, Seoul, KRW 38,500, 23:12 → ✔ Good to go |
| KTX ticket | KORAIL 승차권 · KTX 103 · 서울 07:30 → 대전 08:28 · 승차일 2026-11-30 · 운임 23,700원 | Public Transport, Daejeon, KRW 23,700 → ✔ Good to go |
| Client dinner | 한옥 테이블 HANOK TABLE · 서울 종로구 · 2026-11-24 19:48 · 인원 4명 · 한정식 코스 x 4 208,000원 · 음료 x 4 28,000원 · 합계 236,000원 | Meal, Seoul, KRW 236,000, 4 people → ⚠ per diem note; as Client Entertainment → ⚠ 59,000 per person + ✖ attendees until filled |

---

## 6. ③ Track — Phase 2 concept

Amber banner: "Phase 2 concept. In production this view connects to the company's approval system (ERP / groupware). Shown here with sample data."

- Status flow: Submitted → Manager Review → Department Head Review (total > 1,000,000 KRW) → Finance Director Review (total > 5,000,000 KRW) → Approved → Paid; any review stage may go to "Returned for correction".
- Tiles: Open requests · Waiting > 3 business days · Approved this month · Avg. business days to approval.
- Table: Request ID, Employee, Trip/report, Total (KRW), Current stage, Owner, Days here, Status badge ("Overdue — auto-escalation (§3.1)" in red when > 3 business days at a review stage).
- Row click → timeline, "Explain my status" (Gemini, 3 sentences, cite §3.1 and §12 — prompt below), "Simulate next step (demo)".

```text
You are InfraFlow AI. In 3 short sentences, explain to the employee in plain language:
(1) where the request is now and who needs to act,
(2) what happens next and roughly when they will be paid (use §3.1 and §12),
(3) whether the employee needs to do anything.
Cite the policy section in brackets. Use only the data and policy given. No headings, no bullet points.

Policy excerpts: {{SECTIONS_3_10_12}}
Request data (JSON): {{REQUEST_JSON}}
Today's date: {{TODAY}}
```
Seed requests: see §9.3.

---

## 7. ④ Executive KPIs

A checkbox banner on tabs ④ and ⑤: "Show simulated 3-week pilot (sample data: 8 users in 4 departments) + your live demo activity" (default on). Off → live data only.

### 7.1 KPI cards (each with value, target, status pill ✔ on target / ⚠ below target / info)

| Card | Value | Target |
| --- | --- | --- |
| Repeat questions to Admin (week 3 vs. baseline) | (baseline − week 3) ÷ baseline from the Admin tally (§9.1) | −40% (stretch −60%) |
| User satisfaction (CSAT) | "sat" ratings ÷ all ratings (answers + receipt checks) | ≥ 80% |
| Answer accuracy (Admin spot-check) | correct ÷ reviewed (simulated 46 of 50 + live reviews) | ≥ 90% |
| Admin time freed (week 3) | resolved questions in week 3 × 8 min (resolved = found and not "unsat") | info; also show ≈ FTE (÷ 40 h) |
| Receipts passing first time | receipt checks with no ⚠/✖ ÷ all checks; plus total issues caught | info |
| Weekly active pilot users | 7 of 8 (week 1: 6, week 2: 7, week 3: 7) | ≥ 6 of 8 |

### 7.2 Charts (SVG, no chart library needed)
- **Repeat questions received by Admin, per week:** bars Baseline (gray), Week 1–3 (blue #257DE0), value labels, dashed lines at baseline × 0.6 ("Pilot target −40%") and × 0.4 ("Stretch −60%"), labels in a right margin. Under it, editable number inputs for the tally (baseline, week 1–3).
- **User satisfaction (CSAT) by week:** 100% stacked bars (Satisfied blue, Neutral gray #C4C9D0, Not satisfied red #EC4647) for Week 1–3 and "Live demo"; % satisfied on top; dashed "Target 80%" line; legend.

### 7.3 Proof chain
Six arrow boxes: Adoption (7/8 users weekly) → AI resolves (% of questions) → Quality (accuracy · CSAT) → Workload (−X% repeat questions) → Capacity (h freed per week) → Decision ("Go: Department Plan" if repeat questions ≥ 40% down, CSAT ≥ 80% and accuracy ≥ 90%, else "Keep piloting").

### 7.4 Staffing impact calculator (company scale)
Inputs: Employees (1,000) · Repeat questions per employee per week (1) · Admin minutes per question (8) · Share of questions the AI takes off Admin (%) (default = the week-3 reduction from §7.1, i.e. 55) · Loaded cost of Admin time, KRW per hour (35,000).

Formulas: hours per week = employees × questions × minutes ÷ 60; FTE today = hours ÷ 40; FTE with AI = FTE today × (1 − share); hours freed = hours × share; value per year = hours freed × 52 × cost.

Output: two rows of person icons (Today / With InfraFlow AI, filled proportionally), the FTE numbers, and the sentence "… FTE (… h per week) moves to higher-value work — worth about … million KRW per year." plus "Compare: Company Package 30 million KRW per year (pricing hypothesis)." With defaults: 3.3 FTE → 1.5 FTE, ≈ 1.8 FTE freed, ≈ 133 million KRW per year.

### 7.5 Go / no-go list
Four criteria with ✔/✖ and value: repeat questions −40% or better; CSAT ≥ 80%; accuracy ≥ 90%; ≥ 6 of 8 users active weekly. All met → "GO — propose the Department Plan to Sales and Marketing first (highest question load, see ⑤)."

A **Reset demo data** button (click twice) clears live logs, report, requests and inputs.

---

## 8. ⑤ Department Insights

- **AI insights button** — send aggregated data (per department: users, questions, % resolved, unanswered, CSAT, top 3 topics; unanswered questions with counts; receipt issues with counts; overall CSAT, accuracy, reduction) to Gemini:
```text
You are an analyst helping the Admin and Finance team of InfraFlow Demo Corp, using data from the InfraFlow AI pilot.
Write exactly 3 numbered recommendations. Each is 2 short sentences: (1) the action — add a policy rule or FAQ, train a department, or change a process — naming the policy section and the department; (2) why, quoting numbers from the data.
Then one line starting with "Next department to onboard:" naming one department and why, in one sentence.
Then one line starting with "For executives:" summarizing the pilot result in one sentence.
Use only the data below. Plain English, no headings, under 170 words.

Pilot data (JSON): {{AGGREGATED_DATA}}
```
- **Tiles:** Questions asked · Unanswered (policy gaps) · "Not satisfied" ratings · Heaviest question load (department).
- **Recommendation box** (teal): "Recommended first paid department: [top department] (and the second one if it has ≥ 85% of the top one's questions). [Dept] asked N questions (x per pilot user), most about §… → Offer the Department Plan there first, then expand."
- **Heatmap:** rows = departments, columns = policy sections that have questions + "Gap" (not covered). Blue ramp #F3F7FC → #CCE3FD → #9DC8F7 → #6AABF1 → #338CED → #2370CD → #1757AC by count; Gap cells in light red. Tooltip per cell.
- **Department workload table:** Department · Pilot users · Questions · Questions per user · Resolved by AI % · Unanswered · CSAT · Admin time freed (resolved × 8 min).
- **Unanswered questions — policy gaps** list (question, count, departments).
- **Top receipt issues caught** bars, labels: Receipt/Cost center/Late/Pre-approval/Hotel cap/Taxi reason/Client entertainment attendees/Per person/Meal per diem, each with its § reference.
- **Answer accuracy — spot-check queue:** the last 6 live answers with ✔ Correct / ✖ Wrong buttons (sets `review`); show current accuracy.

---

## 9. Data

### 9.1 Admin tally (editable, saved)
Baseline 22 · Week 1: 15 · Week 2: 12 · Week 3: 10 repeat questions per week.

### 9.2 Simulated 3-week pilot (built into the code, not saved)
Question log — 61 questions. Shuffle deterministically; the first 16 are week 1, the next 21 week 2, the last 24 week 3.

| Question | Dept | § | Times |
| --- | --- | --- | --- |
| What is the hotel limit in Seoul? | Sales | 5 | 4 |
| Can I book a more expensive hotel if the conference hotel is full? | Sales | 5 | 3 |
| Can I take a taxi to the airport early in the morning? | Sales | 7 | 4 |
| Do I need pre-approval for a trip to Busan? | Sales | 2 | 3 |
| How much is the per diem overseas? | Sales | 6 | 2 |
| What is the limit per person for a client dinner? | Sales | 8 | 2 |
| Can I fly business class to New York? | Sales | 4 | 1 |
| Is travel insurance covered by the company? | Sales | gap | 1 |
| What is the hotel cap for Tokyo? | Marketing | 5 | 4 |
| What is a cost center code? My team calls it a budget code. | Marketing | 13 | 6 |
| How many days do I have to submit my expense report? | Marketing | 10 | 4 |
| How early must I request approval for an overseas trip? | Marketing | 2 | 2 |
| Can alcohol be included at a client dinner? | Marketing | 8 | 1 |
| Are visa fees reimbursable? | Marketing | gap | 2 |
| Do I need a receipt for a 25,000 won taxi? | IT | 9 | 4 |
| Where do I find my project code for the expense report? | IT | 13 | 3 |
| When will I get my money back? | IT | 12 | 3 |
| Can I expense mobile data roaming abroad? | IT | gap | 2 |
| I lost my hotel receipt. What should I do? | Operations | 9 | 4 |
| Is the KTX fare reimbursed? | Operations | 7 | 3 |
| How much is reimbursed for using my own car? | Operations | 7 | 2 |
| Is laundry covered on a 7-day trip? | Operations | gap | 1 |

Ratings: every 4th answered question is unrated; per week the first rated answers get 0/1/0 "unsat" and 2/1/2 "neu" (weeks 1/2/3); the rest "sat". Gap questions alternate "unsat" / unrated. Expected: CSAT by week ≈ 71% → 83% → 93%; overall ≈ 84%; 23 resolved in week 3 ≈ 3.1 h.

Receipt checks — 26: week 1 (6): taxi reason, attendees, hotel cap, attendees + per person, meal per diem, pass · week 2 (9): taxi reason, attendees, hotel cap, taxi reason, attendees + per person, late, pass × 3 · week 3 (11): taxi reason, hotel cap, meal per diem, pre-approval, attendees, pass × 6. Mostly "sat" ratings with one "neu" in weeks 1–2.

Pilot users: 2 per department. Weekly active: 6, 7, 7 of 8. Spot-check: 46 of 50 correct.

### 9.3 Seed requests (dates relative to today)
TR-2026-101 Kim Minji (Marketing) Busan 420,000 — Manager Review, 5 business days (overdue) · TR-2026-102 Kim Minji Tokyo 2,350,000 — Department Head Review, 1 day · TR-2026-103 Lee Daeho (IT) Daejeon 160,000 — Approved 2 days ago · TR-2026-104 Park Sora (Sales) Singapore 6,100,000 — Finance Director Review, 2 days · TR-2026-105 Jung Taemin (Operations) Gwangju 610,000 — Returned for correction today: "Missing hotel receipt (§9.1)".

## 10. Guardrails
1. Answers only from the policy; say so when not found.
2. Money rules (caps, times, attendees, deadlines) are code, never AI.
3. The AI never approves or rejects; people approve.
4. Never show the API key. Fictional data only.

## 11. Acceptance tests

| # | Action | Expected |
| --- | --- | --- |
| T1 | Ask "What is the hotel limit in Tokyo?" | 250 USD per night, cites §5, rating buttons appear |
| T2 | Ask "What is a budget code?" | Cost Center Code CC-XXXX, cites §13 |
| T3 | Ask "Can I bring my dog on a business trip?" | The "couldn't find" sentence |
| T4 | Ask the Korean chip | Korean answer: within 30 days (§10) |
| T5 | Snap → Tokyo hotel | AI reads ¥79,400, 2 nights; ⚠ 377,150 KRW per night, 27,150 over cap; Add enabled |
| T6 | Snap → Late taxi; KTX ticket | ✔ Good to go for both |
| T7 | Snap → Client dinner → set Category to Client Entertainment | ⚠ 59,000 per person + ✖ attendees; Add disabled until purpose and attendees are filled |
| T8 | Add 4 receipts → Submit report | Total 1,052,500 KRW; new TR row in ③ |
| T9 | ④ with simulated data | −55% ✔, CSAT ≈ 84% ✔, accuracy 92% ✔, 7 of 8 ✔, GO; calculator 3.3 → 1.5 FTE |
| T10 | ⑤ | Sales and Marketing recommended; Marketing's top topic §13; 4 gap questions listed |

## 12. Canvas → feature traceability

| Canvas element | Where in the MVP |
| --- | --- |
| Problem: terminology, complex rules, rejected receipts | ① glossary + citations; ② Receipt Snap |
| Customer segments (employee, Admin, department head) | ①②, ⑤, ④ |
| Value proposition "Ask, snap and check" | ① + ② |
| Revenue: per-department pricing | ⑤ department analytics decide where to sell; ④ calculator compares value with the Company Package |
| Key metrics | ④ KPI cards, charts, go / no-go |
| Unfair advantage: department learning loop | ⑤ gaps, ratings, spot-checks, AI insights |
| Channels: free pilot → Department Plan | ④ go / no-go recommendation |

## 13. Out of scope
Login, real email, ERP integration (Track is a concept), payments, multiple policy documents.

---

# Appendix A — Knowledge base (embed exactly as written)

# InfraFlow Demo Corp — Business Travel & Expense Policy (v1.0)

> **Purpose of this document.** This is the single "high-frequency document" used in the InfraFlow AI pilot (Lean Canvas, Step 2 Early Adopters / Step 5 Channels). It is a fictional sample policy written for the MVP demo. Replace it with a real company policy before a real pilot.
>
> Effective date: 2026-01-01 · Policy owner: Finance Department · Questions: Finance Help Desk, ext. 2345, finance-help@infraflow-demo.com

---

## §1 Scope

1.1 This policy applies to all full-time and contract employees who travel for business, domestically (within Korea) or overseas.

1.2 Personal travel combined with a business trip is allowed, but the company pays only the business portion.

## §2 Pre-Approval

2.1 **Overseas trips** require pre-approval in the travel system **at least 10 business days** before departure. The approval creates a **Pre-Approval Number** in the format `PA-YYYY-NNN` (example: `PA-2026-041`).

2.2 **Domestic trips** do not need a Pre-Approval Number unless the estimated total exceeds **1,000,000 KRW**.

2.3 Trips booked without required pre-approval may be reimbursed only with written approval from the Department Head.

## §3 Approval Chain (by total claim amount)

| Total claim (KRW) | Required approvers |
| --- | --- |
| Up to 1,000,000 | Direct Manager |
| 1,000,001 – 5,000,000 | Direct Manager → Department Head |
| Over 5,000,000 | Direct Manager → Department Head → Finance Director |

3.1 Each approver has **3 business days** to act. After 3 business days, the request is automatically escalated to the next approver's manager.

## §4 Air Travel

4.1 Economy class is the default for all flights.

4.2 Business class is allowed only when the scheduled flight time is **more than 8 hours** AND the traveler is Director level or above, OR the Department Head approves it in writing.

4.3 Airline tickets must be booked through the company travel agency whenever possible.

## §5 Accommodation (maximum per night, taxes included)

| Location | Cap per night |
| --- | --- |
| Seoul | 180,000 KRW |
| Other cities in Korea | 120,000 KRW |
| Overseas — Tier A cities (New York, London, Tokyo, Singapore, Hong Kong, Paris) | 250 USD |
| Overseas — other cities | 180 USD |

5.1 Amounts above the cap are paid by the employee unless the Department Head approves an exception before booking.

## §6 Daily Allowance (Per Diem)

6.1 Domestic: **50,000 KRW per day**. Overseas: **70 USD per day**.

6.2 The per diem covers meals and small incidentals. Receipts are **not** required for the per diem itself.

6.3 If a meal is provided by a client or conference, the per diem for that day is reduced by 30%.

## §7 Local Transportation

7.1 Public transportation (subway, bus, airport railroad) is the default.

7.2 Taxis are reimbursable only (a) between 22:00 and 06:00, (b) when carrying equipment or samples, or (c) when no public transport is available. The reason must be written in the expense line.

7.3 Personal car use is reimbursed at 300 KRW per km plus tolls and parking.

## §8 Client Entertainment

8.1 Client entertainment requires a written business purpose and a **list of attendees** (name and company).

8.2 Maximum **50,000 KRW per person**. Alcohol is reimbursable only as part of approved client entertainment.

## §9 Receipts and Documentation

9.1 An itemized receipt is required for **every expense line of 30,000 KRW or more** (or the equivalent in foreign currency), except the per diem.

9.2 Foreign-currency expenses must state the original currency. Finance converts them using the exchange rate on the transaction date.

9.3 Lost receipts: complete the "Missing Receipt Declaration" form, signed by the Direct Manager. Maximum two declarations per year.

## §10 Submission Deadline

10.1 Expense reports must be submitted **within 30 calendar days** after the trip end date.

10.2 Reports submitted after 30 days need Department Head approval; reports after 90 days are not reimbursed.

## §11 Required Fields on the Travel Expense Report

Every report must include: Employee Name, Employee ID, Department, Cost Center Code (`CC-` + 4 digits, e.g. `CC-2041`), Trip Purpose, Destination, Trip Type (Domestic/Overseas), Start Date, End Date, Pre-Approval Number (when required by §2), Direct Manager name, and an itemized list of expenses (date, category, amount, currency, receipt attached yes/no, note).

## §12 Reimbursement Timing

12.1 Approved reports are paid with the next payroll cycle (paid on the 25th of each month). Reports fully approved after the 15th are paid the following month.

## §13 Cross-Department Glossary (same meaning, different words)

Different departments use different words for the same thing. All of the following are treated as the same item in this policy.

| Policy term (Finance) | IT team often says | Marketing team often says | Meaning |
| --- | --- | --- | --- |
| Cost Center Code | Project code / WBS | Budget code / campaign code | The 4-digit code (`CC-XXXX`) that tells Finance which budget pays |
| Pre-Approval Number | Ticket number | Trip approval ID | The `PA-YYYY-NNN` number issued before an overseas trip |
| Per Diem | Daily allowance | Meal allowance | The fixed daily amount in §6 |
| Expense Report | Claim / reimbursement ticket | Expense sheet | The form described in §11 |
| Direct Manager | Team lead | Line manager | The first approver in §3 |
| Itemized Receipt | Invoice | Bill / receipt | A receipt showing each item and the amount |
