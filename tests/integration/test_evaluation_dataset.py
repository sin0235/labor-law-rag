import hashlib
import json
from pathlib import Path

import pytest

from labor_law_rag.evaluation.dataset import build_dataset, verify_dataset

REVISION = "699e0d080b010672c2231546a2f4b57bb97b308d"
LABOR_LAW = "45/2019/QH14"
CIVIL_LAW = "91/2015/QH13"
ARTICLE_TEXT = (
    "Thời giờ làm việc\n\n"
    "1. Người lao động được nghỉ giữa giờ:\n\n"
    "a) Trường hợp thứ nhất;\n\n"
    "b) Trường hợp thứ hai.\n\n"
    "2. Người sử dụng lao động phải thông báo."
)


def _write_json(path: Path, value: object) -> bytes:
    payload = (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()
    path.write_bytes(payload)
    return payload


def _refresh_receipt(source_dir: Path) -> None:
    files = []
    for locator in ("law.json", "question.json"):
        payload = (source_dir / locator).read_bytes()
        files.append(
            {
                "source_url": (
                    "https://huggingface.co/datasets/nguyenlab/ALQAC/resolve/"
                    f"{REVISION}/additional_data/ALQAC_2022_training_data/{locator}"
                ),
                "revision": REVISION,
                "locator": locator,
                "http": 200,
                "bytes": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
                "checked_at": "2026-10-10T13:42:32+00:00",
                "status": "DOWNLOADED_VERIFIED_JSON",
            }
        )
    _write_json(source_dir / "receipt.json", {"files": files})


def _fixture(source_dir: Path) -> tuple[list[dict], list[dict]]:
    source_dir.mkdir(parents=True)
    laws = [
        {
            "id": LABOR_LAW,
            "articles": [
                {"id": "1", "text": ARTICLE_TEXT},
                *[
                    {"id": str(i), "text": f"Điều {i} về lao động."}
                    for i in range(2, 15)
                ],
            ],
        },
        {
            "id": CIVIL_LAW,
            "articles": [
                {"id": str(i), "text": f"Nội dung Điều {i} của Bộ luật dân sự."}
                for i in range(1, 10)
            ],
        },
    ]
    questions = []
    for i in range(19):
        questions.append(
            {
                "id": f"q-test-{i:02d}",
                "text": f"Hợp đồng lao động được chấm dứt khi nào? Trường hợp {i}.",
                "answer": f"Đáp án {i}",
                "relevant_articles": [
                    {"law_id": LABOR_LAW, "article_id": str(article_id)}
                    for article_id in range(1, 15)
                ],
            }
        )
    questions.extend(
        [
            {
                "id": "q-near-test",
                "text": "Hợp đồng lao động được chấm dứt khi nào? Trường hợp 0!",
                "answer": "Đáp án ngoài test",
                "relevant_articles": [{"law_id": CIVIL_LAW, "article_id": "9"}],
            },
            {
                "id": "q-near-a",
                "text": "Quy định về thời giờ làm việc?",
                "answer": "Đáp án A",
                "relevant_articles": [{"law_id": CIVIL_LAW, "article_id": "1"}],
            },
            {
                "id": "q-near-b",
                "text": "Quy định về thời giờ làm việc!",
                "answer": "Đáp án B",
                "relevant_articles": [{"law_id": CIVIL_LAW, "article_id": "2"}],
            },
            {
                "id": "q-shared-a",
                "text": "Người lao động cần làm gì trong tình huống này?",
                "answer": "Đáp án C",
                "relevant_articles": [{"law_id": LABOR_LAW, "article_id": "2"}],
            },
            {
                "id": "q-shared-b",
                "text": "Trách nhiệm được xác định ra sao trong tình huống đó?",
                "answer": "Đáp án D",
                "relevant_articles": [{"law_id": LABOR_LAW, "article_id": "2"}],
            },
        ]
    )
    for i in range(3, 9):
        questions.append(
            {
                "id": f"q-independent-{i}",
                "text": f"Câu hỏi độc lập về chủ đề {i} như thế nào?",
                "answer": f"Đáp án độc lập {i}",
                "relevant_articles": [{"law_id": CIVIL_LAW, "article_id": str(i)}],
            }
        )
    _write_json(source_dir / "law.json", laws)
    _write_json(source_dir / "question.json", questions)
    _refresh_receipt(source_dir)
    return laws, questions


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_build_is_deterministic_and_verifiable(tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    _fixture(source_dir)

    first = tmp_path / "first"
    second = tmp_path / "second"
    manifest = build_dataset(source_dir, first)
    build_dataset(source_dir, second)

    assert sorted(p.name for p in first.iterdir()) == sorted(p.name for p in second.iterdir())
    assert {p.name: p.read_bytes() for p in first.iterdir()} == {
        p.name: p.read_bytes() for p in second.iterdir()
    }
    assert manifest["status"] == "FROZEN_DATASET_VERIFIED"
    assert manifest["counts"]["articles"] == 23
    assert manifest["counts"]["queries"] == 19
    assert manifest["benchmark_executed"] is False
    assert set(manifest["runtime_inputs"]) == {
        "articles.jsonl",
        "units.jsonl",
        "edges.jsonl",
        "queries.jsonl",
        "source_sha256",
    }
    mapping = json.loads((first / "mapping.json").read_text(encoding="utf-8"))
    source_key = f"{LABOR_LAW}::article:1"
    assert mapping["articles"][source_key]["article_key"] == source_key
    assert mapping["articles"][source_key]["root_unit_id"].startswith(f"{source_key}::unit:article:")
    assert mapping["articles"][source_key]["unit_ids"]
    assert verify_dataset(first)["valid"] is True


def test_rejects_source_changed_after_receipt(tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    _fixture(source_dir)
    with (source_dir / "law.json").open("ab") as source:
        source.write(b" ")

    with pytest.raises(ValueError, match="checksum|SHA-256|bytes"):
        build_dataset(source_dir, tmp_path / "output")


@pytest.mark.parametrize("duplicate_kind", ["question", "article"])
def test_rejects_duplicate_source_ids(tmp_path: Path, duplicate_kind: str) -> None:
    source_dir = tmp_path / "source"
    laws, questions = _fixture(source_dir)
    if duplicate_kind == "question":
        questions.append({**questions[0], "text": "Bản ghi có ID trùng."})
        _write_json(source_dir / "question.json", questions)
    else:
        laws[0]["articles"].append({"id": "1", "text": "Điều trùng ID."})
        _write_json(source_dir / "law.json", laws)
    _refresh_receipt(source_dir)

    with pytest.raises(ValueError, match="duplicate|trùng"):
        build_dataset(source_dir, tmp_path / "output")


def test_rejects_dangling_label_before_export(tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    _, questions = _fixture(source_dir)
    questions[0]["relevant_articles"] = [{"law_id": LABOR_LAW, "article_id": "404"}]
    _write_json(source_dir / "question.json", questions)
    _refresh_receipt(source_dir)

    with pytest.raises(ValueError, match="reference|tham chiếu|Điều"):
        build_dataset(source_dir, tmp_path / "output")


def test_corpus_does_not_depend_on_questions_or_gold_labels(tmp_path: Path) -> None:
    source_a = tmp_path / "source-a"
    source_b = tmp_path / "source-b"
    _fixture(source_a)
    laws_b, questions_b = _fixture(source_b)
    for question in questions_b:
        if question["id"].startswith("q-test-"):
            question["answer"] = "Nhãn đã đổi"
            question["relevant_articles"].reverse()
    _write_json(source_b / "law.json", laws_b)
    _write_json(source_b / "question.json", questions_b)
    _refresh_receipt(source_b)

    output_a = tmp_path / "output-a"
    output_b = tmp_path / "output-b"
    build_dataset(source_a, output_a)
    build_dataset(source_b, output_b)

    for name in ("articles.jsonl", "units.jsonl", "edges.jsonl", "reference_ledger.jsonl"):
        assert (output_a / name).read_bytes() == (output_b / name).read_bytes()


def test_units_preserve_chapeau_and_unicode_character_spans(tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    _fixture(source_dir)
    output_dir = tmp_path / "output"
    build_dataset(source_dir, output_dir)

    article = next(row for row in _read_jsonl(output_dir / "articles.jsonl") if row["article_id"] == "1")
    units = [row for row in _read_jsonl(output_dir / "units.jsonl") if row["article_key"] == article["article_key"]]
    root = next(row for row in units if row["kind"] == "ARTICLE")
    clause = next(row for row in units if row["kind"] == "CLAUSE" and row["heading"] == "Khoản 1")
    points = [row for row in units if row["kind"] == "POINT"]

    assert root["text"] == article["text"]
    assert clause["parent_unit_id"] == root["unit_id"]
    assert "Người lao động được nghỉ giữa giờ:" in clause["text"]
    assert len(points) == 2
    assert all(article["text"][unit["start"] : unit["end"]] == unit["text"] for unit in units)
    assert all(clause["start"] <= unit["start"] < unit["end"] <= clause["end"] for unit in points)


def test_reference_titles_resolve_from_source_text_or_stay_in_ledger(tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    laws, _ = _fixture(source_dir)
    civil_articles = laws[1]["articles"]
    civil_articles[0]["text"] = (
        "Bộ luật Lao động số 45/2019/QH14 có nội dung tại Điều 1."
    )
    civil_articles[1]["text"] = "Điều 2 của Luật Tên Không Có."
    civil_articles[2]["text"] = "Điều 3 của Bộ luật này."
    _write_json(source_dir / "law.json", laws)
    _refresh_receipt(source_dir)

    output_dir = tmp_path / "output"
    build_dataset(source_dir, output_dir)
    edges = _read_jsonl(output_dir / "edges.jsonl")
    ledger = _read_jsonl(output_dir / "reference_ledger.jsonl")

    labor_target = f"{LABOR_LAW}::article:1::unit:article:0:{len(ARTICLE_TEXT)}"
    title_edge = next(
        edge
        for edge in edges
        if edge["edge_type"] == "REFERENCES"
        and edge["article_key"] == f"{CIVIL_LAW}::article:1"
    )
    assert title_edge["target_unit_id"] == labor_target
    internal_edge = next(
        edge
        for edge in edges
        if edge["edge_type"] == "REFERENCES"
        and edge["article_key"] == f"{CIVIL_LAW}::article:3"
    )
    assert internal_edge["target_unit_id"].startswith(f"{CIVIL_LAW}::article:3::unit:article:")
    unresolved = [row for row in ledger if row["article_key"] == f"{CIVIL_LAW}::article:2"]
    assert len(unresolved) == 1
    assert unresolved[0]["status"] == "UNRESOLVED"
    assert not any(
        edge["edge_type"] == "REFERENCES"
        and edge["article_key"] == f"{CIVIL_LAW}::article:2"
        for edge in edges
    )


def test_test_families_precede_train_and_dev_and_near_duplicates_stay_together(
    tmp_path: Path,
) -> None:
    source_dir = tmp_path / "source"
    _fixture(source_dir)
    output_dir = tmp_path / "output"
    build_dataset(source_dir, output_dir)

    split = json.loads((output_dir / "split_manifest.json").read_text(encoding="utf-8"))
    entries = {row["query_id"]: row for row in split["question_index"]}
    train_ids = {row["query_id"] for row in _read_jsonl(output_dir / "training_candidates.jsonl")}
    dev_ids = {row["query_id"] for row in _read_jsonl(output_dir / "dev_queries.jsonl")}

    assert entries["q-near-test"]["assignment"] == "TEST"
    assert "q-near-test" not in train_ids | dev_ids
    assert entries["q-near-a"]["family_id"] == entries["q-near-b"]["family_id"]
    assert entries["q-shared-a"]["family_id"] == entries["q-shared-b"]["family_id"]
    assert train_ids.isdisjoint(dev_ids)
    assert not ({entries[qid]["family_id"] for qid in train_ids} & {entries[qid]["family_id"] for qid in dev_ids})
    protected = split["test_protection"]
    assert set(protected["query_ids"]) == {f"q-test-{i:02d}" for i in range(19)}
    assert len(protected["article_keys"]) == 14
    assert all("affected_source_ids" in family for family in split["families"])
    assert verify_dataset(output_dir)["valid"] is True


def test_existing_output_is_never_overwritten(tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    _fixture(source_dir)
    output_dir = tmp_path / "existing"
    output_dir.mkdir()
    sentinel = output_dir / "keep.txt"
    sentinel.write_text("giữ nguyên", encoding="utf-8")

    with pytest.raises(FileExistsError):
        build_dataset(source_dir, output_dir)

    assert sentinel.read_text(encoding="utf-8") == "giữ nguyên"
