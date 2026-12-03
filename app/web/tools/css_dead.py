"""Remove CSS declarations that can never apply because a later rule with the same selector overrides them.

Safe by construction: a declaration `p: v` in a rule for selector S (in context C) is dropped only if, for every
selector S in its list, a LATER rule containing exactly S declares the same property with importance >= its own,
in the same context C or at top level (which applies whenever C applies). Same selector => same specificity,
later wins. Nothing is reordered. Keyframes and @font-face are left alone.

    python css_dead.py in.css out.css   → prints a report
"""
import re
import sys


def tokenize_blocks(css):
    """Parse into a list of items: ("comment", text) | ("rule", prelude, body_text) | ("at", prelude, children|None, raw)."""
    i, n = 0, len(css)
    items = []

    def skip_string(j, q):
        j += 1
        while j < n and css[j] != q:
            j += 2 if css[j] == "\\" else 1
        return j + 1

    def read_until_block_end(j):
        depth = 0
        while j < n:
            c = css[j]
            if c in "\"'":
                j = skip_string(j, c)
                continue
            if css.startswith("/*", j):
                j = css.index("*/", j) + 2
                continue
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return j
            j += 1
        raise ValueError("unbalanced braces")

    def parse(seg_start, seg_end):
        out = []
        j = seg_start
        while j < seg_end:
            if css[j].isspace():
                j += 1
                continue
            if css.startswith("/*", j):
                k = css.index("*/", j) + 2
                out.append(("comment", css[j:k]))
                j = k
                continue
            # prelude up to { or ;
            k = j
            while k < seg_end and css[k] not in "{;":
                if css[k] in "\"'":
                    k = skip_string(k, css[k])
                    continue
                if css.startswith("/*", k):
                    k = css.index("*/", k) + 2
                    continue
                k += 1
            prelude = css[j:k].strip()
            if k >= seg_end or css[k] == ";":          # @import / @charset statement
                out.append(("stmt", prelude + ";"))
                j = k + 1
                continue
            end = read_until_block_end(k)
            body = css[k + 1:end]
            if prelude.startswith("@"):
                name = prelude.split()[0].lower()
                if name in ("@media", "@supports", "@container", "@layer"):
                    out.append(("at", prelude, parse(k + 1, end)))
                else:
                    out.append(("raw", prelude, body))   # @font-face, @keyframes, …
            else:
                out.append(("rule", prelude, body))
            j = end + 1
        return out

    return parse(0, n)


def split_decls(body):
    """Split a declaration block into [(prop, value, important, raw)] keeping comments as (None, raw)."""
    out, cur, i, n = [], "", 0, len(body)
    depth = 0
    while i < n:
        c = body[i]
        if body.startswith("/*", i):
            k = body.index("*/", i) + 2
            if cur.strip():
                cur += body[i:k]
            else:
                out.append((None, None, False, body[i:k]))
            i = k
            continue
        if c in "\"'":
            k = i + 1
            while k < n and body[k] != c:
                k += 2 if body[k] == "\\" else 1
            cur += body[i:k + 1]
            i = k + 1
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        if c == ";" and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += c
        i += 1
    if cur.strip():
        out.append(cur)
    res = []
    for d in out:
        if isinstance(d, tuple):
            res.append(d)
            continue
        raw = d.strip()
        if not raw:
            continue
        if ":" not in raw:
            res.append((None, None, False, raw))
            continue
        p, v = raw.split(":", 1)
        imp = bool(re.search(r"!\s*important\s*$", v, re.I))
        res.append((p.strip().lower(), v.strip(), imp, raw))
    return res


def selectors(prelude):
    parts, cur, depth = [], "", 0
    for c in prelude:
        if c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
        if c == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += c
    parts.append(cur)
    return [re.sub(r"\s+", " ", re.sub(r"\s*([>+~])\s*", r" \1 ", p)).strip() for p in parts if p.strip()]


def analyse(items):
    """Flatten rules with their context and compute dead declarations."""
    flat = []   # (ctx, rule_ref, sels, decls)

    def walk(lst, ctx):
        for it in lst:
            if it[0] == "rule":
                flat.append([ctx, it, selectors(it[1]), split_decls(it[2])])
            elif it[0] == "at":
                walk(it[2], (ctx or "") + "|" + re.sub(r"\s+", " ", it[1]))

    walk(items, None)
    dead = {}   # id(rule) -> set(index of decl)
    # index: (selector, prop) -> list of (position, ctx, important)
    later = {}
    for pos in range(len(flat) - 1, -1, -1):
        ctx, it, sels, decls = flat[pos]
        for di, (p, v, imp, raw) in enumerate(decls):
            if p is None:
                continue
            killed_all = True
            for s in sels:
                ok = False
                for (lctx, limp) in later.get((s, p), []):
                    if limp >= imp and (lctx is None or lctx == ctx):
                        ok = True
                        break
                if not ok:
                    killed_all = False
                    break
            if killed_all:
                dead.setdefault(id(it), set()).add(di)
        for di, (p, v, imp, raw) in enumerate(decls):
            if p is None:
                continue
            for s in sels:
                later.setdefault((s, p), []).append((ctx, imp))
    return flat, dead


def render(items, dead, indent=""):
    out = []
    for it in items:
        if it[0] == "comment":
            out.append(indent + it[1])
        elif it[0] == "stmt":
            out.append(indent + it[1])
        elif it[0] == "raw":
            out.append(f"{indent}{it[1]} {{{it[2]}}}")
        elif it[0] == "at":
            inner = render(it[2], dead, indent + "  ")
            if any(x.strip() and not x.strip().startswith("/*") for x in inner):
                out.append(f"{indent}{it[1]} {{\n" + "\n".join(inner) + f"\n{indent}}}")
        else:
            decls = split_decls(it[2])
            gone = dead.get(id(it), set())
            keep = [d[3] for i, d in enumerate(decls) if i not in gone]
            real = [d for i, d in enumerate(decls) if i not in gone and d[0] is not None]
            if not real:
                continue
            out.append(f"{indent}{it[1]} {{ " + "; ".join(keep) + "; }")
    return out


if __name__ == "__main__":
    src = open(sys.argv[1], encoding="utf-8").read()
    items = tokenize_blocks(src)
    flat, dead = analyse(items)
    total = sum(1 for f in flat for d in f[3] if d[0])
    nd = sum(len(v) for v in dead.values())
    rules_gone = sum(1 for f in flat if f[3] and all(i in dead.get(id(f[1]), set()) for i, d in enumerate(f[3]) if d[0]) and any(d[0] for d in f[3]))
    out = "\n".join(render(items, dead)) + "\n"
    open(sys.argv[2], "w", encoding="utf-8").write(out)
    print(f"declarations: {total}, dead: {nd} ({100 * nd / max(total, 1):.0f}%), rules removed: {rules_gone}, "
          f"size {len(src.encode()) / 1024:.1f} kB → {len(out.encode()) / 1024:.1f} kB")
