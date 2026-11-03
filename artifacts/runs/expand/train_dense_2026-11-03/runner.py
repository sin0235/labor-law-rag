"""Runner Kaggle cho khe dense: kiểm backbone trên GPU (MODE=check) và train một ô (MODE=train).

File này là mẫu; `build_kernels.py` thay `__RUN__`, `__PAYLOAD__`, `__PAYLOAD_SHA__`, `__COMMIT__` để
sinh file kernel. Payload là `git archive` của `src/labor_law_rag` và `configs/training` tại commit
ghi trong `CODE_COMMIT`, nên kernel chạy đúng code đã commit, không cần clone hay dataset code.

Chỉ đọc `corpus/`, `train/`, `FREEZE.json` của gói `phctontrn/vn-labor-law-rag-c1-v49`; không mở `eval/`.
Log giai đoạn, heartbeat và receipt nằm trong /kaggle/working/out; lỗi ghi failure_receipt rồi raise.

MODE=check (NHIEM_VU_TIEP_THEO.md mục 1): với từng backbone (mmBERT, BGE-M3)
1. môi trường: GPU, VRAM, bf16, RAM, ổ đĩa, phiên bản;
2. nạp qua sentence-transformers: max_seq_length mặc định, pooling, attention, token đặc biệt;
3. chia window toàn corpus bằng `_unit_windows` ở mỗi độ dài: số unit lỗi theo lý do, số window,
   và decode có trả lại đúng văn bản không (window phải là đoạn con của body);
4. độ dài query train/dev theo token của model;
5. một bước train đầy đủ (fp16, AdamW, có/không gradient checkpointing) ở mỗi độ dài, tăng số chuỗi
   tới khi tràn VRAM: bộ nhớ đỉnh và thời gian, làm căn cứ chốt batch và gradcache_mini_batch_tokens;
6. thời gian encode toàn corpus và dev ở max_seq_length dự kiến (chi phí một lần đánh giá dev).

MODE=train: chạy `labor_law_rag.training.dense` với YAML, seed, lr, temperature đã chọn lúc build;
nếu có output phiên trước trong /kaggle/input (có last/trainer_state.json) thì resume.
"""

import base64
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import traceback
from pathlib import Path

RUN = json.loads(r"""__RUN__""")
PAYLOAD = "__PAYLOAD__"
PAYLOAD_SHA = "__PAYLOAD_SHA__"
CODE_COMMIT = "__COMMIT__"
# Bản khóa trong uv.lock của repo; torch giữ bản CUDA có sẵn của Kaggle.
PACKAGES = [
    "transformers==4.57.6",
    "tokenizers==0.22.2",
    "sentence-transformers==5.7.0",
    "huggingface-hub==0.36.2",
    "pydantic==2.13.5",
    "pyyaml==6.0.3",
]
# Đường dẫn mount đổi theo phiên Kaggle (v1 không thấy ở /kaggle/input/datasets/phctontrn/...),
# nên tìm gói bằng FREEZE.json + train/pairs.jsonl; trainer nhận qua --data-root.
DATA_ROOT = None
CODE = Path("/kaggle/temp/code")
OUT = Path("/kaggle/working/out")
STARTED = time.monotonic()
STATE = {"phase": "START"}


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def log(stage, **fields):
    event = {"stage": stage, "elapsed_s": round(time.monotonic() - STARTED, 1), **fields}
    print(json.dumps(event, ensure_ascii=False, default=str), flush=True)
    with (OUT / "progress.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")


def write_json(name, data):
    (OUT / name).write_text(
        json.dumps(data, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )


def setup():
    """Cài gói đã khóa, giải nén code đã kiểm sha256, thêm src vào sys.path."""
    STATE["phase"] = "INSTALL"
    log("install", packages=PACKAGES, code_commit=CODE_COMMIT)
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *PACKAGES], check=True)
    data = base64.b64decode(PAYLOAD)
    if sha_bytes(data) != PAYLOAD_SHA:
        raise ValueError("payload code lệch sha256")
    if CODE.exists():
        shutil.rmtree(CODE)
    CODE.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        archive.extractall(CODE, filter="data")
    sys.path.insert(0, str(CODE / "src"))
    global DATA_ROOT
    DATA_ROOT = find_data_root()
    log("data_root", path=str(DATA_ROOT))


def find_data_root():
    hits = [
        p.parent
        for p in Path("/kaggle/input").rglob("FREEZE.json")
        if (p.parent / "train/pairs.jsonl").is_file() and (p.parent / "corpus").is_dir()
    ]
    if len(hits) != 1:
        listing = sorted(str(p) for p in Path("/kaggle/input").glob("*/*"))[:50]
        raise FileNotFoundError(f"cần đúng một gói dữ liệu, thấy {hits}; /kaggle/input: {listing}")
    return hits[0]


def environment():
    from importlib import metadata

    import torch

    info = {
        "python": sys.version,
        "torch": torch.__version__,
        "cuda": torch.version.cuda,
        "packages": {
            name: metadata.version(name)
            for name in ("transformers", "tokenizers", "sentence-transformers", "pydantic")
        },
        "code_commit": CODE_COMMIT,
        "payload_sha256": PAYLOAD_SHA,
        "gpus": [],
        "disk_free_gb": {},
    }
    for i in range(torch.cuda.device_count()):
        props = torch.cuda.get_device_properties(i)
        info["gpus"].append(
            {
                "name": props.name,
                "total_memory_gb": round(props.total_memory / 2**30, 2),
                "capability": f"{props.major}.{props.minor}",
            }
        )
    if torch.cuda.is_available():
        info["bf16_supported"] = torch.cuda.is_bf16_supported()
    meminfo = Path("/proc/meminfo")
    if meminfo.exists():
        info["ram_total_gb"] = round(int(meminfo.read_text().split()[1]) / 2**20, 2)
    info["cpu_count"] = os.cpu_count()
    for path in ("/kaggle/working", "/kaggle/temp"):
        if Path(path).exists():
            info["disk_free_gb"][path] = round(shutil.disk_usage(path).free / 2**30, 2)
    return info


# ---------------------------------------------------------------------------------------------
# MODE=check


def read_cell(name):
    import yaml

    base = yaml.safe_load((CODE / "configs/training/dense/base.yaml").read_text(encoding="utf-8"))
    cell = yaml.safe_load((CODE / f"configs/training/dense/{name}").read_text(encoding="utf-8"))
    model = base["model"] | cell["model"]
    return {k: model[k] for k in ("name", "revision", "pooling", "attn_implementation")}


def window_analysis(units, tokenizer, max_len):
    """Chia window đúng như index; đếm lỗi theo lý do và kiểm decode giữ nguyên văn bản."""
    from labor_law_rag.indexing.dense import (
        _WINDOW_OVERLAP,
        DenseIndexError,
        _token_count,
        _unit_windows,
    )

    overlap = min(_WINDOW_OVERLAP, max_len // 4)
    errors, windows, split_units, lossy_units, longest = {}, 0, 0, [], 0
    for unit in units:
        try:
            texts = _unit_windows(unit, tokenizer, max_len, overlap)
        except DenseIndexError as error:
            reason = str(error).split(":")[0]
            errors[reason] = errors.get(reason, 0) + 1
            continue
        windows += len(texts)
        longest = max(longest, max(_token_count(tokenizer, t) for t in texts))
        if len(texts) > 1:
            split_units += 1
            prefix = f"{unit['context_header']}\n[TEXT] "
            body = " ".join(unit["retrieval_text"][len(prefix) :].split())
            if any(" ".join(t[len(prefix) :].split()) not in body for t in texts):
                lossy_units.append(unit["unit_id"])
    return {
        "max_seq_length": max_len,
        "window_overlap": overlap,
        "units": len(units),
        "error_units": errors,
        "windows": windows,
        "split_units": split_units,
        "longest_window_tokens": longest,
        "decode_lossy_units": len(lossy_units),
        "decode_lossy_examples": lossy_units[:20],
    }


def describe(values):
    values = sorted(values)
    if not values:
        return {"n": 0}

    def pct(q):
        return values[min(len(values) - 1, int(q * len(values)))]

    return {"n": len(values), "p50": pct(0.5), "p90": pct(0.9), "p99": pct(0.99), "max": values[-1]}


def query_lengths(pairs, tokenizer, lengths):
    from labor_law_rag.indexing.dense import _token_count

    out = {}
    for row in pairs:
        key = f"{row['split']}/{row['origin']}"
        out.setdefault(key, []).append(_token_count(tokenizer, row["query"]))
    return {
        key: describe(vals) | {f"over_{n}": sum(v > n for v in vals) for n in lengths}
        for key, vals in sorted(out.items())
    }


def train_step_benchmark(model, lengths, max_batch):
    """Một bước train đầy đủ (fp16 autocast, GradScaler, AdamW) trên chuỗi giả độ dài L.

    Optimizer tạo một lần nên trạng thái AdamW (2 bản fp32 của tham số) có trong bộ nhớ đỉnh như
    lúc train thật. Mỗi cấu hình: 1 bước khởi động, đo trung bình 2 bước.
    """
    import torch

    device = torch.device("cuda")
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-6)
    scaler = torch.amp.GradScaler("cuda")
    vocab = model.tokenizer.vocab_size
    results = []
    for checkpointing in (True, False):
        if checkpointing:
            model.gradient_checkpointing_enable({"use_reentrant": False})
        else:
            model[0].auto_model.gradient_checkpointing_disable()
        for length in lengths:
            batch = 1
            while batch <= max_batch:
                row = {"gradient_checkpointing": checkpointing, "length": length, "batch": batch}
                try:
                    ids = torch.randint(10, vocab - 10, (batch, length), device=device)
                    features = {"input_ids": ids, "attention_mask": torch.ones_like(ids)}
                    times = []
                    for repeat in range(3):
                        torch.cuda.synchronize()
                        if repeat == 1:
                            torch.cuda.reset_peak_memory_stats()
                        started = time.monotonic()
                        with torch.autocast("cuda", dtype=torch.float16):
                            emb = model(features)["sentence_embedding"].float()
                        scaler.scale(emb.pow(2).mean()).backward()
                        scaler.step(optimizer)
                        scaler.update()
                        optimizer.zero_grad(set_to_none=True)
                        torch.cuda.synchronize()
                        if repeat:
                            times.append(time.monotonic() - started)
                    row["peak_gb"] = round(torch.cuda.max_memory_allocated() / 2**30, 2)
                    row["step_s"] = round(sum(times) / len(times), 3)
                    row["tokens_per_s"] = round(batch * length / row["step_s"])
                    results.append(row)
                    log("bench", **row)
                    batch *= 2
                except torch.OutOfMemoryError:
                    optimizer.zero_grad(set_to_none=True)
                    torch.cuda.empty_cache()
                    results.append(row | {"oom": True})
                    log("bench_oom", **row)
                    break
    model[0].auto_model.gradient_checkpointing_disable()
    del optimizer
    torch.cuda.empty_cache()
    return results


def encode_cost(model, units, pairs, max_len):
    """Thời gian encode toàn corpus + dev ở max_len: chi phí một lần đánh giá dev của trainer."""
    import torch

    from labor_law_rag.indexing.dense import _token_count
    from labor_law_rag.training.dense import build_corpus, encode_texts

    model.max_seq_length = max_len
    model.eval()
    started = time.monotonic()
    corpus = build_corpus(units, model.tokenizer, max_len)
    window_s = time.monotonic() - started
    torch.cuda.synchronize()
    started = time.monotonic()
    encode_texts(
        model,
        corpus.window_texts,
        corpus.window_lengths,
        torch.device("cuda"),
        torch.float16,
        RUN["eval_batch_tokens"],
    )
    torch.cuda.synchronize()
    corpus_s = time.monotonic() - started
    dev = [row["query"] for row in pairs if row["split"] == "dev"]
    started = time.monotonic()
    encode_texts(
        model,
        dev,
        [_token_count(model.tokenizer, q) for q in dev],
        torch.device("cuda"),
        torch.float16,
        RUN["eval_batch_tokens"],
    )
    torch.cuda.synchronize()
    return {
        "max_seq_length": max_len,
        "windows": len(corpus.window_texts),
        "build_windows_s": round(window_s, 1),
        "encode_corpus_s": round(corpus_s, 1),
        "encode_dev_s": round(time.monotonic() - started, 1),
        "peak_gb": round(torch.cuda.max_memory_allocated() / 2**30, 2),
    }


def run_check():
    import torch
    from sentence_transformers import SentenceTransformer

    from labor_law_rag.training.dense import _read_jsonl, _sha256

    if not torch.cuda.is_available():
        raise RuntimeError("MODE=check cần GPU")
    report = {"run": RUN, "environment": environment(), "models": {}}
    log("env", **report["environment"])
    freeze = json.loads((DATA_ROOT / "FREEZE.json").read_text(encoding="utf-8"))["files"]
    units_rel = RUN["units"]
    pairs_rel = "train/pairs.jsonl"
    for rel in (units_rel, pairs_rel):
        if _sha256(DATA_ROOT / rel) != freeze[rel]["sha256"]:
            raise ValueError(f"lệch sha256 so với FREEZE.json: {rel}")
    units = _read_jsonl(DATA_ROOT / units_rel)
    pairs = _read_jsonl(DATA_ROOT / pairs_rel)
    report["inputs"] = {
        units_rel: freeze[units_rel]["sha256"],
        pairs_rel: freeze[pairs_rel]["sha256"],
    }

    for cell in RUN["cells"]:
        spec = read_cell(cell)
        STATE["phase"] = f"LOAD {spec['name']}"
        log("load", **spec)
        model = SentenceTransformer(
            spec["name"],
            revision=spec["revision"],
            device="cuda",
            model_kwargs={"attn_implementation": spec["attn_implementation"]},
        )
        auto = model[0].auto_model
        pooling = [m for m in model if type(m).__name__ == "Pooling"]
        entry = {
            "spec": spec,
            "default_max_seq_length": model.max_seq_length,
            "modules": [type(m).__name__ for m in model],
            "pooling_mode": pooling[0].pooling_mode if pooling else None,
            "attn_implementation": auto.config._attn_implementation,
            "max_position_embeddings": auto.config.max_position_embeddings,
            "num_parameters": sum(p.numel() for p in model.parameters()),
            "special_tokens_added": model.tokenizer.num_special_tokens_to_add(pair=False),
            "tokenizer_class": type(model.tokenizer).__name__,
        }
        report["models"][cell] = entry
        log("loaded", **{k: v for k, v in entry.items() if k != "spec"})

        STATE["phase"] = f"WINDOWS {cell}"
        entry["windows"] = []
        for max_len in RUN["lengths"]:
            entry["windows"].append(window_analysis(units, model.tokenizer, max_len))
            log("windows", cell=cell, **entry["windows"][-1])
        entry["queries"] = query_lengths(pairs, model.tokenizer, RUN["lengths"])
        write_json("report.json", report)

        STATE["phase"] = f"BENCH {cell}"
        model.train()
        entry["train_step"] = train_step_benchmark(model, RUN["lengths"], RUN["max_batch"])
        write_json("report.json", report)

        STATE["phase"] = f"ENCODE {cell}"
        entry["encode_cost"] = encode_cost(model, units, pairs, RUN["encode_length"])
        log("encode_cost", cell=cell, **entry["encode_cost"])
        write_json("report.json", report)
        del model
        torch.cuda.empty_cache()
    report["elapsed_s"] = round(time.monotonic() - STARTED, 1)
    write_json("report.json", report)


# ---------------------------------------------------------------------------------------------
# MODE=train


def previous_output():
    """Output phiên trước được gắn làm input (kernel_sources); None nếu là phiên đầu."""
    hits = [p.parent.parent for p in Path("/kaggle/input").rglob("last/trainer_state.json")]
    if len(hits) > 1:
        raise ValueError(f"nhiều hơn một output phiên trước trong /kaggle/input: {hits}")
    return hits[0] if hits else None


def run_train():
    from labor_law_rag.training.dense import main as train_main

    report = {"run": RUN, "environment": environment()}
    log("env", **report["environment"])
    write_json("environment.json", report)
    args = [
        "--config",
        str(CODE / "configs/training/dense" / RUN["config"]),
        "--seed",
        str(RUN["seed"]),
        "--lr",
        str(RUN["lr"]),
        "--temperature",
        str(RUN["temperature"]),
        "--output-dir",
        "/kaggle/working/run",
        "--data-root",
        str(DATA_ROOT),
    ]
    if RUN.get("max_steps") is not None:
        args += ["--max-steps", str(RUN["max_steps"])]
    resume = previous_output()
    if resume is not None:
        args += ["--resume-from", str(resume)]
    log("train_start", args=args, resume_from=str(resume) if resume else None)
    STATE["phase"] = "TRAIN"
    train_main(args)
    log("train_end")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()

    def heartbeat():
        while not stop.wait(60):
            (OUT / "heartbeat.json").write_text(
                json.dumps({**STATE, "elapsed_s": round(time.monotonic() - STARTED)})
            )

    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        setup()
        run_check() if RUN["mode"] == "check" else run_train()
        STATE["phase"] = "FINISHED"
        log("finished")
    except Exception as error:
        write_json(
            "failure_receipt.json",
            {
                "status": "FAILED",
                "phase": STATE["phase"],
                "error_type": type(error).__name__,
                "error": str(error),
                "traceback": traceback.format_exc()[-6000:],
            },
        )
        raise
    finally:
        stop.set()


if __name__ == "__main__":
    main()
