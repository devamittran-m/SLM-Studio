"""Local API. Listens on this computer only and needs the key made at launch."""
import json
import re
import secrets
import shutil
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import checks, db, engines, report, sample

STATIC = Path(__file__).parent / "static"
busy = threading.Lock()  # one training or test job at a time


class NewProject(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    instruction: str = Field(min_length=1, max_length=8000)
    scoring: str = Field("exact", pattern="^(exact|contains|json)$")


class Settings(BaseModel):
    pass_mark: float = Field(ge=0.01, le=1)
    max_breaks: int = Field(ge=0, le=100000)


class Import(BaseModel):
    text: str = Field(max_length=50_000_000)


class Example(BaseModel):
    input: str = Field(min_length=1, max_length=100_000)
    output: str = Field(min_length=1, max_length=100_000)
    source: str = Field("typed in", pattern="^(typed in|correction)$")


class OllamaModel(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    shots: int = Field(0, ge=0, le=20)


class Folder(BaseModel):
    folder: str = Field(min_length=1, max_length=2000)


class Train(Folder):
    name: str = Field(min_length=1, max_length=120)
    epochs: int = Field(3, ge=1, le=50)
    rate: float = Field(2e-4, gt=0, le=0.1)
    rank: int = Field(16, ge=1, le=128)
    batch: int = Field(4, ge=1, le=64)


class RunReq(BaseModel):
    model_id: int


class Try(RunReq):
    text: str = Field(min_length=1, max_length=100_000)


class Approve(BaseModel):
    reviewer: str = Field(min_length=1, max_length=120)
    note: str = Field("", max_length=4000)


class Report(BaseModel):
    before_id: int | None = None
    include_text: bool = False


def need(value, what):
    if value is None:
        raise HTTPException(404, f"That {what} no longer exists.")
    return value


def stop(message):
    raise HTTPException(400, message)


def project_of(con, pid):
    return need(db.one(con, "SELECT * FROM projects WHERE id=?", pid), "project")


def examples_of(con, pid, split=None):
    if split:
        return db.rows(con, "SELECT * FROM examples WHERE project_id=? AND split=? ORDER BY id", pid, split)
    return db.rows(con, "SELECT * FROM examples WHERE project_id=? ORDER BY id DESC", pid)


def model_of(con, mid):
    m = need(db.one(con, "SELECT * FROM models WHERE id=?", mid), "model")
    m["config"] = json.loads(m["config"])
    return m


def run_of(con, rid):
    return need(db.one(con, "SELECT * FROM runs WHERE id=?", rid), "test")


def results_of(con, rid):
    return db.rows(con, "SELECT * FROM results WHERE run_id=? ORDER BY id", rid)


def add_model(con, pid, name, kind, config, size_mb, status, count):
    mid = con.execute("INSERT INTO models(project_id,name,kind,config,size_mb,status,train_count,created) VALUES(?,?,?,?,?,?,?,?)",
                      (pid, name, kind, json.dumps(config), size_mb, status, count, db.now())).lastrowid
    db.record(con, pid, "Added model", name)
    return mid


def training_pairs(con, pid):
    everything = examples_of(con, pid)
    if checks.leaks(everything):
        stop("Some test questions are also in the training data. Delete the training copies first.")
    pairs = [{"input": e["input"], "output": e["output"]} for e in reversed(everything) if e["split"] == "train"]
    return pairs or stop("Add training examples first.")


def baseline_of(con, run):
    """The most recently approved test, other than this one."""
    return db.one(con, """SELECT r.* FROM approvals a JOIN runs r ON r.id=a.run_id
        WHERE a.project_id=? AND r.id<>? ORDER BY a.id DESC LIMIT 1""", run["project_id"], run["id"])


def reasons_against(con, run):
    p = project_of(con, run["project_id"])
    base = baseline_of(con, run)
    comparison = checks.compare(results_of(con, base["id"]), results_of(con, run["id"])) if base else None
    reasons = checks.gate(run, p["pass_mark"], p["max_breaks"], comparison)
    if run["test_hash"] != db.test_hash(examples_of(con, p["id"], "test")):
        reasons.append("The test questions changed after this test. Test the model again.")
    return reasons


def in_background(work, on_error):
    """Start a job, or refuse if one is already running."""
    def go():
        try:
            work()
        except Exception as e:
            on_error(str(e) if isinstance(e, engines.EngineError) else f"{type(e).__name__}: {e}")
        finally:
            busy.release()
    threading.Thread(target=go, daemon=True).start()


def claim():
    if not busy.acquire(blocking=False):
        raise HTTPException(409, "Another job is running. Wait for it to finish.")


def create_app(key: str, port: int) -> FastAPI:
    db.init()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # The host check stops other websites reaching this server through DNS tricks.
        if request.headers.get("host") not in hosts:
            return JSONResponse({"detail": "Not allowed."}, 403)
        offered = request.query_params.get("key") if request.url.path == "/" else None
        if offered and secrets.compare_digest(offered.encode(), key.encode()):
            response = RedirectResponse("/", 303)
            response.set_cookie(f"workbench_{port}", key, httponly=True, samesite="strict")
            return response
        if not secrets.compare_digest(request.cookies.get(f"workbench_{port}", "").encode(), key.encode()):
            return JSONResponse({"detail": "Open the app from its own window."}, 403)
        if request.method != "GET" and request.headers.get("x-workbench") != "1":
            return JSONResponse({"detail": "Not allowed."}, 403)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(engines.EngineError)
    async def engine_error(_, e):
        return JSONResponse({"detail": str(e)}, 400)

    # ---------- projects ----------

    @app.get("/api/projects")
    def projects():
        with db.connect() as con:
            return db.rows(con, """SELECT p.*, (SELECT COUNT(*) FROM examples e WHERE e.project_id=p.id) AS examples,
                (SELECT COUNT(*) FROM models m WHERE m.project_id=p.id) AS models FROM projects p ORDER BY id DESC""")

    def new_project(con, name, instruction, scoring):
        pid = con.execute("INSERT INTO projects(name,instruction,scoring,created) VALUES(?,?,?,?)",
                          (name, instruction, scoring, db.now())).lastrowid
        db.record(con, pid, "Created project", name)
        return pid

    def add_records(con, pid, records, source):
        records = checks.split(records, examples_of(con, pid))
        con.executemany("INSERT INTO examples(project_id,input,output,split,source,created) VALUES(?,?,?,?,?,?)",
                        [(pid, r["input"], r["output"], r["split"], source, db.now()) for r in records])
        tests = sum(r["split"] == "test" for r in records)
        db.record(con, pid, "Imported examples", f"{len(records) - tests} for training, {tests} for testing")
        return {"train": len(records) - tests, "test": tests}

    @app.post("/api/projects")
    def create_project(b: NewProject):
        with db.connect() as con:
            return {"id": new_project(con, b.name, b.instruction, b.scoring)}

    @app.post("/api/sample")
    def create_sample():
        with db.connect() as con:
            pid = new_project(con, sample.NAME, sample.INSTRUCTION, "exact")
            add_records(con, pid, sample.records(), "sample")
            return {"id": pid}

    @app.get("/api/projects/{pid}")
    def project(pid: int):
        running = busy.locked()  # read first: a job ending mid-read must still trigger one more refresh
        with db.connect() as con:
            p, ex = project_of(con, pid), examples_of(con, pid)
            current = db.test_hash([e for e in ex if e["split"] == "test"])
            models = db.rows(con, "SELECT id,name,kind,size_mb,status,train_count,log,error,created FROM models WHERE project_id=? ORDER BY id", pid)
            runs = db.rows(con, """SELECT r.*, m.name AS model, m.size_mb FROM runs r JOIN models m ON m.id=r.model_id
                WHERE r.project_id=? ORDER BY r.id DESC""", pid)
            for m in models:
                m["log"] = json.loads(m["log"])
            for r in runs:
                r["low"], r["high"] = checks.likely_range(r["passed"], r["total"])
                r["current"] = r["test_hash"] == current
                r["reasons"] = reasons_against(con, r) if r["status"] == "done" else []
            latest = {}
            for r in runs:
                if r["status"] == "done" and r["current"]:
                    latest.setdefault(r["model_id"], r)
            best = checks.smallest(latest.values(), p["pass_mark"])
            return {"project": p, "examples": ex, "issues": checks.data_check(ex), "models": models, "runs": runs,
                    "smallest": best and best["id"], "approvals": db.rows(con, "SELECT * FROM approvals WHERE project_id=? ORDER BY id DESC", pid),
                    "history": db.rows(con, "SELECT at,action,detail FROM history WHERE project_id=? ORDER BY id DESC", pid),
                    "intact": db.history_intact(con, pid), "busy": running}

    @app.patch("/api/projects/{pid}")
    def settings(pid: int, b: Settings):
        with db.connect() as con:
            project_of(con, pid)
            con.execute("UPDATE projects SET pass_mark=?, max_breaks=? WHERE id=?", (b.pass_mark, b.max_breaks, pid))
            db.record(con, pid, "Changed pass mark", f"{b.pass_mark:.0%}, at most {b.max_breaks} broken")
            return {}

    @app.delete("/api/projects/{pid}")
    def delete_project(pid: int):
        claim()
        try:
            with db.connect() as con:
                project_of(con, pid)
                con.execute("DELETE FROM projects WHERE id=?", (pid,))
            shutil.rmtree(db.data_dir() / "models" / str(pid), ignore_errors=True)
            return {}
        finally:
            busy.release()

    # ---------- examples ----------

    @app.post("/api/projects/{pid}/import")
    def import_examples(pid: int, b: Import):
        try:
            records = checks.parse(b.text)
        except ValueError as e:
            stop(str(e))
        with db.connect() as con:
            project_of(con, pid)
            return add_records(con, pid, records, "import")

    @app.post("/api/projects/{pid}/examples")
    def add_example(pid: int, b: Example):
        with db.connect() as con:
            project_of(con, pid)
            if checks.near_copy(b.input, [e["input"] for e in examples_of(con, pid, "test")]):
                stop("That message is the same as a test question, or nearly. Training on it would spoil the test. Write it in different words.")
            con.execute("INSERT INTO examples(project_id,input,output,split,source,created) VALUES(?,?,?,'train',?,?)",
                        (pid, b.input.strip(), b.output.strip(), b.source, db.now()))
            db.record(con, pid, "Added training example", b.source)
            return {}

    @app.delete("/api/examples/{eid}")
    def delete_example(eid: int):
        with db.connect() as con:
            e = need(db.one(con, "SELECT * FROM examples WHERE id=?", eid), "example")
            con.execute("DELETE FROM examples WHERE id=?", (eid,))
            db.record(con, e["project_id"], "Deleted " + ("test question" if e["split"] == "test" else "training example"), f"#{eid}")
            return {}

    # ---------- models ----------

    @app.get("/api/ollama")
    def ollama():
        return engines.ollama_models()

    @app.post("/api/fit")
    def fit(b: Folder):
        return engines.fit(engines.inspect_base(b.folder), engines.machine())

    @app.post("/api/projects/{pid}/models/matcher")
    def add_matcher(pid: int):
        with db.connect() as con:
            project_of(con, pid)
            pairs = training_pairs(con, pid)
            n = db.one(con, "SELECT COUNT(*) AS n FROM models WHERE project_id=? AND kind='matcher'", pid)["n"] + 1
            return {"id": add_model(con, pid, f"Example matcher {n}", "matcher", {"pairs": pairs}, None, "ready", len(pairs))}

    @app.post("/api/projects/{pid}/models/ollama")
    def add_ollama(pid: int, b: OllamaModel):
        found = {m["name"]: m for m in engines.ollama_models()}
        if b.name not in found:
            stop("Ollama has no model with that name on this computer.")
        with db.connect() as con:
            project_of(con, pid)
            shots = training_pairs(con, pid)[:b.shots] if b.shots else []
            name = b.name + (f" with {len(shots)} examples" if shots else "")
            return {"id": add_model(con, pid, name, "ollama", {"name": b.name, "shots": shots},
                                    found[b.name]["size_mb"], "ready", len(shots))}

    @app.post("/api/projects/{pid}/models/train")
    def train(pid: int, b: Train):
        base = engines.inspect_base(b.folder)
        if engines.fit(base, engines.machine())["verdict"] == "too big":
            stop("This base model needs more memory than this computer has free. Choose a smaller one.")
        claim()
        try:
            with db.connect() as con:
                p = project_of(con, pid)
                pairs = training_pairs(con, pid)
                previews = [e["input"] for e in examples_of(con, pid, "test")[:3]]
                config = {"base": base["path"], "pairs": pairs, "answer_tokens": 256}
                mid = add_model(con, pid, b.name, "trained", config, base["size_mb"], "training", len(pairs))
                folder = db.data_dir() / "models" / str(pid) / str(mid)
                config["adapter"] = str(folder)
                con.execute("UPDATE models SET config=? WHERE id=?", (json.dumps(config), mid))
            folder.mkdir(parents=True)
        except BaseException:
            busy.release()
            raise
        log = []

        def on_event(e):
            log.append(e)
            with db.connect() as con:
                con.execute("UPDATE models SET log=? WHERE id=?", (json.dumps(log), mid))

        def work():
            engines.worker("train", {**config, "instruction": p["instruction"], "epochs": b.epochs, "rate": b.rate, "rank": b.rank,
                                     "batch": b.batch, "max_tokens": 2048, "previews": previews}, on_event)
            extra = sum(f.stat().st_size for f in folder.rglob("*") if f.is_file()) / 1e6
            with db.connect() as con:
                con.execute("UPDATE models SET status='ready', size_mb=? WHERE id=?", (round(base["size_mb"] + extra, 1), mid))
                db.record(con, pid, "Finished training", b.name)

        def failed(message):
            with db.connect() as con:
                con.execute("UPDATE models SET status='failed', error=? WHERE id=?", (message, mid))
                db.record(con, pid, "Training failed", b.name)
        in_background(work, failed)
        return {"id": mid}

    @app.delete("/api/models/{mid}")
    def delete_model(mid: int):
        claim()
        try:
            with db.connect() as con:
                m = model_of(con, mid)
                if db.one(con, "SELECT 1 AS x FROM approvals a JOIN runs r ON r.id=a.run_id WHERE r.model_id=?", mid):
                    stop("This model has been approved, so its record is kept.")
                con.execute("DELETE FROM models WHERE id=?", (mid,))
                db.record(con, m["project_id"], "Deleted model", m["name"])
            shutil.rmtree(db.data_dir() / "models" / str(m["project_id"]) / str(mid), ignore_errors=True)
            return {}
        finally:
            busy.release()

    # ---------- testing ----------

    @app.post("/api/runs")
    def start_run(b: RunReq):
        claim()
        try:
            with db.connect() as con:
                m = model_of(con, b.model_id)
                p = project_of(con, m["project_id"])
                tests = examples_of(con, p["id"], "test")
                if m["status"] != "ready":
                    stop("This model is not ready to test.")
                if not tests:
                    stop("Add test questions first. Importing a file keeps some back for testing.")
                seen = {db.normalize(x["input"]) for x in m["config"].get("pairs", []) + m["config"].get("shots", [])}
                if any(db.normalize(t["input"]) in seen for t in tests):
                    stop("This model was trained on some of the current test questions. Make a new version, then test that.")
                rid = con.execute("INSERT INTO runs(project_id,model_id,total,scoring,test_hash,created) VALUES(?,?,?,?,?,?)",
                                  (p["id"], m["id"], len(tests), p["scoring"], db.test_hash(tests), db.now())).lastrowid
        except BaseException:
            busy.release()
            raise

        def on_answer(i, text, ms):
            t = tests[i]
            good = checks.score(p["scoring"], t["output"], text)
            with db.connect() as con:
                con.execute("INSERT INTO results(run_id,example_id,input,expected,actual,passed,ms) VALUES(?,?,?,?,?,?,?)",
                            (rid, t["id"], t["input"], t["output"], text, good, ms))
                con.execute("UPDATE runs SET done=done+1, passed=passed+? WHERE id=?", (good, rid))

        def work():
            engines.answers(m, p["instruction"], [t["input"] for t in tests], on_answer)
            with db.connect() as con:
                r = run_of(con, rid)
                if r["done"] != r["total"]:
                    raise engines.EngineError("The model stopped before answering every question.")
                con.execute("UPDATE runs SET status='done' WHERE id=?", (rid,))
                db.record(con, p["id"], "Tested model", f"{m['name']}: {r['passed']} of {r['total']}")

        def failed(message):
            with db.connect() as con:
                con.execute("UPDATE runs SET status='failed', error=? WHERE id=?", (message, rid))
                db.record(con, p["id"], "Test failed", m["name"])
        in_background(work, failed)
        return {"id": rid}

    @app.get("/api/runs/{rid}")
    def run_results(rid: int):
        with db.connect() as con:
            return {"run": run_of(con, rid), "results": results_of(con, rid)}

    @app.get("/api/compare")
    def compare(before: int, after: int):
        with db.connect() as con:
            if run_of(con, before)["project_id"] != run_of(con, after)["project_id"]:
                stop("Those tests belong to different projects.")
            return checks.compare(results_of(con, before), results_of(con, after))

    @app.post("/api/try")
    def try_model(b: Try):
        claim()
        try:
            with db.connect() as con:
                m = model_of(con, b.model_id)
                p = project_of(con, m["project_id"])
            if m["status"] != "ready":
                stop("This model is not ready.")
            got = []
            engines.answers(m, p["instruction"], [b.text], lambda i, text, ms: got.append(text))
            return {"answer": got[0]}
        finally:
            busy.release()

    # ---------- approval ----------

    @app.post("/api/runs/{rid}/approve")
    def approve(rid: int, b: Approve):
        with db.connect() as con:
            run = run_of(con, rid)
            reasons = reasons_against(con, run)
            if reasons:
                stop(" ".join(reasons))
            con.execute("INSERT INTO approvals(project_id,run_id,reviewer,note,created) VALUES(?,?,?,?,?)",
                        (run["project_id"], rid, b.reviewer.strip(), b.note.strip(), db.now()))
            db.record(con, run["project_id"], "Approved model", f"{model_of(con, run['model_id'])['name']}, by {b.reviewer.strip()}")
            return {}

    @app.post("/api/runs/{rid}/report")
    def make_report(rid: int, b: Report):
        with db.connect() as con:
            run = run_of(con, rid)
            if run["status"] != "done":
                stop("Finish the test first.")
            p, m, ex = project_of(con, run["project_id"]), model_of(con, run["model_id"]), examples_of(con, run["project_id"])
            before = run_of(con, b.before_id) if b.before_id else baseline_of(con, run)
            if before and before["project_id"] != p["id"]:
                stop("Those tests belong to different projects.")
            db.record(con, p["id"], "Saved report", m["name"])
            page = report.build(
                p, m, run, reasons_against(con, run),
                checks.compare(results_of(con, before["id"]), results_of(con, rid)) if before else None,
                model_of(con, before["model_id"])["name"] if before else "", checks.data_check(ex),
                {"train": sum(e["split"] == "train" for e in ex)},
                db.one(con, "SELECT * FROM approvals WHERE run_id=? ORDER BY id DESC LIMIT 1", rid),
                db.rows(con, "SELECT * FROM history WHERE project_id=? ORDER BY id", p["id"]),
                db.history_intact(con, p["id"]), b.include_text)
        folder = db.data_dir() / "exports"
        folder.mkdir(exist_ok=True)
        slug = re.sub(r"[^a-z0-9]+", "-", p["name"].lower()).strip("-")[:50] or "project"
        path = folder / f"{slug}-test-{rid}.html"
        path.write_text(page, encoding="utf-8")
        return {"path": str(path), "html": page}

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/")
    def home():
        return FileResponse(STATIC / "index.html")

    return app
