# InfraFlow AI — Business Model Canvas

**The AI admin desk for every department:** ask the policy, snap a receipt, see where the work is — grounded in your own company rules.

| Prepared by | Assignment | AI technology | Status |
| --- | --- | --- | --- |
| OUYUANHUA | Final term — "Building Your Own AI Business Model" | LLM + RAG + vision OCR + rule checks | Working MVP prototype; updated after consultation feedback (December 2026) |

## 1. Customer Segments

- **Primary:** mid-sized companies in Korea (about 300–2,000 employees) with a central Admin/Finance team serving many departments.
- **Buyer:** department head or Admin/Finance leader (the budget owner). **Users:** employees. **Beneficiaries:** Admin staff and executives.
- **Early adopters:** departments with the heaviest question load (pilot result: Sales and Marketing) and companies with foreign employees, who benefit from answers in Korean, English or Chinese.
- **Market size (top-down estimate):** about 3,900 companies with 300+ regular employees (Ministry of Employment and Labor, 2023); 3.09 million employees at companies with 300+ workers (KOSIS, 2023) ≈ ₩220 billion per year at ≈ ₩6,000 per employee per month. Year-3 goal: 40 companies (≈1%) ≈ ₩1.2 billion per year.

## 2. Value Propositions

> "Ask, snap and check — grounded in your own company rules."

- **Employees:** instant plain-language answers with the policy section cited; snap a receipt and know at once whether it will pass.
- **Admin & Finance staff:** fewer repeat questions (pilot target −40%), fewer rejected receipts, and data on which rules confuse which department.
- **Department heads & executives:** a KPI proof chain — adoption, accuracy, satisfaction, hours freed → FTE capacity for higher-value work — without replacing existing systems.
- **Versus alternatives:** rulebooks and FAQs do not answer or check; general chatbots do not know company rules; expense systems need a large rollout.

## 3. Channels

- Direct B2B sales to HR / Admin / Finance leaders, always starting with a pilot.
- Expansion inside the customer: first department → more departments → company package.
- Partners: groupware marketplaces, consulting and accounting firms.
- Content: pilot case studies with KPI results; HR/admin communities.
- Product channels: web app now; Microsoft Teams / Slack / KakaoWork bot in Phase 2.

## 4. Customer Relationships

- Free 3-week department pilot, co-designed with the Admin team.
- Self-service AI, with escalation to the Finance help desk when the policy has no answer.
- Monthly department insight report; quarterly business review with KPI results.
- Built-in satisfaction ratings (CSAT) on every answer and every receipt check.

## 5. Revenue Streams (pricing hypotheses — to test)

| Plan | Price and scope |
| --- | --- |
| Pilot | Free for 3 weeks · 1 department · 1 policy document · KPI report at the end |
| Department Plan | ₩300,000 per department per month, billed annually · up to 60 employees, 5 documents · Q&A + Receipt Snap + Department Insights |
| Company Package | ₩30 million per year · up to 10 departments · single sign-on, cross-department dashboard, onboarding included |
| Add-ons (Phase 2+) | Approval-system integration (Track), extra document packs, private deployment |

**Why price by department, with the company paying:** the department head owns the budget and feels the pain; value is measured per department; we land in one department and expand. ₩300,000 is about ₩6,000 per employee per month.

**Value logic (assumptions):** 50 employees × 1 repeat question per week × 8 minutes ≈ 29 hours of Admin time per month. The AI removes about 55% (pilot week 3) ≈ 16 hours ≈ ₩560,000 at a loaded cost of ₩35,000 per hour — about 1.9× the price, before counting fewer rejected receipts.

## 6. Key Resources

- The agent workflow: RAG retrieval + rule engine + vision OCR + feedback loop.
- Per-customer knowledge bases and question logs, which improve with every use.
- Pilot playbook and KPI dashboard templates.
- Founder's domain insight from administrative management work.

## 7. Key Activities

- Onboarding: load policy documents, build the department glossary and receipt rules.
- Quality: weekly answer spot-checks; close policy gaps found in the question log.
- Run 3-week department pilots and executive KPI reports (go / no-go).
- Product development: Receipt Snap OCR, integrations, multi-agent workflow.
- Land-and-expand sales, department by department.

## 8. Key Partners

- AI platform providers (for example Google Gemini, Anthropic Claude): language, retrieval and OCR models through enterprise APIs.
- Groupware / messenger platforms (for example Microsoft Teams, Slack, KakaoWork): where employees already ask — the Phase 2 chatbot channel.
- ERP and expense-system vendors: approval status for the Track feature (Phase 2).
- HR, admin and accounting consulting firms: resellers and implementation partners.
- Each customer's Admin & Finance team: policy owners who co-design the glossary and check rules.

## 9. Cost Structure

- Variable: LLM and OCR API usage per question / receipt; cloud hosting. Estimate: ≈ ₩10 per answer and ≈ ₩5 per receipt (≈3,000 tokens in / 300 out at Gemini Flash standard pricing of $1.50 / $7.50 per million tokens from January 2027; 1 USD ≈ ₩1,400) → ≈ ₩3,000 per department per month, about 1% of the price.
- People: onboarding and customer success (policy loading, rule setup, pilot support).
- Product development and security (enterprise API terms, private-deployment option).
- Sales and partner commissions.
- The main cost driver is people for onboarding; it falls per customer as templates for common policies (travel, HR leave, IT, purchasing) are reused.

## Sources

- McKinsey Global Institute (2012), *The social economy* — ≈19% of working hours spent tracking down information (based on IDC estimates).
- GBTA Foundation & HRS (2015), *Expense Reporting: Global Practices and Pain Points* — 19% of expense reports have errors or missing information; ≈18 minutes and ≈$52 to correct each.
- Ministry of Employment and Labor (2023), Employment Type Disclosure — 3,887 companies with 300+ regular employees.
- Statistics Korea / KOSIS (2024) — 3.087 million employees at companies with 300+ workers in 2023.
- Ministry of Data and Statistics & Korea Employment Information Service — 1,109,000 employed foreign residents as of May 2025.
- Google Cloud (2026), Generative AI pricing — Gemini Flash standard pricing from January 1, 2027.
- Wei, T. et al. (2026), *Agentic Reasoning for Large Language Models*, arXiv:2601.12538.
