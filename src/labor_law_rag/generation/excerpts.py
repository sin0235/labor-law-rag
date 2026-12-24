"""Chiếu lựa chọn nguồn thành câu trích, không sinh thêm nội dung pháp luật."""

from __future__ import annotations

from labor_law_rag.generation.context import (
    source_quote_text,
    validate_generator_context,
    validate_source_window,
)


def expand_source_selection(selection: dict, context: dict) -> dict:
    """Kiểm schema/ID rồi lấy nguyên văn; QA tiếp tục kiểm binding và gate của hệ thống."""
    value = validate_generator_context(context)
    if not isinstance(selection, dict) or set(selection) != {"coverage", "sources"}:
        raise ValueError("source selection sai schema đóng")
    coverage, sources = selection["coverage"], selection["sources"]
    if (
        not isinstance(coverage, str)
        or coverage not in {"SUFFICIENT", "PARTIAL", "INSUFFICIENT"}
        or not isinstance(sources, dict)
        or any(not isinstance(key, str) or item is not True for key, item in sources.items())
        or (coverage == "INSUFFICIENT") != (not sources)
    ):
        raise ValueError("source selection sai coverage hoặc nguồn")
    if not set(sources) <= {row["evidence_id"] for row in value["evidence"]}:
        raise ValueError("source selection có evidence ID ngoài context")
    rows = [
        (row, _merge_key({"text": source_quote_text(row, value["system"])}, row, value["system"]))
        for row in value["evidence"]
    ]
    # B0 chọn Điều-version; không để lựa chọn một window làm rơi điều kiện ở window khác.
    selected_articles = {
        key for row, key in rows if row["evidence_id"] in sources and key is not None
    }
    claims = []
    for row, article_key in rows:
        if row["evidence_id"] not in sources and article_key not in selected_articles:
            continue
        claims.append(
            {
                "claim_id": f"Q{len(claims) + 1}",
                "claim_type": "QUOTE",
                "evidence_ids": [row["evidence_id"]],
                "case_fact_ids": [],
                "issue_ids": list(row.get("issue_ids", [])),
                "depends_on": [],
                "text": source_quote_text(row, value["system"]),
            }
        )
    result = {"coverage": coverage, "claims": claims}
    if not claims:
        result["abstain_reason_code"] = "INSUFFICIENT_EVIDENCE"
    return result


def render_quote_answer(claims: list[dict], context: dict) -> str:
    """Hiển thị nguồn và dấu trích; không biến câu nguồn thành kết luận cho người hỏi."""
    evidence = {row["evidence_id"]: row for row in context["evidence"]}
    pieces = []
    merge_groups = {}
    for index, claim in enumerate(claims):
        if claim["claim_type"] != "QUOTE" or len(claim["evidence_ids"]) != 1:
            raise ValueError("renderer trích nguồn chỉ nhận QUOTE có một evidence")
        row = evidence[claim["evidence_ids"][0]]
        if claim["text"] != source_quote_text(row, context["system"]):
            raise ValueError("câu trích đã khác nguồn")
        pieces.append(
            _render_piece(row, _with_extent_markers(claim["text"], row), context["system"])
        )
        merge_key = _merge_key(claim, row, context["system"])
        if merge_key is not None:
            merge_groups.setdefault(merge_key, []).append((index, claim, row))

    for entries in merge_groups.values():
        if len(entries) < 2:
            continue
        merged_text = _merge_window_text(entries)
        if merged_text is None:
            continue
        first_index, _claim, first_row = entries[0]
        pieces[first_index] = _render_piece(first_row, merged_text, context["system"])
        for index, _claim, _row in entries[1:]:
            pieces[index] = None
    return "\n\n".join(piece for piece in pieces if piece is not None)


def _render_piece(row: dict, excerpt: str, system: str) -> str:
    """Nêu tên văn bản cùng số hiệu và locator của đoạn được trích."""
    citation = row["citation"]
    label = [citation["title"]]
    if citation["document_number"]:
        label.append(citation["document_number"])
    label.append(citation["locator"])
    if system in {"C1", "P1"} and row.get("applicable_segments"):
        spans = dict.fromkeys(
            (item["start_inclusive"], item["end_exclusive"]) for item in row["applicable_segments"]
        )
        label.append(
            "Thời gian nguồn: "
            + "; ".join(f"từ {start} đến trước {end}" for start, end in sorted(spans))
        )
    return f"Trích {' — '.join(label)}:\n“{excerpt}”"


def _source_window(row: dict) -> dict | None:
    try:
        return validate_source_window(row.get("source_window"))
    except (TypeError, ValueError):
        return None


def _with_extent_markers(text: str, row: dict) -> str:
    window = _source_window(row)
    if window is None:
        return text
    before = "…" if window["word_start"] > 0 else ""
    after = "…" if window["word_end"] < window["total_words"] else ""
    return f"{before}{text}{after}"


def _merge_key(claim: dict, row: dict, system: str) -> tuple | None:
    if system != "B0":
        return None
    window = _source_window(row)
    citation = row.get("citation")
    text = claim.get("text")
    required_citation_fields = {"document_number", "title", "locator", "version_id", "url"}
    if (
        window is None
        or not isinstance(citation, dict)
        or not required_citation_fields <= set(citation)
        or any(value is not None and not isinstance(value, str) for value in citation.values())
        or not isinstance(text, str)
        or " ".join(text.split()) != text
    ):
        return None
    words = text.split(" ")
    if (
        not words
        or any(not word for word in words)
        or len(words) != window["word_end"] - window["word_start"]
    ):
        return None
    citation_identity = tuple(sorted(citation.items()))
    return citation_identity, window["total_words"]


def _merge_window_text(entries: list[tuple[int, dict, dict]]) -> str | None:
    """Gộp các từ có vị trí đã cung cấp; trả None nếu overlap mâu thuẫn."""
    words_by_position = {}
    for _index, claim, row in entries:
        window = _source_window(row)
        if window is None:
            return None
        words = claim["text"].split(" ")
        for offset, word in enumerate(words):
            position = window["word_start"] + offset
            existing = words_by_position.get(position)
            if existing is not None and existing != word:
                return None
            words_by_position[position] = word

    positions = sorted(words_by_position)
    if not positions:
        return None
    segments = []
    current = [words_by_position[positions[0]]]
    previous = positions[0]
    for position in positions[1:]:
        if position == previous + 1:
            current.append(words_by_position[position])
        else:
            segments.append(" ".join(current))
            current = [words_by_position[position]]
        previous = position
    segments.append(" ".join(current))

    excerpt = " … ".join(segments)
    if positions[0] > 0:
        excerpt = "… " + excerpt
    first_window = _source_window(entries[0][2])
    if first_window is None:
        return None
    total_words = first_window["total_words"]
    if positions[-1] + 1 < total_words:
        excerpt += " …"
    return excerpt
