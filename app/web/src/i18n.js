/* UI language: English / 한국어 / 中文. Source strings are English; ko/zh dictionaries map them. Missing → English. */
import ko from "./locales/ko.json";
import zh from "./locales/zh.json";
import { createElement, Fragment } from "react";

export const LANGS = [["en", "EN", "English"], ["ko", "한", "한국어"], ["zh", "中", "中文"]];
const DICT = { ko, zh };
const KEY = "infraflow-lang";
let current = "en";

export function initialLang() {
  try { const s = localStorage.getItem(KEY); if (s && DICT[s] || s === "en") return s; } catch { /* private mode */ }
  const n = (navigator.language || "en").toLowerCase();
  return n.startsWith("ko") ? "ko" : n.startsWith("zh") ? "zh" : "en";
}
export function applyLang(l) {
  current = l === "ko" || l === "zh" ? l : "en";
  try { localStorage.setItem(KEY, current); } catch { /* ignore */ }
  document.documentElement.lang = { en: "en", ko: "ko", zh: "zh-CN" }[current];
}
export const getLang = () => current;

/* tm("…") marks a string kept in a table and translated later with t() — tests/i18n_test.py checks it like t("…"). */
export const tm = (s) => s;

/* t("Hello {name}", { name }) */
export function t(s, vars) {
  if (s === null || s === undefined) return s;
  let out = current !== "en" && DICT[current][s] !== undefined ? DICT[current][s] : s;
  if (vars) out = out.replace(/\{(\w+)\}/g, (m, k) => (vars[k] !== undefined && vars[k] !== null ? vars[k] : m));
  return out;
}

/* tj("Paid on {date}", { date: <b>…</b> }) — like t(), but placeholders may be React elements. */
export function tj(s, vars) {
  const parts = t(s).split(/(\{\w+\})/).map((p) => { const m = /^\{(\w+)\}$/.exec(p); return m && vars[m[1]] !== undefined ? vars[m[1]] : p; });
  return createElement(Fragment, null, ...parts);
}
