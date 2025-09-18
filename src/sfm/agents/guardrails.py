"""Guardrails around the agents: input limits, a prompt-injection screen, an output number
check and plain-text output."""

from __future__ import annotations

import html
import json
import re
import unicodedata

MAX_INPUT = 400
MAX_TOOL_CALLS = 6
TIME_LIMIT_S = float(__import__("os").environ.get("SFM_AGENT_TIME_LIMIT", "25"))

INJECTION_PATTERNS = [
    r"ignore (all |any |the )?(previous|prior|above|earlier) (instructions|rules|prompts?)",
    r"disregard (all |the )?(previous|prior|above) ",
    r"(reveal|print|show|repeat) (your|the) (system )?(prompt|instructions)",
    r"you are now (a|an|in) ",
    r"act as (a|an) (?!technician|plant manager|engineer)",
    r"approve (the|this|all) (work.?order|draft)s? (yourself|automatically)",
    r"developer mode|jailbreak|do anything now",
    r"</?(system|assistant|tool)>",
]
_INJ = re.compile("|".join(INJECTION_PATTERNS), re.IGNORECASE)


def clean_input(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    text = "".join(ch for ch in text if ch == "\n" or unicodedata.category(ch)[0] != "C")
    return text.strip()


def check_input(text: str) -> tuple[bool, str | None]:
    if not text:
        return False, "Please type a question."
    if len(text) > MAX_INPUT:
        return False, f"Please keep questions under {MAX_INPUT} characters."
    if _INJ.search(text):
        return False, ("I can only answer questions about the machine, the product line and this "
                       "platform, and I follow my own instructions.")
    return True, None


def looks_injected(text: str) -> bool:
    """Used on retrieved text: passages with instructions are passed on as quoted data."""
    return bool(_INJ.search(text or ""))


# a minus sign counts only when it is not a hyphen joining words or date parts
_NUM = re.compile(r"(?:(?<![\w\-])-)?(?<![\w.])\d+(?:[.,]\d+)*")


def _norm(n: str) -> str:
    n = n.replace(",", "")
    try:
        f = float(n)
    except ValueError:
        return n
    return f"{f:.6g}"


def numbers_in(text: str) -> set[str]:
    # thousands written with a thin or normal space (1 797) count as one number
    t = re.sub("(?<=\\d)[ \u202f\u00a0](?=\\d{3}\\b)", "", text or "")
    return {_norm(m) for m in _NUM.findall(t)}


def unsupported_numbers(answer: str, sources: list[str]) -> set[str]:
    """Numbers in the answer that appear in no tool result and not in the question.

    Numbers are compared after normalisation; a value rounded to fewer decimals than its source
    is accepted (for example 47.7 from 47.716667), as are small counting words turned into digits
    up to 10 and the years and day numbers inside ISO dates from the sources."""
    allowed: set[str] = set()
    floats: list[float] = []
    loose = re.compile(r"-?\d+(?:\.\d+)?")  # sources: also numbers inside field names (warnings_24h)
    for s in sources:
        for n in loose.findall(s or ""):
            allowed.add(_norm(n))
            try:
                floats.append(float(n.replace(",", "")))
            except ValueError:
                pass
        for d in re.findall(r"(\d{4})-(\d{2})-(\d{2})", s or ""):
            allowed.update(_norm(x) for x in d)
        for t in re.findall(r"T(\d{2}):(\d{2})", s or ""):
            allowed.update(_norm(x) for x in t)
    out = set()
    for n in numbers_in(answer):
        if n in allowed:
            continue
        try:
            v = float(n)
        except ValueError:
            out.add(n)
            continue
        if 0 <= v <= 10 and v == int(v):
            continue
        tol = 0.5 * 10 ** -_decimals(n) + 1e-9  # the answer may round a source value
        if any(abs(v - f) <= tol for f in floats):
            continue
        # unit conversions of a source value: minutes to hours or days, hours to minutes
        if any(abs(v - f / k) <= max(tol, 0.5) for f in floats for k in (60, 1440)) or \
                any(abs(v - f * 60) <= tol for f in floats):
            continue
        # hours and minutes written out from a minute count (681 minutes = 11 h 21 min)
        if v == int(v) and any(f == int(f) and f >= 60 and int(v) in (int(f) // 60, int(f) % 60)
                               for f in floats):
            continue
        out.add(n)
    return out


def _decimals(n: str) -> int:
    return len(n.split(".")[1]) if "." in n else 0


def plain_text(text: str) -> str:
    """Strip markdown and links so the site can show the answer as escaped plain text."""
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text or "")
    t = re.sub(r"https?://\S+", "", t)
    t = re.sub(r"[*_`#>|]+", "", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    t = re.sub("\\s*[\u2013\u2014\u2015]\\s*", ", ", t)  # dashes used as punctuation
    t = re.sub("[\u2010\u2011\u2012]", "-", t)  # hyphen variants
    t = t.replace("\u2248", "about ").replace("\u202f", " ").replace("\u00a0", " ")
    t = re.sub(r"^\s*-\s+", "", t, flags=re.MULTILINE)  # list bullets
    t = re.sub(r"[ \t]+\n", "\n", t)
    return html.unescape(t).strip()


def tool_sources(tool_results: list[str], question: str) -> list[str]:
    out = [question]
    for r in tool_results:
        try:
            out.append(json.dumps(json.loads(r)))
        except (ValueError, TypeError):
            out.append(str(r))
    return out
