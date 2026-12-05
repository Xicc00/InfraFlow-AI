"""Run SQL on a test server's database, whichever engine it uses: the SQLite file in DATA_DIR, or MySQL when DATABASE_URL
is set (e.g. DATABASE_URL=mysql://root:pw@127.0.0.1:3306/ift_{datadir}?ssl=off gives every test data directory a database
of its own). The statement goes through the app's own db module, so it is written like the app's SQL (? placeholders)."""
import json
import os
import pathlib
import subprocess
import sys

APP = pathlib.Path(__file__).resolve().parents[1]
MYSQL = os.environ.get("DATABASE_URL", "").startswith(("mysql://", "mysql+pymysql://"))
CODE = "import sys, json\nfrom infraflow import db\nprint(json.dumps(db.q(sys.argv[1], *json.loads(sys.argv[2])), default=str))"


def sql(data_dir, statement, *params, env=None):
    out = subprocess.run([sys.executable, "-c", CODE, statement, json.dumps(params)], cwd=APP, capture_output=True, text=True,
                         env={**(env or os.environ), "DATA_DIR": str(data_dir)})
    if out.returncode:
        raise AssertionError(f"{statement}\n{out.stderr[-1500:]}")
    return json.loads(out.stdout.strip().splitlines()[-1])
