"""Mã hóa ALQAC bằng nhiều kernel Kaggle CPU song song cho một model embedding (không cần GPU).

Ba bước, mỗi bước một lệnh con (chạy từ gốc repo):
  make   sinh kernel private cho một model: shard văn bản và shard câu hỏi (dữ liệu nhúng trong mã kernel, không tạo dataset)
  drive  đẩy kernel (tối đa 5 phiên CPU đồng thời mỗi tài khoản), tải đầu ra khi COMPLETE; chạy lại thì tiếp tục
  merge  gộp đầu ra vào cache của `eval_external.py` (emb_<model>_<năm>.npy, qemb_<model>_<tập>.npy)
Rồi chạy `eval_external.py --models <model>` (dùng cache, không nạp model). Token lấy từ ~/.kaggle/access_tokenN, không in ra.
Đầu ra và trạng thái nằm ở artifacts/runs/expand/alqac_cpu_shards_2026-11-18/<model>/.
"""

import argparse
import base64
import collections
import gzip
import json
import os
import subprocess
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
# Hai bộ ngoài dùng chung kernel: `--dataset alqac` (mặc định) hoặc `--dataset vmteb` (25/11/2026, corpus 62.643 Điều, một tập câu hỏi)
PROFILES = {
    "alqac": {
        "data": ROOT / "data/processed/official_v2/external_alqac_2026-11-18",
        "eval": ROOT / "artifacts/runs/expand/external_alqac_eval_2026-11-18",
        "work": ROOT / "artifacts/runs/expand/alqac_cpu_shards_2026-11-18",
        "corpus": {y: f"corpus_ALQAC_{y}.jsonl" for y in ("2023", "2024", "2025")},
        "sets": (
            "alqac2023_public",
            "alqac2023_private",
            "alqac2024_public",
            "alqac2024_private",
            "alqac2025_private",
            "alqac2025_train",
        ),
        "slug": "tlcn-alqac",
    },
    "vmteb": {
        "data": ROOT / "data/processed/official_v2/external_vmteb_2026-11-25",
        "eval": ROOT / "artifacts/runs/expand/external_vmteb_eval_2026-11-25",
        "work": ROOT / "artifacts/runs/expand/vmteb_cpu_shards_2026-11-25",
        "corpus": {"all": "corpus_VMTEB_all.jsonl"},
        "sets": ("vmteb",),
        "slug": "tlcn-vmteb",
    },
}
DATA: Path | None = None
EVAL: Path | None = None
WORK: Path | None = None  # gán theo --dataset trong main()
CORPUS_FILES: dict = {}
SLUG_PREFIX = ""
OWNERS = [
    "luphuc",
    "phctontrn",
    "llllluuuuu",
    "mefixbugswith",
    "minh0810",
    "n2min43",
]  # access_token1..6
LIMIT = 5  # phiên CPU đồng thời tối đa mỗi tài khoản (Kaggle)
INSTRUCT = "Instruct: Given a Vietnamese legal question, retrieve the legal articles that answer it\nQuery: "
MODELS = {  # tên -> (id, revision đã xác minh, tiền tố tài liệu, tiền tố câu hỏi)
    # revision lấy từ results.json của lượt ALQAC (cùng revision để hai bộ ngoài so được với nhau)
    "bge-m3": ("BAAI/bge-m3", "5617a9f61b028005a4858fdac845db406aefb181", "", ""),
    "aiteamvn": (
        "AITeamVN/Vietnamese_Embedding",
        "dea33aa1ab339f38d66ae0a40e6c40e0a9249568",
        "",
        "",
    ),
    "qwen3-0.6b": (
        "Qwen/Qwen3-Embedding-0.6B",
        "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
        "",
        INSTRUCT,
    ),
    "harrier-0.6b": (
        "microsoft/harrier-oss-v1-0.6b",
        "f9b9dc8d367d443f2479d27aa5d8d2850c0774ee",
        "",
        INSTRUCT,
    ),
}
# Model fine-tune lưu ở output của một kernel (không có trên HF): kernel_sources gắn output vào /kaggle/input, `KERNEL_BEST` tìm đúng một best/.
KERNEL_MODELS = {
    "p1_r9_step360": {
        "source": "phctontrn/tlcn-p1-v2r9ab-10ep-s11-lr1e5-t0p02",  # best/ = bước 360 (khóa bằng best.step khi chấm test_b)
        # 25/11/2026: kiểm lại cả sáu tài khoản đều đọc được kernel nguồn
        "owners": ["luphuc", "phctontrn", "llllluuuuu", "mefixbugswith", "minh0810", "n2min43"],
    }
}
# sha256 theo meta xếp hạng dense của bước 360
MODELS["p1_r9_step360"] = (
    "KERNEL_BEST",
    "17b9dfefdd9206d77bd5cee950dc60bf017fac161a351eb200d26bc8fdecd0e8",
    "",
    "",
)
# C1-mmBERT bước 450 đã chuyển sang dataset private (25/11/2026); với KERNEL_BEST, trường revision là sha256 của model.safetensors cần khớp
KERNEL_MODELS["mmbert_r9_step450"] = {
    "dataset": "phctontrn/tlcn-mmbert-r9-step450",
    "owners": ["luphuc", "phctontrn", "llllluuuuu", "mefixbugswith", "minh0810", "n2min43"],
}
MODELS["mmbert_r9_step450"] = (
    "KERNEL_BEST",
    "5f49f53887b6f3f99d0f4745b50882f268069341a6afdcdb4c4fd811e7006e41",
    "",
    "",
)
SETS: tuple = ()
KERNEL = """import base64, gzip, json, os, time
import numpy as np
import torch
torch.set_num_threads(os.cpu_count())
from sentence_transformers import SentenceTransformer
rows = json.loads(gzip.decompress(base64.b64decode(DATA)).decode("utf-8"))
if MODEL_ID == "KERNEL_BEST":
    from pathlib import Path
    hits = list(Path("/kaggle/input").rglob("best/model.safetensors"))
    assert len(hits) == 1, hits
    if REVISION:
        import hashlib
        got = hashlib.sha256(hits[0].read_bytes()).hexdigest()
        assert got == REVISION, ("sha256 model không khớp", got)
        print("[model] sha256 khớp", got[:16], flush=True)
    MODEL_ID, REVISION = str(hits[0].parent), None
model = SentenceTransformer(MODEL_ID, revision=REVISION, device="cpu")
model.max_seq_length = 512
texts = [r[2] for r in rows]
order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
out = np.zeros((len(texts), model.get_sentence_embedding_dimension()), dtype=np.float32)
t0 = time.time()
for start in range(0, len(order), 8):
    idx = order[start:start + 8]
    out[idx] = model.encode([texts[i] for i in idx], batch_size=8, normalize_embeddings=True)
    print(f"[embed] {start + len(idx)}/{len(order)} {time.time() - t0:.0f}s", flush=True)
os.makedirs("/kaggle/working/out", exist_ok=True)
np.save("/kaggle/working/out/emb.npy", out)
json.dump([[r[0], r[1]] for r in rows], open("/kaggle/working/out/ids.json", "w"))
print("xong", time.time() - t0, flush=True)
"""


def kaggle(owner: str, *args: str, timeout: int = 300) -> str:
    token = (Path.home() / f".kaggle/access_token{OWNERS.index(owner) + 1}").read_text().strip()
    try:
        done = subprocess.run(
            ["kaggle", *args],
            env=dict(os.environ, KAGGLE_API_TOKEN=token),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return "TIMEOUT"
    return (done.stdout + done.stderr).strip()


def _require_path(value: Path | None, name: str) -> Path:
    if value is None:
        raise RuntimeError(f"Chưa khởi tạo đường dẫn {name} theo --dataset")
    return value


def corpus_rows() -> tuple[list, dict]:
    """Văn bản đã khử trùng (2023 và 2024 cùng nội dung) và kích thước từng corpus, theo dạng (năm, chỉ số, văn bản)."""
    data_dir = _require_path(DATA, "DATA")
    corpora = {
        y: [json.loads(x) for x in (data_dir / name).read_text("utf-8").splitlines()]
        for y, name in CORPUS_FILES.items()
    }
    signature = {y: tuple((u["key"], u["text"]) for u in c) for y, c in corpora.items()}
    keep = [y for y in corpora if all(signature[y] != signature[z] for z in corpora if z < y)]
    return [(y, i, u["text"]) for y in keep for i, u in enumerate(corpora[y])], {
        y: len(corpora[y]) for y in keep
    }


def make(args: argparse.Namespace) -> None:
    data_dir = _require_path(DATA, "DATA")
    work_dir = _require_path(WORK, "WORK")
    model_id, revision, dprefix, qprefix = MODELS[args.model]
    docs, _ = corpus_rows()
    jobs = {}
    for i in range(args.doc_shards):
        jobs[f"{SLUG_PREFIX}-{args.model}-d{i:02d}".replace(".", "").replace("_", "-")] = [
            (y, n, dprefix + t) for y, n, t in docs[i :: args.doc_shards]
        ]
    queries = []
    for name in SETS:
        qs = [
            json.loads(x)
            for x in (data_dir / f"queries_{name}.jsonl").read_text("utf-8").splitlines()
        ]
        queries += [(f"q:{name}", i, qprefix + q["query"]) for i, q in enumerate(qs)]
    for i in range(args.query_shards):
        jobs[f"{SLUG_PREFIX}-{args.model}-q{i:02d}".replace(".", "").replace("_", "-")] = queries[
            i :: args.query_shards
        ]
    folder_root = work_dir / args.model / "kernels"
    spec = KERNEL_MODELS.get(args.model, {})
    owners = spec.get("owners", OWNERS)
    for k, (slug, rows) in enumerate(jobs.items()):
        blob = base64.b64encode(
            gzip.compress(json.dumps(rows, ensure_ascii=False).encode("utf-8"))
        ).decode()
        code = f"DATA = {blob!r}\nMODEL_ID = {model_id!r}\nREVISION = {revision!r}\n{KERNEL}"
        compile(code, "kernel.py", "exec")
        folder = folder_root / slug
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "kernel.py").write_text(code, encoding="utf-8")
        meta = {
            "id": f"{owners[k % len(owners)]}/{slug}",
            "title": slug,
            "code_file": "kernel.py",
            "language": "python",
            "kernel_type": "script",
            "is_private": True,
            "enable_gpu": False,
            "enable_internet": True,
            "dataset_sources": [spec["dataset"]] if "dataset" in spec else [],
            "kernel_sources": [spec["source"]] if "source" in spec else [],
            "competition_sources": [],
        }
        (folder / "kernel-metadata.json").write_text(
            json.dumps(meta, indent=2) + "\n", encoding="utf-8"
        )
    print(f"đã sinh {len(jobs)} kernel ở {folder_root}")


def drive(args: argparse.Namespace) -> None:
    base = _require_path(WORK, "WORK") / args.model
    kernels, outs, state_file = base / "kernels", base / "outs", base / "state.json"
    state = json.loads(state_file.read_text()) if state_file.exists() else {}
    for slug in sorted(p.name for p in kernels.iterdir()):
        state.setdefault(slug, "pending")
    outs.mkdir(exist_ok=True)
    owner_of = {
        s: json.loads((kernels / s / "kernel-metadata.json").read_text())["id"].split("/")[0]
        for s in state
    }
    while True:
        active = collections.Counter()
        for slug, st in sorted(state.items()):
            if st != "pushed":
                continue
            owner = owner_of[slug]
            text = kaggle(owner, "kernels", "status", f"{owner}/{slug}", timeout=90)
            if "COMPLETE" in text:
                (outs / slug).mkdir(exist_ok=True)
                kaggle(owner, "kernels", "output", f"{owner}/{slug}", "-p", str(outs / slug))
                state[slug] = "downloaded" if list((outs / slug).rglob("emb.npy")) else "no_output"
            elif "KernelWorkerStatus.ERROR" in text or "KernelWorkerStatus.CANCEL" in text:
                # chỉ nhận trạng thái do Kaggle trả; lỗi mạng hoặc API (chuỗi có "ERROR") không phải kernel lỗi (25/11/2026)
                state[slug] = "error"
            else:
                active[owner] += 1
        for slug, st in sorted(state.items()):
            owner = owner_of[slug]
            if (
                st == "pending"
                and active[owner] < LIMIT
                and "successfully" in kaggle(owner, "kernels", "push", "-p", str(kernels / slug))
            ):
                state[slug] = "pushed"
                active[owner] += 1
        state_file.write_text(json.dumps(state, indent=1))
        print(time.strftime("%H:%M:%S"), dict(collections.Counter(state.values())), flush=True)
        if all(v in ("downloaded", "error", "no_output") for v in state.values()):
            return
        time.sleep(90)


def merge(args: argparse.Namespace) -> None:
    data_dir = _require_path(DATA, "DATA")
    eval_dir = _require_path(EVAL, "EVAL")
    work_dir = _require_path(WORK, "WORK")
    _, sizes = corpus_rows()
    qsizes = {
        s: len((data_dir / f"queries_{s}.jsonl").read_text("utf-8").splitlines()) for s in SETS
    }
    docs, queries, seen = {}, {}, collections.Counter()
    for folder in sorted((work_dir / args.model / "outs").iterdir()):
        emb_files, id_files = list(folder.rglob("emb.npy")), list(folder.rglob("ids.json"))
        if not emb_files or not id_files:
            continue
        emb, ids = np.load(emb_files[0]), json.loads(id_files[0].read_text())
        for vector, (kind, idx) in zip(emb, ids, strict=True):
            if kind.startswith("q:"):
                queries.setdefault(
                    kind[2:], np.zeros((qsizes[kind[2:]], emb.shape[1]), np.float32)
                )[idx] = vector
            else:
                docs.setdefault(kind, np.zeros((sizes[kind], emb.shape[1]), np.float32))[idx] = (
                    vector
                )
            seen[kind] += 1
    for year, matrix in docs.items():
        print(f"corpus {year}: {seen[year]}/{sizes[year]}")
        if seen[year] == sizes[year]:
            np.save(eval_dir / f"emb_{args.model}_{year}.npy", matrix)
    for name, matrix in queries.items():
        print(f"câu hỏi {name}: {seen['q:' + name]}/{qsizes[name]}")
        if seen["q:" + name] == qsizes[name]:
            np.save(eval_dir / f"qemb_{args.model}_{name}.npy", matrix)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name, fn in (("make", make), ("drive", drive), ("merge", merge)):
        p = sub.add_parser(name)
        p.add_argument("--model", choices=list(MODELS), required=True)
        p.add_argument("--dataset", choices=list(PROFILES), default="alqac")
        if name == "make":
            p.add_argument("--doc-shards", type=int, default=50)
            p.add_argument("--query-shards", type=int, default=10)
        p.set_defaults(fn=fn)
    args = parser.parse_args()
    global DATA, EVAL, WORK, SETS, CORPUS_FILES, SLUG_PREFIX
    profile = PROFILES[args.dataset]
    DATA, EVAL, WORK = profile["data"], profile["eval"], profile["work"]
    SETS, CORPUS_FILES, SLUG_PREFIX = profile["sets"], profile["corpus"], profile["slug"]
    _require_path(EVAL, "EVAL").mkdir(parents=True, exist_ok=True)
    args.fn(args)


if __name__ == "__main__":
    main()
