import json
import time

import pytest
from fastapi.testclient import TestClient

from workbench import checks, db, engines, sample
from workbench.server import create_app

KEY = "k" * 40


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKBENCH_DATA", str(tmp_path / "data"))
    c = TestClient(create_app(KEY, 9000), base_url="http://127.0.0.1:9000", headers={"X-Workbench": "1"})
    c.get(f"/?key={KEY}")
    return c


def ok(r):
    assert r.status_code == 200, r.text
    return r.json()


def finish(api, pid, seconds=120):
    end = time.time() + seconds
    while time.time() < end:
        d = ok(api.get(f"/api/projects/{pid}"))
        if not d["busy"]:
            return d
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def run(api, pid, mid):
    rid = ok(api.post("/api/runs", json={"model_id": mid}))["id"]
    return next(r for r in finish(api, pid)["runs"] if r["id"] == rid)


def matcher(api, pid):
    return ok(api.post(f"/api/projects/{pid}/models/matcher"))["id"]


# ---------- logic ----------

def test_parse_formats_and_errors():
    assert checks.parse("input,output\n\"a, b\",x") == [{"input": "a, b", "output": "x"}]
    assert checks.parse('{"input":"a","output":{"n":1}}') == [{"input": "a", "output": '{"n": 1}'}]
    for bad in ("", "a,b\n1,2", '{"input":"a"}', "input,output\na,", "{oops"):
        with pytest.raises(ValueError):
            checks.parse(bad)


def test_split_never_leaks_repeats():
    records = [{"input": f"Q{i % 20}", "output": "x"} for i in range(60)]
    out = checks.split(records, [])
    assert len({r["input"] for r in out if r["split"] == "test"}) == 4
    tagged = [{**r, "id": i} for i, r in enumerate(out)]
    assert checks.leaks(tagged) == []
    again = checks.split(records, tagged)
    assert [r["split"] for r in again] == [r["split"] for r in out]


def test_data_check_finds_each_problem():
    def e(i, text, out="a", split="train"):
        return {"id": i, "input": text, "output": out, "split": split}
    found = {i["title"]: i["ids"] for i in checks.data_check([
        e(1, "Hello"), e(2, "hello ", split="test"), e(3, "pay", "a"), e(4, "Pay", "b"), e(5, "mail jo@example.com"),
        e(6, "card 4111 1111 1111 1111"), e(7, "order 1234 5678 9012 3456"), e(8, "call 555-123-4567"), e(9, "ssn 123-45-6789")])}
    assert found["Test questions are also in the training data"] == [1]
    assert found["Same message, different answers"] == [3, 4]
    assert found["Possible email address"] == [5]
    assert found["Possible card number"] == [6]
    assert found["Possible phone number"] == [8]
    assert found["Possible US Social Security number"] == [9]


def test_scoring():
    assert checks.score("exact", "New client", " new  CLIENT")
    assert not checks.score("exact", "billing", "billing.")
    assert checks.score("contains", "billing", "This is billing.")
    assert checks.score("json", '{"a":1,"b":2}', '```json\n{"b":2,"a":1}\n```')
    assert not checks.score("json", '{"a":1}', "nope")


def test_compare_gate_and_smallest():
    def r(i, good):
        return {"example_id": i, "input": str(i), "expected": "x", "actual": "x" if good else "y", "passed": good}
    c = checks.compare([r(1, 1), r(2, 0), r(3, 1), r(4, 0), r(9, 1)], [r(1, 0), r(2, 1), r(3, 1), r(4, 0)])
    assert c["counts"] == {"improved": 1, "broke": 1, "still right": 1, "still wrong": 1} and c["left_out"] == 1
    done = {"status": "done", "passed": 9, "total": 10}
    assert checks.gate(done, 0.9, 1, c) == []
    assert len(checks.gate(done, 0.95, 0, c)) == 2
    models = [{"size_mb": 900, "passed": 10, "total": 10}, {"size_mb": 300, "passed": 9, "total": 10},
              {"size_mb": 100, "passed": 5, "total": 10}, {"size_mb": None, "passed": 10, "total": 10}]
    assert checks.smallest(models, 0.9)["size_mb"] == 300


def test_likely_range_matches_known_value():
    low, high = checks.likely_range(9, 10)
    assert round(low, 3) == 0.596 and round(high, 3) == 0.982


def test_cloud_models_are_hidden(monkeypatch):
    monkeypatch.setattr(engines, "_ollama", lambda *a, **k: {"models": [
        {"name": "small:1b", "size": 1e9}, {"name": "big:cloud", "size": 1}, {"name": "x", "remote_host": "https://example.com"}]})
    assert [m["name"] for m in engines.ollama_models()] == ["small:1b"]


def test_ollama_request_and_reply():
    """Checks the request against a stand-in server, not a real Ollama."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    got = {}

    class Fake(BaseHTTPRequestHandler):
        def do_POST(self):
            got.update(json.loads(self.rfile.read(int(self.headers["Content-Length"]))), path=self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"message":{"content":"<think>hm</think> billing"}}')

        def log_message(self, *a):
            pass
    server = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with pytest.MonkeyPatch.context() as m:
        m.setattr(engines, "OLLAMA", f"http://127.0.0.1:{server.server_port}")
        assert engines.ollama_answer("small:1b", "Sort it", "my bill", [{"input": "a", "output": "b"}]) == "billing"
    server.shutdown()
    assert got["path"] == "/api/chat" and got["stream"] is False
    assert [x["role"] for x in got["messages"]] == ["system", "user", "assistant", "user"]


# ---------- security ----------

def test_server_refuses_outsiders(api):
    stranger = TestClient(api.app, base_url="http://127.0.0.1:9000")
    assert stranger.get("/api/projects").status_code == 403
    assert stranger.get("/?key=wrong").status_code == 403
    assert api.get("/api/projects", headers={"Host": "evil.example"}).status_code == 403
    assert api.post("/api/sample", headers={"X-Workbench": ""}).status_code == 403


# ---------- the whole loop ----------

def test_correct_retest_compare_approve(api):
    pid = ok(api.post("/api/sample"))["id"]
    d = ok(api.get(f"/api/projects/{pid}"))
    assert len(d["examples"]) == len(sample.records()) == 70
    first = run(api, pid, matcher(api, pid))
    assert 0 < first["passed"] < first["total"] == 14
    assert first["reasons"] and api.post(f"/api/runs/{first['id']}/approve", json={"reviewer": "Sam"}).status_code == 400

    wrong = [r for r in ok(api.get(f"/api/runs/{first['id']}"))["results"] if not r["passed"]]
    copied = api.post(f"/api/projects/{pid}/examples", json={"input": wrong[0]["input"].upper(), "output": "x"})
    assert copied.status_code == 400 and "test question" in copied.json()["detail"]
    assert api.post(f"/api/projects/{pid}/examples", json={"input": wrong[0]["input"] + " please", "output": "x"}).status_code == 400
    ok(api.patch(f"/api/projects/{pid}", json={"pass_mark": 0.7, "max_breaks": 0}))
    for r in wrong:
        reworded = " ".join(r["input"].split()[2:]) + " thanks so much again"
        ok(api.post(f"/api/projects/{pid}/examples", json={"input": reworded, "output": r["expected"], "source": "correction"}))

    second = run(api, pid, matcher(api, pid))
    c = ok(api.get("/api/compare", params={"before": first["id"], "after": second["id"]}))
    assert c["counts"]["improved"] >= 3 and c["counts"]["broke"] == 0
    assert second["reasons"] == []
    ok(api.post(f"/api/runs/{second['id']}/approve", json={"reviewer": "<b>Sam</b>"}))
    page = ok(api.post(f"/api/runs/{second['id']}/report", json={"before_id": first["id"]}))["html"]
    assert "<b>Sam" not in page and "&lt;b&gt;Sam" in page and wrong[0]["input"] not in page
    with_text = ok(api.post(f"/api/runs/{second['id']}/report", json={"before_id": first["id"], "include_text": True}))["html"]
    assert "Message text was left out" not in with_text

    # A worse model now counts as breaking the approved one, even with a low pass mark.
    ok(api.patch(f"/api/projects/{pid}", json={"pass_mark": 0.1, "max_breaks": 0}))
    d = ok(api.get(f"/api/projects/{pid}"))
    assert any("broke" in x for x in next(r for r in d["runs"] if r["id"] == first["id"])["reasons"])
    assert api.delete(f"/api/models/{second['model_id']}").status_code == 400

    # Changing the test makes the old result stale.
    test_q = next(e for e in d["examples"] if e["split"] == "test")
    ok(api.delete(f"/api/examples/{test_q['id']}"))
    d = ok(api.get(f"/api/projects/{pid}"))
    assert any("changed" in x for x in d["runs"][0]["reasons"])


def test_model_cannot_be_tested_on_what_it_learned(api):
    pid = ok(api.post("/api/projects", json={"name": "n", "instruction": "i"}))["id"]
    rows = "\n".join(json.dumps({"input": f"message {i}", "output": "a"}) for i in range(10))
    ok(api.post(f"/api/projects/{pid}/import", json={"text": rows}))
    mid = matcher(api, pid)
    with db.connect() as con:  # a former training message comes back as a test question
        con.execute("UPDATE examples SET split='test' WHERE split='train'")
    assert "trained on" in api.post("/api/runs", json={"model_id": mid}).json()["detail"]


def test_history_shows_tampering(api):
    pid = ok(api.post("/api/sample"))["id"]
    assert ok(api.get(f"/api/projects/{pid}"))["intact"]
    with db.connect() as con:
        con.execute("UPDATE history SET detail='changed' WHERE id=(SELECT MIN(id) FROM history)")
    assert not ok(api.get(f"/api/projects/{pid}"))["intact"]


def test_failed_job_is_reported_and_frees_the_app(api, monkeypatch):
    pid = ok(api.post("/api/sample"))["id"]
    mid = matcher(api, pid)

    def boom(*a):
        raise engines.EngineError("It broke.")
    monkeypatch.setattr(engines, "answers", boom)
    r = run(api, pid, mid)
    assert r["status"] == "failed" and r["error"] == "It broke."
    ok(api.delete(f"/api/projects/{pid}"))


def test_published_demo_is_up_to_date(tmp_path):
    """If this fails, run: python demo/build.py"""
    import runpy
    from pathlib import Path
    root = Path(__file__).parent.parent
    runpy.run_path(str(root / "demo" / "build.py"))["build"](tmp_path / "docs")
    for f in (tmp_path / "docs").rglob("*"):
        if f.is_file():
            assert (root / "docs" / f.relative_to(tmp_path / "docs")).read_bytes() == f.read_bytes(), f.name
