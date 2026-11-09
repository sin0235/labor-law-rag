"""Chạy P1 (C1 với dense là checkpoint BGE-M3 fine-tune seed 11, lr 1e-5, temperature 0,05) trên Kaggle GPU.

Cùng khung với eval_full/run_eval.py và eval_q2_notrain (cùng corpus, graph, reranker, budget, mốc 2026-09-04). B0 và
C1 chuẩn nằm ở lượt eval_full; ở đây chỉ chạy hệ thống P1. Dừng ngay nếu 5 câu đầu đều RUN_FAILURE.

Mặc định chỉ 178 câu PRIMARY_OFFICIAL_QA; đặt biến môi trường EVAL_LEGACY=1 để thêm hai panel phụ cũ.
Mỗi (system, query_id) ghi một dòng vào results.jsonl ngay khi xong; chạy lại trong cùng /kaggle/working
sẽ bỏ qua dòng đã có. Lỗi giữ nguyên thành RUN_FAILURE, không bỏ câu.
"""

import gzip
import hashlib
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

PACKAGES = [
    "numpy==2.0.2",
    "bm25s==0.3.11",
    "transformers==4.51.3",
    "sentence-transformers==5.7.0",
    "huggingface-hub==0.30.2",
]
PROJECT = Path(
    "/kaggle/temp/fair_eval_v30_provision_scope/project"
)  # path tuyệt đối đã ghi trong manifest index
C1_INDEX = "artifacts/indexes/expand/fair_eval_v48_data_repair/c1"
B0_INDEX = "artifacts/indexes/expand/fair_eval_rebuild_v31_stage3_20261024/b0"
GRAPH = "artifacts/runs/expand/fair_eval_2026-10-24_v31/original_278/review_repair_v48/prepared_data_native/graph"
RERANKER = ("BAAI/bge-reranker-v2-m3", "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e", ["*.json", "*.model", "*.safetensors"])
# Tokenizer context đã khóa của B0/C1 (chỉ file tokenizer, không tải trọng số 8B).
CONTEXT_TOKENIZER = ("Qwen/Qwen3-8B-AWQ", "4da05a8edb55c6046cce958586c33b61da07bb79", ["*.json", "merges.txt", "vocab.json"])
BASE_ENCODER = (
    "BAAI/bge-m3", "5617a9f61b028005a4858fdac845db406aefb181",
    ["*.json", "*.model", "pytorch_model.bin"],
)
BASE_ENCODER_WEIGHTS_SHA256 = "b5e0ce3470abf5ef3831aa1bd5553b486803e83251590ab7ff35a117cf6aad38"
P1_MODEL = {"name": "sin0235/tlcn-p1-bge-m3-luna-v4-s11-step580", "revision": "f20ae7fc69fdbcfb37941b8f8bd44f3b6180ed26"}
AS_OF = "2026-09-04"
BUDGET = 4096
OUT = Path("/kaggle/working/out")
STARTED = time.monotonic()
STATE = {"phase": "START", "done": 0, "failed": 0}
FREEZE_SHA256 = "e36af358099c8f57c357d5df900e450517fa2dc2ab1d89702853b6c2a578d147"
LINEAGE_REPO = "sin0235/tlcn-c1-v49-runtime-lineage"
LINEAGE_REVISION = "6b0394f4260c0599cd97ddf6ffd077449ad5844a"
LINEAGE_SHA256 = "ea1b762f641e0a679d2ec8e5118f60cfc2739608f32cd1da803b3a14f68c90f8"
LINEAGE_ARCHIVE = Path("/kaggle/temp/graph_lineage_v49.tar.gz")
SMOKE_IDS = (
    "official-qa:48bb546c50d0cef3e4ef",
    "official-qa:4660ebf67f76101f7492",
    "official-qa:a3e02a0bc3f597407d6b",
)
EXPECTED_HAS_VERSION = 25648
BASELINE_EXPECTED = {'B0': {'official-qa:48bb546c50d0cef3e4ef': '4eb7d58df34ebf8c6860d0f242ce72575217f1c6fa1d206c085c50f81a6630a8', 'official-qa:4660ebf67f76101f7492': 'e3505c6958332f780b7739cd6a86b4d9615add74cdca33aade4537bb42bdb098', 'official-qa:a3e02a0bc3f597407d6b': '7b29b18123c0e0648ab27233f2a58745f80747b5d0496628fedac507c690f9cf'}, 'C1': {'official-qa:48bb546c50d0cef3e4ef': 'b4c29438355548c0524785e7b727155949dc6548825806a630b5384d10e71dab', 'official-qa:4660ebf67f76101f7492': '63b5db7d0cef00e128559ba257c540060fe8860c5eaa453f52783a918ea4ce97', 'official-qa:a3e02a0bc3f597407d6b': '40266c7876eb96565d6d2a754602f125be84420a2f9061d3ac2372be583ac4f4'}}


def sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()

P1_NAME = P1_MODEL["name"]
P1_SHA = P1_MODEL["revision"]
P1_WEIGHTS_SHA256 = "f86a682b25b297a6cb6f83fb36380bbf13dfa045c1fc3830ed219e5bd64b0911"


def use_offline_hf_cache(prefetch=()):
    """Nạp checkpoint P1 từ bộ nhớ đệm HF trong dataset private, không cần token và không gọi mạng.

    Dataset chứa hub/models--<owner>--<repo>/{refs/main,snapshots/<sha>/...}. Chép sang /kaggle/temp
    (input chỉ đọc) rồi bật chế độ offline để SentenceTransformer(name, revision=sha) dùng đúng snapshot.
    """
    folder = "models--" + P1_NAME.replace("/", "--")
    hits = [p for p in Path("/kaggle/input").rglob(folder) if (p / "snapshots" / P1_SHA).is_dir()]
    if len(hits) != 1:
        raise FileNotFoundError(f"không xác định được cache checkpoint P1: {hits}")
    weights = hits[0] / "snapshots" / P1_SHA / "model.safetensors"
    if sha(weights) != P1_WEIGHTS_SHA256:
        raise ValueError("model.safetensors của P1 lệch checksum đã ghi")
    cache_root = Path("/kaggle/temp/hf/hub")
    target = cache_root / folder
    shutil.copytree(hits[0], target, symlinks=False, dirs_exist_ok=True)
    cache = {"HF_HOME": str(cache_root.parent), "HF_HUB_CACHE": str(cache_root)}
    # Tải sẵn các model công khai (reranker) vào cùng cache khi còn online, trong tiến trình con để
    # huggingface_hub của tiến trình chính đọc cờ offline lúc import.
    for name, revision, patterns in prefetch:
        subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import json, sys; from huggingface_hub import snapshot_download;"
                    "snapshot_download(sys.argv[1], revision=sys.argv[2],"
                    " allow_patterns=json.loads(sys.argv[3]))"
                ),
                name,
                revision,
                json.dumps(patterns),
            ],
            check=True,
            env={**os.environ, **cache},
        )
        if name == BASE_ENCODER[0]:
            weights = cache_root / "models--BAAI--bge-m3" / "snapshots" / revision / "pytorch_model.bin"
            if not weights.is_file() or sha(weights) != BASE_ENCODER_WEIGHTS_SHA256:
                raise ValueError("cache BGE-M3 thiếu hoặc sai checksum pytorch_model.bin")
    os.environ.update(cache, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    return target


def log(stage, **fields):
    event = {"stage": stage, "elapsed_s": round(time.monotonic() - STARTED), **fields}
    print(json.dumps(event, ensure_ascii=False), flush=True)
    with (OUT / "progress.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(event, ensure_ascii=False) + "\n")


def find_root():
    hits = [
        p.parent.parent
        for p in Path("/kaggle/input").rglob("MANIFEST.json")
        if p.parent.name == "corpus"
    ]
    if len(hits) != 1 or not (hits[0] / "runtime/code/src").is_dir():
        raise FileNotFoundError(f"không xác định được gói dữ liệu: {hits}")
    return hits[0]


def read_rows(path):
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def compact(result, metadata_rows):
    """Chiếu kết quả thô sang khóa Điều (scorer đọc được ngay) và bỏ phần nặng.

    Bản đầy đủ nằm trong traces.jsonl.gz; một dòng C1 thô nặng khoảng 38 MB.
    """
    from labor_law_rag.evaluation.source_runtime import _retrieval_keys

    events = [
        {"stage": stage, "candidates": result.get(field, [])}
        for stage, field in (("RRF", "fused_candidates"), ("RERANKER", "reranked_candidates"))
    ]
    heavy = {
        "eligibility",
        "applicability",
        "evidence_packet",
        "channels",
        "fused_candidates",
        "reranked_candidates",
    }
    seeds = {r["source_entity_id"] for r in result.get("fused_candidates", [])}
    admitted = {r["source_entity_id"] for r in result.get("reranked_candidates", [])}
    slim = {k: v for k, v in result.items() if k not in heavy}
    slim["graph_added_source_ids"] = sorted(admitted - seeds)
    slim["seed_removed_source_ids"] = sorted(seeds - admitted)
    return slim, _retrieval_keys(events, metadata_rows)


def overlay(src, dst):
    shutil.copytree(src, dst, dirs_exist_ok=True)


def download_lineage():
    hits = list(Path("/kaggle/input").rglob("graph_lineage_v49.tar.bin"))
    if len(hits) != 1 or sha(hits[0]) != LINEAGE_SHA256:
        raise ValueError("Thiếu hoặc sai companion graph lineage")
    LINEAGE_ARCHIVE.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(hits[0], LINEAGE_ARCHIVE)


def verify_package(root):
    """Kiểm đúng freeze và toàn bộ file corpus/runtime/eval trước khi dùng."""
    if sha(root / "FREEZE.json") != FREEZE_SHA256:
        raise ValueError("gói dữ liệu khác freeze đã khóa")
    freeze = json.loads((root / "FREEZE.json").read_text())
    entries = {
        name: entry
        for name, entry in freeze["files"].items()
        if name.startswith(("corpus/", "runtime/", "eval/"))
    }
    for name, entry in entries.items():
        if not (root / name).is_file() or sha(root / name) != entry["sha256"]:
            raise ValueError(f"gói thiếu hoặc lệch checksum: {name}")
    log("package_verified", files=len(entries), freeze_sha256=FREEZE_SHA256)


def stage(root):
    """Giữ nguyên graph manifest, khôi phục và kiểm đủ mọi input đã khai báo."""
    overlay(root / "corpus/data", PROJECT / "data")
    overlay(root / "corpus/artifacts", PROJECT / "artifacts")
    overlay(root / "runtime/b0_src", PROJECT)
    overlay(root / "runtime/b0_index", PROJECT / B0_INDEX)
    (PROJECT / "pyproject.toml").write_text("", encoding="utf-8")
    manifest = PROJECT / GRAPH / "manifest.json"
    original_hash = sha(manifest)
    graph = json.loads(manifest.read_text(encoding="utf-8"))
    allowed = {Path(name).relative_to(PROJECT).as_posix() for name in graph["input_hashes"]}
    with tarfile.open(LINEAGE_ARCHIVE) as archive:
        for member in archive:
            if not member.isfile() or member.name not in allowed:
                raise ValueError(f"archive có mục ngoài lineage: {member.name}")
            target = PROJECT / member.name
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as source, target.open("wb") as sink:
                shutil.copyfileobj(source, sink)
    for name, digest in graph["input_hashes"].items():
        path = Path(name)
        if not path.is_relative_to(PROJECT) or not path.is_file() or sha(path) != digest:
            raise ValueError(f"thiếu hoặc sai input lineage: {name}")
    if sha(manifest) != original_hash:
        raise ValueError("graph manifest đã bị thay đổi")
    log("graph_lineage_verified", declared=len(graph["input_hashes"]), manifest_sha256=original_hash)
    overlay(root / "runtime/c1_index", PROJECT / C1_INDEX)


def check_graph(pipeline):
    graph = pipeline._load_content_graph()
    count = sum(edge.get("edge_type") == "HAS_VERSION" for edge in graph.edges.values())
    if count != EXPECTED_HAS_VERSION:
        raise RuntimeError(f"HAS_VERSION {count} khác {EXPECTED_HAS_VERSION}")
    return {"nodes": len(graph.nodes), "edges": len(graph.edges), "HAS_VERSION": count}


def native_preflight(root, graph_config, queries):
    """Nạp B0/C1 từ gói và giữ trace của các câu hồi quy trước khi thay dense."""
    import gc

    import torch

    from labor_law_rag.retrieval.b0_pipeline import B0Pipeline
    from labor_law_rag.retrieval.c1_pipeline import C1Pipeline

    smoke = [row for row in queries if row[1] in SMOKE_IDS]
    if len(smoke) != len(SMOKE_IDS):
        raise ValueError("thiếu câu preflight đã khóa")
    receipt = {"status": "RUNNING", "queries": [], "package_freeze_sha256": FREEZE_SHA256}
    with gzip.open(OUT / "preflight_traces.jsonl.gz", "wt", encoding="utf-8") as traces:
        for system in ("B0", "C1"):
            pipeline = (
                B0Pipeline(PROJECT / B0_INDEX, context_token_budget=BUDGET)
                if system == "B0"
                else C1Pipeline(
                    PROJECT / C1_INDEX,
                    graph_dir=PROJECT / GRAPH,
                    graph_config=graph_config,
                    context_token_budget=BUDGET,
                )
            )
            if system == "C1":
                receipt["graph"] = check_graph(pipeline)
            for panel, qid, question in smoke[:1] if system == "B0" else smoke:
                result = (
                    pipeline.retrieve(question, legal_as_of=AS_OF)
                    if system == "B0"
                    else pipeline.retrieve(question, mode="full", legal_as_of=AS_OF)
                )
                if not result.get("fused_candidates") or not result.get("reranked_candidates"):
                    raise RuntimeError(f"preflight không có trace retrieval: {system}/{qid}")
                row = {"system": system, "panel": panel, "query_id": qid, "result": result}
                traces.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
                _, keys = compact(result, read_rows(
                    PROJECT / (B0_INDEX if system == "B0" else C1_INDEX) / "metadata/metadata.jsonl"
                ))
                signature = hashlib.sha256(json.dumps(keys, sort_keys=True).encode()).hexdigest()
                expected = BASELINE_EXPECTED[system][qid]
                if signature != expected:
                    log("baseline_parity_failed", system=system, query_id=qid,
                        expected=expected, observed=signature)
                    raise RuntimeError(f"preflight khác kết quả B0/C1 đã khóa: {system}/{qid}")
                receipt["queries"].append({"system": system, "query_id": qid, "status": result["status"]})
                log("native_preflight_query", system=system, query_id=qid, status=result["status"])
            del pipeline
            gc.collect()
            torch.cuda.empty_cache()
    receipt["status"] = "PASSED"
    (OUT / "native_preflight_receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def load_queries(root):
    panels = [("PRIMARY_OFFICIAL_QA", root / "eval/primary_official_qa/queries.jsonl")]
    if os.environ.get("EVAL_LEGACY") == "1":
        panels += [
            ("LEGACY_FAIR_V32", root / "eval/legacy_fair_v32/queries.jsonl"),
            ("LEGACY_HOLDOUT_V1", root / "eval/legacy_holdout_v1/queries.jsonl"),
        ]
    rows = []
    for panel, path in panels:
        for line in path.open(encoding="utf-8"):
            if line.strip():
                row = json.loads(line)
                rows.append((panel, row["query_id"], row["question"]))
    return rows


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
        STATE["phase"] = "INSTALL"
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", *PACKAGES], check=True)
        root = find_root()
        verify_package(root)
        download_lineage()
        sys.path.insert(0, str(root / "runtime/code/src"))
        log("hf_cache", path=str(use_offline_hf_cache(prefetch=[RERANKER, CONTEXT_TOKENIZER, BASE_ENCODER])), model=P1_MODEL, reranker=RERANKER[:2], context_tokenizer=CONTEXT_TOKENIZER[:2])
        os.environ.update(USE_TF="0", USE_FLAX="0", TOKENIZERS_PARALLELISM="false")
        import torch

        if not torch.cuda.is_available():
            raise RuntimeError("eval chỉ chạy Kaggle GPU")
        log("env", gpus=[torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())])
        if torch.cuda.device_count() < 2:
            raise RuntimeError("cần T4 x2: push với --accelerator NvidiaTeslaT4")

        STATE["phase"] = "STAGE"
        stage(root)
        queries = load_queries(root)
        if len(queries) != 178 or len({(p, q) for p, q, _ in queries}) != 178:
            raise ValueError("panel chính phải có đúng 178 query_id duy nhất")
        queries.sort(key=lambda row: row[1] not in SMOKE_IDS)
        (OUT / "query_manifest.json").write_text(
            json.dumps({
                "model": P1_MODEL,
                "package_freeze_sha256": FREEZE_SHA256,
                "queries_sha256": sha(root / "eval/primary_official_qa/queries.jsonl"),
                "keys": [[panel, "P1", qid] for panel, qid, _ in queries],
            }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        log("staged", queries=len(queries))

        graph_config = json.loads(
            (root / "runtime/config/c1_full.json").read_text(encoding="utf-8")
        )
        STATE["phase"] = "NATIVE_PREFLIGHT"
        native_preflight(root, graph_config, queries)
        results = OUT / "results.jsonl"
        done = set()
        if results.exists():
            for line in results.open(encoding="utf-8"):
                row = json.loads(line)
                done.add((row["panel"], row["system"], row["query_id"]))

        def p1_bundle():
            hits = [
                p.parent
                for p in Path("/kaggle/input").rglob("provision_manifest.json")
                if p.parent.name == "c1_dense"
            ]
            if len(hits) != 1:
                raise FileNotFoundError(f"không xác định được bundle P1: {hits}")
            receipt = json.loads((hits[0].parent / "completion_receipt.json").read_text())
            if receipt["status"] != "FINISHED" or receipt["model"] != P1_MODEL:
                raise ValueError("receipt index khác checkpoint đã khóa")
            if receipt["package_freeze_sha256"] != FREEZE_SHA256:
                raise ValueError("index và eval khác freeze")
            for name, entry in receipt["files"].items():
                if sha(hits[0] / name) != entry["sha256"]:
                    raise ValueError(f"index lệch receipt: {name}")
            return hits[0]

        def load_c1(system):
            shutil.rmtree(PROJECT / C1_INDEX)  # thay bundle BGE-M3 bằng bundle P1
            shutil.copytree(p1_bundle(), PROJECT / C1_INDEX)
            return C1Pipeline(
                PROJECT / C1_INDEX,
                graph_dir=PROJECT / GRAPH,
                graph_config=graph_config,
                context_token_budget=BUDGET,
                dense_model=P1_MODEL,
            )

        import gc

        from labor_law_rag.retrieval.c1_pipeline import C1Pipeline

        STATE["phase"] = "RUN"
        with (
            results.open("a", encoding="utf-8") as sink,
            gzip.open(OUT / "traces.jsonl.gz", "at", encoding="utf-8", compresslevel=1) as traces,
        ):
            for system in ("P1",):
                log("load", system=system)
                c1 = load_c1(system)
                log("p1_graph_verified", **check_graph(c1))
                metadata = read_rows(PROJECT / C1_INDEX / "metadata/metadata.jsonl")
                for i, (panel, qid, question) in enumerate(queries, 1):
                    if (panel, system, qid) in done:
                        continue
                    t0 = time.monotonic()
                    row = {"panel": panel, "system": system, "query_id": qid}
                    try:
                        result = c1.retrieve(question, mode="full", legal_as_of=AS_OF)
                        if i <= len(SMOKE_IDS) and (
                            not result.get("fused_candidates") or not result.get("reranked_candidates")
                        ):
                            raise RuntimeError("preflight P1 không có trace retrieval đầy đủ")
                        traces.write(
                            json.dumps({**row, "result": result}, ensure_ascii=False, default=str)
                            + "\n"
                        )
                        slim, keys = compact(result, metadata)
                        row.update(run_status="COMPLETED", result=slim, retrieval=keys)
                        STATE["done"] += 1
                    except Exception as error:  # noqa: BLE001 - giữ lỗi trong mẫu số
                        row.update(
                            run_status="RUN_FAILURE",
                            error_type=type(error).__name__,
                            error=str(error),
                            traceback=traceback.format_exc(limit=6),
                            retrieval={"pre_rerank": [], "post_rerank": []},
                        )
                        STATE["failed"] += 1
                    row["latency_s"] = round(time.monotonic() - t0, 2)
                    sink.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
                    sink.flush()
                    log(
                        "query",
                        n=i,
                        of=len(queries),
                        system=system,
                        query_id=qid,
                        status=row["run_status"],
                        latency_s=row["latency_s"],
                    )
                    if i <= len(SMOKE_IDS) and row["run_status"] == "RUN_FAILURE":
                        raise RuntimeError(f"preflight P1 thất bại: {qid}")
                    if i == len(SMOKE_IDS):
                        (OUT / "p1_preflight_receipt.json").write_text(
                            json.dumps({"status": "PASSED", "model": P1_MODEL,
                                        "query_ids": [r[1] for r in queries[:len(SMOKE_IDS)]],
                                        "graph": check_graph(c1)}) + "\n"
                        )
                        log("p1_preflight_passed", queries=len(SMOKE_IDS))
                        if os.environ.get("EVAL_SMOKE_ONLY") == "1":
                            STATE["phase"] = "PREFLIGHT_FINISHED"
                            (OUT / "smoke_completion_receipt.json").write_text(
                                json.dumps({
                                    "status": "PASSED", "scope": "END_TO_END_PREFLIGHT_ONLY",
                                    "queries": len(SMOKE_IDS), "model": P1_MODEL,
                                    "code_sha256": sha(__file__),
                                    "package_freeze_sha256": FREEZE_SHA256,
                                    "base_encoder": BASE_ENCODER[:2],
                                    "base_encoder_weights_sha256": BASE_ENCODER_WEIGHTS_SHA256,
                                    "responsible_person": "Trần Phúc Toàn",
                                }, ensure_ascii=False, indent=2) + "\n"
                            )
                            return
                    if STATE["done"] == 0 and STATE["failed"] >= 5:
                        raise RuntimeError("5 câu đầu đều RUN_FAILURE")
                del c1
                gc.collect()
                torch.cuda.empty_cache()
        STATE["phase"] = "FINISHED"
        (OUT / "completion_receipt.json").write_text(
            json.dumps(
                {
                    "status": "FINISHED",
                    "queries": len(queries),
                    "completed": STATE["done"],
                    "failed": STATE["failed"],
                    "as_of": AS_OF,
                    "budget": BUDGET,
                    "model": P1_MODEL,
                    "code_sha256": sha(__file__),
                    "package_freeze_sha256": sha(root / "FREEZE.json"),
                    "lineage": {"repo": LINEAGE_REPO, "revision": LINEAGE_REVISION,
                                "archive_sha256": LINEAGE_SHA256},
                    "query_manifest_sha256": sha(OUT / "query_manifest.json"),
                    "results_sha256": sha(results),
                    "traces_sha256": sha(OUT / "traces.jsonl.gz"),
                    "responsible_person": "Trần Phúc Toàn",
                },
                indent=2,
            )
        )
    except BaseException:
        (OUT / "failure_receipt.json").write_text(
            json.dumps(
                {"status": "FAILED", "phase": STATE["phase"], "traceback": traceback.format_exc()},
                indent=2,
            )
        )
        raise
    finally:
        stop.set()


if __name__ == "__main__":
    os.environ["EVAL_SMOKE_ONLY"] = "1"
    main()
