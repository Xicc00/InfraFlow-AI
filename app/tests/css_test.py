"""Stylesheet hygiene: the partials in web/src/styles/ contain no declaration that a later rule with the identical
selector always overrides (dead CSS). Fix a failure by deleting the earlier declaration.     python tests/css_test.py"""
import pathlib
import re
import sys

WEB = pathlib.Path(__file__).resolve().parents[1] / "web"
sys.path.insert(0, str(WEB / "tools"))
import css_dead  # noqa: E402


def main():
    entry = (WEB / "src" / "styles.css").read_text(encoding="utf-8")
    parts = re.findall(r'@import "\./(styles/[^"]+)";', entry)
    assert parts, "styles.css should only @import the partials"
    files = [(p, (WEB / "src" / p).read_text(encoding="utf-8")) for p in parts]
    on_disk = sorted(str(f.relative_to(WEB / "src")) for f in (WEB / "src" / "styles").glob("*.css"))
    assert sorted(parts) == on_disk, f"every partial must be imported once: {on_disk} vs {parts}"
    css = "\n".join(text for _, text in files)
    flat, dead = css_dead.analyse(css_dead.tokenize_blocks(css))
    found = []
    for ctx, rule, sels, decls in flat:
        for i in sorted(dead.get(id(rule), ())):
            found.append(f"{rule[1][:70]} {{ {decls[i][3]} }}" + (f"  in {ctx}" if ctx else ""))
    assert not found, "dead declarations (a later identical selector overrides them):\n  " + "\n  ".join(found[:30])
    n = sum(1 for f in flat for d in f[3] if d[0])
    print(f"✓ CSS: {len(parts)} partials, {n} declarations, none overridden by a later identical selector")


if __name__ == "__main__":
    main()
