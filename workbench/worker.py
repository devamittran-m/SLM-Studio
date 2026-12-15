"""Runs in a separate process so the app stays responsive and memory is freed afterwards.

Usage: python -m workbench.worker train|answer config.json
Each line printed to stdout is one JSON event.
"""
import json
import random
import sys
import time


def emit(event, **data):
    print(json.dumps({"event": event, **data}), flush=True)


def prompt(tok, instruction, text):
    message = f"{instruction}\n\n{text}"
    if tok.chat_template:
        return tok.apply_chat_template([{"role": "user", "content": message}], tokenize=False,
                                       add_generation_prompt=True, enable_thinking=False)
    return f"{message}\n\nAnswer: "


def load(base):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = torch.float32
    if device == "cuda":
        dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
    tok = AutoTokenizer.from_pretrained(base, local_files_only=True)
    if tok.eos_token_id is None:
        raise ValueError("This base model has no end-of-text token, so it cannot be trained here.")
    if tok.pad_token_id is None:
        tok.pad_token = tok.eos_token
    # use_safetensors: older pickle files can run code when opened.
    model = AutoModelForCausalLM.from_pretrained(base, local_files_only=True, use_safetensors=True, dtype=dtype)
    return model.to(device), tok, device


def reply(model, tok, device, instruction, text, limit):
    import torch
    ids = tok(prompt(tok, instruction, text), return_tensors="pt", add_special_tokens=False).to(device)
    with torch.no_grad():
        out = model.generate(input_ids=ids["input_ids"], attention_mask=ids["attention_mask"],
                             max_new_tokens=limit, do_sample=False, pad_token_id=tok.pad_token_id)
    return tok.decode(out[0, ids["input_ids"].shape[1]:], skip_special_tokens=True).strip()


def encode(tok, instruction, pair, limit):
    """Tokens and labels. The prompt is masked so only the answer is learned."""
    head = tok(prompt(tok, instruction, pair["input"]), add_special_tokens=False)["input_ids"]
    tail = tok(pair["output"], add_special_tokens=False)["input_ids"] + [tok.eos_token_id]
    if len(head) + len(tail) > limit:
        return None
    return head + tail, [-100] * len(head) + tail


def train(c):
    import torch
    from peft import LoraConfig, get_peft_model
    random.seed(7)
    torch.manual_seed(7)
    emit("stage", text="Loading the base model")
    model, tok, device = load(c["base"])
    data = [x for x in (encode(tok, c["instruction"], p, c["max_tokens"]) for p in c["pairs"]) if x]
    skipped = len(c["pairs"]) - len(data)
    if not data:
        raise ValueError("Every example is too long for this model's limit.")
    emit("stage", text=f"Training on {len(data)} examples" + (f"; {skipped} were too long and were skipped" if skipped else ""))
    model = get_peft_model(model, LoraConfig(task_type="CAUSAL_LM", r=c["rank"], lora_alpha=2 * c["rank"],
                                             lora_dropout=0.0, target_modules="all-linear"))
    # Adapter weights train in full precision even when the base is in half precision.
    weights = [p for p in model.parameters() if p.requires_grad]
    for p in weights:
        p.data = p.data.float()
    opt = torch.optim.AdamW(weights, lr=c["rate"])
    scaler = torch.amp.GradScaler(device, enabled=model.dtype == torch.float16)
    size = c["batch"]
    for epoch in range(1, c["epochs"] + 1):
        model.train()
        random.shuffle(data)
        total = 0.0
        for start in range(0, len(data), size):
            batch = data[start:start + size]
            width = max(len(ids) for ids, _ in batch)
            ids = torch.tensor([i + [tok.pad_token_id] * (width - len(i)) for i, _ in batch], device=device)
            labels = torch.tensor([y + [-100] * (width - len(y)) for _, y in batch], device=device)
            mask = torch.tensor([[1] * len(i) + [0] * (width - len(i)) for i, _ in batch], device=device)
            with torch.autocast(device, dtype=model.dtype, enabled=device == "cuda"):
                loss = model(input_ids=ids, attention_mask=mask, labels=labels).loss
            if not torch.isfinite(loss):
                raise ValueError("Training became unstable. Try again with a lower learning rate.")
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(weights, 1.0)
            scaler.step(opt)
            scaler.update()
            opt.zero_grad(set_to_none=True)
            total += loss.item() * len(batch)
        model.eval()
        previews = [reply(model, tok, device, c["instruction"], t, c["answer_tokens"]) for t in c["previews"]]
        emit("epoch", n=epoch, of=c["epochs"], loss=round(total / len(data), 4), previews=previews)
    model.save_pretrained(c["adapter"])
    emit("stage", text="Saved")


def answer(c):
    from peft import PeftModel
    model, tok, device = load(c["base"])
    model = PeftModel.from_pretrained(model, c["adapter"], local_files_only=True).eval()
    for i, text in enumerate(c["inputs"]):
        start = time.perf_counter()
        out = reply(model, tok, device, c["instruction"], text, c["answer_tokens"])
        emit("answer", i=i, text=out, ms=(time.perf_counter() - start) * 1000)


if __name__ == "__main__":
    with open(sys.argv[2], encoding="utf-8") as fh:
        {"train": train, "answer": answer}[sys.argv[1]](json.load(fh))
