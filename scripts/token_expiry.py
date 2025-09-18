"""Fails when the Databricks credential used by automation expires within the warning window,
so the owner renews it before scheduled runs stop. Prints dates only, never token values."""
import datetime as dt
import json
import os
import sys
import urllib.request

WARN_DAYS = int(os.environ.get("SFM_TOKEN_WARN_DAYS", "14"))
host = os.environ["DATABRICKS_HOST"].rstrip("/")
req = urllib.request.Request(f"{host}/api/2.0/token/list",
                             headers={"Authorization": f"Bearer {os.environ['DATABRICKS_TOKEN']}"})
tokens = json.loads(urllib.request.urlopen(req, timeout=30).read()).get("token_infos", [])
now = dt.datetime.now(dt.UTC)
soon = []
for t in tokens:
    exp = t.get("expiry_time", -1)
    if exp and exp > 0:
        when = dt.datetime.fromtimestamp(exp / 1000, dt.UTC)
        days = (when - now).days
        print(f"{t.get('comment') or 'token'}: expires {when:%Y-%m-%d} ({days} days)")
        if days <= WARN_DAYS:
            soon.append(t.get("comment") or "token")
if soon:
    print(f"renew before expiry: {', '.join(soon)} (see docs/runbook.md, Databricks credential expiring)")
    sys.exit(1)
