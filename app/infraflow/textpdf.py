"""A plain-text PDF without any extra library: an e-mail receipt that has no attachment (only its text) is kept as a
PDF, so it opens like every other receipt. Korean or Chinese text uses the standard CJK fonts every PDF viewer
provides (Adobe-Korea1 / Adobe-GB1, not embedded); Latin-only text uses Helvetica."""
import re
import unicodedata

PAGE_W, PAGE_H, MARGIN, SIZE, LEAD = 595, 842, 50, 10, 14
LINES_PER_PAGE = (PAGE_H - 2 * MARGIN) // LEAD
WIDTH_UNITS = (PAGE_W - 2 * MARGIN) * 1000 // SIZE        # usable line width in 1/1000 of the font size
FONTS = {"ko": ("HYSMyeongJo-Medium", "UniKS-UCS2-H", "Korea1", 1), "zh": ("STSong-Light", "UniGB-UCS2-H", "GB1", 2)}


def _script(text):
    if re.search(r"[가-힣㄰-㆏]", text):
        return "ko"
    if re.search(r"[㐀-鿿　-〿＀-￯]", text):
        return "zh"
    return "latin"


def _width(ch, cjk):
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 1000
    return 500 if cjk else 556                                   # rough: monospaced Latin in the CJK fonts, Helvetica's average


def _wrap(text, cjk):
    out = []
    for para in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line, w = "", 0
        for ch in para.expandtabs(4):
            cw = _width(ch, cjk)
            if w + cw > WIDTH_UNITS and line:
                cut = line.rfind(" ")
                if cut > len(line) * 0.6:                        # break at a space when one is near the end
                    out.append(line[:cut])
                    line = line[cut + 1:]
                    w = sum(_width(c, cjk) for c in line)
                else:
                    out.append(line)
                    line, w = "", 0
            line += ch
            w += cw
        out.append(line)
    return out


def _clean(text, cjk):
    text = "".join(ch for ch in text if ch in "\n\t" or (unicodedata.category(ch)[0] != "C" and ord(ch) <= 0xFFFF))
    if not cjk:
        text = text.encode("cp1252", "replace").decode("cp1252")
    return text


def _str(line, cjk):
    if cjk:
        return "<" + line.encode("utf-16-be").hex().upper() + ">"
    raw = line.encode("cp1252", "replace")
    return "(" + raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)").decode("latin-1") + ")"


def make(text: str, title: str = "") -> bytes:
    """The text on A4 pages; returns the PDF's bytes."""
    script = _script(text + title)
    cjk = script in FONTS
    lines = _wrap(_clean((title + "\n\n" if title else "") + text, cjk), cjk) or [""]
    pages = [lines[i:i + LINES_PER_PAGE] for i in range(0, len(lines), LINES_PER_PAGE)]
    objs = []                                                    # objects 1..n, numbered by position

    def add(body: bytes) -> int:
        objs.append(body)
        return len(objs)

    if cjk:
        name, enc, order, sup = FONTS[script]
        desc = add(f"<< /Type /FontDescriptor /FontName /{name} /Flags 6 /FontBBox [-25 -254 1000 880] /ItalicAngle 0 /Ascent 880 "
                   f"/Descent -120 /CapHeight 880 /StemV 93 >>".encode())
        cid = add(f"<< /Type /Font /Subtype /CIDFontType0 /BaseFont /{name} /CIDSystemInfo << /Registry (Adobe) /Ordering ({order}) "
                  f"/Supplement {sup} >> /FontDescriptor {desc} 0 R /DW 1000 /W [1 95 500] >>".encode())
        font = add(f"<< /Type /Font /Subtype /Type0 /BaseFont /{name} /Encoding /{enc} /DescendantFonts [{cid} 0 R] >>".encode())
    else:
        font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    pages_id = len(objs) + 1 + 2 * len(pages)                    # the page tree comes after every page and its content
    kids = []
    for pg in pages:
        ops = [f"BT /F1 {SIZE} Tf {LEAD} TL {MARGIN} {PAGE_H - MARGIN} Td"]
        ops += [f"{_str(ln, cjk)} Tj T*" for ln in pg]
        ops.append("ET")
        stream = "\n".join(ops).encode("latin-1")
        content = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        kids.append(add(f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] /Contents {content} 0 R "
                        f"/Resources << /Font << /F1 {font} 0 R >> >> >>".encode()))
    assert add(f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>".encode()) == pages_id
    catalog = add(f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode())
    out, offsets = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"), []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, catalog, xref)
    return bytes(out)
