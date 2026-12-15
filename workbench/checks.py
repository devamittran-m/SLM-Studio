"""Pure logic: importing, data checks, scoring, comparing and choosing models."""
import csv
import hashlib
import io
import json
import math
import re
from collections import defaultdict

from .db import normalize

# ---------- import ----------


def parse(text: str) -> list[dict]:
    """Read JSONL, a JSON list, or CSV. Each record needs an input and an output."""
    text = text.lstrip("﻿").strip()
    if not text:
        raise ValueError("The file is empty.")
    if text[0] in "{[":
        try:
            records = json.loads(text) if text[0] == "[" else [json.loads(x) for x in text.splitlines() if x.strip()]
        except json.JSONDecodeError as e:
            raise ValueError(f"This is not valid JSON: {e.msg} at line {e.lineno}.") from e
    else:
        records = list(csv.DictReader(io.StringIO(text)))
        if not records:
            raise ValueError("The first row must name the columns: input,output")
    out = []
    for n, rec in enumerate(records, 1):
        if not isinstance(rec, dict) or "input" not in rec or "output" not in rec:
            raise ValueError(f"Record {n} needs both an input and an output.")
        pair = {}
        for key in ("input", "output"):
            value = rec[key]
            if value is None:
                value = ""
            pair[key] = (value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)).strip()
            if not pair[key]:
                raise ValueError(f"Record {n} has an empty {key}.")
        out.append(pair)
    return out


def split(records, existing, test_share=0.2):
    """Choose test questions. Repeats of one input always land on the same side."""
    side = {normalize(e["input"]): e["split"] for e in existing}
    fresh = sorted({normalize(r["input"]) for r in records} - side.keys(),
                   key=lambda s: hashlib.sha256(s.encode()).digest())
    cut = round(len(fresh) * test_share)
    side.update({key: "test" if i < cut else "train" for i, key in enumerate(fresh)})
    return [{**r, "split": side[normalize(r["input"])]} for r in records]


# ---------- data check ----------

PRIVATE = {
    "email address": re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
    "phone number": re.compile(r"(?<!\d)(?:\+?\d{1,3}[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?!\d)"),
    "US Social Security number": re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)"),
    "card number": re.compile(r"(?<!\d)(?:\d[ -]?){13,16}(?!\d)"),
}


def _is_card(text):
    digits = [int(c) for c in text if c.isdigit()]
    total = sum(digits[-1::-2]) + sum(sum(divmod(2 * d, 10)) for d in digits[-2::-2])
    return total % 10 == 0


def leaks(examples) -> list[int]:
    tests = {normalize(e["input"]) for e in examples if e["split"] == "test"}
    return [e["id"] for e in examples if e["split"] == "train" and normalize(e["input"]) in tests]


def near_copy(text, others, limit=0.8) -> bool:
    """True if the text shares at least 80% of its words with any of the others."""
    words = set(re.findall(r"\w+", text.lower()))
    for other in others:
        theirs = set(re.findall(r"\w+", other.lower()))
        if normalize(text) == normalize(other) or (words and len(words & theirs) / len(words | theirs) >= limit):
            return True
    return False


def data_check(examples) -> list[dict]:
    issues = []

    def add(level, title, advice, ids):
        if ids:
            issues.append({"level": level, "title": title, "advice": advice, "ids": ids})

    by_input = defaultdict(list)
    for e in examples:
        by_input[normalize(e["input"])].append(e)
    add("stop", "Test questions are also in the training data",
        "Scores would look better than they are. Delete the training copies.", leaks(examples))
    clash, repeat = [], []
    for group in by_input.values():
        if len({normalize(e["output"]) for e in group}) > 1:
            clash += [e["id"] for e in group]
        else:
            repeat += [e["id"] for e in group[1:]]
    add("fix", "Same message, different answers",
        "The model cannot learn both. Keep the right one.", clash)
    add("note", "Repeated examples", "Repeats teach nothing new and can skew the model.", repeat)
    for label, pattern in PRIVATE.items():
        hits = [e["id"] for e in examples
                if any(label != "card number" or _is_card(m.group())
                       for m in pattern.finditer(e["input"] + "\n" + e["output"]))]
        add("fix", f"Possible {label}", "A trained model can repeat private details. Replace them with stand-ins.", hits)
    tests = sum(e["split"] == "test" for e in examples)
    if examples and tests < 30:
        issues.append({"level": "note", "title": f"Only {tests} test questions",
                       "advice": "Scores swing widely on small tests. Aim for at least 100 before relying on one.", "ids": []})
    return issues


# ---------- scoring ----------

SCORING = {"exact": "Same answer", "contains": "Contains the answer", "json": "Same fields"}


def _json(text):
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    return json.loads(text)


def score(rule, expected, actual) -> bool:
    if rule == "exact":
        return normalize(expected) == normalize(actual)
    if rule == "contains":
        return normalize(expected) in normalize(actual)
    if rule == "json":
        try:
            return _json(expected) == _json(actual)
        except (ValueError, TypeError):
            return False
    raise ValueError(f"Unknown scoring rule: {rule}")


def likely_range(passed, total) -> tuple[float, float]:
    """95% Wilson interval: where the true pass rate plausibly sits."""
    if not total:
        return 0.0, 1.0
    z, p = 1.96, passed / total
    mid = (p + z * z / (2 * total)) / (1 + z * z / total)
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return max(0.0, mid - half), min(1.0, mid + half)


# ---------- compare, gate, size ----------


def compare(before, after) -> dict:
    """Line up two sets of results on the questions they share."""
    old = {(r["example_id"], r["input"], r["expected"]): r for r in before}
    items = []
    for r in after:
        b = old.get((r["example_id"], r["input"], r["expected"]))
        if b:
            change = ("improved" if r["passed"] and not b["passed"] else "broke" if b["passed"] and not r["passed"]
                      else "still right" if r["passed"] else "still wrong")
            items.append({"example_id": r["example_id"], "input": r["input"], "expected": r["expected"],
                          "before": b["actual"], "after": r["actual"], "change": change})
    counts = {c: sum(i["change"] == c for i in items) for c in ("improved", "broke", "still right", "still wrong")}
    return {"items": items, "counts": counts, "shared": len(items),
            "left_out": len(before) + len(after) - 2 * len(items)}


def gate(run, pass_mark, max_breaks, comparison=None) -> list[str]:
    """Reasons a tested model may not be approved. An empty list means it may."""
    reasons = []
    if run["status"] != "done" or not run["total"]:
        return ["This test did not finish."]
    if run["passed"] / run["total"] < pass_mark:
        reasons.append(f"It passed {run['passed']} of {run['total']}. The pass mark is {pass_mark:.0%}.")
    if comparison and comparison["counts"]["broke"] > max_breaks:
        reasons.append(f"It broke {comparison['counts']['broke']} answers that were right before. The limit is {max_breaks}.")
    return reasons


def smallest(candidates, pass_mark):
    """Smallest sized model whose finished test meets the pass mark."""
    good = [c for c in candidates if c["size_mb"] and c["total"] and c["passed"] / c["total"] >= pass_mark]
    return min(good, key=lambda c: (c["size_mb"], -c["passed"]), default=None)
