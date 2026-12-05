/* Everything the assistant says or labels, in English; t() gives the Korean / Chinese. tm() only marks a string for
   translation (tests/i18n_test.py checks every tm("…") and t("…") has ko and zh). */
import { t, tm } from "../i18n.js";
import { fdate } from "../lib.jsx";

export const PET_NAME = "Flower";       // the same in every language

/* said when the page is opened (not the first time this session) or when someone comes back to the tab */
export const HELLO = {
  morning: tm("Good morning, {name}! Anything you'd like to ask me today?"),
  afternoon: tm("Good afternoon, {name}! Need a hand with anything?"),
  evening: tm("Good evening, {name}! Still working? I'm here if you need me."),
  night: tm("It's late, {name}~ Don't stay up too long. Need anything quick?"),
  casual: [tm("Hi {name}! Got a question? Click me — about InfraFlow or anything else."), tm("Hello again! Want me to check your tasks?"),
    tm("I'm here~ Ask me about the policy, your trips or anything else."), tm("Nice to see you, {name}! Shall we get something done today?")],
  back: [tm("Welcome back, {name}! Need anything?"), tm("Oh, you're back! Want to ask me something?"), tm("There you are~ I kept your seat warm.")],
  task: tm("Welcome, {name}! One thing first: {tip}"),
};

const isDate = (v) => typeof v === "string" && /^\d{4}-\d{2}-\d{2}/.test(v);
/* t() with dates in the reader's format */
export const fill = (s, vals = {}) => t(s, Object.fromEntries(Object.entries(vals).map(([k, v]) => [k, isDate(v) ? fdate(v) : v])));

export const SUGGEST = {
  s_returned: tm("Report {code} was returned — fix it and submit again."),
  s_approvals: tm("Reports waiting for your approval: {n} (oldest {days} days)."),
  s_trips: tm("Trip requests waiting for your decision: {n}."),
  s_trip_report: tm("Your trip to {title} is over — start the expense report."),
  s_tickets: tm("Open Admin-desk tickets: {n}."),
  s_payments: tm("Approved reports ready for payment: {n}."),
  s_draft: tm("Report {code} is still a draft — add receipts and submit it."),
  s_inbox: tm("Receipts not in a report yet: {n}."),
  s_answers: tm("New answers from the Admin desk: {n}."),
  s_review: tm("Answers waiting for a quality review: {n}."),
};
export const PAGE_TIP = {
  home: tm("Tip: click me to ask anything about InfraFlow — or to see your tasks."),
  ask: tm("Ask in your own words — the answer cites the policy section."),
  receipts: tm("Snap a receipt and the rules check it in seconds."),
  reports: tm("Going abroad? Request pre-approval first — the PA number comes when your manager approves."),
  requests: tm("Questions the AI couldn't answer go to the Admin desk; the answers show up here."),
  approvals: tm("The AI recommendation is only a hint — you make the call."),
  desk: tm("Turn a good answer into an FAQ entry, and the AI can answer it next time."),
  knowledge: tm("Upload a new policy version, then let the rules follow its amounts in Settings → Policy limits."),
  quality: tm("Reviewing a few answers each week keeps accuracy above 90%."),
  insights: tm("Repeat questions fell 55% in the pilot — every go criterion is met."),
  payments: tm("Approved reports are paid with payroll on the 25th."),
  settings: tm("Policy limits show where the rules and the policy text disagree."),
};
export const LINES = {
  pet: [tm("Hehe, that tickles!"), tm("Mm~ a little more!"), tm("I'm working, you know~")],
  wake: [tm("Huh? I'm awake, I'm awake!"), tm("I was only resting my eyes…")],
  sleep: [tm("So sleepy… I'll nap until you're back.")],
  dream: [tm("Zzz… receipts… §5…"), tm("Zzz… per diem… 100 dollars…"), tm("Zzz… approved… approved…")],
  dizzy: [tm("Waah… the room is spinning…"), tm("Ouch! Gently, please~")],
};

export const TILE = {
  approvals: [tm("To approve"), "/approvals"], trips: [tm("Trip requests"), "/approvals?tab=trips"], todo: [tm("To finish"), "/reports"],
  waiting: [tm("Awaiting approval"), "/reports"], inbox: [tm("Loose receipts"), "/receipts"], answers: [tm("New answers"), "/requests"],
  tickets: [tm("Open tickets"), "/desk"], review: [tm("To review"), "/quality"], payments: [tm("To pay"), "/payments"], notifications: [tm("Unread"), null],
};
export const TILES_BY_ROLE = {
  employee: ["todo", "waiting", "inbox", "answers"], manager: ["approvals", "trips", "todo", "waiting"],
  admin: ["tickets", "review", "payments", "approvals"], executive: ["approvals", "payments", "todo", "notifications"],
};
export const STAGES = [tm("Pre-approval"), tm("Report"), tm("Approval"), tm("Payment")];
export const JOURNEY = {
  trip_waiting: tm("Pre-approval waiting for {name}"), trip_go: tm("Pre-approved — trip starts {date}"), trip_ended: tm("Trip over — start the expense report"),
  draft: tm("Draft — add receipts and submit"), returned: tm("Returned — fix and submit again"), approval: tm("Approval {step}/{steps} — {name}"),
  payday: tm("Approved — paid with payroll on {date}"), paid: tm("Paid on {date}"),
};
export const CHIPS = {
  employee: [tm("What's left on my list?"), tm("How do I claim my Tokyo trip?"), tm("What's the hotel limit in Tokyo?"), tm("What can InfraFlow do?")],
  manager: [tm("What's waiting for my approval?"), tm("How does the AI recommendation work?"), tm("Who approves reports over 1 million won?"), tm("What can InfraFlow do?")],
  admin: [tm("What should I do first today?"), tm("How do tickets become FAQ entries?"), tm("How do policy limits work?"), tm("Explain the business model")],
  executive: [tm("Summarize the pilot results"), tm("What does InfraFlow cost?"), tm("What's waiting for me?"), tm("Explain the business model")],
};

