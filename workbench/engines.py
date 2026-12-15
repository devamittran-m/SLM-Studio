"""Ways to get an answer from a model. Everything here stays on this computer."""
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

OLLAMA = "http://127.0.0.1:11434"
# Ignore system proxy settings so local requests cannot be routed elsewhere.
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class EngineError(Exception):
    """A problem the user can act on."""


# ---------- example matcher: a baseline, not a language model ----------

def _words(text):
    return re.findall(r"\w+", text.lower())


class Matcher:
    """Returns the answer of the most similar training example (TF-IDF cosine)."""

    def __init__(self, pairs):
        if not pairs:
            raise EngineError("Add training examples first.")
        docs = [Counter(_words(p["input"])) for p in pairs]
        seen = Counter(w for d in docs for w in d)
        self.idf = {w: math.log((1 + len(docs)) / (1 + n)) + 1 for w, n in seen.items()}
        self.docs = [(self._vector(d), p["output"]) for d, p in zip(docs, pairs)]

    def _vector(self, counts):
        v = {w: n * self.idf[w] for w, n in counts.items() if w in self.idf}
        size = math.sqrt(sum(x * x for x in v.values())) or 1
        return {w: x / size for w, x in v.items()}

    def answer(self, text):
        q = self._vector(Counter(_words(text)))
        best, out = max(((sum(x * d.get(w, 0) for w, x in q.items()), o) for d, o in self.docs), key=lambda t: t[0])
        return out if best > 0 else ""


# ---------- Ollama ----------

def _ollama(path, body=None, timeout=300):
    req = urllib.request.Request(OLLAMA + path, data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with _opener.open(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise EngineError(f"Ollama refused the request: {e.read().decode(errors='replace')[:200]}") from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise EngineError("Ollama is not answering. Start Ollama and try again.") from e


def runs_in_cloud(entry) -> bool:
    return bool(entry.get("remote_host") or entry.get("remote_model")) or entry["name"].endswith("cloud")


def ollama_models():
    found = _ollama("/api/tags", timeout=3).get("models", [])
    return [{"name": m["name"], "size_mb": round(m.get("size", 0) / 1e6, 1)} for m in found if not runs_in_cloud(m)]


def ollama_answer(name, instruction, text, shots=()):
    messages = [{"role": "system", "content": instruction}]
    for s in shots:
        messages += [{"role": "user", "content": s["input"]}, {"role": "assistant", "content": s["output"]}]
    messages.append({"role": "user", "content": text})
    reply = _ollama("/api/chat", {"model": name, "messages": messages, "stream": False,
                                  "options": {"temperature": 0, "seed": 7}})
    content = reply.get("message", {}).get("content", "")
    return re.sub(r"<think>.*?</think>", "", content, flags=re.S).strip()


# ---------- trained models ----------

def inspect_base(folder) -> dict:
    """Count parameters from file headers, without loading the model."""
    path = Path(folder).expanduser()
    files = sorted(path.glob("*.safetensors")) if path.is_dir() else []
    if not files or not (path / "config.json").exists():
        raise EngineError("Choose a model folder that contains config.json and .safetensors files.")
    params = 0
    for f in files:
        with open(f, "rb") as fh:
            size = struct.unpack("<Q", fh.read(8))[0]
            if size > 100_000_000:
                raise EngineError(f"{f.name} is not a valid model file.")
            header = json.loads(fh.read(size))
        params += sum(math.prod(v["shape"]) for k, v in header.items() if k != "__metadata__")
    return {"path": str(path.resolve()), "params": params, "size_mb": round(sum(f.stat().st_size for f in files) / 1e6, 1)}


def machine() -> dict:
    """Memory training could use: the graphics card if there is one, else system memory."""
    if shutil.which("nvidia-smi"):
        try:
            out = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=5, check=True).stdout
            return {"device": "graphics card", "free_gb": round(int(out.splitlines()[0]) / 1024, 1)}
        except (subprocess.SubprocessError, ValueError, IndexError, OSError):
            pass
    try:
        free = os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
        return {"device": "processor", "free_gb": round(free / 2**30, 1)}
    except (ValueError, OSError, AttributeError):
        return {"device": "processor", "free_gb": None}


def fit(base, mach) -> dict:
    """Rough LoRA memory need: weights, plus 40% for activations, plus 1 GB."""
    per_param = 2 if mach["device"] == "graphics card" else 4
    need = base["params"] * per_param * 1.4 / 2**30 + 1
    free = mach["free_gb"]
    verdict = "unknown" if free is None else "fits" if need <= free * 0.9 else "tight" if need <= free else "too big"
    return {"need_gb": round(need, 1), **mach, "verdict": verdict, "params": base["params"]}


def worker(mode, config, on_event):
    """Run training or answering in its own process and pass each event back."""
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1",
           "TOKENIZERS_PARALLELISM": "false", "PYTHONIOENCODING": "utf-8",
           "PYTHONPATH": str(Path(__file__).resolve().parent.parent)}
    fd, name = tempfile.mkstemp(suffix=".json")  # created readable only by this user
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(config, fh)
        with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as err:
            proc = subprocess.Popen([sys.executable, "-m", "workbench.worker", mode, name], env=env,
                                    stdout=subprocess.PIPE, stderr=err, text=True, encoding="utf-8")
            try:
                for line in proc.stdout:
                    if line.startswith('{"event"'):
                        on_event(json.loads(line))
                code = proc.wait()
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
            if code:
                err.seek(0)
                tail = [x for x in err.read().strip().splitlines() if x.strip()]
                message = tail[-1] if tail else f"The worker stopped with code {code}."
                if "No module named" in message:
                    message = "Training libraries are missing. Run: pip install -r requirements-train.txt"
                elif "out of memory" in message.lower():
                    message = "This computer ran out of memory. Try a smaller base model."
                raise EngineError(message)
    finally:
        os.unlink(name)


# ---------- one entry point ----------

def answers(model, instruction, texts, on_answer):
    """Answer each text in order, calling on_answer(index, answer, milliseconds)."""
    import time
    cfg = model["config"]
    if model["kind"] == "trained":
        worker("answer", {**cfg, "instruction": instruction, "inputs": texts},
               lambda e: on_answer(e["i"], e["text"], e["ms"]) if e["event"] == "answer" else None)
        return
    if model["kind"] == "matcher":
        get = Matcher(cfg["pairs"]).answer
    elif model["kind"] == "ollama":
        def get(text):
            return ollama_answer(cfg["name"], instruction, text, cfg.get("shots", ()))
    else:
        raise EngineError(f"Unknown model type: {model['kind']}")
    for i, text in enumerate(texts):
        start = time.perf_counter()
        out = get(text)
        on_answer(i, out, (time.perf_counter() - start) * 1000)
