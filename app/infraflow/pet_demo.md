# The public demo and the course project (only told in the demo: DEMO_MODE=true)

InfraFlow AI was built by OUYUANHUA (business-administration student) as the final-term assignment of the English-taught
course "Building Your Own AI Business Model": a business model (lean canvas) plus a working MVP.
Live demo: https://infraflow-ai.top (fictional company "InfraFlow Demo Corp", fictional data, reset every night; do not
enter real personal or financial data). Code: github.com/Xicc00/InfraFlow-AI.
Demo accounts (password demo1234 for every account): Employee Kim Minji (Sales), Manager Choi Jiwoo, Admin desk Lim Soyeon,
Executive Yoon Hana (CFO), Department Head Han Seojun.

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
