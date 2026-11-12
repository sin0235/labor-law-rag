"""Đầu vào train v5: như v4 (tách theo câu hỏi) nhưng chia lại dev cho cùng phân phối với phía eval.

Lý do (rà soát 12/11/2026, Trần Phúc Toàn yêu cầu). Dev của v2-v4 sinh từ luật tách rời theo Điều: mọi Điều là gold
phía eval bị cấm ở dev, nên dev dồn về văn bản cũ (Bộ luật Lao động 2012, Nghị định 05/2015) trong khi panel test
hỏi chủ yếu Luật BHXH 2014, Luật Việc làm 2013, Bộ luật Lao động 2019. Khóa chọn checkpoint vì thế đo một phân phối
khác với test.

Luật chia dev mới (không đọc output hệ thống, không dùng câu hỏi eval):
- Tập ứng viên: câu chính thức ngoài split EVAL, có positive, có ít nhất một Điều gold trùng Điều gold phía eval
  (`eval_article_keys.json` của v4: gold gốc và gold gắn lại của toàn bộ split EVAL, không phụ thuộc cách chọn panel).
- Dev là mẫu ngẫu nhiên `DEV_SIZE` câu từ tập ứng viên, seed cố định; phần còn lại và mọi câu khác vào train.
Dev và train tách theo câu hỏi (cùng corpus, có thể chung Điều); câu train gần trùng câu dev do `build_candidates.py`
loại. Giới hạn phải nêu: tập ứng viên dev được xác định bằng danh sách Điều gold phía eval (nhãn, không phải output).
"""

import hashlib
import json
import random
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
V4 = ROOT / "data/processed/expand/training/official_qa_train_inputs_2026-11-12_v4"
OUT = ROOT / "data/processed/expand/training/official_qa_train_inputs_2026-11-12_v5"
DEV_SIZE, SEED = 80, 20261112


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    eval_keys = set(
        json.loads((V4 / "eval_article_keys.json").read_text(encoding="utf-8"))["article_keys"]
    )
    pairs = [json.loads(x) for x in (V4 / "official_pairs.jsonl").open(encoding="utf-8")]
    usable = [p for p in pairs if p["split"] in ("train", "dev")]
    pool = sorted(p["query_id"] for p in usable if set(p["source_article_keys"]) & eval_keys)
    dev = set(random.Random(SEED).sample(pool, DEV_SIZE))
    for p in usable:
        p["split"] = "dev" if p["query_id"] in dev else "train"
    OUT.mkdir(parents=True, exist_ok=False)
    payload = "".join(json.dumps(p, ensure_ascii=False, sort_keys=True) + "\n" for p in pairs)
    (OUT / "official_pairs.jsonl").write_text(payload, encoding="utf-8")
    files = {"official_pairs.jsonl": hashlib.sha256(payload.encode()).hexdigest()}
    for name in ("protected_articles.json", "eval_article_keys.json"):
        (OUT / name).write_bytes((V4 / name).read_bytes())
        files[name] = sha(OUT / name)
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "TRAIN_INPUT_PREPARATION",
        "supersedes": "official_qa_train_inputs_2026-11-12_v4 (giữ nguyên; v5 chỉ chia lại dev)",
        "split_rule": "QUERY_DISJOINT_SHARED_CORPUS",
        "dev_split": {
            "rule": "SEEDED_RANDOM_SAMPLE_FROM_QUERIES_TOUCHING_EVAL_GOLD_ARTICLES",
            "size": DEV_SIZE,
            "seed": SEED,
            "candidate_pool": len(pool),
        },
        "label_strength": "WEAK_TRAIN_LABEL",
        "selection_uses_system_output": False,
        "decided_by": "Trần Phúc Toàn",
        "decided_at": "2026-11-12",
        "counts": {"by_split": dict(Counter(p["split"] for p in pairs))},
        "inputs_sha256": {
            f"official_qa_train_inputs_2026-11-12_v4/{n}": sha(V4 / n)
            for n in ("manifest.json", "official_pairs.jsonl", "eval_article_keys.json")
        },
        "code_sha256": {"build_train_inputs_v5.py": sha(__file__)},
        "files_sha256": files,
        "responsible_person": "Trần Phúc Toàn",
    }
    (OUT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest["dev_split"] | manifest["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
