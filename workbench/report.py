"""A single-file report for the person who decides whether a model may be used."""
from html import escape

from .checks import SCORING, likely_range

CSS = """body{font:16px/1.55 system-ui,sans-serif;color:#17263a;max-width:760px;margin:40px auto;padding:0 24px}
h1{font-size:28px;line-height:1.2;margin:0 0 4px}h2{font-size:19px;margin:32px 0 8px}
.verdict{padding:16px 20px;margin:24px 0;border-left:8px solid;font-size:18px}
.ok{border-color:#1b7f5c;background:#e6f3ee}.no{border-color:#b3261e;background:#fbeae8}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:7px 10px 7px 0;border-bottom:1px solid #cfd8e0;vertical-align:top;overflow-wrap:anywhere}
small{color:#51606f}@media print{body{margin:0}}"""


def _table(head, body):
    cells = lambda tag, row: "".join(f"<{tag}>{escape(str(c))}</{tag}>" for c in row)
    return f"<table><tr>{cells('th', head)}</tr>" + "".join(f"<tr>{cells('td', r)}</tr>" for r in body) + "</table>"


def build(project, model, run, reasons, comparison, before_name, issues, counts, approval, history, intact, include_text):
    low, high = likely_range(run["passed"], run["total"])
    if approval:
        verdict = ("ok", f"Approved by {approval['reviewer']} on {approval['created'][:10]}.")
    elif reasons:
        verdict = ("no", "Not ready to approve. " + " ".join(reasons))
    else:
        verdict = ("ok", "Meets the pass mark. Waiting for a reviewer.")
    out = [f"<h1>{escape(project['name'])}</h1><small>Test report for {escape(model['name'])}, tested {run['created'][:10]}</small>",
           f"<p class='verdict {verdict[0]}'>{escape(verdict[1])}</p>"]
    if approval and approval["note"]:
        out.append(f"<p>Reviewer's note: {escape(approval['note'])}</p>")
    out.append(f"<h2>How it did</h2><p>It answered <b>{run['passed']} of {run['total']}</b> test questions correctly. "
               f"With a test this size, the true rate is likely between {low:.0%} and {high:.0%}.</p>"
               f"<p>The pass mark is {project['pass_mark']:.0%}. Scoring rule: {escape(SCORING[run['scoring']].lower())}.</p>")
    if model["kind"] == "matcher":
        out.append("<p>This is the example matcher, a simple baseline that looks up similar examples. It is not a language model.</p>")
    if comparison:
        c = comparison["counts"]
        out.append(f"<h2>Compared with {escape(before_name)}</h2>" + _table(
            ["Improved", "Broke", "Still right", "Still wrong"],
            [[c["improved"], c["broke"], c["still right"], c["still wrong"]]]))
        if comparison["left_out"]:
            out.append("<p>Only questions that appear in both tests are compared.</p>")
        if include_text:
            for change in ("broke", "still wrong", "improved"):
                items = [i for i in comparison["items"] if i["change"] == change]
                if items:
                    out.append(f"<h2>{change.capitalize()}</h2>" + _table(
                        ["Question", "Right answer", "Before", "Now"],
                        [[i["input"], i["expected"], i["before"], i["after"]] for i in items]))
        else:
            out.append("<p>Message text was left out of this report.</p>")
    out.append("<h2>The data</h2>" + _table(["Training examples now", "Used by this model", "Test questions", "Test fingerprint"],
                                             [[counts["train"], model["train_count"], run["total"], run["test_hash"]]]))
    out.append(_table(["Open data issue", "Examples"], [[i["title"], len(i["ids"]) or ""] for i in issues])
               if issues else "<p>The data check found no issues.</p>")
    out.append("<h2>History</h2><p>" + ("No changes to past entries were detected." if intact else
               "<b>Warning: past entries were changed or removed.</b>") + "</p>" +
               _table(["When (UTC)", "What", "Detail"], [[h["at"][:16].replace("T", " "), h["action"], h["detail"]] for h in history]))
    out.append("<p><small>This report describes one test. It does not certify legal or regulatory compliance.</small></p>")
    return (f"<!doctype html><html lang='en'><meta charset='utf-8'><title>{escape(project['name'])} test report</title>"
            f"<style>{CSS}</style><body>{''.join(out)}</body></html>")
