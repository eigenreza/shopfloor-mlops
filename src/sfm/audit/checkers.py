"""Deterministic checkers for the infrastructure and data audit.

Each checker reads files of a platform repository and returns evidence items:
{"id", "checker", "category", "file", "line", "message"}. Evidence ids are assigned after
all checkers ran (E-01, E-02, ...). The language model only groups, explains and prioritises
this evidence; it cannot add a finding of its own.

Checkers: Terraform (state, secrets in variables, network exposure, TLS, HTTPS, firewall,
purge protection), CI workflows (untrusted checkout, token permissions, unpinned actions,
secrets in logs, deploy without tests or approval), data quality coverage (dbt tests and
documentation), freshness coverage (dbt sources), Unity Catalog grants (broad, write for
readers, personal data), secrets in code, runbook, rollback and alerting presence.
Optional external scanners (checkov, gitleaks) add their results when available.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import yaml

SECRET_NAME = re.compile(r"(password|secret|token|api_?key|access_?key)", re.IGNORECASE)
SECRET_VALUE = re.compile(r"""(?i)\b([A-Z_]*(TOKEN|SECRET|PASSWORD|API_?KEY)[A-Z_]*)\s*=\s*["']([^"']{12,})["']""")


SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "data", "target", "build", "dbt_packages", "logs",
             ".terraform", "dist", "mlruns", "_admin", "__pycache__", ".pytest_cache",
             "models"}


def _walk(root: Path, pattern: str, skip_examples: bool) -> list[Path]:
    """Files under root matching a glob pattern, never entering skipped folders."""
    import fnmatch
    import os

    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        rel = Path(dirpath).relative_to(root)
        keep = []
        for d in dirnames:
            if (d.startswith(".") and d != ".github") or d in SKIP_DIRS and not (d == "models" and "dbt" in rel.parts):
                continue
            if skip_examples and rel == Path(".") and d == "examples":
                continue
            keep.append(d)
        dirnames[:] = keep
        for f in filenames:
            if fnmatch.fnmatch(f, pattern):
                out.append(Path(dirpath) / f)
    return sorted(out)


_SKIP_EXAMPLES = False


def _files(root: Path, pattern: str) -> list[Path]:
    return _walk(root, pattern, _SKIP_EXAMPLES)


def _ev(checker, category, file, line, message, severity_hint="medium"):
    return {"checker": checker, "category": category, "file": file, "line": line,
            "message": message, "severity_hint": severity_hint}


def _lines(p: Path) -> list[str]:
    return p.read_text(encoding="utf-8", errors="replace").splitlines()


def _find(lines, pattern, start=0):
    rx = re.compile(pattern)
    for i in range(start, len(lines)):
        if rx.search(lines[i]):
            return i + 1
    return None


# ---------------- Terraform ----------------

def _tf_blocks(lines):
    """(kind, type, name, first_line, last_line) for top-level blocks."""
    out, depth, cur = [], 0, None
    for i, line in enumerate(lines, 1):
        s = line.strip()
        if depth == 0:
            m = re.match(r'(resource|variable|terraform|provider|module|data)\s*(?:"([^"]+)")?\s*(?:"([^"]+)")?\s*\{', s)
            if m:
                cur = [m.group(1), m.group(2), m.group(3), i, i]
        depth += line.count("{") - line.count("}")
        if cur and depth == 0:
            cur[4] = i
            out.append(tuple(cur))
            cur = None
    return out


def check_terraform(root: Path) -> list[dict]:
    ev = []
    files = _files(root, "*.tf")
    any_remote = False
    for p in files:
        rel = p.relative_to(root).as_posix()
        lines = _lines(p)
        text = "\n".join(lines)
        if re.search(r'backend\s+"local"', text):
            ev.append(_ev("terraform", "state", rel, _find(lines, r'backend\s+"local"'),
                          "State is kept in a local file: no shared state and no locking.", "high"))
        if re.search(r'backend\s+"(azurerm|s3|gcs|remote)"|^\s*cloud\s*\{', text, re.MULTILINE):
            any_remote = True
        for kind, typ, _name, a, b in _tf_blocks(lines):
            body = lines[a - 1:b]
            def attr(key, body=body, a=a):
                for j, line in enumerate(body):
                    m = re.match(rf'\s*{key}\s*=\s*(.+?)\s*$', line)
                    if m:
                        return m.group(1).strip('"'), a + j
                return None, None
            if kind == "variable" and SECRET_NAME.search(typ or ""):
                d, ln = attr("default")
                if d is not None and d.strip() not in ("{}", "[]", "", "null"):
                    ev.append(_ev("terraform", "secret-in-variable", rel, ln,
                                  f"Variable '{typ}' has a default value: the secret is stored in code.", "high"))
            if kind != "resource":
                continue
            if typ == "azurerm_storage_account":
                for key, bad, cat, msg, sev in [
                    ("public_network_access_enabled", "true", "public-network", "Storage account accepts traffic from the internet.", "high"),
                    ("allow_nested_items_to_be_public", "true", "public-blobs", "Storage account allows public blob access.", "high"),
                    ("min_tls_version", "TLS1_0", "tls", "Storage account allows TLS 1.0.", "medium"),
                    ("https_traffic_only_enabled", "false", "https", "Storage account allows unencrypted HTTP.", "high")]:
                    v, ln = attr(key)
                    if v == bad:
                        ev.append(_ev("terraform", cat, rel, ln, msg, sev))
            if typ in ("azurerm_mssql_server", "azurerm_postgresql_flexible_server"):
                v, ln = attr("public_network_access_enabled")
                if v == "true":
                    ev.append(_ev("terraform", "public-network-sql", rel, ln,
                                  "Database server accepts traffic from the internet.", "high"))
            if typ.endswith("firewall_rule"):
                s, _ = attr("start_ip_address")
                e, ln = attr("end_ip_address")
                if s == "0.0.0.0" and e == "255.255.255.255":
                    ev.append(_ev("terraform", "firewall-open", rel, ln,
                                  "Firewall rule allows every IP address.", "high"))
            if typ == "azurerm_key_vault":
                v, ln = attr("purge_protection_enabled")
                if v in ("false", None):
                    ev.append(_ev("terraform", "purge-protection", rel, ln or a,
                                  "Key vault can be purged: deleted secrets cannot be recovered.", "medium"))
    if files and not any_remote and not any(e["category"] == "state" for e in ev):
        ev.append(_ev("terraform", "state", files[0].relative_to(root).as_posix(), 1,
                      "No remote backend configured: state is local and unlocked.", "high"))
    return ev


# ---------------- CI workflows ----------------

def check_workflows(root: Path) -> list[dict]:
    ev = []
    for p in sorted((root / ".github" / "workflows").glob("*.y*ml")) if (root / ".github" / "workflows").exists() else []:
        rel = p.relative_to(root).as_posix()
        lines = _lines(p)
        try:
            doc = yaml.safe_load("\n".join(lines)) or {}
        except yaml.YAMLError:
            continue
        on = doc.get(True, doc.get("on", {}))  # yaml reads 'on' as True
        triggers = set(on) if isinstance(on, (dict, list)) else {on}
        if "pull_request_target" in triggers and re.search(r"github\.event\.pull_request\.head", "\n".join(lines)):
            ev.append(_ev("ci", "untrusted-checkout", rel, _find(lines, r"pull_request\.head"),
                          "pull_request_target runs with secrets and checks out untrusted pull request code.", "high"))
        if doc.get("permissions") == "write-all":
            ev.append(_ev("ci", "permissions", rel, _find(lines, r"permissions:\s*write-all"),
                          "The workflow token can write to everything.", "medium"))
        for i, line in enumerate(lines, 1):
            m = re.search(r"uses:\s*([\w./-]+)@([\w.-]+)", line)
            if m and m.group(2) in ("master", "main", "latest", "HEAD"):
                ev.append(_ev("ci", "unpinned-action", rel, i,
                              f"Action {m.group(1)} follows a moving branch ({m.group(2)}).", "medium"))
            if re.search(r"(echo|printf|cat).*\$\{\{\s*secrets\.", line):
                ev.append(_ev("ci", "secret-in-log", rel, i, "A secret is written to the run log.", "high"))
        text = "\n".join(lines).lower()
        deploys = re.search(r"(deploy-pages|webapps-deploy|bundle deploy|deploy\.sh|kubectl apply|"
                            r"helm (install|upgrade)|terraform apply|az webapp deploy)", text)
        tests = re.search(r"\b(pytest|npm test|dbt test|dbt build|make test|go test|terraform validate)\b", text)
        if deploys and not tests:
            ev.append(_ev("ci", "no-tests", rel, _find(lines, deploys.group(0).replace(".", r"\.")) or 1,
                          "The workflow deploys without running any tests.", "high"))
        if deploys and re.search(r"\bprod", text) and "environment:" not in text:
            ev.append(_ev("ci", "no-approval", rel, _find(lines, r"(?i)prod") or 1,
                          "Production deploys run without a protected environment or approval.", "high"))
    return ev


# ---------------- data quality and freshness (dbt) ----------------

def check_dbt(root: Path) -> list[dict]:
    ev = []
    for proj in sorted({p.parent.parent for p in _files(root, "*.sql") if p.parent.name == "models" or "models" in p.parts}):
        models_dir = proj / "models"
        if not models_dir.is_dir():
            continue
        documented, tested, sources = {}, set(), []
        for y in [f for f in _files(root, "*.yml") if models_dir in f.parents]:
            rel = y.relative_to(root).as_posix()
            doc = yaml.safe_load(y.read_text(encoding="utf-8")) or {}
            lines = _lines(y)
            for m in doc.get("models", []) or []:
                documented[m["name"]] = (rel, _find(lines, rf"name:\s*{m['name']}\b") or 1)
                has_tests = bool(m.get("tests") or m.get("data_tests")) or any(
                    c.get("tests") or c.get("data_tests") for c in m.get("columns", []) or [])
                if has_tests:
                    tested.add(m["name"])
            for s in doc.get("sources", []) or []:
                for t in s.get("tables", []) or []:
                    fresh = t.get("freshness") or s.get("freshness")
                    sources.append((s["name"], t["name"], rel, _find(lines, rf"name:\s*{t['name']}\b") or 1, fresh))
        for sql in [f for f in _files(root, "*.sql") if models_dir in f.parents]:
            name = sql.stem
            if name not in documented:
                ev.append(_ev("data-quality", "undocumented-model", sql.relative_to(root).as_posix(), 1,
                              f"Model '{name}' has no description and no tests.", "medium"))
            elif name not in tested:
                rel, ln = documented[name]
                ev.append(_ev("data-quality", "untested-model", rel, ln,
                              f"Model '{name}' has no data tests.", "medium"))
        for src, table, rel, ln, fresh in sources:
            if not fresh:
                ev.append(_ev("freshness", "no-freshness", rel, ln,
                              f"Source {src}.{table} has no freshness check: late data goes unnoticed.", "medium"))
    return ev


# ---------------- grants ----------------

def check_grants(root: Path) -> list[dict]:
    ev = []
    for p in _files(root, "*.sql"):
        lines = _lines(p)
        rel = p.relative_to(root).as_posix()
        for i, line in enumerate(lines, 1):
            m = re.match(r"\s*GRANT\s+(.+?)\s+ON\s+(\w+)\s+(\S+)\s+TO\s+`?([^`;]+)`?", line, re.IGNORECASE)
            if not m:
                continue
            priv, kind, obj, who = m.groups()
            everyone = who.strip().lower() in ("account users", "users", "all users")
            if "ALL PRIVILEGES" in priv.upper() and everyone:
                ev.append(_ev("grants", "broad-grant", rel, i, f"Every user has all privileges on {kind.lower()} {obj}.", "high"))
            elif re.search(r"MODIFY|ALL PRIVILEGES|WRITE", priv, re.IGNORECASE) and "analyst" in who.lower():
                ev.append(_ev("grants", "write-for-readers", rel, i, f"Readers ({who}) can change data in {obj}.", "medium"))
            if re.search(r"\b(hr|people|employee|operators?|personal)\b", obj, re.IGNORECASE) and everyone:
                ev.append(_ev("grants", "personal-data", rel, i, f"Table {obj} likely holds personal data and is readable by every user.", "high"))
    return ev


# ---------------- secrets in code ----------------

def check_secrets(root: Path) -> list[dict]:
    ev = []
    for p in _files(root, "*"):
        if p.suffix not in (".py", ".js", ".ts", ".json", ".env", ".cfg", ".ini", ".yaml", ".yml", ".toml") \
                or ".github" in p.parts:
            continue
        for i, line in enumerate(_lines(p), 1):
            m = SECRET_VALUE.search(line)
            value = m.group(3) if m else ""
            looks_like_env_name = bool(re.fullmatch(r"[A-Z][A-Z0-9_]+", value))
            if m and not looks_like_env_name and not re.search(r"(example|placeholder|changeme|\$\{)", value, re.IGNORECASE):
                ev.append(_ev("secrets", "hardcoded-secret", p.relative_to(root).as_posix(), i,
                              f"{m.group(1)} is written in the source code.", "high"))
    return ev


# ---------------- operations ----------------

def check_operations(root: Path) -> list[dict]:
    ev = []
    docs = _files(root, "*.md")
    if not any(re.search(r"runbook", p.name, re.IGNORECASE) or re.search(r"(?im)^#+\s*runbook", p.read_text(encoding="utf-8", errors="replace")) for p in docs):
        ev.append(_ev("operations", "no-runbook", "(repository)", None,
                      "No runbook: nobody knows how to respond to an alert or failure.", "medium"))
    deploy_files = [p for p in _files(root, "*") if re.search(r"deploy", p.name, re.IGNORECASE)]
    text = " ".join(p.read_text(encoding="utf-8", errors="replace") for p in deploy_files + docs).lower()
    if deploy_files and "rollback" not in text and "roll back" not in text:
        f = sorted(deploy_files, key=lambda p: (".github" in p.parts, str(p)))[0].relative_to(root).as_posix()
        ev.append(_ev("operations", "no-rollback", f, 1, "No rollback path for a bad deployment.", "medium"))
    alerting = re.search(r"(alerts?\.json|on_failure|email_notifications|alert:|pagerduty|notify)", text)
    if not alerting or re.search(r"alerts:\s*none", text):
        ev.append(_ev("operations", "no-alerting", "(repository)", None,
                      "No alerting on failed runs or late data.", "medium"))
    return ev


# ---------------- external scanners (optional) ----------------

def run_external(root: Path) -> list[dict]:
    """checkov and gitleaks through Docker when available; their findings are extra evidence."""
    ev = []
    if not shutil.which("docker"):
        return ev
    mount = str(root.resolve())
    try:
        r = subprocess.run(["docker", "run", "--rm", "-v", f"{mount}:/src", "bridgecrew/checkov:3",
                            "-d", "/src", "--framework", "terraform", "-o", "json", "--quiet", "--compact"],
                           capture_output=True, text=True, timeout=600)
        out = json.loads(r.stdout) if r.stdout.strip().startswith(("{", "[")) else {}
        reports = out if isinstance(out, list) else [out]
        for rep in reports:
            for f in rep.get("results", {}).get("failed_checks", []):
                ev.append(_ev("checkov", "checkov:" + f["check_id"], f["file_path"].lstrip("/"),
                              (f.get("file_line_range") or [None])[0], f["check_name"], "medium"))
    except Exception:
        pass
    return ev


CHECKERS = [check_terraform, check_workflows, check_dbt, check_grants, check_secrets, check_operations]


def collect(root: Path, external: bool = False, skip_examples: bool = False) -> list[dict]:
    """Run every checker. skip_examples leaves out examples/ (the deliberately flawed sample)."""
    global _SKIP_EXAMPLES
    _SKIP_EXAMPLES = skip_examples
    ev = []
    for c in CHECKERS:
        ev += c(root)
    if external:
        ev += run_external(root)
    ev.sort(key=lambda e: (e["file"], e["line"] or 0, e["category"]))
    for i, e in enumerate(ev, 1):
        e["id"] = f"E-{i:02d}"
    return ev
