"""Build the browser demo into docs/, which GitHub Pages serves.

Run from the project folder: python demo/build.py
"""
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from workbench import checks, sample  # noqa: E402

NOTE = ('<p class="demo">Demo with made-up messages. It runs in your browser and resets when you reload. '
        'Training a real model needs the desktop app.</p>')


def build(out):
    static = ROOT / "workbench" / "static"
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(static, out)
    shutil.copy(ROOT / "demo" / "demo-api.js", out)
    page = (static / "index.html").read_text(encoding="utf-8").replace("/static/", "")
    page = page.replace("<title>SLM Workbench</title>", "<title>SLM Workbench demo</title>")
    page = page.replace("<body>", "<body>\n" + NOTE).replace('<script src="app.js">', '<script src="demo-api.js"></script>\n<script src="app.js">')
    (out / "index.html").write_text(page, encoding="utf-8")
    with open(out / "style.css", "a", encoding="utf-8") as css:
        css.write(".demo{background:#ffe9a8;padding:8px 24px;text-align:center}\n")
    data = {"name": sample.NAME, "instruction": sample.INSTRUCTION, "examples": checks.split(sample.records(), [])}
    (out / "sample.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    (out / ".nojekyll").touch()


if __name__ == "__main__":
    build(ROOT / "docs")
    print("Built docs/")
