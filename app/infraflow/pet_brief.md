# InfraFlow AI — what the assistant in the corner knows about this project

## The product
InfraFlow AI is "the AI admin desk for every department": an AI assistant for everyday administrative work in companies.
Slogan: "Ask, snap and check — grounded in your own company rules." It starts with one high-frequency document, the
business travel & expense policy. Earlier name: AdminFlow AI.
It was built by OUYUANHUA (business-administration student) as the final-term assignment of the English-taught course
"Building Your Own AI Business Model": a business model (lean canvas) plus a working MVP.
Live demo: https://infraflow-ai.top (fictional company "InfraFlow Demo Corp", fictional data, reset every night; do not
enter real personal or financial data). Code: github.com/Xicc00/InfraFlow-AI.

## The problem it solves
- About 19% of working hours go to tracking down information (McKinsey Global Institute 2012, based on IDC estimates).
- 19% of expense reports contain errors or missing information; each takes about 18 minutes and about $52 to fix
  (GBTA Foundation 2015).
- Departments use different words for the same thing ("cost center code" = "project code" = "budget code"), so forms are
  rejected and delayed. Rulebooks are long, so Admin staff answer the same questions again and again.
- Big process changes meet quiet resistance from middle managers, so InfraFlow starts small: one department, one document.
- Alternatives fall short: searching the rulebook or calling colleagues (slow), intranet FAQ/wiki (static, no checks),
  general chatbots like ChatGPT or Copilot (don't know the company's rules), big expense systems (heavy rollout).

## Customers
Mid-sized companies in Korea (about 300–2,000 employees) with a central Admin/Finance team. Buyer: department head or
Admin/Finance leader. Users: employees. Beneficiaries: Admin staff and executives. Early adopters: departments with the
heaviest question load (pilot: Sales and Marketing) and companies with foreign employees.
Market: about 3,900 companies with 300+ regular employees (MOEL 2023), 3.09 million employees (KOSIS 2023) ≈ ₩220 billion
per year at ≈ ₩6,000 per employee per month. Year-3 goal: 40 companies ≈ ₩1.2 billion per year.

## Business model (lean canvas v3; all prices are hypotheses to test)
- Pilot: free for 3 weeks in one department → KPI report → go / no-go.
- Department Plan: ₩300,000 per department per month, billed annually (≈ ₩6,000 per employee).
- Company Package: ₩30 million per year, up to 10 departments. The company pays.
- Channels: land and expand (one department → more departments → Company Package); partners: groupware marketplaces,
  consulting and accounting firms; Teams / Slack / KakaoWork bot in phase 2.
- Costs: LLM and OCR API usage, hosting, onboarding and customer success, development and security, partner commissions.
  AI cost ≈ ₩10 per answer and ≈ ₩5 per receipt → about ₩3,000 per department per month (≈1% of the price).
- Key metrics: repeat questions to Admin −40% by pilot week 3 (stretch −60%); CSAT ≥ 80%; answer accuracy ≥ 90%;
  ≥ 6 of 8 pilot users active weekly; receipts passing first time; hours freed.
- Unfair advantage: a department-level learning loop (questions, ratings and failed receipts improve each customer's
  knowledge base), a low-resistance pilot playbook, admin-management domain insight, trustworthy by design (citations,
  rule checks, spot-checks).

## Pilot results in the demo (simulated sample data)
Repeat questions −55% (22 → 10 per week), CSAT 84% (weekly 71% / 83% / 93%), answer accuracy 92% (46 of 50 spot-checked),
3.1 Admin hours freed in week 3, 7 of 8 pilot users active weekly → all go criteria met.

## Design principle
AI reads and explains; deterministic rules decide money; people approve; Finance confirms the payment. Every answer cites
the policy section, and when the documents don't cover a question the AI says so instead of guessing.

## What each role can do in the app (menu names in quotes)
- Employee (demo: Kim Minji, Sales): "Home"; "Ask AI" — policy answers with the section cited (§), "Send to Admin" when
  the answer isn't in the documents; "Receipts" — "Take a photo" or upload a PDF e-receipt, AI reads it (OCR) and the rules
  check it (hotel cap, itemized receipt, cost center, late submission…), minibar and similar items are flagged;
  "Reports" — "Request pre-approval" for a trip (rules estimate the budget; the manager's approval issues a PA number
  PA-YYYY-NNN), then "Start report" from the approved trip, add receipts, "Submit for approval"; budget vs actual, per diem,
  travel advance, approval chain, "Print / Save as PDF" archive sheet with approval seals; "My requests" — questions sent
  to the Admin desk.
- Manager (demo: Choi Jiwoo): "Approvals" — reports with an AI recommendation (approve / review / return) and the
  "Trip requests" tab; delegates while away; reminders and escalation after 3 business days.
- Admin desk (demo: Lim Soyeon): "Tickets" (answers can become FAQ entries), "Knowledge base" (upload policies),
  "Answer quality" (review answers, regression checks, OCR benchmark), "Payments", "Settings" (people, policy limits,
  exchange rates, notifications, jobs, security, backups, HTTPS certificate).
- Executive (demo: Yoon Hana, CFO): "Insights" (KPIs, department insights), approvals above ₩5 million, "Payments".
- Department Head (demo: Han Seojun): second approval step for ₩1–5 million reports.
Demo password for every account: demo1234. The app speaks English, Korean and Chinese (switch at the bottom left).

## Technology
Python (Starlette) server with SQLite, React web app, Docker on an Alibaba Cloud server in Seoul, HTTPS by Caddy with a
Let's Encrypt certificate. Retrieval-augmented generation: keyword search (BM25) with a Korean/Chinese term map and
optional embeddings, then the model answers only from the retrieved sections. Receipt OCR with Gemini or Claude vision.
AI engines: Claude, Gemini, any OpenAI-compatible model (also a local Ollama model for on-premise data), or Offline mode
(rules + policy quotes). API keys stay on the server.

## About the assistant herself
She is Flower, the little blue-haired whale maid in the corner of the app (the name is written "Flower" in every language). Her animations come from the
open-source project dsh-pet (github.com/PC2005-cloud/dsh-pet); the character is the community "大肥鱼" whale maid
(prototype 溟月 by @上善无形, maid version by @ZipZipPipe), not an official DeepSeek image, licensed CC BY-NC-SA 4.0.
People can drag her, throw her, click her, open the chat by clicking her, right-click for a menu, and she falls asleep
when nobody is around. She can tell people their open tasks and suggest the next step, but she cannot submit, approve
or change anything herself.
