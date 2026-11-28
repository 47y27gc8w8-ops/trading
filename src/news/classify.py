"""Turn an 8-K (item numbers + text) or a news headline into event types.

Deliberately simple, transparent keyword rules: every event carries the rule that fired, so a wrong
classification can be traced and fixed. The event study (scripts/news/event_study.py) measures which
types actually move prices; only those are traded.
"""
from __future__ import annotations

import re

CEO = r"(chief executive officer|\bceo\b)"
LEAVE = r"(resign|resignation|step(ped|ping|s)? down|depart|terminat|separat|retire|retirement|will not stand|leave the company|removed)"
ABRUPT = r"(effective immediately|with immediate effect|terminated .{0,60}(for cause|without cause)|interim (chief executive officer|ceo)|acting (chief executive officer|ceo))"
RETURN = r"(reinstat|return(ed|s|ing)? (to the company )?as (president and )?(chief executive officer|ceo)|re-?join(ed|s)? .{0,40}(chief executive officer|ceo)|re-?appoint)"
APPOINT = r"(appoint|named|elect(ed)?|promot|succeed|will serve as|to become)"
CFO = r"(chief financial officer|\bcfo\b)"

MERGER = r"(agreement and plan of merger|merger agreement|plan of merger|tender offer)"
# The FILER is being bought: Merger Sub merges into "the Company", which survives as Parent's subsidiary.
# (Wording that also appears in the buyer's filing, e.g. "each share ... converted into the right to receive",
# is deliberately not used: it made acquirers look like targets.)
TARGET = (r"(merger sub\W{0,3} will merge with and into the company|merge with and into the company, with the company surviving|"
          r"company will (become|survive as|continue as) a wholly[- ]owned subsidiary of parent|"
          r"company (will be|is being|has agreed to be) acquired by)")
ACQUIRER = r"(company (will|agreed to) acquire|wholly[- ]owned subsidiary of the company .{0,80}merge with and into|merger sub, .{0,40}wholly[- ]owned subsidiary of the company)"


def _has(p: str, t: str) -> bool:
    return re.search(p, t, re.I | re.S) is not None


def _sentences_with(p: str, t: str, maxn: int = 40) -> str:
    out = [s for s in re.split(r"(?<=[.;])\s+", t) if re.search(p, s, re.I)]
    return " ".join(out[:maxn])


def item_section(text: str, item: str) -> str:
    """Text of 'Item x.xx' up to the next 'Item y.yy' (falls back to the whole text)."""
    m = re.search(rf"item\s*{re.escape(item)}\.?", text, re.I)
    if not m:
        return text
    rest = text[m.end():]
    n = re.search(r"item\s*\d\.\d\d", rest, re.I)
    return rest[: n.start()] if n else rest


def classify_8k(items: list[str], text: str, press: str = "") -> list[dict]:
    """Return a list of {type, rule, abrupt?} for one 8-K. An 8-K can carry several events."""
    ev: list[dict] = []
    items = [i.strip() for i in items if i.strip()]
    full = f"{text} {press}"

    if "5.02" in items:
        sec = item_section(text, "5.02") + " " + press
        ceo_s = _sentences_with(CEO, sec)
        if ceo_s:
            if _has(RETURN, ceo_s):
                ev.append({"type": "ceo_return", "rule": "5.02+return"})
            elif _has(LEAVE, ceo_s):
                ev.append({"type": "ceo_departure", "rule": "5.02+leave", "abrupt": _has(ABRUPT, sec)})
            elif _has(APPOINT, ceo_s):
                ev.append({"type": "ceo_appointment", "rule": "5.02+appoint"})
        cfo_s = _sentences_with(CFO, sec)
        if cfo_s and _has(LEAVE, cfo_s) and not any(e["type"] == "ceo_departure" for e in ev):
            ev.append({"type": "cfo_departure", "rule": "5.02+cfo-leave", "abrupt": _has(ABRUPT, sec)})

    if "1.01" in items or "8.01" in items:
        sec = (item_section(text, "1.01") if "1.01" in items else item_section(text, "8.01")) + " " + press
        if _has(MERGER, sec):
            if _has(TARGET, sec):
                ev.append({"type": "merger_target", "rule": "merger+target"})
            elif _has(ACQUIRER, sec):
                ev.append({"type": "merger_acquirer", "rule": "merger+acquirer"})

    simple = {"1.03": "bankruptcy", "1.05": "cyber_incident", "2.04": "debt_acceleration",
              "2.05": "restructuring", "2.06": "impairment", "3.01": "delisting_notice",
              "4.01": "auditor_change", "4.02": "restatement", "5.01": "change_in_control",
              "2.02": "earnings"}
    for it, typ in simple.items():
        if it in items:
            ev.append({"type": typ, "rule": f"item {it}"})
    return ev


# ---- headlines (Alpaca / press wires): weaker, used for alerts and as a second confirmation ----
HEADLINE_RULES = [
    ("ceo_return", rf"{CEO}.{{0,60}}{RETURN}|{RETURN}.{{0,60}}{CEO}|reinstate[sd]? .{{0,40}}(ceo|chief executive)"),
    ("ceo_departure", rf"{CEO}.{{0,60}}{LEAVE}|{LEAVE}.{{0,60}}(as )?{CEO}|ousts? .{{0,30}}{CEO}"),
    ("merger_target", r"(to be acquired by|agrees to be acquired|to acquire .{0,40} for \$[\d.]+ ?(billion|bn|per share)|takeover bid|buyout offer|go(es|ing)? private)"),
    ("bankruptcy", r"(chapter 11|files? for bankruptcy|bankruptcy protection)"),
    ("restatement", r"(restate|non-reliance|accounting irregularit)"),
    ("investigation", r"(sec (probe|investigation|charges)|doj (probe|investigation)|fbi (probe|raid|investigation)|subpoena)"),
    ("fda_approval", r"fda (approv|grants? approval|clear)"),
    ("fda_rejection", r"(complete response letter|fda (reject|declin)|crl\b)"),
    ("guidance_cut", r"(cuts?|lowers?|slashes?|withdraws?) .{0,30}(guidance|outlook|forecast)"),
    ("guidance_raise", r"(raises?|lifts?|boosts?) .{0,30}(guidance|outlook|forecast)"),
]


def classify_headline(headline: str, summary: str = "") -> list[dict]:
    t = f"{headline} {summary}"
    out = []
    for typ, pat in HEADLINE_RULES:
        if re.search(pat, headline, re.I):
            out.append({"type": typ, "rule": "headline"})
    rumor = bool(re.search(r"\b(reportedly|report:|sources say|considering|weighs|in talks|rumou?r)", t, re.I))
    for e in out:
        e["rumor"] = rumor
    return out
