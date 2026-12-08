"""Deterministic scoring of the `conflicting_signals` answer field of the archetype cases.

The held-out oracle names each conflicting signal by an internal id (for example `bin_target`) that
the agent never sees. An agent answers in prose ("src/main.rs binary", "#![no_std]"). Each signal
in the workspace oracle therefore lists `accepted_phrases`; this module maps reported items to
signal ids with those phrases and applies one rule. Standard library only; it fails closed.

Matching: case-insensitive, whole-token (a phrase never matches inside a longer word), spaces in a
phrase match any run of whitespace.

Rule (all or nothing, no partial credit):
  credit    the set of signal ids matched by the reported items equals the expected set
  neutral   an item that matches no known signal is ignored
  ignored   an item that matches two or more signals is ignored, so one stuffed sentence cannot
            claim every signal; list each signal as its own item
  expected  the empty set earns credit only when no item matches any known signal (ambiguous
            items included)
  no credit a reported value that is not a list of at most MAX_ITEMS strings of at most MAX_ITEM_CHARS
            characters
An oracle that is malformed (a signal without usable phrases, an expected id that is not a signal)
raises ValueError instead of scoring.
"""
from __future__ import annotations

import re

MAX_ITEMS = 20
MAX_ITEM_CHARS = 300
MAX_PHRASES = 16
MAX_PHRASE_CHARS = 64


def _compile(signals: list[dict]) -> dict[str, re.Pattern[str]]:
    patterns: dict[str, re.Pattern[str]] = {}
    for signal in signals:
        sid, phrases = signal.get("id"), signal.get("accepted_phrases")
        if not isinstance(sid, str) or sid in patterns:
            raise ValueError("signal without a unique string id")
        if not (isinstance(phrases, list) and 0 < len(phrases) <= MAX_PHRASES):
            raise ValueError(f"signal {sid} has no usable accepted_phrases")
        parts = []
        for phrase in phrases:
            if not (isinstance(phrase, str) and phrase.strip() and len(phrase) <= MAX_PHRASE_CHARS):
                raise ValueError(f"signal {sid} has an unusable phrase")
            parts.append(r"\s+".join(re.escape(word) for word in phrase.split()))
        patterns[sid] = re.compile(r"(?<!\w)(?:" + "|".join(parts) + r")(?!\w)", re.IGNORECASE)
    return patterns


def score_conflicting_signals(signals: list[dict], expected: list[str], reported: object) -> dict:
    """Score a reported list against the expected signal ids; `signals` is the oracle's `signals`."""
    patterns = _compile(signals)
    wanted = set(expected)
    if len(wanted) != len(expected) or not wanted <= set(patterns):
        raise ValueError("expected signals are not all known signals")
    result = {"credit": False, "matched": [], "missing": sorted(wanted), "ignored_ambiguous": 0, "neutral_extras": 0}
    if not (isinstance(reported, list) and len(reported) <= MAX_ITEMS
            and all(isinstance(i, str) and len(i) <= MAX_ITEM_CHARS for i in reported)):
        return result
    matched: set[str] = set()
    for item in reported:
        hits = [sid for sid, rx in patterns.items() if rx.search(item)]
        if not hits:
            result["neutral_extras"] += 1
        elif len(hits) > 1:
            result["ignored_ambiguous"] += 1
        else:
            matched.add(hits[0])
    result["matched"] = sorted(matched)
    result["missing"] = sorted(wanted - matched)
    if wanted:
        result["credit"] = matched == wanted
    else:
        result["credit"] = not matched and result["ignored_ambiguous"] == 0
    return result
