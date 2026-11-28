"""Trả lời trực tiếp từ selected evidence: áp quy định vào tình huống, trích dẫn theo ID evidence (26/11/2026).

Khác `extract_then_answer`: câu trả lời không bị ràng buộc vào đoạn trích, nên chỉ kiểm được rằng mọi trích dẫn trỏ
tới evidence có thật trong context; không chứng minh nội dung câu được evidence hỗ trợ.
"""

from __future__ import annotations

import json
import re

PROMPT_VERSION = "direct_answer_v2"
COVERAGE = ("SUFFICIENT", "PARTIAL", "INSUFFICIENT")
_CITE = re.compile(r"\[(E\d+)\]")
_SYSTEM = """Bạn là trợ lý pháp luật lao động Việt Nam, giải đáp tận tình, lịch sự. Chỉ dựa trên các căn cứ được cung cấp.
Cách làm:
1. Tách câu hỏi thành từng ý cần kết luận và xác định các tình tiết quyết định.
2. Tìm căn cứ điều chỉnh đúng đối tượng và đúng thời điểm hỏi. Căn cứ chỉ giống từ khóa nhưng khác đối tượng thì không dùng.
3. Kiểm đủ điều kiện, ngoại lệ, điều khoản chuyển tiếp trước khi kết luận.
4. Ý nào căn cứ cho phép thì trả lời được phần nào trả lời phần đó, kết luận rõ ràng và áp vào tình huống của người hỏi.
   Ý nào không đủ căn cứ thì nói thẳng là chưa đủ căn cứ để trả lời ý đó, không đoán.
Cách trình bày (tiếng Việt, trang nhã, mạch lạc, ấm áp vừa phải, không dài dòng):
- Một câu mở đầu lịch sự nhắc lại vấn đề của người hỏi.
- Phần giải đáp: mỗi ý một đoạn ngắn, nêu kết luận trước, lý do và điều kiện sau.
- Nếu còn ý chưa đủ căn cứ: một đoạn riêng bắt đầu bằng "Phần chưa đủ căn cứ:", nêu rõ ý nào và cần thêm gì.
- Một câu kết ngắn, thiện chí. Không hứa hẹn, không khen ngợi sáo rỗng.
Quy tắc nội dung:
- Sau mỗi ý dựa vào căn cứ nào, ghi ID căn cứ đó trong ngoặc vuông, ví dụ [E2].
- Không dùng kiến thức ngoài căn cứ, không tự thêm điều kiện, con số hay thời hạn. Câu mở đầu và câu kết không được
  chứa nội dung pháp lý. Thiếu tình tiết quyết định thì trả lời theo từng trường hợp.
- coverage: SUFFICIENT khi trả lời được mọi ý; PARTIAL khi chỉ một phần; INSUFFICIENT khi không trả lời được ý nào
  (answer vẫn là lời nhắn lịch sự nói chưa đủ căn cứ và cần thêm gì, evidence_ids rỗng).
Chỉ xuất JSON: {"coverage": "...", "answer": "...", "evidence_ids": ["E1"]}"""


def direct_messages(context: dict) -> list[dict[str, str]]:
    blocks = []
    for row in context["evidence"]:
        c = row["citation"]
        label = " — ".join(x for x in (c["document_number"], c["locator"]) if x)
        blocks.append(f"[{row['evidence_id']}] {label}\n{row['text']}")
    when = context.get("legal_as_of") or "không nêu"
    user = f"NGÀY HỎI: {when}\n\nCÂU HỎI:\n{context['question']}\n\nCĂN CỨ:\n" + "\n\n".join(blocks)
    return [{"role": "system", "content": _SYSTEM}, {"role": "user", "content": user}]


def parse_direct_answer(reply: str, context: dict) -> dict:
    """Kiểm schema và mọi ID trích dẫn thuộc context; sai thì `ValueError`, không sửa nội dung."""
    match = re.search(r"\{.*\}", reply, re.DOTALL)
    if not match:
        raise ValueError("đầu ra không có JSON")
    value = json.loads(match.group(0))
    if set(value) != {"coverage", "answer", "evidence_ids"}:
        raise ValueError("đầu ra sai schema")
    coverage, answer, cited = value["coverage"], value["answer"], value["evidence_ids"]
    if coverage not in COVERAGE or not isinstance(answer, str) or not isinstance(cited, list):
        raise ValueError("đầu ra sai kiểu")
    known = {row["evidence_id"] for row in context["evidence"]}
    inline = _CITE.findall(answer)
    if not set(cited) <= known or not set(inline) <= known:
        raise ValueError("trích dẫn evidence không có trong context")
    if not answer.strip():
        raise ValueError("answer rỗng")
    if coverage != "INSUFFICIENT" and not cited:
        raise ValueError("câu trả lời không có trích dẫn")
    return {
        "coverage": coverage,
        "answer": answer.strip(),
        "evidence_ids": list(dict.fromkeys([*cited, *inline])),
    }
