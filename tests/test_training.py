"""Trains a tiny, randomly initialised model. Checks the pipeline, not answer quality."""
import pytest

pytest.importorskip("torch")
pytest.importorskip("peft")

from test_app import api, finish, ok, run  # noqa: E402,F401
from workbench import sample  # noqa: E402


@pytest.fixture(scope="session")
def tiny_base(tmp_path_factory):
    import torch
    from tokenizers import Tokenizer, models, pre_tokenizers, trainers, decoders
    from transformers import LlamaConfig, LlamaForCausalLM, PreTrainedTokenizerFast
    folder = tmp_path_factory.mktemp("base")
    tok = Tokenizer(models.BPE(unk_token="<unk>"))
    tok.pre_tokenizer, tok.decoder = pre_tokenizers.ByteLevel(), decoders.ByteLevel()
    tok.train_from_iterator([sample.INSTRUCTION] + [r["input"] + " " + r["output"] for r in sample.records()],
                            trainers.BpeTrainer(vocab_size=600, special_tokens=["<unk>", "<eos>"]))
    PreTrainedTokenizerFast(tokenizer_object=tok, unk_token="<unk>", eos_token="<eos>").save_pretrained(folder)
    torch.manual_seed(0)
    LlamaForCausalLM(LlamaConfig(vocab_size=tok.get_vocab_size(), hidden_size=64, intermediate_size=128, num_hidden_layers=2,
                                 num_attention_heads=4, max_position_embeddings=512, initializer_range=0.2, bos_token_id=None, eos_token_id=1)).save_pretrained(folder)
    return folder


def test_train_save_reload_answer(api, tiny_base):  # noqa: F811
    pid = ok(api.post("/api/sample"))["id"]
    fit = ok(api.post("/api/fit", json={"folder": str(tiny_base)}))
    assert fit["verdict"] == "fits" and 50_000 < fit["params"] < 500_000
    mid = ok(api.post(f"/api/projects/{pid}/models/train",
                      json={"folder": str(tiny_base), "name": "Tiny", "epochs": 12, "rate": 0.005}))["id"]
    m = next(x for x in finish(api, pid)["models"] if x["id"] == mid)
    assert m["status"] == "ready", m["error"]
    losses = [e["loss"] for e in m["log"] if e["event"] == "epoch"]
    assert len(losses) == 12 and losses[-1] < losses[0] * 0.5, losses
    r = run(api, pid, mid)
    assert r["status"] == "done", r["error"]
    assert r["done"] == 14
    answers = [x["actual"] for x in ok(api.get(f"/api/runs/{r['id']}"))["results"]]
    final_previews = [e for e in m["log"] if e["event"] == "epoch"][-1]["previews"]
    assert sum(a in sample.DATA for a in answers) >= 12, answers  # it learned to reply with real labels
    assert answers[:3] == final_previews  # the saved adapter behaves like the one in memory


def test_bad_folder_is_explained(api, tmp_path):  # noqa: F811
    r = api.post("/api/fit", json={"folder": str(tmp_path)})
    assert r.status_code == 400 and "config.json" in r.json()["detail"]
