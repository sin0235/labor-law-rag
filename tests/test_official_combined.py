import gzip
import json
import random
import sys
from pathlib import Path

import pytest
import torch

from labor_law_rag.official.evaluation.evaluate import rrf
from labor_law_rag.official.retrieval.combined import (
    article_key,
    drop_masked,
    fine_tuned_on_full,
    graph_extend,
    graph_seeds,
    hybrid,
    paired_diff,
    rank_articles,
    score_ranking,
    summarize,
    unit_set_sha256,
)
from labor_law_rag.official.retrieval.ranking import live_articles

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "scripts" / "official_v2" / "retrieval")
)


def test_article_key_matches_gold_format():
    assert article_key("101917:article:1#0") == "101917:1"
    assert article_key("101917:article:1~2#3") == "101917:1~2"
    assert article_key("10085:section:IV#1") == "10085:IV"
    assert (
        article_key("0f5e2bd0-d42e-11f1-b226-3fc90cc27485:article:11#1")
        == "0f5e2bd0-d42e-11f1-b226-3fc90cc27485:11"
    )


def test_masking_after_grouping_equals_masking_before_grouping():
    """Cơ sở của chấm gộp: xếp hạng một lần, bỏ Điều bị mask sau, giống hệt lọc mask trước khi gộp Điều."""
    rng = random.Random(3)
    arts = [f"d{i}:{j}" for i in range(4) for j in range(6)]
    for _ in range(200):
        units = [f"{rng.choice(arts)}#{rng.randrange(3)}" for _ in range(40)]
        article_of = {u: u.split("#")[0] for u in units}
        validity = {
            u: {
                "valid_from": rng.choice([None, "2010-01-01", "2024-06-01"]),
                "valid_to": rng.choice([None, "2015-01-01", "2030-01-01"]),
            }
            for u in units
        }
        when = rng.choice([None, "2012-01-01", "2025-01-01"])
        mask = set(rng.sample(arts, 5))
        once = rank_articles(units, article_of, validity, when)
        assert drop_masked(once, mask) == live_articles(
            units, article_of, validity, when, mask=mask
        )


def _original_scores(ranked, gold, neighbors):
    """Bản chép nguyên cách tính trong scripts/official_v2/retrieval/eval_retrieval.py."""
    out = {}
    for k in (10, 100, 150):
        top = set(ranked[:k])
        out[f"R@{k}"] = len(gold & top) / len(gold)
        out[f"R@{k} credited"] = sum(
            1 for g in gold if g in top or neighbors.get(g, set()) & top
        ) / len(gold)
    return out


def test_score_ranking_equals_the_original_scorer_with_credit():
    rng = random.Random(5)
    pool = [f"a{i}" for i in range(400)]
    for _ in range(100):
        ranked = rng.sample(pool, 300)
        gold = set(rng.sample(pool, rng.randint(1, 4)))
        neighbors = {g: set(rng.sample(pool, 3)) for g in gold}
        assert score_ranking(ranked, gold, neighbors) == _original_scores(ranked, gold, neighbors)
    # credited: Điều gần trùng của gold trong top-k được tính đúng, Recall thường thì không
    got = score_ranking(["x", "twin"], {"g"}, {"g": {"twin"}})
    assert got["R@10"] == 0.0 and got["R@10 credited"] == 1.0


def test_hybrid_is_rrf_of_masked_runs_and_summaries_are_deterministic():
    assert hybrid(["a", "b", "c"], ["c", "a"]) == rrf([["a", "b", "c"], ["c", "a"]])
    values = {"x R@10": [0.0, 1.0, 1.0, 0.5], "y R@10": [1.0, 1.0, 1.0, 1.0]}
    first, second = summarize(values), summarize(values)
    assert first == second and first["y R@10"]["lo"] == first["y R@10"]["hi"] == 1.0
    same = paired_diff([0.2, 0.4, 0.9], [0.2, 0.4, 0.9])
    assert same["diff"] == 0.0 and same["lo"] == same["hi"] == 0.0
    better = paired_diff([1.0] * 50, [0.0] * 50)
    assert better["diff"] == 1.0 and better["lo"] == 1.0
    with pytest.raises(ValueError):
        paired_diff([1.0], [1.0, 0.0])


# ---------------------------------------------------------------------------------------------
# rank_dense.py đầu cuối trên CPU với model nhỏ


def _tiny_model(path: Path, texts: list[str]) -> None:
    from tokenizers import Tokenizer, models, pre_tokenizers, processors, trainers
    from transformers import ModernBertConfig, ModernBertModel, PreTrainedTokenizerFast

    specials = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]"]
    tokenizer = Tokenizer(models.WordLevel(unk_token="[UNK]"))
    tokenizer.pre_tokenizer = pre_tokenizers.Whitespace()
    tokenizer.train_from_iterator(texts, trainers.WordLevelTrainer(special_tokens=specials))
    tokenizer.post_processor = processors.TemplateProcessing(
        single="[CLS] $A [SEP]", special_tokens=[("[CLS]", 2), ("[SEP]", 3)]
    )
    fast = PreTrainedTokenizerFast(
        tokenizer_object=tokenizer,
        pad_token="[PAD]",
        unk_token="[UNK]",
        cls_token="[CLS]",
        sep_token="[SEP]",
        mask_token="[MASK]",
        model_input_names=["input_ids", "attention_mask"],
    )
    fast.save_pretrained(path)
    config = ModernBertConfig(
        vocab_size=fast.vocab_size,
        hidden_size=32,
        intermediate_size=48,
        num_hidden_layers=2,
        num_attention_heads=2,
        max_position_embeddings=64,
        local_attention=16,
        global_attn_every_n_layers=2,
        pad_token_id=0,
        cls_token_id=2,
        sep_token_id=3,
        bos_token_id=2,
        eos_token_id=3,
        mask_token_id=4,
    )
    torch.manual_seed(0)
    ModernBertModel(config).save_pretrained(path)


def _read_gz(path: Path) -> dict[str, list[str]]:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return {r["query_id"]: r["articles"] for r in map(json.loads, handle)}


def test_rank_dense_matches_brute_force_and_two_device_split(tmp_path):
    import rank_dense
    from sentence_transformers import SentenceTransformer

    words = [
        "lương",
        "nghỉ",
        "phép",
        "thai",
        "sản",
        "kỷ",
        "luật",
        "hợp",
        "đồng",
        "bảo",
        "hiểm",
        "xã",
        "hội",
    ]
    rng = random.Random(1)
    units, validity = [], []
    for d in range(3):
        for a in range(1, 6):
            for part in range(2):
                uid = f"doc{d}:article:{a}#{part}"
                body = " ".join(rng.choice(words) for _ in range(10))
                header = f"[DOC] {d}"  # gói thật có context_header, trainer dùng để cắt window
                units.append(
                    {
                        "unit_id": uid,
                        "context_header": header,
                        "retrieval_text": f"{header}\n[TEXT] {body}",
                    }
                )
                # doc2 hết hiệu lực từ 2020 để kiểm lọc theo ngày hỏi
                validity.append(
                    {
                        "unit_id": uid,
                        "valid_from": None,
                        "valid_to": "2020-01-01" if d == 2 else None,
                    }
                )
    root = tmp_path / "pkg"
    (root / "corpus").mkdir(parents=True)
    (root / "corpus" / "logical_retrieval_units.jsonl").write_text(
        "".join(json.dumps(u) + "\n" for u in units), "utf-8"
    )
    (root / "corpus" / "validity.jsonl").write_text(
        "".join(json.dumps(v) + "\n" for v in validity), "utf-8"
    )
    queries = [
        {
            "query_id": f"q{i}",
            "query": " ".join(rng.choice(words) for _ in range(6)),
            "query_time": t,
        }
        for i, t in enumerate(["2019-05-01", "2024-05-01", None, "2024-05-01", "2019-05-01"])
    ]
    qpath = tmp_path / "queries.jsonl"
    qpath.write_text("".join(json.dumps(q) + "\n" for q in queries), "utf-8")
    model_dir = tmp_path / "model"
    _tiny_model(model_dir, [u["retrieval_text"] for u in units] + [q["query"] for q in queries])

    common = [
        "--corpus-root",
        str(root),
        "--queries",
        str(qpath),
        "--model",
        "tiny/model",
        "--revision",
        "0" * 40,
        "--max-seq-length",
        "32",
        "--budget",
        "64",
        "--models",
        f"tiny={model_dir}",
    ]
    one, two = tmp_path / "one", tmp_path / "two"
    rank_dense.main([*common, "--devices", "cpu", "--out", str(one)])
    rank_dense.main([*common, "--devices", "cpu", "cpu", "--out", str(two)])
    got_one, got_two = (
        _read_gz(one / "dense_rankings_tiny.jsonl.gz"),
        _read_gz(two / "dense_rankings_tiny.jsonl.gz"),
    )
    assert got_one == got_two  # chia corpus cho hai thiết bị không đổi xếp hạng

    st = SentenceTransformer(str(model_dir), device="cpu")
    st.max_seq_length = 32
    unit_emb = torch.nn.functional.normalize(
        torch.tensor(st.encode([u["retrieval_text"] for u in units])), dim=1
    )
    ids = [u["unit_id"] for u in units]
    article_of = {u: article_key(u) for u in ids}
    validity_of = {
        v["unit_id"]: {"valid_from": v["valid_from"], "valid_to": v["valid_to"]} for v in validity
    }
    for q in queries:
        qe = torch.nn.functional.normalize(torch.tensor(st.encode([q["query"]])), dim=1)[0]
        order = torch.argsort(-(unit_emb @ qe), stable=True).tolist()
        expected = rank_articles((ids[i] for i in order), article_of, validity_of, q["query_time"])
        assert got_one[q["query_id"]] == expected, q["query_id"]
        if q["query_time"] == "2024-05-01":
            assert not any(
                a.startswith("doc2:") for a in got_one[q["query_id"]]
            )  # unit hết hiệu lực bị loại
    meta = json.loads((one / "meta_tiny.json").read_text("utf-8"))
    assert meta["queries"] == 5 and meta["units"] == 30 and meta["queries_sha256"]
    assert meta["filter_validity"] is True and meta["unit_set_sha256"] == unit_set_sha256(ids)
    # B0: tắt lọc hiệu lực tường minh thì unit hết hiệu lực quay lại xếp hạng và meta ghi đúng chế độ
    three = tmp_path / "three"
    rank_dense.main([*common, "--devices", "cpu", "--no-validity-filter", "--out", str(three)])
    unfiltered = _read_gz(three / "dense_rankings_tiny.jsonl.gz")
    assert json.loads((three / "meta_tiny.json").read_text("utf-8"))["filter_validity"] is False
    assert any(a.startswith("doc2:") for a in unfiltered["q1"])  # q1 hỏi ngày 2024-05-01


# ---------------------------------------------------------------------------------------------
# chốt chặn của bộ chấm: eval_full chỉ cho hệ không huấn luyện trên Q&A; meta BM25 và dense phải khớp


def test_filter_validity_off_keeps_expired_and_defaults_to_on():
    article_of = {"a#0": "A", "b#0": "B"}
    validity = {
        "a#0": {"valid_from": None, "valid_to": None},
        "b#0": {"valid_from": None, "valid_to": "2020-01-01"},
    }
    assert rank_articles(["b#0", "a#0"], article_of, validity, "2024-01-01") == ["A"]
    assert rank_articles(["b#0", "a#0"], article_of, validity, "2024-01-01", False) == ["B", "A"]


def test_unit_set_fingerprint_ignores_order_but_not_content():
    assert unit_set_sha256(["a", "b", "c"]) == unit_set_sha256(["c", "a", "b"])
    assert unit_set_sha256(["a", "b"]) != unit_set_sha256(["a", "b", "c"])


def test_fine_tuned_models_are_blocked_from_eval_full_unless_declared_untrained():
    sets = ["dev_b", "test_b", "eval_full"]
    assert fine_tuned_on_full(sets, ["p1", "base"], ["base"]) == ["p1"]
    assert fine_tuned_on_full(sets, ["base"], ["base"]) == []
    assert (
        fine_tuned_on_full(["dev_b", "test_b"], ["p1"], []) == []
    )  # không có eval_full thì không chặn
    assert fine_tuned_on_full(sets, ["p1"], []) == ["p1"]  # mặc định coi là đã fine-tune


def _write_rankings(path: Path, rows: dict[str, list[str]]) -> None:
    with gzip.open(path, "wt", encoding="utf-8") as sink:
        for qid, articles in rows.items():
            sink.write(json.dumps({"query_id": qid, "articles": articles}) + "\n")


def _scoring_fixture(tmp_path: Path, dense_unit_hash: str | None = None):
    root = tmp_path / "root"
    (root / "datasets").mkdir(parents=True)
    row = {"query_id": "q1", "gold": ["d:1"], "mask": [], "stratum": "single"}
    for name in ("dev_b", "test_b", "eval_full"):
        (root / "datasets" / f"{name}.jsonl").write_text(json.dumps(row) + "\n", "utf-8")
    inputs, out = tmp_path / "in", tmp_path / "out"
    inputs.mkdir()
    _write_rankings(inputs / "bm25.jsonl.gz", {"q1": ["d:1", "d:2"]})
    meta = {"unit_set_sha256": unit_set_sha256(["u1", "u2"]), "filter_validity": True}
    (inputs / "bm25_meta.json").write_text(json.dumps(meta), "utf-8")
    for tag in ("base", "p1"):
        _write_rankings(inputs / f"dense_rankings_{tag}.jsonl.gz", {"q1": ["d:2", "d:1"]})
        dense_meta = dict(meta, unit_set_sha256=dense_unit_hash or meta["unit_set_sha256"])
        (inputs / f"meta_{tag}.json").write_text(json.dumps(dense_meta), "utf-8")
    return root, inputs, out


def _argv(root, inputs, out, *extra):
    return [
        "--root",
        str(root),
        "--bm25",
        str(inputs / "bm25.jsonl.gz"),
        "--dense",
        f"base={inputs / 'dense_rankings_base.jsonl.gz'}",
        f"p1={inputs / 'dense_rankings_p1.jsonl.gz'}",
        "--out",
        str(out),
        *extra,
    ]


def test_score_rankings_refuses_fine_tuned_model_on_eval_full(tmp_path, monkeypatch):
    import score_rankings

    root, inputs, out = _scoring_fixture(tmp_path)
    monkeypatch.setattr(sys, "argv", ["x", *_argv(root, inputs, out, "--untrained", "base")])
    with pytest.raises(SystemExit, match="in_train"):
        score_rankings.main()
    assert not out.exists()  # dừng trước khi ghi bất cứ thứ gì
    # chỉ chấm dev_b và test_b thì hợp lệ; eval_full hợp lệ khi mọi model khai không huấn luyện
    monkeypatch.setattr(sys, "argv", ["x", *_argv(root, inputs, out, "--sets", "dev_b", "test_b")])
    score_rankings.main()
    ok = tmp_path / "ok"
    monkeypatch.setattr(sys, "argv", ["x", *_argv(root, inputs, ok, "--untrained", "base", "p1")])
    score_rankings.main()
    assert (ok / "results.json").is_file()


def test_score_rankings_stops_on_unit_set_or_validity_mode_mismatch(tmp_path, monkeypatch):
    import score_rankings

    root, inputs, out = _scoring_fixture(tmp_path, dense_unit_hash="0" * 64)
    monkeypatch.setattr(sys, "argv", ["x", *_argv(root, inputs, out, "--untrained", "base", "p1")])
    with pytest.raises(SystemExit, match="unit_set_sha256"):
        score_rankings.main()
    root, inputs, out = _scoring_fixture(tmp_path / "b")
    bm25_meta = json.loads((inputs / "bm25_meta.json").read_text("utf-8"))
    (inputs / "bm25_meta.json").write_text(
        json.dumps(bm25_meta | {"filter_validity": False}), "utf-8"
    )  # BM25 không lọc trộn với dense có lọc
    monkeypatch.setattr(sys, "argv", ["x", *_argv(root, inputs, out, "--untrained", "base", "p1")])
    with pytest.raises(SystemExit, match="filter_validity"):
        score_rankings.main()
    (inputs / "bm25_meta.json").write_text(json.dumps(bm25_meta), "utf-8")  # trả lại meta đúng
    (inputs / "meta_p1.json").unlink()
    with pytest.raises(SystemExit, match="thiếu meta"):
        score_rankings.main()


# ---------------------------------------------------------------------------------------------
# Q1: B0 (không lọc hiệu lực) so C1 rút gọn (lọc hiệu lực, mở rộng văn bản dưới B_pre=100)


def test_graph_seeds_decay_by_first_appearance_of_documents():
    assert graph_seeds(["d1:1", "d1:2", "d2:1", "d1:3"]) == {"d1": 1.0, "d2": 0.5}
    assert graph_seeds(["d1:1", "d2:1", "d3:1"], seed_k=2) == {"d1": 1.0, "d2": 0.5}


def test_graph_extend_replaces_low_seeds_within_budget_and_keeps_top10():
    ranked = [f"a{i}" for i in range(120)]
    out = graph_extend(ranked, ["x1", "a5", "x2", "x3"], extras=2)
    assert out[:98] == ranked[:98] and out[98:100] == [
        "x1",
        "x2",
    ]  # a5 đã có nên bỏ qua, x3 vượt extras
    assert len(set(out)) == len(out) and set(out) == set(ranked) | {"x1", "x2"}
    assert out[:10] == ranked[:10]
    assert graph_extend(ranked, ["x1"], extras=0) == ranked
    with pytest.raises(ValueError):
        graph_extend(ranked, ["x1"], extras=101)


def _q1_fixture(tmp_path: Path):
    from labor_law_rag.official.retrieval import sparse

    root = tmp_path / "root"
    (root / "datasets").mkdir(parents=True)
    units = [
        ("d1:article:1#0", "d1", None, "thuê lao động hợp đồng"),
        ("d1:article:2#0", "d1", None, "nghỉ phép năm"),
        ("d2:article:1#0", "d2", None, "hợp đồng lao động trả lương"),
        ("d3:article:1#0", "d3", "2020-01-01", "tiền lương thôi việc"),  # hết hiệu lực từ 2020
    ]
    with (root / "units.jsonl").open("w", encoding="utf-8") as sink:
        for uid, doc, valid_to, text in units:
            row = {
                "unit_id": uid,
                "doc_id": doc,
                "provision_id": uid.split("#")[0],
                "valid_from": None,
                "valid_to": valid_to,
                "retrieval_text": text,
            }
            sink.write(json.dumps(row, ensure_ascii=False) + "\n")
    (root / "relations.jsonl").write_text(
        json.dumps({"source_id": "d1", "target_id": "d2", "type": "LEGAL_BASIS"}) + "\n", "utf-8"
    )
    sparse.build(root)
    ids = [u[0] for u in units]
    rows = [
        {
            "query_id": "q1",
            "query": "hợp đồng lao động",
            "query_time": "2024-05-01",
            "gold": ["d2:1"],
        },
        {"query_id": "q2", "query": "tiền lương", "query_time": "2024-05-01", "gold": ["d3:1"]},
    ]
    for name in ("dev_b", "test_b", "eval_full"):
        (root / "datasets" / f"{name}.jsonl").write_text(
            "".join(
                json.dumps(r | {"mask": [], "stratum": "single"}, ensure_ascii=False) + "\n"
                for r in rows
            ),
            "utf-8",
        )
    inputs = tmp_path / "in"
    inputs.mkdir()
    filtered = {"q1": ["d1:1", "d1:2"], "q2": ["d1:1"]}
    unfiltered = {
        "q1": ["d1:1", "d1:2"],
        "q2": ["d3:1", "d1:1"],
    }  # q2 chỉ thấy d3:1 khi không lọc hiệu lực
    meta = {"unit_set_sha256": unit_set_sha256(ids)}
    for name, ranking, flt in (
        ("bm25", filtered, True),
        ("bm25_nofilter", unfiltered, False),
        ("dense_rankings_base", filtered, True),
        ("dense_rankings_base_nofilter", unfiltered, False),
    ):
        _write_rankings(inputs / f"{name}.jsonl.gz", ranking)
        meta_name = {
            "bm25": "bm25_meta.json",
            "bm25_nofilter": "bm25_meta_nofilter.json",
            "dense_rankings_base": "meta_base.json",
            "dense_rankings_base_nofilter": "meta_base_nofilter.json",
        }[name]
        (inputs / meta_name).write_text(json.dumps(meta | {"filter_validity": flt}), "utf-8")
    return root, inputs


def _q1_argv(root, inputs, out, *extra):
    return [
        "--root", str(root),
        "--bm25", str(inputs / "bm25.jsonl.gz"),
        "--bm25-nofilter", str(inputs / "bm25_nofilter.jsonl.gz"),
        "--dense",
        f"base={inputs / 'dense_rankings_base.jsonl.gz'}",
        f"base_nofilter={inputs / 'dense_rankings_base_nofilter.jsonl.gz'}",
        "--untrained", "base",
        "--b0", "base",
        "--c1", "base",
        "--graph-docs", "20",
        "--graph-extras", "1",
        "--pair", "c1lite-d20-e1:b0",
        "--out", str(out),
        *extra,
    ]  # fmt: skip


def test_score_rankings_q1_b0_keeps_expired_and_c1lite_pulls_neighbour_document(
    tmp_path, monkeypatch
):
    import score_rankings

    root, inputs = _q1_fixture(tmp_path)
    out = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["x", *_q1_argv(root, inputs, out, "--sets", "eval_full")])
    score_rankings.main()
    result = json.loads((out / "results.json").read_text("utf-8"))["eval_full"]
    mean = {k: v["mean"] for k, v in result["overall"].items()}
    assert mean["base+bm25 R@100"] == 0.0  # lọc hiệu lực bỏ d3:1, d2:1 không nằm trong xếp hạng
    assert mean["b0 R@100"] == 0.5  # q2: B0 không lọc nên còn d3:1 (Điều đã hết hiệu lực)
    assert mean["c1lite-d20-e1 R@100"] == 0.5  # q1: đồ thị kéo d2:1 từ văn bản láng giềng d1
    assert "c1lite-d20-e1:b0" in result["pairs"]
    assert "base_nofilter+bm25" not in {
        k.split(" ")[0] for k in mean
    }  # không trộn dense không lọc với BM25 có lọc


def test_score_rankings_q1_requires_untrained_models_and_matching_filter_meta(
    tmp_path, monkeypatch
):
    import score_rankings

    root, inputs = _q1_fixture(tmp_path)
    argv = _q1_argv(root, inputs, tmp_path / "out", "--sets", "eval_full")
    i = argv.index("--untrained")
    monkeypatch.setattr(sys, "argv", ["x", *argv[:i], *argv[i + 2 :]])  # bỏ "--untrained base"
    with pytest.raises(SystemExit, match="in_train"):
        score_rankings.main()
    monkeypatch.setattr(sys, "argv", ["x", *argv[:i], *argv[i + 2 :], "--sets", "dev_b"])
    with pytest.raises(
        SystemExit, match="--untrained"
    ):  # --b0/--c1 cần khai chưa fine-tune dù không chấm eval_full
        score_rankings.main()
    meta_path = inputs / "meta_base_nofilter.json"
    meta = json.loads(meta_path.read_text("utf-8"))
    meta_path.write_text(
        json.dumps(meta | {"filter_validity": True}), "utf-8"
    )  # bản "nofilter" khai có lọc
    monkeypatch.setattr(sys, "argv", ["x", *argv])
    with pytest.raises(SystemExit, match="không khớp tên"):
        score_rankings.main()
