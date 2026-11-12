"""Ghép câu train/dev (Q&A chính thức + câu tổng hợp đã lọc) và mining ứng viên negative trên corpus C1 v49.

BM25 đọc thẳng native index sparse C1 bằng bm25s với đúng tokenizer của runtime; checksum file native
được đối chiếu với sparse_manifest (BM25Retriever kiểm path tuyệt đối /kaggle/temp của lượt dựng nên
không dùng được ngoài Kaggle; không nới phép kiểm đó). Ứng viên còn qua bước lọc false negative bằng
BGE-M3 zero-shot trên Kaggle trước khi thành train_pairs.jsonl.
"""

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

import bm25s
from filter_synthetic import protected_questions  # cùng thư mục, script dir nằm trong sys.path

from labor_law_rag.evaluation import train_mining as tm
from labor_law_rag.evaluation.cohort import near_duplicate_pairs
from labor_law_rag.evaluation.cohort_sources import normalized

ROOT = Path(__file__).resolve().parents[4]
INPUTS = ROOT / "data/processed/expand/training/official_qa_train_inputs_2026-11-01_v2"
SRC_LABELS = ROOT / "data/processed/expand/evaluation/official_qa_source_2026-11-01_v1/labels.jsonl"
UNITS_SHA = "03e73f258fbc2f534cf4f402f0d0c092935ad87cddc5f763ae4550a34571bbed"
META_SHA = "8d561bb1a29bbb1b2a5e92f97b84123501c35ea4b4ef42f42e97ee2be9762b1b"
K_LEX, K_STRUCT, K_DENSE = 8, 4, 8
# Unit phụ lục/biểu mẫu và dòng chữ ký: không bao giờ là positive (0 positive train), BM25 kéo lên vì từ chung
# ("người lao động", "đơn") và qua được ngưỡng false negative vì xa positive về ngữ nghĩa; làm negative dễ chiếm chỗ.
FORM_TOKENS = {"APPENDIX", "FORM", "FORM_FIELD", "FORM_PART", "FORM_OPTION"}
SIGNATURE = re.compile(r"\(\s*[Kk]ý[^)]{0,40}(họ tên|họ và tên)[^)]*\)")
STRUCTURE = re.compile(r"^\[STRUCTURE\] (.+)$", re.MULTILINE)


def form_units(units):
    """unit_id của phụ lục/biểu mẫu (theo [STRUCTURE]) hoặc có dòng chữ ký kiểu "(Ký và ghi rõ họ tên)"."""
    out = set()
    for u in units:
        match = STRUCTURE.search(u.get("context_header") or u.get("retrieval_text") or "")
        tokens = {t.split(":")[0] for t in match.group(1).split(" > ")} if match else set()
        if tokens & FORM_TOKENS or SIGNATURE.search(u.get("text_raw") or ""):
            out.add(u["unit_id"])
    return out


SYNTHETIC_DEV_MOD = 20  # ~5% Điều có câu tổng hợp làm dev phụ, chọn bằng hash cố định
SCOPE_CONFIG = ROOT / "configs/evaluation/expand_cohort_2026-11-01_scope_v2.json"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rows(path):
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


def load_bm25(sparse_dir):
    manifest = json.loads((sparse_dir / "sparse_manifest.json").read_text())
    for name, digest in manifest["output_sha256"].items():
        if sha(sparse_dir / name) != digest:
            raise ValueError(f"Checksum sparse lệch: {name}")
    if manifest["inputs"]["logical_retrieval_units.jsonl"]["sha256"] != UNITS_SHA:
        raise ValueError("Sparse index không dựng từ units v49")
    tokenizer = json.loads((sparse_dir / "tokenizer.json").read_text())
    mapping = json.loads((sparse_dir / "row_id_to_unit_id.json").read_text())
    if mapping["row_ids"] != list(range(len(mapping["unit_ids"]))):
        raise ValueError("row_id_to_unit_id không liên tục")
    row_to_unit = mapping["unit_ids"]
    return bm25s.BM25.load(sparse_dir / "bm25"), tokenizer, row_to_unit


def bm25_scores(retriever, tokenizer, row_to_unit, query):
    terms = bm25s.tokenize(
        [query],
        lower=tokenizer["lower"],
        token_pattern=tokenizer["token_pattern"],
        stopwords=tokenizer.get("stopwords"),
        show_progress=False,
        return_ids=False,
    )[0]
    if not terms:
        return {}
    values = retriever.get_scores(terms)
    return {row_to_unit[i]: float(v) for i, v in enumerate(values) if v > 0}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--units", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--graph-edges", type=Path, required=True)
    parser.add_argument("--sparse-dir", type=Path, required=True)
    parser.add_argument("--synthetic", type=Path, help="synthetic_queries.jsonl đã lọc")
    parser.add_argument(
        "--extra-protected-queries",
        type=Path,
        nargs="*",
        default=[],
        help="jsonl có positives của dev phụ (SOURCE_QA); Điều của chúng được bảo vệ như dev",
    )
    parser.add_argument(
        "--dense-neighbors",
        type=Path,
        help="dense_neighbors.jsonl từ dense_mine.py (láng giềng BGE-M3 zero-shot toàn corpus); thêm N_DENSE",
    )
    parser.add_argument(
        "--dense-k",
        type=int,
        default=K_DENSE,
        help="số ứng viên N_DENSE giữ sau mask, trước ngưỡng false negative của fnfilter; lấy sâu hơn số cần giữ",
    )
    parser.add_argument(
        "--official-to-dev",
        type=Path,
        help="json có query_ids OFFICIAL_QA train chuyển sang dev (nhóm Điều liên thông); Điều của chúng được bảo vệ như dev",
    )
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--k-lex", type=int, default=K_LEX, help="số ứng viên N_LEX trước lọc false negative"
    )
    parser.add_argument(
        "--exclude-form-negatives",
        action="store_true",
        help="không lấy unit phụ lục/biểu mẫu/dòng chữ ký làm negative (N_LEX, N_STRUCT, N_DENSE)",
    )
    parser.add_argument(
        "--inputs",
        type=Path,
        default=INPUTS,
        help="thư mục train inputs (official_pairs.jsonl, protected_articles.json, manifest.json); mặc định bản v2",
    )
    parser.add_argument(
        "--extra-real",
        type=Path,
        help="jsonl câu hỏi thật ngoài đề tài (origin EXTERNAL_QA, split train, positives là unit corpus); chỉ train",
    )
    parser.add_argument(
        "--query-level-split",
        action="store_true",
        help="tách train/dev/eval theo câu hỏi (corpus dùng chung): bỏ mọi bảo vệ theo Điều; vẫn loại câu trùng/gần "
        "trùng câu dev và câu eval. Dùng với train inputs v4.",
    )
    args = parser.parse_args()
    inputs = args.inputs
    if sha(args.units) != UNITS_SHA or sha(args.metadata) != META_SHA:
        raise ValueError("Units/metadata không khớp snapshot C1 v49")
    unit_rows = rows(args.units)
    view = tm.build_view(unit_rows, rows(args.metadata), rows(args.graph_edges))
    excluded_negatives = form_units(unit_rows) if args.exclude_form_negatives else set()
    del unit_rows
    retriever, tokenizer, row_to_unit = load_bm25(args.sparse_dir)
    protected_doc = json.loads((inputs / "protected_articles.json").read_text())
    protected = set(protected_doc["eval"]) | set(protected_doc["dev"])
    extra_protected = {
        view.article[u]
        for path in args.extra_protected_queries
        for r in rows(path)
        for u in r["positives"]
        if view.article.get(u)
    }
    protected |= extra_protected
    to_dev = set()
    if args.official_to_dev:
        to_dev = set(json.loads(args.official_to_dev.read_text(encoding="utf-8"))["query_ids"])
        flipped = [
            c
            for c in rows(inputs / "official_pairs.jsonl")
            if c["query_id"] in to_dev and c["origin"] == "OFFICIAL_QA" and c["split"] == "train"
        ]
        if {c["query_id"] for c in flipped} != to_dev:
            raise ValueError("official-to-dev có query_id không phải OFFICIAL_QA train")
        protected |= {
            view.article[u] for c in flipped for u in c["positives"] if view.article.get(u)
        }
    eval_units = tm.protect(view, set(protected_doc["eval"]))
    if args.query_level_split:
        if protected_doc["eval"] or protected_doc["dev"]:
            raise ValueError("query-level-split cần train inputs không có Điều bảo vệ (v4)")
        protected, eval_units = set(), set()
    synthetic = [s for s in rows(args.synthetic)] if args.synthetic else []
    # Dev phụ tổng hợp: Điều tách rời với train; Điều đó được bảo vệ như dev chính thức (không vào positive/negative train).
    dev_articles = {
        a
        for s in synthetic
        for a in {view.article[u] for u in s["positives"]}
        if a and hashlib.sha256(a.encode()).digest()[0] % SYNTHETIC_DEV_MOD == 0
    }
    dev_articles = tm.expand_article_groups(view, [s["positives"] for s in synthetic], dev_articles)
    # Tách theo câu hỏi: câu tổng hợp vẫn chia dev theo Điều, nhưng Điều đó không còn bị cấm với câu thật.
    protected_units = (
        set() if args.query_level_split else tm.protect(view, protected | dev_articles)
    )
    dense = {}
    if args.dense_neighbors:
        dense = {r["query_id"]: r["neighbors"] for r in rows(args.dense_neighbors)}
    quotes = {r["query_id"]: [q["text"] for q in r["source_quotes"]] for r in rows(SRC_LABELS)}

    queries = [
        {
            **{
                k: c[k]
                for k in (
                    "query_id",
                    "query",
                    "query_time",
                    "split",
                    "family_id",
                    "origin",
                    "positives",
                )
            },
            "quotes": quotes[c["query_id"]],
        }
        for c in rows(inputs / "official_pairs.jsonl")
        if c["split"] in ("train", "dev")
    ]
    for q in queries:
        if q["query_id"] in to_dev:
            q["split"] = "dev"
    extra_real = rows(args.extra_real) if args.extra_real else []
    if any(r["origin"] != "EXTERNAL_QA" or r["split"] != "train" for r in extra_real):
        raise ValueError("extra-real chỉ nhận câu EXTERNAL_QA split train")
    queries += [
        {
            **{
                k: r[k]
                for k in (
                    "query_id",
                    "query",
                    "query_time",
                    "split",
                    "family_id",
                    "origin",
                    "positives",
                )
            },
            "quotes": [],
        }
        for r in extra_real
    ]
    # Câu Q&A chính thức về lương hưu nằm ngoài vòng đời hợp đồng; rule do scope v2 khóa (EVAL không đổi).
    rule = next(
        r
        for r in json.loads(SCOPE_CONFIG.read_text())["scope"]["rules"]
        if r["id"] == "pension_benefit"
    )
    pension = re.compile(rule["pattern"], re.IGNORECASE)
    # Câu ngoài đề tài cùng chịu rule phạm vi (từ 12/11/2026); trước đó chỉ áp cho câu chính thức.
    out_of_scope = [
        q
        for q in queries
        if q["origin"] in ("OFFICIAL_QA", "EXTERNAL_QA") and pension.search(q["query"])
    ]
    queries = [q for q in queries if q not in out_of_scope]
    # Positive trùng văn bản với unit bị bảo vệ bị bỏ (train: eval và dev; dev: eval); câu hết positive thì bỏ hẳn.
    trimmed_official = 0
    for q in list(queries):
        units = protected_units if q["split"] == "train" else eval_units
        if set(q["positives"]) & units:
            trimmed_official += 1
            q["positives"] = [u for u in q["positives"] if u not in units]
            if not q["positives"]:
                queries.remove(q)
    dropped_protected_text = 0
    dropped_official_dev_articles = 0
    for q in list(queries):
        if (
            not args.query_level_split
            and q["split"] == "train"
            and {view.article[u] for u in q["positives"]} & dev_articles
        ):
            queries.remove(q)
            dropped_official_dev_articles += 1
    for s in synthetic:
        in_dev = any(view.article[u] in dev_articles for u in s["positives"])
        if not in_dev and set(s["positives"]) & protected_units:
            dropped_protected_text += 1  # seed trùng văn bản unit eval/dev ở văn bản khác
            continue
        if in_dev and set(s["positives"]) & eval_units:
            dropped_protected_text += 1
            continue
        t = tm.temp_query_time(view, s["positives"][0])
        queries.append({**s, "query_time": t, "split": "dev" if in_dev else "train", "quotes": []})
    # Câu train trùng/gần trùng câu dev bị bỏ (dev giữ nguyên để không đổi tập chọn checkpoint).
    all_texts = [normalized(q["query"]) for q in queries]
    near_dev = set()
    for i, j in near_duplicate_pairs(all_texts):
        if queries[i]["split"] != queries[j]["split"]:
            near_dev.add(i if queries[i]["split"] == "train" else j)
    queries = [q for n, q in enumerate(queries) if n not in near_dev]
    # Guard rò rỉ: positive train không chạm unit được bảo vệ; câu train/dev không trùng/gần trùng câu eval.
    for q in queries:
        own = set(q["positives"]) if q["split"] == "dev" and q["origin"] == "SYNTHETIC" else set()
        units = protected_units if q["split"] == "train" else eval_units
        assert not set(q["positives"]) & (units - own), q["query_id"]
    evals = [normalized(x) for x in protected_questions(include_dev=False)]
    texts = [normalized(q["query"]) for q in queries] + evals
    leaks = {
        i for i, j in near_duplicate_pairs(texts) if i < len(queries) <= j
    }  # Jaccard 1 gồm cả trùng hẳn
    # Câu ngoài đề tài trùng/gần trùng câu eval thì bỏ (nguồn độc lập nên có thể trùng thật); nguồn khác vẫn phải dừng.
    # Khi tách theo câu hỏi, câu chính thức phía train gần trùng câu eval cũng bị bỏ (trước đây Điều tách rời đã chặn).
    external_leaks = {
        i
        for i in leaks
        if queries[i]["origin"] == "EXTERNAL_QA"
        or (args.query_level_split and queries[i]["split"] == "train")
    }
    queries = [q for n, q in enumerate(queries) if n not in external_leaks]
    leaks -= external_leaks
    assert not leaks, [queries[i]["query_id"] for i in sorted(leaks)][:10]

    out = []
    for q in queries:
        mask = (
            tm.build_mask(view, q["positives"], protected_units, q["quotes"]) | excluded_negatives
        )
        scores = bm25_scores(retriever, tokenizer, row_to_unit, q["query"])
        negatives = (
            [{"unit_id": u, "type": "N_LEX"} for u in tm.n_lex(scores, mask, args.k_lex)]
            + [
                {"unit_id": u, "type": "N_STRUCT"}
                for u in tm.n_struct(view, q["positives"], scores, mask, K_STRUCT)
            ]
            + [
                {"unit_id": u, "type": "N_TEMP"}
                for u in tm.n_temp(view, q["positives"], q["query_time"], protected_units)
            ]
        )
        if args.dense_neighbors:
            if q["query_id"] not in dense:
                raise ValueError(f"dense-neighbors thiếu câu {q['query_id']}")
            # Thêm sau cùng để loại trùng giữ nguyên N_LEX/N_STRUCT/N_TEMP của bản không dense.
            # Mọi phiên bản của cùng điều khoản với positive bị loại: unit gần nhất theo dense thường chính là chúng.
            versions = {
                v
                for p in q["positives"]
                if view.identity.get(p)
                for v in view.by_identity[view.identity[p]]
            }
            negatives += [
                {"unit_id": u, "type": "N_DENSE"}
                for u in tm.n_lex(dict(dense[q["query_id"]]), mask | versions, args.dense_k)
            ]
        seen, unique = set(), []
        for n in negatives:
            if n["unit_id"] not in seen:
                seen.add(n["unit_id"])
                unique.append(n)
        out.append(
            {
                k: q[k]
                for k in (
                    "query_id",
                    "query",
                    "query_time",
                    "split",
                    "family_id",
                    "origin",
                    "positives",
                )
            }
            | {"negative_candidates": unique}
        )

    args.output_dir.mkdir(parents=True, exist_ok=False)
    payload = "".join(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n" for x in out)
    (args.output_dir / "candidates.jsonl").write_text(payload, encoding="utf-8")
    counts = {
        "queries": dict(Counter(f"{x['split']}/{x['origin']}" for x in out)),
        "negative_candidates": dict(
            Counter(n["type"] for x in out for n in x["negative_candidates"])
        ),
        "queries_with_time": sum(x["query_time"] is not None for x in out),
        "queries_without_negative": sum(not x["negative_candidates"] for x in out),
        "synthetic_dropped_protected_text": dropped_protected_text,
        "official_trimmed_protected_text": trimmed_official,
        "synthetic_dev_articles": len(dev_articles),
        "extra_protected_articles": len(extra_protected),
        "official_train_moved_to_dev": len(to_dev),
        "external_real_input": len(extra_real),
        "external_real_dropped_near_eval": len(external_leaks),
        "split_rule": "QUERY_DISJOINT" if args.query_level_split else "ARTICLE_DISJOINT",
        "dense_neighbor_queries": len(dense),
        "train_dropped_near_dev": len(near_dev),
        "official_train_dropped_for_synthetic_dev_articles": dropped_official_dev_articles,
        "official_dropped_pension_scope": dict(
            Counter(q["split"] for q in out_of_scope if q["origin"] == "OFFICIAL_QA")
        ),
        "external_dropped_pension_scope": sum(q["origin"] == "EXTERNAL_QA" for q in out_of_scope),
        "protected_units": len(protected_units),
    }
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "TRAIN_NEGATIVE_CANDIDATES",
        "label_strength": "WEAK_TRAIN_LABEL",
        "excluded_form_negative_units": len(excluded_negatives),
        "k": {
            "N_LEX": args.k_lex,
            "N_STRUCT": K_STRUCT,
            **({"N_DENSE": args.dense_k} if dense else {}),
        },
        "false_negative_filter": "PENDING_KAGGLE_BGE_M3",
        "counts": counts,
        "inputs_sha256": {
            "scope_config": sha(SCOPE_CONFIG),
            "c1_v49_units": UNITS_SHA,
            "c1_v49_metadata": META_SHA,
            "graph_edges": sha(args.graph_edges),
            "train_inputs_manifest": sha(inputs / "manifest.json"),
            **({"synthetic": sha(args.synthetic)} if args.synthetic else {}),
            **{f"extra_protected:{p.name}": sha(p) for p in args.extra_protected_queries},
            **({"official_to_dev": sha(args.official_to_dev)} if args.official_to_dev else {}),
            **({"extra_real": sha(args.extra_real)} if args.extra_real else {}),
            **({"dense_neighbors": sha(args.dense_neighbors)} if args.dense_neighbors else {}),
        },
        "code_sha256": {
            "build_candidates.py": sha(__file__),
            "train_mining.py": sha(ROOT / "src/labor_law_rag/evaluation/train_mining.py"),
        },
        "files_sha256": {"candidates.jsonl": hashlib.sha256(payload.encode()).hexdigest()},
        "responsible_person": "Trần Phúc Toàn",
    }
    (args.output_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    )
    print(json.dumps(counts, ensure_ascii=False))


if __name__ == "__main__":
    main()
