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

MODE=memprobe: đo bộ nhớ và thời gian của đúng `backward_batch` trên batch thật (smoke 03/11 tràn
VRAM dù bước đo bằng chuỗi giả không padding vừa 32768 token). Trạng thái AdamW được cấp sẵn để
đo ở trạng thái ổn định; mỗi ngân sách GradCache chạy batch nặng nhất và batch trung vị của epoch 0;
ghi tổng token mỗi batch của ô dpr và ô proposed để ước thời gian một epoch.

MODE=vramdiag: smoke 2 (03/11) đo đỉnh VRAM của mmBERT khi train 13,05 GB, memprobe chỉ 6,65 GB
trên cùng batch. Hai khác biệt đã biết: MLP của ModernBERT qua `torch.compile`, và lượt train đánh
giá dev (eval, không gradient) trước bước 1. Đo `backward_batch` như memprobe ở từng tổ hợp
{compile bật/tắt} × {có/không đánh giá dev trước}; mỗi tổ hợp nạp model mới sau
`torch._dynamo.reset()`.

MODE=train: chạy `labor_law_rag.training.dense` với YAML, seed, lr, temperature đã chọn lúc build;
nếu có output phiên trước trong /kaggle/input (có last/trainer_state.json) thì resume.
Trainer ghi checkpoint vào /kaggle/temp/run (trống hàng trăm GB); /kaggle/working chỉ khoảng 19,5 GB, không
đủ giữ last/ + last.tmp + best/ của BGE-M3 (~16 GB, ước tính). Khi trainer thoát (kể cả lỗi), `publish` chép
sang /kaggle/working/run phần cần giữ. Tiến trình bị giết đột ngột (hết RAM, Kaggle cắt phiên) thì
/kaggle/temp mất, không resume được.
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
# Ô khởi tạo từ checkpoint của kernel train khác (huấn luyện hai giai đoạn): model chỉ có trên HF private,
# notebook không có token nên nạp từ output kernel nguồn đã bind vào cache HF; bật offline trước mọi import HF.
if RUN.get("init_model"):
    os.environ.update(
        HF_HUB_CACHE="/kaggle/temp/hf/hub", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1"
    )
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
STAGE = Path("/kaggle/temp/run")  # nơi trainer ghi checkpoint
FINAL = Path("/kaggle/working/run")  # output của kernel; phiên sau đọc last/ ở đây
RESUMABLE = ("RUNNING", "PAUSED", "MAX_STEPS")  # khớp `_prepare_resume` của trainer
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


def find_extra_dev_root(name):
    """Thư mục mount của gói dev phụ (không có FREEZE.json); trainer kiểm sha256 file theo YAML."""
    hits = [p.parent for p in Path("/kaggle/input").rglob(Path(name).name) if p.is_file()]
    if len(hits) != 1:
        raise FileNotFoundError(f"cần đúng một gói chứa {name}, thấy {hits}")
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
# MODE=memprobe


def resolve_cell(cell):
    from labor_law_rag.training.config import load_config, resolve_run

    path = CODE / "configs/training/dense" / cell
    config, _ = load_config(path)
    run, _ = resolve_run(
        path,
        seed=config.seeds[0],
        lr=config.search.lr[0],
        temperature=config.search.temperature[0],
        output_dir="/kaggle/working/memprobe",
        data_root=str(DATA_ROOT),
    )
    return run


def epoch_batches(rows, seed, size):
    from labor_law_rag.training.dense import epoch_order

    order = epoch_order(len(rows), seed, 0)
    return [[rows[i] for i in order[start : start + size]] for start in range(0, len(order), size)]


def batch_tokens(rows, corpus, lengths):
    """Token thật của một batch: query + mọi window của pool unit (positive + hard negative)."""
    pool = {}
    for q in rows:
        for uid in (*q.positives, *(item["unit_id"] for item in q.negatives)):
            pool.setdefault(uid)
    windows = sum(
        corpus.window_lengths[w] for uid in pool for w in corpus.unit_windows[corpus.column[uid]]
    )
    return windows + sum(lengths[q.query_id] for q in rows)


def epoch_token_stats(rows, seed, size, corpus, lengths):
    totals = [batch_tokens(b, corpus, lengths) for b in epoch_batches(rows, seed, size)]
    return totals, describe(totals) | {"sum": sum(totals), "batches": len(totals)}


def run_memprobe():
    import gc

    import torch

    from labor_law_rag.training import dense as D

    if not torch.cuda.is_available():
        raise RuntimeError("MODE=memprobe cần GPU")
    device = torch.device("cuda")
    report = {"run": RUN, "environment": environment(), "cells": {}}
    log("env", **report["environment"])
    for cell in RUN["cells"]:
        STATE["phase"] = f"PREPARE {cell}"
        run = resolve_cell(cell)
        D._seed_all(run.seed)
        prep = D.prepare_run(run, D.verified_inputs(run), device)
        model = prep.model
        size = run.config.train.batch_queries
        entry = {
            "model": run.config.model.name,
            "max_seq_length": run.config.model.max_seq_length,
            "batch_queries": size,
            "train_queries": len(prep.train_rows),
            "dropped_train_queries": len(prep.dropped),
            "epoch_tokens": {},
            "probe": [],
        }
        report["cells"][cell] = entry
        totals, entry["epoch_tokens"][cell] = epoch_token_stats(
            prep.train_rows, run.seed, size, prep.corpus, prep.lengths
        )
        other = RUN["time_cells"].get(cell)
        if other:
            other_run = resolve_cell(other)
            queries = D.parse_queries(
                D._read_jsonl(D.verified_inputs(other_run)["pairs"]), set(prep.view.units)
            )
            lengths = {
                q.query_id: prep.lengths.get(q.query_id) or D._token_count(model.tokenizer, q.text)
                for q in queries
            }
            rows = [
                q
                for q in queries
                if q.split == "train" and lengths[q.query_id] <= run.config.model.max_seq_length
            ]
            _, entry["epoch_tokens"][other] = epoch_token_stats(
                rows, other_run.seed, size, prep.corpus, lengths
            )
        log("epoch_tokens", cell=cell, **entry["epoch_tokens"])

        STATE["phase"] = f"PROBE {cell}"
        amp = D._amp_dtype(run.config.train.precision, device)
        optimizer = torch.optim.AdamW(
            D._decay_groups(model, run.config.train.weight_decay), lr=run.lr
        )
        for group in optimizer.param_groups:
            for param in group["params"]:
                state = optimizer.state[param]
                state["step"] = torch.tensor(0.0)
                state["exp_avg"] = torch.zeros_like(param, memory_format=torch.preserve_format)
                state["exp_avg_sq"] = torch.zeros_like(param, memory_format=torch.preserve_format)
        scaler = torch.amp.GradScaler("cuda")
        entry["baseline_gb"] = round(torch.cuda.memory_allocated(device) / 2**30, 2)
        batches = epoch_batches(prep.train_rows, run.seed, size)
        order = sorted(range(len(totals)), key=lambda i: totals[i])
        picks = {"heaviest": order[-1], "median": order[len(order) // 2]}
        keep = (
            "gc_chunks",
            "max_chunk_seqs",
            "real_tokens",
            "pad_tokens",
            "time_encode_s",
            "time_reencode_s",
            "mem_peak_encode_gb",
            "mem_peak_reencode_gb",
        )
        failed = False
        for budget in RUN["budgets"]:
            for name, index in picks.items():
                row = {"budget": budget, "batch": name, "batch_tokens": totals[index]}
                batch = D.make_batch(batches[index], prep.corpus, prep.view, prep.lengths)
                torch.cuda.reset_peak_memory_stats(device)
                started = time.monotonic()
                try:
                    result = D.backward_batch(
                        model, batch, run.temperature, device, amp, scaler, budget
                    )
                    torch.cuda.synchronize(device)
                    row["step_s"] = round(time.monotonic() - started, 2)
                    row["peak_gb"] = round(
                        max(
                            result.stats.get("mem_peak_encode_gb", 0.0),
                            torch.cuda.max_memory_allocated(device) / 2**30,
                        ),
                        2,
                    )
                    row |= {k: round(v, 3) for k, v in result.stats.items() if k in keep}
                except torch.OutOfMemoryError as error:
                    row["oom"] = True
                    row["error"] = "; ".join(
                        [str(error).splitlines()[0], *getattr(error, "__notes__", [])]
                    )
                    failed = True
                finally:
                    optimizer.zero_grad(set_to_none=True)
                    torch.cuda.empty_cache()
                entry["probe"].append(row)
                log("probe", cell=cell, **row)
                write_json("report.json", report)
                if failed:
                    break
            if failed:
                break
        del model, optimizer, prep, batches
        gc.collect()
        torch.cuda.empty_cache()
    report["elapsed_s"] = round(time.monotonic() - STARTED, 1)
    write_json("report.json", report)


# ---------------------------------------------------------------------------------------------
# MODE=vramdiag


def dynamo_stats():
    """Bộ đếm của torch._dynamo (API nội bộ, có thể đổi theo bản torch)."""
    try:
        from torch._dynamo.utils import counters

        return {group: dict(values) for group, values in counters.items() if values}
    except (ImportError, AttributeError) as error:  # chỉ để chẩn đoán, không chặn phép đo
        return {"error": repr(error)}


def run_vramdiag():
    import gc

    import torch

    from labor_law_rag.training import dense as D

    if not torch.cuda.is_available():
        raise RuntimeError("MODE=vramdiag cần GPU")
    device = torch.device("cuda")
    report = {"run": RUN, "environment": environment(), "variants": []}
    log("env", **report["environment"])
    run = resolve_cell(RUN["cell"])
    cfg = run.config
    budget = cfg.train.gradcache_mini_batch_tokens
    amp = D._amp_dtype(cfg.train.precision, device)
    for variant in RUN["variants"]:
        name = f"compile={variant['compile']} eval_first={variant['eval_first']}"
        STATE["phase"] = f"PREPARE {name}"
        torch._dynamo.reset()
        gc.collect()
        torch.cuda.empty_cache()
        D._seed_all(run.seed)
        prep = D.prepare_run(run, D.verified_inputs(run), device)
        model = prep.model
        backbone = model[0].auto_model
        if not variant["compile"]:
            backbone.config.reference_compile = False
        entry = {**variant, "probe": []}
        report["variants"].append(entry)
        if variant["eval_first"]:
            STATE["phase"] = f"EVAL {name}"
            started = time.monotonic()
            torch.cuda.reset_peak_memory_stats(device)
            metrics = D.evaluate_dev(
                model,
                prep.corpus,
                prep.dev_rows,
                prep.lengths,
                cfg.eval.ks,
                cfg.model.max_seq_length,
                device,
                amp,
                cfg.eval.batch_tokens,
            )
            entry["eval"] = {
                "time_s": round(time.monotonic() - started, 1),
                "peak_gb": round(torch.cuda.max_memory_allocated(device) / 2**30, 2),
                "recall@10_official": metrics["OFFICIAL_QA"]["recall@10"],
                "dynamo": dynamo_stats(),
            }
            log("eval", variant=name, **entry["eval"])
        STATE["phase"] = f"PROBE {name}"
        entry["training_mode"] = model.training
        optimizer = torch.optim.AdamW(D._decay_groups(model, cfg.train.weight_decay), lr=run.lr)
        for group in optimizer.param_groups:
            for param in group["params"]:
                state = optimizer.state[param]
                state["step"] = torch.tensor(0.0)
                state["exp_avg"] = torch.zeros_like(param, memory_format=torch.preserve_format)
                state["exp_avg_sq"] = torch.zeros_like(param, memory_format=torch.preserve_format)
        scaler = torch.amp.GradScaler("cuda")
        entry["baseline_gb"] = round(torch.cuda.memory_allocated(device) / 2**30, 2)
        size = cfg.train.batch_queries
        batches = epoch_batches(prep.train_rows, run.seed, size)
        totals = [batch_tokens(b, prep.corpus, prep.lengths) for b in batches]
        order = sorted(range(len(totals)), key=lambda i: totals[i])
        # Như memprobe: batch nặng nhất (bước 116 của smoke 2) rồi batch trung vị; lặp lại batch
        # nặng nhất để thấy đỉnh có đổi sau khi compile đã chạy với gradient.
        for label, index in (
            ("heaviest", order[-1]),
            ("median", order[len(order) // 2]),
            ("heaviest_again", order[-1]),
        ):
            row = {"batch": label, "batch_tokens": totals[index]}
            batch = D.make_batch(batches[index], prep.corpus, prep.view, prep.lengths)
            torch.cuda.reset_peak_memory_stats(device)
            started = time.monotonic()
            try:
                result = D.backward_batch(
                    model, batch, run.temperature, device, amp, scaler, budget
                )
                torch.cuda.synchronize(device)
                row["step_s"] = round(time.monotonic() - started, 2)
                row |= {
                    k: round(v, 3)
                    for k, v in result.stats.items()
                    if k.startswith(("mem_peak_", "time_", "gc_chunks", "pad_tokens"))
                }
            except torch.OutOfMemoryError as error:
                row["oom"] = True
                row["error"] = "; ".join(
                    [str(error).splitlines()[0], *getattr(error, "__notes__", [])]
                )
            finally:
                optimizer.zero_grad(set_to_none=True)
                torch.cuda.empty_cache()
            entry["probe"].append(row)
            log("probe", variant=name, **row)
            write_json("report.json", report)
            if row.get("oom"):
                break
        entry["dynamo"] = dynamo_stats()
        # None trước forward đầu tiên; ModernBERT tự đặt True nếu có triton.
        entry["reference_compile"] = backbone.config.reference_compile
        write_json("report.json", report)
        del model, backbone, optimizer, scaler, prep, batches
        gc.collect()
        torch.cuda.empty_cache()
    report["elapsed_s"] = round(time.monotonic() - STARTED, 1)
    write_json("report.json", report)


# ---------------------------------------------------------------------------------------------
# MODE=train


def previous_output(root="/kaggle/input", exclude=None):
    """Output phiên trước được gắn làm input (kernel_sources); None nếu là phiên đầu.

    `last.old/` là bản duy nhất còn lại khi phiên trước bị ngắt giữa hai lệnh rename của
    `_replace_dir`; trainer biết đọc nó (`checkpoint_dir`). `exclude` là output của kernel nguồn
    dùng để khởi tạo model (ô hai giai đoạn), không phải phiên trước của chính lượt này.
    """
    hits = {
        p.parent.parent
        for pattern in ("last/trainer_state.json", "last.old/trainer_state.json")
        for p in Path(root).rglob(pattern)
    } - ({Path(exclude)} if exclude is not None else set())
    if len(hits) > 1:
        raise ValueError(f"nhiều hơn một output phiên trước trong {root}: {sorted(hits)}")
    return next(iter(hits), None)


def check_resume(found, expected):
    """Kernel dựng bằng --resume-kernel mà không thấy output phiên trước phải dừng, không được
    chạy lại từ bước 0; ngược lại, output lạ gắn vào kernel phiên đầu cũng bị từ chối."""
    if expected and found is None:
        raise FileNotFoundError(
            "kernel resume nhưng /kaggle/input không có last/trainer_state.json"
        )
    if found is not None and not expected:
        raise ValueError(f"kernel phiên đầu nhưng thấy output phiên trước: {found}")


def dir_bytes(path):
    return sum(p.stat().st_size for p in Path(path).rglob("*") if p.is_file())


def staged_status(stage):
    """Trạng thái trong trainer_state.json của last/ (hoặc last.old/); None nếu chưa lưu lần nào."""
    for name in ("last", "last.old"):
        state = Path(stage) / name / "trainer_state.json"
        if state.is_file():
            return json.loads(state.read_text(encoding="utf-8"))["status"]
    return None


def _copy_dir(src, dst, only=None):
    """Chép vào `dst.tmp` rồi rename: bản chép dở không bao giờ mang tên thư mục hợp lệ."""
    tmp = dst.with_name(dst.name + ".tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    if only is None:
        shutil.copytree(src, tmp)
    else:
        tmp.mkdir()
        shutil.copy2(src / only, tmp / only)
    if dst.exists():
        shutil.rmtree(dst)
    tmp.rename(dst)


def publish(stage, final):
    """Chép kết quả train từ `stage` sang `final`; trả thống kê để ghi log.

    File lẻ (metrics, receipt, config) và best/ luôn được chép. last/ chép đủ khi lượt còn resume
    được (RUNNING sau lỗi, PAUSED, MAX_STEPS); lượt đã kết thúc chỉ giữ trainer_state.json, vì
    optimizer và model của last/ không còn dùng. last/ chép sau cùng để best/ đã an toàn nếu hết chỗ.
    Thiếu chỗ cho một mục thì dừng ngay với lỗi, không chép dở.
    """
    stage, final = Path(stage), Path(final)
    if not stage.is_dir():
        return {}
    final.mkdir(parents=True, exist_ok=True)
    status = staged_status(stage)
    report = {"status": status, "staged_bytes": {}, "copied_bytes": {}}
    last_names = ("last", "last.old")
    for item in sorted(stage.iterdir(), key=lambda p: (p.name in last_names, p.name)):
        if item.name.endswith(".tmp"):  # lần lưu dở của trainer
            continue
        if item.is_dir():
            report["staged_bytes"][item.name] = dir_bytes(item)
        light = item.name in last_names and status not in RESUMABLE
        need = (item / "trainer_state.json").stat().st_size if light else None
        if need is None:
            need = dir_bytes(item) if item.is_dir() else item.stat().st_size
        free = shutil.disk_usage(final).free
        if need > free:
            raise OSError(
                f"không đủ chỗ chép {item.name} ({need / 2**30:.2f} GB) sang {final} "
                f"(trống {free / 2**30:.2f} GB)"
            )
        if not item.is_dir():
            shutil.copy2(item, final / item.name)
        else:
            _copy_dir(item, final / item.name, "trainer_state.json" if light else None)
        report["copied_bytes"][item.name] = need
    return report


def bind_init_model(spec, root="/kaggle/input", cache=None):
    """Liên kết best/ của kernel nguồn vào cache HF dưới đúng tên + revision đã đăng HF private.

    Mọi file trong `spec["files"]` phải khớp sha256 (cùng receipt publish_model.py); trả thư mục
    output của kernel nguồn (cha của best/) để không nhầm là phiên trước khi resume.
    """
    hits = [p.parent for p in Path(root).rglob("best/model.safetensors")]
    if len(hits) != 1:
        raise FileNotFoundError(f"cần đúng một best/ của kernel nguồn, thấy {hits}")
    source = hits[0]
    cache = Path(cache or os.environ["HF_HUB_CACHE"])
    folder = cache / ("models--" + spec["name"].replace("/", "--"))
    target = folder / "snapshots" / spec["revision"]
    for name, entry in spec["files"].items():
        path = source / name
        if not path.is_file() or sha_file(path) != entry["sha256"]:
            raise ValueError(f"best/ của kernel nguồn khác bản HF đã đăng: {name}")
        dest = target / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            dest.symlink_to(path)
    (folder / "refs").mkdir(parents=True, exist_ok=True)
    (folder / "refs/main").write_text(spec["revision"])
    return source.parent


def find_init_best(root="/kaggle/input"):
    """`best/` duy nhất của kernel nguồn (kernel_sources) làm trọng số khởi tạo, không qua HF."""
    hits = [p.parent for p in Path(root).rglob("best/model.safetensors")]
    if len(hits) != 1:
        raise FileNotFoundError(f"cần đúng một best/ của kernel nguồn, thấy {hits}")
    return hits[0]


def sha_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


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
        str(STAGE),
        "--data-root",
        str(DATA_ROOT),
    ]
    from labor_law_rag.training.config import load_config

    data = load_config(CODE / "configs/training/dense" / RUN["config"])[0].data
    extra_input = data.extra_dev or data.pairs_extra or data.dev_pipeline
    if extra_input is not None:
        args += ["--extra-dev-root", str(find_extra_dev_root(extra_input))]
    if RUN.get("max_steps") is not None:
        args += ["--max-steps", str(RUN["max_steps"])]
    if RUN.get("time_budget_hours") is not None:
        args += ["--time-budget-hours", str(RUN["time_budget_hours"])]
    init_source = None
    if RUN.get("init_model"):
        spec = RUN["init_model"]
        cfg = load_config(CODE / "configs/training/dense" / RUN["config"])[0]
        if (cfg.model.name, cfg.model.revision) != (spec["name"], spec["revision"]):
            raise ValueError("model của YAML khác checkpoint khởi tạo")
        init_source = bind_init_model(spec)
        log("init_model", model={k: spec[k] for k in ("name", "revision")}, source=str(init_source))
    init_best = None
    if RUN.get("init_best"):
        if init_source is not None:
            raise ValueError("init_model và init_best loại trừ nhau")
        init_best = find_init_best()
        init_source = init_best.parent
        log("init_best", kernel=RUN["init_best"]["kernel"], source=str(init_best))
    resume = previous_output(exclude=init_source)
    check_resume(resume, RUN.get("expect_resume", False))
    if resume is not None:
        args += ["--resume-from", str(resume)]
    elif init_best is not None:
        args += ["--init-from", str(init_best)]
    log("train_start", args=args, resume_from=str(resume) if resume else None)
    STATE["phase"] = "TRAIN"
    try:
        train_main(args)
    finally:
        log("publish", **publish(STAGE, FINAL))
    log("train_end")


# ---------------------------------------------------------------------------------------------
# MODE=mine (19/11/2026): ứng viên negative cho LLM rà false negative (`training/neg_candidates.py`)


def run_mine():
    import torch

    from labor_law_rag.training.dense import _sha256
    from labor_law_rag.training.neg_candidates import mine

    if not torch.cuda.is_available():
        raise RuntimeError("MODE=mine cần GPU")
    STATE["phase"] = "MINE"
    info = environment()
    log("env", **info)
    freeze_sha = _sha256(DATA_ROOT / "FREEZE.json")
    if freeze_sha != RUN["freeze_sha256"]:
        raise ValueError(f"FREEZE.json lệch: {freeze_sha} khác {RUN['freeze_sha256']}")
    freeze = json.loads((DATA_ROOT / "FREEZE.json").read_text(encoding="utf-8"))["files"]
    for rel in ("train/pairs.jsonl", "corpus/logical_retrieval_units.jsonl"):
        if _sha256(DATA_ROOT / rel) != freeze[rel]["sha256"]:
            raise ValueError(f"lệch sha256 so với FREEZE.json: {rel}")
    result = mine(DATA_ROOT, Path("/kaggle/working/mine"), RUN["dense_k"], RUN["budget"], log)
    write_json(
        "mine_receipt.json",
        {
            "status": "COMPLETED",
            "run": RUN,
            "freeze_sha256": freeze_sha,
            "code_commit": CODE_COMMIT,
            "payload_sha256": PAYLOAD_SHA,
            "environment": info,
            **result,
        },
    )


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
        {
            "check": run_check,
            "memprobe": run_memprobe,
            "vramdiag": run_vramdiag,
            "train": run_train,
            "mine": run_mine,
        }[RUN["mode"]]()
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
