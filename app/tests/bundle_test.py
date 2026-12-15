"""The committed web bundle (infraflow/static) was built from the current source.   python tests/bundle_test.py

The server does not build the web app (no Node in the image), so a change to web/src that was pushed without running
the build would never reach users. build.mjs writes a fingerprint of the source files into static/build-info.json;
this test recomputes it and fails when they differ. Fix: cd app/web && npm run build, then commit infraflow/static.
"""
import hashlib
import json
import pathlib
import sys

APP = pathlib.Path(__file__).resolve().parents[1]
WEB = APP / "web"
info = json.loads((APP / "infraflow" / "static" / "build-info.json").read_text())
files = sorted([p.relative_to(WEB).as_posix() for d in ("src", "icons") for p in (WEB / d).rglob("*") if p.is_file()]
               + ["sw.js", "build.mjs", "package.json"])
h = hashlib.sha256()
for f in files:
    h.update(f.encode() + b"\0")
    h.update((WEB / f).read_bytes().decode("latin1").replace("\r\n", "\n").encode("latin1"))
    h.update(b"\0")
static = APP / "infraflow" / "static"
assert (static / info["app"]).exists() and (static / info["style"]).exists(), "build-info.json names files that are not there"
if h.hexdigest() != info["source_sha256"]:
    sys.exit("✗ infraflow/static is older than web/src — run: cd app/web && npm run build, then commit infraflow/static")
print(f"✓ bundle: infraflow/static was built from the current web/src ({len(files)} files)")
