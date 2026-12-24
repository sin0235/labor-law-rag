"""Chấm test gộp từ xếp hạng đã tính sẵn (23/11/2026): Recall@k cấp Điều, mask, credited, tầng, khoảng tin cậy, so sánh ghép cặp.

Đọc `bm25_rankings.jsonl.gz` (`prepare_combined.py`) và `dense_rankings_<tag>.jsonl.gz` (`rank_dense.py`), áp mask và gold của
từng tập (`datasets/<tập>.jsonl`), tính đúng như `eval_retrieval.py` (cùng hàm `official.combined`). Hệ: `bm25`, mỗi `<tag>` dense và
`<tag>+bm25` (RRF). Chạy CPU, vài giây, nên có thể chấm lại bất kỳ lúc nào hoặc thêm cặp so sánh mới.

  PYTHONPATH=src python scripts/official_v2/score_rankings.py --root data/processed/official_v2/2026-11-18_r9 \
      --bm25 inputs/bm25_rankings.jsonl.gz --dense p1_r8=out/dense_rankings_p1_r8.jsonl.gz base=out/dense_rankings_base.jsonl.gz \
      --untrained base --pair p1_r8:base --out results/

Q1 (B0 so C1 rút gọn, cùng dense chưa fine-tune; đề xuất C1 rút gọn ở mức truy hồi, Toàn chọn 23/11/2026): `--b0 base` dùng
`dense_rankings_base_nofilter` và `--bm25-nofilter` (sinh bằng `--emit-unfiltered` của `rank_dense.py`/`prepare_combined.py`);
`--c1 base` thêm hệ `c1lite-d<D>-e<E>`: top `100-E` của lai (có lọc hiệu lực) cộng E Điều từ D văn bản láng giềng theo
`DocGraph`, xếp theo BM25, dưới ngân sách `B_pre=100`. Không có exact-reference, compiler, structural context dưới Điều
(corpus v2 chỉ có unit cấp Điều), selector hay rerank: đây KHÔNG phải C1 đầy đủ.

Hai chốt chặn (23/11/2026). (1) Model dense mặc định coi là đã fine-tune trên Q&A: chấm `eval_full` (có câu train, trường
`in_train`) cần khai `--untrained <tag>` cho từng model không huấn luyện; model khác chỉ chấm `dev_b`/`test_b`. (2) Cạnh mỗi tệp
xếp hạng phải có meta (`bm25_meta.json`, `meta_<tag>.json`): cùng dấu vân tay tập unit và cùng `filter_validity`, nếu không dừng.
"""

from __future__ import annotations

import argparse
import collections
import dataclasses
import gzip
import json
from pathlib import Path
from typing import cast

from labor_law_rag.official.evaluation.evaluate import rrf
from labor_law_rag.official.retrieval.combined import (
    GRAPH_SEED_K,
    KS,
    amend_candidates,
    drop_masked,
    extend_budget,
    fine_tuned_on_full,
    graph_extend,
    graph_seeds,
    hybrid,
    paired_diff,
    score_ranking,
    summarize,
)
from labor_law_rag.official.retrieval.exact_reference import ExactReference
from labor_law_rag.official.retrieval.graph import DocGraph
from labor_law_rag.official.retrieval.ranking import live_articles
from labor_law_rag.official.retrieval.sparse import load, query_tokens


def read_rankings(path: Path) -> dict[str, list[str]]:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return {r["query_id"]: r["articles"] for r in map(json.loads, handle)}


def check_meta(
    bm25_path: Path | None, dense_paths: dict[str, Path], bm25_nofilter: Path | None = None
) -> None:
    """Mọi xếp hạng phải trên cùng tập unit; chế độ lọc hiệu lực phải khớp tên (`*_nofilter` là không lọc); thiếu meta thì dừng."""
    metas: dict[str, tuple[Path, bool]] = {}
    if bm25_path is not None:
        metas["bm25"] = (bm25_path.with_name("bm25_meta.json"), True)
    if bm25_nofilter is not None:
        metas["bm25_nofilter"] = (bm25_nofilter.with_name("bm25_meta_nofilter.json"), False)
    for tag, path in dense_paths.items():
        metas[tag] = (path.with_name(f"meta_{tag}.json"), not tag.endswith("_nofilter"))
    loaded = {}
    for tag, (path, expected_filter) in metas.items():
        if not path.is_file():
            raise SystemExit(f"thiếu meta {path} cho {tag}")
        loaded[tag] = json.loads(path.read_text(encoding="utf-8"))
        if loaded[tag].get("filter_validity") is not expected_filter:
            raise SystemExit(
                f"{tag}: filter_validity={loaded[tag].get('filter_validity')} không khớp tên (mong {expected_filter})"
            )
    values = {tag: m.get("unit_set_sha256") for tag, m in loaded.items()}
    if None in values.values() or len(set(values.values())) > 1:
        raise SystemExit(f"meta không khớp hoặc thiếu unit_set_sha256: {values}")


def read_amend_links(root: Path) -> dict[str, set[str]]:
    """Cạnh cấp Điều từ văn bản sửa đổi (`article_edges.jsonl`: AMEND, INSERT, REPLACE, REPEAL), hai chiều, khóa `doc_id:label`."""
    links: dict[str, set[str]] = collections.defaultdict(set)
    for line in (root / "article_edges.jsonl").open(encoding="utf-8"):
        e = json.loads(line)
        a, b = (
            f"{e['source_doc_id']}:{e['source_label']}",
            f"{e['target_doc_id']}:{e['target_label']}",
        )
        if a != b:
            links[a].add(b)
            links[b].add(a)
    return links


def read_neighbors(root: Path) -> dict[str, set[str]]:
    neighbors: dict[str, set[str]] = collections.defaultdict(set)
    path = root / "article_equiv.jsonl"
    if path.exists():
        for line in path.open(encoding="utf-8"):
            pair = json.loads(line)
            neighbors[pair["a"]].add(pair["b"])
            neighbors[pair["b"]].add(pair["a"])
    return neighbors


@dataclasses.dataclass
class Q1:
    """Hệ của Q1 (B0 so C1 rút gọn, cùng dense chưa fine-tune): B0 không lọc hiệu lực; C1 rút gọn có lọc và mở rộng văn bản."""

    b0: str | None = None
    c1: str | None = None
    bm25_nofilter: dict[str, list[str]] | None = None
    graph: GraphContext | None = None
    graph_docs: tuple[int, ...] = (20,)
    graph_extras: tuple[int, ...] = (20,)
    exact: ExactReference | None = None
    fusions: dict[str, tuple[float, float, float]] = dataclasses.field(default_factory=dict)
    q2: tuple[
        str, ...
    ] = ()  # khe dense của Q2: tag dense hoặc `bm25` (khe rỗng), cùng khung C1 rút gọn
    q2_fusion: tuple[float, float, float] = (3, 2, 1)
    q2_graph: tuple[int, int] = (10, 10)
    # độ nhạy (24/11/2026): trọng số fusion riêng cho từng khe dense, hệ `c1xt[<tag>]`; không thay bảng chính dùng chung `q2_fusion`
    q2_tuned: dict[str, tuple[float, float, float]] = dataclasses.field(default_factory=dict)
    # C1 mở rộng theo cạnh sửa đổi (25/11/2026): `amend_extras` chỗ trong B_pre cho Điều nối với hạt giống qua article_edges
    amend_links: dict[str, set[str]] | None = None
    amend_extras: tuple[int, ...] = ()
    amend_seed_k: int = GRAPH_SEED_K


def split_pair(text: str) -> tuple[str, str]:
    """`A:B` tại dấu `:` đầu tiên nằm ngoài ngoặc vuông (tên hệ có thể chứa `[3:2:1]`)."""
    depth = 0
    for i, ch in enumerate(text):
        depth += (ch == "[") - (ch == "]")
        if ch == ":" and depth == 0:
            return text[:i], text[i + 1 :]
    raise SystemExit(f"--pair cần dạng A:B, nhận {text!r}")


def parse_fusion(text: str) -> tuple[float, float, float]:
    """`exact:dense:bm25` (ví dụ `3:2:1`, trọng số RRF của proposal 2.5 bước 3)."""
    parts = text.split(":")
    if len(parts) != 3:
        raise SystemExit(f"--fusion cần dạng exact:dense:bm25, nhận {text!r}")
    weights = tuple(float(x) for x in parts)
    if min(weights) < 0 or weights[1] + weights[2] <= 0:
        raise SystemExit(f"--fusion {text!r}: trọng số không âm và dense hoặc bm25 phải dương")
    return weights  # type: ignore[return-value]


class GraphContext:
    """Mở rộng theo văn bản láng giềng như `eval_retrieval.py`: ứng viên là Điều của các văn bản đó, xếp theo điểm BM25."""

    def __init__(self, root: Path):
        self.retriever, self.ids = load(root)
        index_of = {uid: i for i, uid in enumerate(self.ids)}
        self.article_of: dict[str, str] = {}
        self.validity_of: dict[str, dict] = {}
        self.doc_rows: dict[str, list[int]] = collections.defaultdict(list)
        with (root / "units.jsonl").open(encoding="utf-8") as handle:
            for line in handle:
                u = json.loads(line)
                label = u["provision_id"].split(":", 1)[1].split(":", 1)[1]
                self.article_of[u["unit_id"]] = f"{u['doc_id']}:{label}"
                self.validity_of[u["unit_id"]] = {k: u[k] for k in ("valid_from", "valid_to")}
                self.doc_rows[u["doc_id"]].append(index_of[u["unit_id"]])
        self.graph = DocGraph.load(root, set(self.doc_rows))
        self._scores_for: str | None = None
        self._scores = None

    def candidates(self, row: dict, ranked: list[str], graph_docs: int, mask) -> list[str]:
        near = list(self.graph.expand(graph_seeds(ranked, GRAPH_SEED_K), limit=graph_docs))
        if (
            self._scores is None or self._scores_for != row["query_id"]
        ):  # điểm BM25 của mọi unit, tính một lần mỗi câu
            tokens = cast(list[str], query_tokens(self.retriever, [row["query"]])[0])
            self._scores, self._scores_for = self.retriever.get_scores(tokens), row["query_id"]
        scores = self._scores
        assert scores is not None
        rows = sorted((i for d in near for i in self.doc_rows.get(d, [])), key=lambda i: -scores[i])
        return live_articles(
            (self.ids[i] for i in rows), self.article_of, self.validity_of, row["query_time"], mask
        )


def make_runs(r, bm25, dense, q1: Q1 | None = None) -> dict[str, list[str]]:
    """Xếp hạng Điều của mọi hệ cho một câu (đã bỏ mask); dùng chung cho chấm và dựng pool reranker."""
    mask = r.get("mask", ())
    runs = {}
    if bm25 is not None:
        runs["bm25"] = drop_masked(bm25[r["query_id"]], mask)
    for tag, ranking in dense.items():
        runs[tag] = drop_masked(ranking[r["query_id"]], mask)
        if bm25 is not None and not tag.endswith("_nofilter"):
            runs[f"{tag}+bm25"] = hybrid(runs["bm25"], runs[tag])
    if q1 and q1.b0:
        if q1.bm25_nofilter is None:
            raise ValueError("Thiếu bm25_nofilter cho hệ B0")
        runs["b0"] = hybrid(
            drop_masked(q1.bm25_nofilter[r["query_id"]], mask), runs[f"{q1.b0}_nofilter"]
        )
    if q1 and q1.c1:
        if q1.graph is None:
            raise ValueError("Thiếu graph cho hệ C1")
        base = runs[f"{q1.c1}+bm25"]
        for d in q1.graph_docs:
            near = q1.graph.candidates(r, base, d, mask)
            for e in q1.graph_extras:
                runs[f"c1lite-d{d}-e{e}"] = graph_extend(base, near, e)
    if q1 and q1.exact is not None:
        for label, (w_exact, w_dense, w_bm25) in q1.fusions.items():
            if q1.b0:  # B0: phiên bản mới nhất, không lọc hiệu lực
                if q1.bm25_nofilter is None:
                    raise ValueError("Thiếu bm25_nofilter cho hệ B0+x")
                exact = (
                    q1.exact.refs(r["query"], r["query_time"], temporal=False, mask=mask)
                    if w_exact
                    else []
                )
                runs[f"b0+x[{label}]"] = rrf(
                    [
                        exact,
                        runs[f"{q1.b0}_nofilter"],
                        drop_masked(q1.bm25_nofilter[r["query_id"]], mask),
                    ],
                    weights=(w_exact, w_dense, w_bm25),
                )
            if q1.c1:  # C1 rút gọn: phiên bản theo ngày hỏi, lọc hiệu lực, rồi mở rộng văn bản
                if q1.graph is None:
                    raise ValueError("Thiếu graph cho hệ C1+x")
                exact = (
                    q1.exact.refs(r["query"], r["query_time"], temporal=True, mask=mask)
                    if w_exact
                    else []
                )
                fused = rrf([exact, runs[q1.c1], runs["bm25"]], weights=(w_exact, w_dense, w_bm25))
                runs[f"{q1.c1}+bm25+x[{label}]"] = fused
                for d in q1.graph_docs:
                    near = q1.graph.candidates(r, fused, d, mask)
                    for e in q1.graph_extras:
                        runs[f"c1lite-d{d}-e{e}+x[{label}]"] = graph_extend(fused, near, e)
    if q1 and q1.q2:  # Q2: cùng exact, lọc hiệu lực, fusion và mở rộng văn bản, chỉ đổi khe dense
        if q1.graph is None:
            raise ValueError("Thiếu graph cho hệ Q2")
        w_exact, w_dense, w_bm25 = q1.q2_fusion
        if w_exact:
            if q1.exact is None:
                raise ValueError("Thiếu exact cho hệ Q2")
            exact = q1.exact.refs(r["query"], r["query_time"], temporal=True, mask=mask)
        else:
            exact = []
        for tag in q1.q2:
            if tag == "bm25":
                fused = rrf([exact, runs["bm25"]], weights=(w_exact, w_bm25))
            else:
                fused = rrf([exact, runs[tag], runs["bm25"]], weights=(w_exact, w_dense, w_bm25))
            near = q1.graph.candidates(r, fused, q1.q2_graph[0], mask)
            runs[f"c1x[{tag}]"] = graph_extend(fused, near, q1.q2_graph[1])
            if q1.amend_links is not None and q1.amend_extras:
                if q1.exact is None:
                    raise ValueError("Thiếu exact cho mở rộng theo cạnh sửa đổi")
                linked = amend_candidates(fused, q1.amend_links, q1.amend_seed_k)
                units = [u for a in linked for u in q1.exact.units_of.get(a, ())]
                live = live_articles(
                    units, q1.exact.article_of, q1.exact.validity_of, r["query_time"], mask
                )
                for extra in q1.amend_extras:
                    runs[f"c1xa{extra}[{tag}]"] = extend_budget(
                        fused, [(live, extra), (near, q1.q2_graph[1])]
                    )
        for tag, (w_exact, w_dense, w_bm25) in q1.q2_tuned.items():
            if w_exact:
                if q1.exact is None:
                    raise ValueError("Thiếu exact cho hệ Q2 tuned")
                exact_t = q1.exact.refs(r["query"], r["query_time"], temporal=True, mask=mask)
            else:
                exact_t = []
            fused = rrf([exact_t, runs[tag], runs["bm25"]], weights=(w_exact, w_dense, w_bm25))
            near = q1.graph.candidates(r, fused, q1.q2_graph[0], mask)
            runs[f"c1xt[{tag}]"] = graph_extend(fused, near, q1.q2_graph[1])
    return runs


def score_set(rows, bm25, dense, neighbors, q1: Q1 | None = None):
    """Giá trị theo câu cho mọi hệ; trả (agg theo khóa, agg theo tầng, danh sách từng câu)."""
    agg = collections.defaultdict(list)
    strata = collections.defaultdict(lambda: collections.defaultdict(list))
    per_query = []
    for r in rows:
        gold = set(r["gold"])
        runs = make_runs(r, bm25, dense, q1)
        values = {}
        for label, ranked in runs.items():
            for key, v in score_ranking(ranked, gold, neighbors).items():
                values[f"{label} {key}"] = v
        for key, v in values.items():
            agg[key].append(v)
            if r.get("stratum"):
                strata[r["stratum"]][key].append(v)
        per_query.append({"query_id": r["query_id"], "stratum": r.get("stratum"), "values": values})
    return agg, strata, per_query


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--bm25", type=Path)
    parser.add_argument("--dense", nargs="*", default=[], help="tag=đường_dẫn dense_rankings")
    parser.add_argument("--sets", nargs="+", default=["dev_b", "test_b", "eval_full"])
    parser.add_argument(
        "--untrained",
        nargs="*",
        default=[],
        help="tag không huấn luyện trên Q&A (được chấm eval_full); tag khác bị chặn ở eval_full",
    )
    parser.add_argument("--bm25-nofilter", type=Path, help="BM25 không lọc hiệu lực (B0)")
    parser.add_argument(
        "--b0", help="tag dense chưa fine-tune cho hệ B0 (cần TAG_nofilter và --bm25-nofilter)"
    )
    parser.add_argument(
        "--c1", help="tag dense chưa fine-tune cho C1 rút gọn (lọc hiệu lực và mở rộng văn bản)"
    )
    parser.add_argument(
        "--exact",
        action="store_true",
        help="thêm kênh exact-reference (tham chiếu Điều trong câu hỏi) vào B0 và C1 rút gọn, hệ `...+x[<fusion>]`",
    )
    parser.add_argument(
        "--fusion",
        nargs="+",
        default=["3:2:1"],
        help="trọng số RRF exact:dense:bm25 cho các hệ có exact (0 ở exact = bỏ kênh)",
    )
    parser.add_argument(
        "--q2",
        nargs="+",
        default=[],
        help="khe dense của Q2 trong khung C1 rút gọn (cần --exact, --bm25): tag dense hoặc `bm25`; hệ `c1x[<tag>]`",
    )
    parser.add_argument("--q2-fusion", default="3:2:1", help="trọng số RRF exact:dense:bm25 của Q2")
    parser.add_argument(
        "--q2-tuned",
        nargs="*",
        default=[],
        metavar="TAG=E:D:B",
        help="độ nhạy: trọng số fusion riêng cho khe dense TAG (hệ c1xt[TAG]), không thay bảng chính",
    )
    parser.add_argument(
        "--q2-graph",
        nargs=2,
        type=int,
        default=[10, 10],
        metavar=("D", "E"),
        help="D văn bản, E Điều",
    )
    parser.add_argument(
        "--amend-extras",
        nargs="*",
        type=int,
        default=[],
        help="số chỗ trong B_pre cho Điều nối qua cạnh sửa đổi (article_edges.jsonl), hệ c1xa<E>[tag]",
    )
    parser.add_argument("--amend-seeds", type=int, default=GRAPH_SEED_K)
    parser.add_argument("--graph-docs", nargs="+", type=int, default=[20])
    parser.add_argument("--graph-extras", nargs="+", type=int, default=[20])
    parser.add_argument("--pair", nargs="*", default=[], help="A:B so sánh ghép cặp (tên hệ)")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    dense_paths = {}
    for entry in args.dense:
        tag, _, path = entry.partition("=")
        dense_paths[tag] = Path(path)
    models = {t.removesuffix("_nofilter") for t in dense_paths}  # `X_nofilter` là cùng model X
    unknown = set(args.untrained) - models
    if unknown:
        raise SystemExit(f"--untrained có tag không có trong --dense: {sorted(unknown)}")
    blocked = fine_tuned_on_full(args.sets, sorted(models), args.untrained)
    if blocked:
        raise SystemExit(
            f"eval_full có câu train (in_train): {blocked} chưa khai --untrained; chấm các model này chỉ trên dev_b/test_b"
        )
    q1 = None
    if args.exact and not (args.b0 or args.c1 or args.q2):
        raise SystemExit("--exact chỉ dùng cùng --b0, --c1 hoặc --q2")
    if args.q2 and not (args.exact and args.bm25):
        raise SystemExit("--q2 cần --exact và --bm25")
    unknown_q2 = [t for t in args.q2 if t != "bm25" and t not in dense_paths]
    if unknown_q2:
        raise SystemExit(f"--q2 có tag không có trong --dense: {unknown_q2}")
    if args.b0 or args.c1 or args.q2:
        for flag, tag in (("--b0", args.b0), ("--c1", args.c1)):
            if tag and tag not in args.untrained:
                raise SystemExit(
                    f"{flag} {tag}: Q1 chỉ dùng model chưa fine-tune, cần khai --untrained {tag}"
                )
        if args.b0 and (args.bm25_nofilter is None or f"{args.b0}_nofilter" not in dense_paths):
            raise SystemExit("--b0 cần --bm25-nofilter và --dense <tag>_nofilter=...")
        if args.c1 and (args.bm25 is None or args.c1 not in dense_paths):
            raise SystemExit("--c1 cần --bm25 và --dense <tag>=...")
        q1 = Q1(
            b0=args.b0,
            c1=args.c1,
            bm25_nofilter=read_rankings(args.bm25_nofilter) if args.b0 else None,
            graph=GraphContext(args.root) if args.c1 or args.q2 else None,
            graph_docs=tuple(args.graph_docs),
            graph_extras=tuple(args.graph_extras),
            exact=ExactReference(args.root) if args.exact else None,
            fusions={f: parse_fusion(f) for f in args.fusion} if args.exact else {},
            q2=tuple(args.q2),
            q2_fusion=parse_fusion(args.q2_fusion),
            q2_graph=tuple(args.q2_graph),
            q2_tuned={t: parse_fusion(w) for t, _, w in (e.partition("=") for e in args.q2_tuned)},
            amend_links=read_amend_links(args.root) if args.amend_extras else None,
            amend_extras=tuple(args.amend_extras),
            amend_seed_k=args.amend_seeds,
        )
    check_meta(args.bm25, dense_paths, args.bm25_nofilter)
    args.out.mkdir(parents=True, exist_ok=True)
    bm25 = read_rankings(args.bm25) if args.bm25 else None
    dense = {tag: read_rankings(path) for tag, path in dense_paths.items()}
    neighbors = read_neighbors(args.root)
    results = {}
    for name in args.sets:
        rows = [
            json.loads(l) for l in (args.root / "datasets" / f"{name}.jsonl").open(encoding="utf-8")
        ]
        agg, strata, per_query = score_set(rows, bm25, dense, neighbors, q1)
        out = {"n": len(rows), "overall": summarize(agg), "strata": {}, "pairs": {}}
        for stratum, items in sorted(strata.items()):
            out["strata"][stratum] = {"n": len(next(iter(items.values()))), **summarize(items)}
        for pair in args.pair:
            a, b = split_pair(pair)
            out["pairs"][pair] = {
                key: paired_diff(agg[f"{a} {key}"], agg[f"{b} {key}"])
                for key in (f"R@{k}{s}" for k in KS for s in ("", " credited"))
            }
        results[name] = out
        with (args.out / f"per_query_{name}.jsonl").open("w", encoding="utf-8") as sink:
            for row in per_query:
                sink.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f"== {name} n={len(rows)}")
        for key, s in out["overall"].items():
            print(f"   {key}: {s['mean']:.3f} [{s['lo']:.3f}; {s['hi']:.3f}]")
        for pair, items in out["pairs"].items():
            for key, s in items.items():
                print(f"   ({pair}) {key}: {s['diff']:+.3f} [{s['lo']:+.3f}; {s['hi']:+.3f}]")
    (args.out / "results.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1), "utf-8"
    )


if __name__ == "__main__":
    main()
