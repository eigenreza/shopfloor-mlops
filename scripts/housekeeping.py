"""Repository housekeeping through the GitHub API (gh CLI).

keepalive <workflow files...>  re-enable scheduled workflows (GitHub disables schedules in
                               public repositories after 60 days without activity)
prune --days N                 delete workflow runs and deployments older than N days
"""
import datetime as dt
import json
import os
import subprocess
import sys

REPO = os.environ["REPO"]


def gh(*args, check=True):
    return subprocess.run(["gh", *args], capture_output=True, text=True, check=check).stdout


def paged(path, key=None):
    items, page = [], 1
    while True:
        sep = "&" if "?" in path else "?"
        data = json.loads(gh("api", f"{path}{sep}page={page}"))
        batch = data[key] if key else data
        if not batch:
            return items
        items += batch
        page += 1


def main():
    if sys.argv[1] == "keepalive":
        for w in sys.argv[2:]:
            gh("workflow", "enable", w, "-R", REPO, check=False)
    elif sys.argv[1] == "prune":
        days = int(sys.argv[sys.argv.index("--days") + 1])
        cutoff = (dt.datetime.now(dt.UTC) - dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        runs = [r for r in paged(f"repos/{REPO}/actions/runs?per_page=100", "workflow_runs")
                if r["created_at"] < cutoff]
        for r in runs:
            gh("api", "-X", "DELETE", f"repos/{REPO}/actions/runs/{r['id']}", check=False)
        deps = [d for d in paged(f"repos/{REPO}/deployments?per_page=100") if d["created_at"] < cutoff]
        for d in deps:
            gh("api", "-X", "POST", f"repos/{REPO}/deployments/{d['id']}/statuses", "-f",
               "state=inactive", check=False)
            gh("api", "-X", "DELETE", f"repos/{REPO}/deployments/{d['id']}", check=False)
        print(f"deleted {len(runs)} runs and {len(deps)} deployments older than {days} days")


if __name__ == "__main__":
    main()
