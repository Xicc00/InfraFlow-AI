"""Every text a user can see has a Korean and a Chinese version.   python tests/i18n_test.py

Checks, without starting the app:
* each literal t("…") / tj("…") in the web app is in ko.json and zh.json;
* receipt-check labels (Insights), holiday names, schema-update names (audit log) and server error messages are too;
* every rule message, notification template and privacy notice has en / ko / zh.
"""
import ast
import json
import pathlib
import re
import sys

APP = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
from infraflow import db, holidays, notify, privacy, rules  # noqa: E402

SRC = APP / "web" / "src"
KO = json.loads((SRC / "locales" / "ko.json").read_text(encoding="utf-8"))
ZH = json.loads((SRC / "locales" / "zh.json").read_text(encoding="utf-8"))
problems = []


def need(text, where):
    for name, d in (("ko", KO), ("zh", ZH)):
        if text not in d:
            problems.append(f"{where}: no {name} for {text!r}")
        elif not str(d[text]).strip():
            problems.append(f"{where}: empty {name} for {text!r}")


# 1. literal UI strings (comments are skipped)
CALL = re.compile(r'\b(?:t|tj)\(\s*("(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\')')
COMMENT = re.compile(r"/\*.*?\*/|(?<![:\"'])//[^\n]*", re.S)
n_ui = 0
for f in SRC.rglob("*.js*"):
    if "locales" in f.parts:
        continue
    for m in CALL.finditer(COMMENT.sub("", f.read_text(encoding="utf-8"))):
        raw = m.group(1)
        text = json.loads(raw) if raw[0] == '"' else raw[1:-1].replace("\\'", "'")
        need(text, f.relative_to(APP).as_posix())
        n_ui += 1

# 2. server texts the UI shows through t()
for v in rules.ISSUE_LABEL.values():
    need(v, "rules.ISSUE_LABEL")
for v in set(holidays.KR.values()) | {"Company holiday"}:
    need(v, "holidays")
for _, name, _ in db.MIGRATIONS:
    need(name, "db.MIGRATIONS")
n_err = 0
for f in (APP / "infraflow").rglob("*.py"):
    for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call) and (getattr(node.func, "id", None) or getattr(node.func, "attr", None)) in ("ValueError", "HTTPError"):
            for a in node.args:
                if isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value[:1].isupper() and "{" not in a.value:
                    need(a.value, f"{f.relative_to(APP).as_posix()}:{node.lineno}")
                    n_err += 1

# 3. texts the server writes in three languages
for key, msg in rules.MSG.items():
    if set(msg) != {"en", "ko", "zh"}:
        problems.append(f"rules.MSG[{key!r}] has {sorted(msg)}")
for kind, (subj, body) in notify.T.items():
    for part in (subj, body):
        if set(part) != {"en", "ko", "zh"}:
            problems.append(f"notify.T[{kind!r}] has {sorted(part)}")
def shape(x):
    return {k: shape(v) for k, v in x.items()} if isinstance(x, dict) else len(x) if isinstance(x, list) else "text"


if set(privacy.TEXT) != {"en", "ko", "zh"} or shape(privacy.TEXT["ko"]) != shape(privacy.TEXT["en"]) or shape(privacy.TEXT["zh"]) != shape(privacy.TEXT["en"]):
    problems.append("privacy.TEXT: the Korean or Chinese notice does not have the same parts as the English one")

if problems:
    print("\n".join(problems))
    sys.exit(f"✗ {len(problems)} untranslated texts")
print(f"✓ i18n: {n_ui} UI texts, {len(rules.ISSUE_LABEL)} check labels, {len(set(holidays.KR.values()))} holidays, {n_err} server errors, "
      f"{len(rules.MSG)} rule messages and {len(notify.T)} notifications all in English, Korean and Chinese")
