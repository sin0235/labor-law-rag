import gzip
import json
import random
import sys
from pathlib import Path

import pytest
import torch

from labor_law_rag.official.combined import (
    article_key,
    drop_masked,
    hybrid,
    paired_diff,
    rank_articles,
    score_ranking,
    summarize,
)
from labor_law_rag.official.evaluate import rrf
from labor_law_rag.official.ranking import live_articles

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "official_v2"))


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
    """Bản chép nguyên cách tính trong scripts/official_v2/eval_retrieval.py."""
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
