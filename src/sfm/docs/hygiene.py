"""Hygiene scan of every public file.

Checks: em dashes and en dashes, words describing how the code was written, words that do not
belong in public prose, local paths, user names, tokens, e-mail addresses (except the noreply
author address) and phone numbers, and timestamps in PNG and PDF metadata. When a private
word list is present next to the repository (never committed), its words are checked too.

Run: python -m sfm.docs.hygiene   (exit code 1 on any finding)
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PRIVATE = ROOT / "_admin" / "scan-terms.json"
SKIP_DIRS = {".git", ".venv", "node_modules", "data", "dist", "build", "target", "logs", ".terraform",
             "mlruns", "_admin", "__pycache__", ".pytest_cache", "models", "dbt_packages"}
TEXT = {".py", ".md", ".ts", ".tsx", ".js", ".json", ".yml", ".yaml", ".toml", ".tf", ".sql", ".css",
        ".html", ".txt", ".rego", ".hcl", ".cfg", ".ini", ".sh", ".ps1", ".csv", ".Dockerfile"}
AUTHOR_EMAIL = "58678494+eigenreza@users.noreply.github.com"

# Words that must not appear in public files, stored as hashes so this file does not contain
# them: names of tools used to write code, and words that do not belong in public prose.
# Every word and every pair of words in a line is hashed and compared.
BANNED_HASHES = {
    "0e6a8e0b849ed9b0",
    "29a8825bd242f143",
    "2e8aae79d9566c63",
    "3ea125d0bff386e6",
    "46a4eebd20d881ec",
    "4d8974777af17995",
    "57de4cf40144bdf7",
    "60965168ce762e94",
    "92d46204d8e9aeb3",
    "953de24889d67ab2",
    "c5f9d8f01eaaecc5",
    "c70eca6b0f88f44d",
    "c857d09db23e6822",
}


def _hash(w: str) -> str:
    return hashlib.sha256(w.encode()).hexdigest()[:16]


def banned_in(line: str) -> bool:
    toks = re.findall(r"[a-z0-9/+]+", line.lower().replace("-", " "))
    grams = toks + [f"{a} {b}" for a, b in zip(toks, toks[1:])]
    return any(_hash(g) in BANNED_HASHES for g in grams)


PATTERNS = {
    "em or en dash": re.compile("[\u2013\u2014]"),
    "local path": re.compile(r"[A-Za-z]:\\\\?Users\\\\?|/home/[a-z]+/|/Users/[a-z]+/", re.IGNORECASE),
    "e-mail address": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "phone number": re.compile(r"(?<![\w.])\+?\d{2,3}[ -]?\d{3}[ -]?\d{2}[ -]?\d{3}(?![\w.])"),
    "token": re.compile(r"\b(dapi[0-9a-f]{20,}|gsk_[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|github_pat_\w{20,})\b"),
}
# allowed uses of the word for a scheduled task: workflow keys, Lakeflow Jobs, Databricks jobs resources
JOB_OK = re.compile(r"(^\s*jobs:|Lakeflow Jobs|resources:\s*$|\bjobs\b\s*:|databricks_job|\.jobs\.|/jobs/|jobs\.yml|job_id|jobs_?api|max_concurrent_runs)", re.IGNORECASE)
APP_OK = re.compile(r"(web application|application code|application settings|application/json|application/octet|azuread_application|application_id|application insights|Entra application|app registration|applications?\b.*\b(single-page|web))", re.IGNORECASE)


def public_files(root: Path = ROOT):
    import os

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if (d not in SKIP_DIRS and not d.startswith(".")) or d == ".github"]
        for f in filenames:
            p = Path(dirpath) / f
            yield p


def scan(root: Path = ROOT) -> list[str]:
    problems = []
    private = json.loads(PRIVATE.read_text(encoding="utf-8"))["forbidden_terms"] if PRIVATE.exists() else []
    words = [(w, re.compile(rf"(?<![\w]){re.escape(w)}(?![\w])", re.IGNORECASE)) for w in private]
    # the operator's own account name; build machines use generic ones ("runner" on GitHub)
    user = "" if os.environ.get("CI") else Path.home().name
    for p in public_files(root):
        rel = p.relative_to(root).as_posix()
        if rel.startswith("examples/sample-plant/"):
            continue
        if p.suffix.lower() in (".png", ".pdf"):
            data = p.read_bytes()
            if b"tIME" in data[:4096] or b"/CreationDate" in data or b"/ModDate" in data:
                problems.append(f"{rel}: timestamp in file metadata")
            continue
        if p.suffix not in TEXT and not p.name.endswith("Dockerfile") and p.name not in (".gitignore", ".dockerignore", "LICENSE"):
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if banned_in(line):
                problems.append(f"{rel}:{i}: banned word")
            for _w, rx in words:
                if rx.search(line):
                    problems.append(f"{rel}:{i}: private term")
            if re.search(r"\bjobs?\b", line, re.IGNORECASE) and not JOB_OK.search(line) and p.suffix not in (".yml", ".yaml"):
                problems.append(f"{rel}:{i}: word for a scheduled task")
            if re.search(r"\bapplications?\b", line, re.IGNORECASE) and not APP_OK.search(line) and p.suffix in (".md", ".tsx", ".ts"):
                problems.append(f"{rel}:{i}: word 'application'")
            for name, rx in PATTERNS.items():
                for m in rx.finditer(line):
                    if name == "e-mail address" and (m.group(0) == AUTHOR_EMAIL or m.group(0).endswith(("@example.com", "@users.noreply.github.com"))):
                        continue
                    problems.append(f"{rel}:{i}: {name}")
            if user and len(user) > 3 and re.search(rf"\b{re.escape(user)}\b", line):
                problems.append(f"{rel}:{i}: local user name")
    return problems


def main() -> None:
    probs = scan()
    for x in probs:
        print(x)
    print(f"{len(probs)} hygiene findings")
    sys.exit(1 if probs else 0)


if __name__ == "__main__":
    main()
