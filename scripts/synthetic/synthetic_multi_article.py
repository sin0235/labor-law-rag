"""Bộ sinh câu hỏi tổng hợp nhiều Điều trên corpus v2 r7 (Task 1 & Task 2).

Bao gồm các subcommand và API chính:
- `seeds`: lập bộ seed nhiều Điều nguyên vẹn từ `OFFICIAL_QA/train`, chuẩn hóa khóa Điều thống nhất
  giữa `<doc_id>:<label>` và `<DOC_ID_UPPER>::article:<label>` (kể cả UUID hoa/thường), lọc cụm giữ ra
  865 Điều, lọc cặp tương đương trực tiếp và bộ vượt `max_chars`, tính giao khoảng hiệu lực
  `anchor_range` từ `end_known` trong `units.jsonl`, chia quota theo phần dư lớn nhất (hòa chọn
  bậc nhỏ) kèm áp trần theo số bộ phân biệt, và lập hàng đợi pilot 100 lượt (`pilot_queue.jsonl`).
- `generate`: sinh một vòng duy nhất mỗi `attempt_id` (tối đa 1 + 1 + k lượt gọi cho bậc k) với
  prompt giấu chủ đề Điều phụ (hiện tại bản v3, hỗ trợ trường tự kiểm `check`), chấm đủ nguồn
  (`supported_with_all`, `joint_conclusion`, `secondary_hidden`, `realistic`, `leak`) và chấm
  đối chiếu bỏ từng Điều (`supported_without`); hỗ trợ resume theo `attempt_id` qua proxy local
  dùng `make_call` của `synthetic_queries_v2`.
- `pilot2-queue`: lập hàng đợi pilot vòng 2 với `attempt_id` mới hoàn toàn (ưu tiên seed chưa thử
  ở vòng trước, hết mới dùng `variant_index` mới).
- `filter`: kiểm lại trạng thái judge, xác minh `source_span` (NFC + gộp khoảng trắng + độ dài tối
  thiểu), xác minh ngày hỏi và hiệu lực từng Điều (`in_force`), khử trùng hai tầng (nội bộ và tập
  `protected` gồm train + mọi tập eval), đo mốc tham chiếu Điều phụ `OFFICIAL_QA` train nhiều Điều
  và ứng viên pilot trước cổng `dieu_phu_de`, áp cổng `dieu_phu_de` (loại nếu Điều phụ hạng BM25
  <= 10), ghi `accepted.jsonl`, báo cáo JSON (hỗ trợ đối chiếu vòng 1) và file mẫu đọc thủ công.
"""

from __future__ import annotations

import argparse
import collections
import concurrent.futures as cf
import datetime as dt
import hashlib
import json
import os
import random
import re
import sys
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
if str(_REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "src"))

from labor_law_rag.official.corpus.validity import in_force
from labor_law_rag.official.retrieval.sparse import load as load_bm25
from labor_law_rag.official.retrieval.sparse import query_tokens
from scripts.synthetic import synthetic_queries_v2 as sq2

WEIGHTS: dict[int, int] = {2: 260, 3: 77, 4: 17, 5: 8, 6: 2}
MAX_VARIANTS_PER_SEED: dict[int, int] = {2: 2, 3: 2, 4: 1, 5: 1, 6: 1}
FULL_DEGREE_CAPS: dict[int, int] = {2: 390, 3: 144, 4: 15, 5: 8, 6: 2}
DEFAULT_FULL_VARIANTS: dict[int, int] = {2: 6, 3: 6, 4: 3, 5: 3, 6: 3}
EXPECTED_R7_COUNTS_BEFORE_LEN: dict[int, int] = {2: 204, 3: 73, 4: 15, 5: 8, 6: 2}
EXPECTED_R7_ANCHORABLE = 292
EXPECTED_R7_TOTAL_SETS = 302

DEFAULT_MAX_CHARS = 24000
DEFAULT_CUTOFF = "2026-11-18"
MIN_SPAN_CHARS = 20
BM25_RETRIEVE_K = 1000
SECONDARY_BM25_MAX_RANK_DROP = 10
PILOT_MIN_PASS_RATE = 0.25
PILOT_MAX_SEC_TOP10_MARGIN = 0.10
PROMPT_REVISION = "v2"

VARIANT_ANGLES_V2 = (
    "Hỏi trực tiếp về quyền lợi hoặc nghĩa vụ trong tình huống của người lao động.",
    "Hỏi dưới góc độ người sử dụng lao động hoặc cán bộ nhân sự đang xử lý hồ sơ cho nhân viên.",
    "Nêu một cách hiểu hoặc thông báo từ phía công ty rồi hỏi làm vậy có đúng quy định không.",
    "Hỏi về cách tính toán hoặc phương án giải quyết khi gặp tình huống phát sinh cụ thể.",
)

VARIANT_ANGLES_V3 = (
    "Hỏi trực tiếp về quyền lợi, điều kiện hoặc nghĩa vụ trong tình huống của người lao động.",
    "Hỏi dưới góc độ người sử dụng lao động hoặc cán bộ nhân sự đang xử lý tình huống cụ thể.",
    "Nêu một cách hiểu hoặc thông báo từ phía công ty rồi hỏi làm vậy có đúng quy định không.",
    "Hỏi về cách tính toán hoặc phương án áp dụng cho một tình huống cụ thể.",
)

VARIANT_ANGLES = VARIANT_ANGLES_V2

# Hướng dẫn dạng câu hỏi của phiên bản v3 dành riêng cho bài toán nhiều Điều (giữ lại để tái lập).
MULTI_FORM_INSTRUCTIONS: dict[str, str] = {
    "NGAN": (
        "câu hỏi gọn khoảng 20 đến 45 từ, hỏi thẳng ĐÚNG MỘT ý duy nhất, nhưng phải nêu đủ "
        "các dữ kiện sự kiện thiết yếu (chủ thể, loại hợp đồng/đơn vị, loại việc/bệnh...) "
        "để áp dụng chặt chẽ trọn vẹn cả {k} Điều."
    ),
    "KE_TINH_HUONG": (
        "dài 40 đến 110 từ (2 đến 4 câu): kể MỘT tình huống nhất quán với đầy đủ chi tiết sự kiện "
        "thực tế cần thiết, rồi hỏi ĐÚNG MỘT câu hỏi duy nhất chốt vào điểm giao các Điều "
        "(TUYỆT ĐỐI chỉ 1 ý hỏi, không hỏi 2 ý)."
    ),
    "XAC_NHAN": (
        "dài 25 đến 85 từ: người hỏi nêu đủ chi tiết hoàn cảnh của mình và kể một kết luận hoặc "
        "thông báo ngắn nghe được từ công ty/đồng nghiệp (CHỈ nêu kết quả họ khẳng định, KHÔNG "
        "nêu lý do pháp lý hay mức/con số đáp án), rồi hỏi như vậy có đúng không."
    ),
    "THU_TUC": (
        "dài 25 đến 75 từ: hỏi điều kiện bắt buộc, bên có thẩm quyền quyết định hay tính hợp pháp "
        "của ĐÚNG MỘT yêu cầu trong tình huống cụ thể (chỉ hỏi hồ sơ/thẩm quyền khi chính yếu tố "
        "đó là điểm quyết định và vẫn giấu Điều phụ; nếu không, chuyển sang hỏi thẳng một ý về "
        "quyền lợi hoặc kết quả áp dụng)."
    ),
}

GEN_SYSTEM_V2 = (
    "Bạn tạo dữ liệu huấn luyện truy xuất văn bản pháp luật lao động Việt Nam cho câu hỏi "
    "cần phối hợp nhiều Điều luật."
)

GEN_USER_V2 = """Dưới đây là {k} Điều quy định pháp luật cần ĐỒNG THỜI làm căn cứ trả lời một câu hỏi:

{articles_block}

Nhiệm vụ:
1. Chọn MỘT Điều làm Điều CHÍNH (`primary_article`) — Điều trả lời trực tiếp nhất nhu cầu bề mặt của người hỏi. Các Điều còn lại là Điều PHỤ (đóng vai trò điều kiện ràng buộc, loại trừ, giới hạn, căn cứ tính toán hoặc quy định liên đới làm thay đổi kết quả).
2. Nghĩ ra MỘT tình huống đời sống hoặc công việc cụ thể, viết MỘT câu hỏi tự nhiên (`query`) và MỘT kết luận tổng hợp thống nhất (`conclusion`).
   - Câu hỏi chỉ hỏi MỘT ý chính duy nhất (ví dụ "có được hưởng không?", "mức nhận tính ra sao?", "công ty làm vậy có đúng không?"). TUYỆT ĐỐI KHÔNG ghép 2 câu hỏi (như "...và công ty phải xử lý thủ tục ra sao?").
   - Kết luận PHẢI đòi hỏi đồng thời CẢ {k} Điều: nếu bỏ bất kỳ một Điều nào trong {k} Điều thì các Điều còn lại KHÔNG thể chứng minh đầy đủ kết luận đó.
3. QUY TẮC GIẤU ĐIỀU PHỤ (RẤT QUAN TRỌNG):
   - Câu hỏi chỉ kể tình huống sự kiện đời thường của người hỏi và hỏi thẳng vào vấn đề CHÍNH.
   - KHÔNG nêu tên, chủ đề quy định, tiêu đề hay thuật ngữ chuyên môn/từ khóa đặc trưng của bất kỳ Điều PHỤ nào (ví dụ: nếu Điều phụ quy định về thủ tục, hồ sơ, thời hạn nộp, sửa đổi giấy tờ, mức trần, ngoại lệ... thì KHÔNG nhắc các cụm từ chuyên ngành đó trong câu hỏi; thay vì dùng từ ngữ của luật, hãy mô tả sự việc bằng ngôn ngữ đời thường tự nhiên).
4. Hình thức câu hỏi: {form}
   Góc tiếp cận gợi ý: {angle}
   {hints}{time_line}5. Ràng buộc văn bản và đoạn trích:
   - Không nhắc số hiệu văn bản, số Điều, Khoản, Điểm.
   - Không chép nguyên cụm từ 6 từ liên tiếp trở lên của bất kỳ Điều nào; không nêu sẵn đáp án.
   - Với mỗi Điều trong {k} Điều, trích nguyên văn một đoạn liên tiếp (`source_span`) dài ít nhất 25 ký tự nằm chính xác trong Điều đó để chứng minh vai trò của nó trong lập luận chung.

Nếu các Điều thực sự không thể kết nối tự nhiên để mọi Điều đều bắt buộc cho một kết luận chung, trả về JSON: {{"skip": true, "reason": "một câu ngắn"}}.
Ngược lại, CHỈ trả về một JSON hợp lệ đúng mẫu sau (không thêm chữ ngoài JSON):
{{"skip": false, "query": "...", "conclusion": "...", "primary_article": "<article_key>", "evidence": [{{"article_key": "<article_key>", "role": "chinh|phu: mô tả vai trò ngắn", "source_span": "..."}}]}}"""

GEN_SYSTEM_V3 = (
    "Bạn tạo dữ liệu huấn luyện truy xuất văn bản pháp luật lao động Việt Nam cho câu hỏi "
    "tình huống cần phối hợp đồng thời nhiều Điều luật, bảo đảm mọi Điều đều là mắt xích "
    "bắt buộc cho một câu hỏi duy nhất và không suy diễn dữ kiện ngoài văn bản."
)

GEN_USER_V3 = """Dưới đây là {k} Điều quy định pháp luật cần ĐỒNG THỜI làm căn cứ trả lời một câu hỏi:

{articles_block}

Nhiệm vụ:
1. Chọn MỘT Điều làm Điều CHÍNH (`primary_article`) — Điều trả lời trực tiếp nhất ý hỏi trên bề mặt của người hỏi. Các Điều còn lại là Điều PHỤ (làm mắt xích bắt buộc: điều kiện áp dụng/đối tượng, ngoại lệ/loại trừ, khấu trừ/giới hạn, căn cứ định nghĩa trung gian hoặc quy định sửa đổi/chuyển tiếp làm thay đổi kết quả).
   Các cách kết nối tự nhiên nên ưu tiên trước khi cân nhắc bỏ qua:
   - Đối chiếu xung đột, loại trừ hoặc khấu trừ chéo (ví dụ một Điều cho phép chung, Điều kia trừ thời gian hoặc loại trừ đối tượng; hoặc hai văn bản quy định khác nhau).
   - Bắc cầu khái niệm/đối tượng -> hệ quả (Điều phụ xác định tư cách đối tượng, loại đơn vị, loại hợp đồng, loại địa bàn hoặc thẩm quyền phân cấp quyết định kết quả ở Điều chính).
   - Cặp Điều gốc + Điều sửa đổi/bổ sung: KHÔNG bỏ qua vội; hãy đặt tình huống cần đồng thời phần không bị sửa (hoặc đối tượng/mốc cũ) ở Điều gốc VÀ nội dung sửa đổi/chuyển tiếp ở Điều mới. Chỉ bỏ qua nếu Điều mới bãi bỏ/thay thế hoàn toàn Điều cũ khiến Điều cũ không còn vai trò gì.
   - Nếu kết luận phụ thuộc một nhánh hoàn cảnh (ví dụ bổ nhiệm hay phụ trách, bệnh thông thường hay dài ngày, cơ quan tự chủ hay chưa, công dân Việt Nam hay người nước ngoài): CHỦ ĐỘNG chọn dứt khoát một nhánh và viết thẳng sự kiện đó vào tình huống `query` thay vì bỏ qua.

2. Thiết kế MỘT tình huống nhất quán, viết MỘT câu hỏi (`query`) và MỘT kết luận (`conclusion`) đạt CẢ BA yêu cầu sau:
   a) MỘT Ý HỎI DUY NHẤT & BẮT BUỘC CẢ {k} ĐIỀU (`joint_conclusion`):
      - `query` chỉ hỏi ĐÚNG MỘT câu hỏi hẹp, chốt thẳng (ví dụ "có được hưởng không?", "công ty làm vậy có đúng không?", "tối đa bao nhiêu?", "bên nào quyết định?").
      - TUYỆT ĐỐI KHÔNG hỏi liệt kê rộng ("được nhận những quyền lợi nào?", "phải chịu trách nhiệm gì?") và KHÔNG ghép hai câu hỏi hay hai sự kiện song song (như vừa hỏi địa điểm vừa hỏi giờ làm; vừa hỏi nghỉ ốm vừa hỏi khám thai; vừa hỏi được hưởng không vừa hỏi thủ tục).
      - Cài tình tiết trong `query` chạm đúng điểm giao hoặc ngoại lệ giữa các Điều sao cho thiếu bất kỳ Điều nào thì câu trả lời cho CHÍNH câu hỏi đó bị đảo ngược, sai hoặc thiếu mắt xích/đại lượng bắt buộc.
      - QUY TẮC VIẾT `conclusion`: CHỈ trả lời đúng câu hỏi ở `query`. TUYỆT ĐỐI KHÔNG nhồi thêm vế thủ tục, hồ sơ, thẩm quyền, nguyên tắc chung hay chế độ khác vào cuối `conclusion` nếu câu hỏi đã trả lời xong mà không cần chúng. Nếu Điều phụ là thủ tục/thẩm quyền/giới hạn, hãy cho nhân vật trong `query` chưa làm thủ tục đó hoặc chạm đúng giới hạn đó để Điều phụ trực tiếp quyết định đáp án Có/Không của `query`.

   b) ĐỦ DỮ KIỆN SỰ KIỆN & CHỈ DỰA TRÊN VĂN BẢN (`supported_with_all`):
      - Rà toàn bộ điều kiện đầu vào của cả {k} Điều (quốc tịch/công dân Việt Nam hay nước ngoài, loại hợp đồng, loại đơn vị công lập/tự chủ/doanh nghiệp, đối tượng công chức/viên chức, tính chất bệnh thông thường hay dài ngày, điều kiện làm việc bình thường, nghỉ việc riêng không hưởng lương, đủ tuổi/thâm niên, loại giấy tờ hoặc cơ quan kết luận như Hội đồng giám định y khoa, cơ sở khám bệnh chữa bệnh...) và cài ĐẦY ĐỦ các sự kiện đó vào `query` bằng ngôn ngữ tự nhiên chính xác.
      - Không dùng từ chung chung làm sai lệch phạm vi pháp lý (ví dụ: không viết "bảo hiểm bắt buộc" nếu văn bản chỉ quy định "bảo hiểm xã hội bắt buộc"; không thay "nghỉ việc riêng không hưởng lương" bằng "nghỉ không lương" chung chung nếu luật phân biệt; không thay "Hội đồng giám định y khoa" bằng "bác sĩ").
      - CẤM SUY DIỄN NGOÀI VĂN BẢN trong `conclusion`: Mọi con số, mức lương cơ sở, tỷ lệ, ngoại lệ hay quy định trong `conclusion` phải có trong {k} Điều đính kèm. Nếu văn bản ghi "0,15 lần mức lương cơ sở" thì kết luận giữ nguyên "0,15 lần mức lương cơ sở", TUYỆT ĐỐI KHÔNG tự điền con số lương cơ sở từ kiến thức ngoài.
      - Kết luận phải phản ánh đúng và đầy đủ ngoại lệ/điều kiện kèm theo của văn bản (như "và", "hoặc", trường hợp chưa có công đoàn cơ sở, mốc hiệu lực như "từ ngày 01/01/2018"), hoặc cài sẵn điều kiện nền vào tình huống `query` để kết luận chặt chẽ tuyệt đối.

   c) GIẤU ĐIỀU PHỤ & KHÔNG LEAK (`secondary_hidden`, `dieu_phu_de`, không `leak`):
      - `query` chỉ kể sự kiện đời thường của người hỏi và hỏi vào vấn đề CHÍNH; KHÔNG nêu tên, tiêu đề, chủ đề quy định hay thuật ngữ chuyên môn/từ khóa đặc trưng của bất kỳ Điều PHỤ nào (như "hồ sơ", "thủ tục", "phân cấp", "trần", "di chuyển trong nội bộ doanh nghiệp", "bảo lưu thời gian đóng"...); diễn đạt hoàn cảnh bằng lời đời thường tự nhiên.
      - Không nêu số hiệu văn bản, số Điều, Khoản, Điểm; không chép cụm từ 6 từ liên tiếp trở lên của bất kỳ Điều nào; không đặt con số hoàn cảnh trùng đúng ngưỡng đáp án (ví dụ không nói "dự định nghỉ đúng 20 ngày" khi đáp án tối đa là 20 ngày); với dạng xác nhận chỉ kể nhận định kết quả của công ty/đồng nghiệp, không nêu sẵn lý do pháp lý của đáp án.

3. Hình thức câu hỏi: {form}
   Góc tiếp cận gợi ý: {angle}
   {hints}{time_line}4. Đoạn trích chứng minh:
   - Với mỗi Điều trong {k} Điều, trích nguyên văn một đoạn liên tiếp (`source_span`) dài ít nhất 25 ký tự nằm chính xác trong nội dung Điều đó (không tự sửa chữ hay rút gọn ngắt giữa câu).

Nếu các Điều thực sự rời rạc, bao trùm hoàn toàn lẫn nhau hoặc không thể có câu hỏi một ý nào mà mọi Điều đều bắt buộc cho kết luận (tránh cố ghép hai vế độc lập), trả về JSON: {{"skip": true, "reason": "một câu ngắn"}}.
Ngược lại, CHỈ trả về một JSON hợp lệ đúng mẫu sau (trường `check` ghi ngắn 1-2 câu tự rà: mỗi Điều giữ mắt xích gì, `query` đã đủ hết dữ kiện điều kiện chưa, `conclusion` có tự bịa số ngoài hoặc nhồi vế thừa không):
{{"skip": false, "check": "...", "query": "...", "conclusion": "...", "primary_article": "<article_key>", "evidence": [{{"article_key": "<article_key>", "role": "chinh|phu: mô tả vai trò ngắn", "source_span": "..."}}]}}"""

GEN_SYSTEM = GEN_SYSTEM_V2
GEN_USER = GEN_USER_V2

JUDGE_FULL_PROMPT = """Bạn kiểm tra chất lượng câu hỏi huấn luyện cần phối hợp nhiều Điều luật Việt Nam.

CÂU HỎI:
\"\"\"{query}\"\"\"

KẾT LUẬN CẦN KIỂM:
\"\"\"{conclusion}\"\"\"

Điều được đánh dấu là Điều CHÍNH: {primary_article}
Các Điều còn lại là Điều PHỤ: {secondary_articles}

NGUỒN VĂN BẢN ĐẦY ĐỦ ({k} Điều):
{articles_block}

Hãy đánh giá 5 tiêu chí độc lập, CHỈ dựa vào đúng văn bản đính kèm (cấm suy diễn từ kiến thức ngoài):
1. supported_with_all (true/false): toàn bộ kết luận trả lời câu hỏi có được chứng minh đầy đủ, chặt chẽ từ {k} Điều đính kèm không?
2. joint_conclusion (true/false): câu hỏi có hỏi một bài toán thống nhất đòi hỏi phối hợp các Điều, hay là ghép các vế độc lập có thể giải riêng từng vế? (false nếu có thể giải tách thành nhiều vế độc lập).
3. secondary_hidden (true/false): câu hỏi có giữ ẩn được chủ đề quy định của các Điều phụ không? Đặt true nếu người hỏi chỉ kể tình huống sự kiện thực tế và hỏi về vấn đề chính, KHÔNG nêu thẳng tên, tiêu đề, thuật ngữ pháp lý đặc trưng hay đặt câu hỏi riêng về chủ đề của Điều phụ (ví dụ: hỏi chế độ ốm đau thì không nhắc "hồ sơ", "thủ tục", "sửa đổi giấy tờ" nếu đó là Điều phụ; việc kể các chi tiết hoàn cảnh đời thường như đi làm ở tỉnh khác, tuổi tác, số năm đóng bảo hiểm... để tạo tình huống hợp lệ vẫn được tính là true miễn không nhắc thẳng tên/thuật ngữ quy định của Điều phụ).
4. realistic (true/false): câu hỏi có tự nhiên như người dân hoặc doanh nghiệp thật gửi lên cổng hỏi đáp chính sách không?
5. leak (true/false): câu hỏi có nêu sẵn đáp án, chép nguyên cụm từ then chốt của quy định, hoặc nhắc số Điều/Khoản/văn bản không?

Chỉ trả về một dòng JSON:
{{"supported_with_all": true|false, "joint_conclusion": true|false, "secondary_hidden": true|false, "realistic": true|false, "leak": true|false, "reason": "một câu ngắn"}}"""

JUDGE_WITHOUT_PROMPT = """Bạn kiểm tra xem một kết luận pháp lý có còn đủ căn cứ hay không khi ĐÃ BỎ BỚT một Điều luật.

CÂU HỎI:
\"\"\"{query}\"\"\"

KẾT LUẬN CẦN KIỂM:
\"\"\"{conclusion}\"\"\"

CHỈ CÁC ĐIỀU CÒN LẠI DƯỚI ĐÂY ĐƯỢC CUNG CẤP (tuyệt đối KHÔNG sử dụng kiến thức pháp luật bên ngoài):
{articles_block}

Câu hỏi: CHỈ dựa vào các Điều còn lại ở trên, bạn có thể chứng minh đầy đủ TOÀN BỘ kết luận trên để trả lời câu hỏi hay không?
- Đặt "supported": true chỉ khi mọi ý, điều kiện, ngoại lệ và kết quả trong kết luận đều có căn cứ trực tiếp trong các Điều còn lại.
- Đặt "supported": false nếu thiếu dù chỉ một mắt xích, điều kiện, mức tính, ngoại lệ hoặc căn cứ mà các Điều còn lại không nêu.

Chỉ trả về một dòng JSON: {{"supported": true|false, "reason": "một câu ngắn"}}"""


def _calc_prompt_sha(revision: str, gen_system: str, gen_user: str) -> str:
    return hashlib.sha256(
        json.dumps(
            [revision, gen_system, gen_user, JUDGE_FULL_PROMPT, JUDGE_WITHOUT_PROMPT],
            ensure_ascii=False,
            sort_keys=True,
        ).encode()
    ).hexdigest()


PROMPT_PROFILES: dict[str, dict] = {
    "v2": {
        "revision": "v2",
        "system": GEN_SYSTEM_V2,
        "user": GEN_USER_V2,
        "angles": VARIANT_ANGLES_V2,
        "form_instructions": None,
        "gen_max_tokens": 3500,
        "sha256": _calc_prompt_sha("v2", GEN_SYSTEM_V2, GEN_USER_V2),
    },
    "v3": {
        "revision": "v3",
        "system": GEN_SYSTEM_V3,
        "user": GEN_USER_V3,
        "angles": VARIANT_ANGLES_V3,
        "form_instructions": MULTI_FORM_INSTRUCTIONS,
        "gen_max_tokens": 4500,
        "sha256": _calc_prompt_sha("v3", GEN_SYSTEM_V3, GEN_USER_V3),
    },
}


def get_prompt_profile(revision: str = PROMPT_REVISION) -> dict:
    """Trả về cấu hình prompt đầy đủ (và `sha256`) theo `revision` (`v2` hoặc `v3`)."""
    if revision not in PROMPT_PROFILES:
        raise ValueError(f"Phiên bản prompt không hỗ trợ: {revision!r}")
    return PROMPT_PROFILES[revision]


PROMPT_SHA256 = PROMPT_PROFILES[PROMPT_REVISION]["sha256"]


def _rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def _write_jsonl(path: Path, items: Sequence[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for item in items:
            handle.write(json.dumps(item, ensure_ascii=False) + "\n")


def _sha_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _rank_hash(salt: str, key: str) -> str:
    return hashlib.sha256(f"{salt}:{key}".encode()).hexdigest()


def normalize_article_key(raw: str) -> str:
    """Chuẩn hóa khóa Điều thống nhất giữa `<doc_id>:<label>`, `<doc_id>:article:<label>` và
    `<DOC_ID_UPPER>::article:<label>`, bao gồm mã UUID chữ thường/hoa; giữ nguyên phần `<label>`.
    """
    if not isinstance(raw, str):
        raise TypeError(f"Khóa Điều phải là chuỗi: {raw!r}")
    s = raw.strip()
    if "::article:" in s:
        doc_id, label = s.split("::article:", 1)
    elif ":article:" in s:
        doc_id, label = s.split(":article:", 1)
    elif ":" in s:
        doc_id, label = s.split(":", 1)
    else:
        raise ValueError(f"Định dạng khóa Điều không hợp lệ: {raw!r}")
    doc_clean = doc_id.strip().lower()
    label_clean = label.strip()
    if not doc_clean or not label_clean:
        raise ValueError(f"Khóa Điều rỗng doc_id hoặc label: {raw!r}")
    return f"{doc_clean}:{label_clean}"


def allocate_quota(total: int, weights: dict[int, int]) -> dict[int, int]:
    """Chia `total` theo tỷ trọng `weights`: lấy phần nguyên rồi phân phần dư theo số dư giảm dần,
    hòa số dư thì ưu tiên bậc nhỏ trước."""
    if total < 0:
        raise ValueError(f"Tổng quota không được âm: {total}")
    if not weights:
        return {}
    weight_sum = sum(weights.values())
    if total == 0 or weight_sum <= 0:
        return {k: 0 for k in sorted(weights)}
    quotas: dict[int, int] = {}
    remainders: dict[int, int] = {}
    for deg, w in weights.items():
        num = total * w
        quotas[deg] = num // weight_sum
        remainders[deg] = num % weight_sum
    leftover = total - sum(quotas.values())
    order = sorted(weights, key=lambda d: (-remainders[d], d))
    for deg in order[:leftover]:
        quotas[deg] += 1
    return {k: quotas[k] for k in sorted(weights)}


def cap_quota(
    quota: dict[int, int],
    available: dict[int, int],
    weights: dict[int, int] = WEIGHTS,
    max_variants: dict[int, int] | None = None,
) -> tuple[dict[int, int], dict]:
    """Áp trần theo số bộ Điều phân biệt của từng bậc (mỗi bộ tối đa 1 câu ở bậc 4-6, tối đa 2 biến
    thể ở bậc 2-3); phần bị cắt dồn sang bậc 2 rồi bậc 3 theo tỷ trọng trong sức chứa còn lại."""
    var_caps = max_variants or MAX_VARIANTS_PER_SEED
    degrees = sorted(quota)
    capacity = {d: max(0, available.get(d, 0) * var_caps.get(d, 1)) for d in degrees}
    capped = {d: min(quota[d], capacity[d]) for d in degrees}
    cut = {d: quota[d] - capped[d] for d in degrees}
    excess = sum(cut.values())
    redistributed: dict[int, int] = {2: 0, 3: 0}

    remaining_excess = excess
    while remaining_excess > 0:
        receivers = [d for d in (2, 3) if d in capped and capacity[d] > capped[d]]
        if not receivers:
            break
        room = {d: capacity[d] - capped[d] for d in receivers}
        add_budget = min(remaining_excess, sum(room.values()))
        if len(receivers) == 1:
            d = receivers[0]
            capped[d] += add_budget
            redistributed[d] += add_budget
            remaining_excess -= add_budget
        else:
            share = allocate_quota(add_budget, {d: weights[d] for d in receivers})
            moved = 0
            for d in receivers:
                delta = min(share[d], room[d])
                capped[d] += delta
                redistributed[d] += delta
                moved += delta
            remaining_excess -= moved
            if moved == 0:
                break

    meta = {
        "before_cap": {str(k): int(v) for k, v in sorted(quota.items())},
        "after_cap": {str(k): int(v) for k, v in sorted(capped.items())},
        "available_sets": {str(k): int(available.get(k, 0)) for k in degrees},
        "capacity_by_degree": {str(k): int(v) for k, v in sorted(capacity.items())},
        "cut_by_degree": {str(k): int(v) for k, v in sorted(cut.items()) if v > 0},
        "redistributed": {str(k): int(v) for k, v in sorted(redistributed.items()) if v > 0},
        "total_target": sum(quota.values()),
        "total_after_cap": sum(capped.values()),
        "max_capacity_total": sum(capacity.values()),
        "shortfall": remaining_excess,
    }
    return {k: capped[k] for k in degrees}, meta


def _load_excluded_articles(root: Path) -> set[str]:
    excluded: set[str] = set()
    excl_path = root / "train_package" / "train" / "exclude_negative_articles.json"
    if excl_path.exists():
        raw = json.loads(excl_path.read_text(encoding="utf-8"))
        items = raw["article_keys"] if isinstance(raw, dict) else raw
        for x in items:
            excluded.add(normalize_article_key(x))
    split_path = root / "split_articles.json"
    if split_path.exists():
        sa = json.loads(split_path.read_text(encoding="utf-8"))
        for key in ("a_dev", "a_test"):
            for x in sa.get(key, []):
                excluded.add(normalize_article_key(x))
    return excluded


def _load_equiv_pairs(root: Path) -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    eq_path = root / "article_equiv.jsonl"
    if not eq_path.exists():
        return pairs
    for r in _rows(eq_path):
        a = normalize_article_key(r["a"])
        b = normalize_article_key(r["b"])
        if a != b:
            pairs.add((min(a, b), max(a, b)))
    return pairs


def _extract_structure(unit: dict, label: str) -> str:
    rt = unit.get("retrieval_text") or ""
    raw = unit.get("text_raw") or ""
    if raw and rt.endswith(raw):
        return rt[: len(rt) - len(raw)].strip()
    heading = unit.get("heading") or ""
    doc_num = unit.get("doc_number") or unit.get("doc_id") or ""
    return f"[DOCUMENT] {doc_num}\n[ARTICLE] Điều {label}. {heading}".strip()


def _compute_anchor_and_latest_year(
    units_list: list[dict],
    docs: dict[str, dict],
    cutoff: str,
) -> tuple[list[str] | None, int]:
    """Tính giao khoảng hiệu lực [lo, hi] khi MỌI unit/Điều đều có `end_known=True` và `valid_from`."""
    all_known = True
    starts: list[str] = []
    ends: list[str] = []
    for u in units_list:
        doc_info = docs.get(str(u["doc_id"]).lower(), {})
        ek = u.get("end_known")
        if ek is None:
            ek = doc_info.get("end_known")
        vf = u.get("valid_from")
        vt = u.get("valid_to")
        if vt:
            ends.append(str(vt)[:10])
        if not ek or not vf:
            all_known = False
        else:
            starts.append(str(vf)[:10])
    years = [int(cutoff[:4])] + [int(e[:4]) for e in ends]
    latest_year = min(years)
    if not all_known or not starts:
        return None, latest_year
    lo = max(starts)
    hi_cands = [cutoff] + [
        (dt.date.fromisoformat(e) - dt.timedelta(days=1)).isoformat() for e in ends
    ]
    hi = min(hi_cands)
    if lo > hi:
        return None, latest_year
    return [lo, hi], latest_year


def _dist_stats(values: list[int]) -> dict:
    if not values:
        return {"count": 0, "min": 0, "p50": 0, "p90": 0, "max": 0}
    s = sorted(values)
    n = len(s)
    return {
        "count": n,
        "min": s[0],
        "p50": s[n // 2],
        "p90": s[min(n - 1, int(0.9 * n))],
        "max": s[-1],
    }


def build_seeds(
    root: Path,
    out: Path,
    *,
    max_chars: int | None = DEFAULT_MAX_CHARS,
    cutoff: str = DEFAULT_CUTOFF,
    pilot_total: int = 100,
    full_total: int = 895,
    salt: str = "multi_r7",
) -> dict:
    """Lập tập seed nhiều Điều nguyên vẹn từ `OFFICIAL_QA/train` trên corpus r7 và ghi `seeds.jsonl`,
    `pilot_queue.jsonl` và `seed_receipt.json` vào thư mục `out` (chỉ đọc `root`)."""
    root = Path(root)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)

    docs: dict[str, dict] = {}
    for d in _rows(root / "documents.jsonl"):
        docs[str(d["id"]).lower()] = d

    unit_by_id: dict[str, dict] = {}
    unit_article: dict[str, str] = {}
    units_by_article: dict[str, list[dict]] = collections.defaultdict(list)
    with (root / "units.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            u = json.loads(line)
            uid = u["unit_id"]
            unit_by_id[uid] = u
            prov_id = u["provision_id"]
            if u.get("kind") == "article" or ":article:" in prov_id:
                label = prov_id.split(":", 2)[2]
                ak = normalize_article_key(f"{u['doc_id']}:{label}")
                unit_article[uid] = ak
                units_by_article[ak].append(u)

    for unit_list in units_by_article.values():
        unit_list.sort(key=lambda x: (int(x.get("part", 0)), x["unit_id"]))

    excluded = _load_excluded_articles(root)
    equiv_pairs = _load_equiv_pairs(root)

    pairs_path = root / "train_package" / "train" / "pairs.jsonl"
    if not pairs_path.exists():
        pairs_path = root / "datasets" / "final_fix_tv" / "train.jsonl"

    grouped_queries: dict[tuple[str, ...], list[str]] = collections.defaultdict(list)
    official_train_count = 0
    official_multi_count = 0
    invalid_pos_queries = 0
    for r in _rows(pairs_path):
        if r.get("split", "train") != "train" or r.get("origin") != "OFFICIAL_QA":
            continue
        official_train_count += 1
        arts: set[str] = set()
        bad = False
        for uid in r.get("positives", []):
            ak = unit_article.get(uid)
            if ak is None:
                bad = True
                break
            arts.add(ak)
        if bad:
            invalid_pos_queries += 1
            continue
        if len(arts) >= 2:
            official_multi_count += 1
            grouped_queries[tuple(sorted(arts))].append(r["query_id"])

    counts_before_len: collections.Counter[int] = collections.Counter()
    anchorable_before_len = 0
    chars_before_by_deg: dict[int, list[int]] = collections.defaultdict(list)
    units_before_by_deg: dict[int, list[int]] = collections.defaultdict(list)

    dropped_counts: collections.Counter[str] = collections.Counter()
    dropped_details: list[dict] = []
    seeds: list[dict] = []

    for art_tuple in sorted(grouped_queries):
        deg = len(art_tuple)
        qids = sorted(set(grouped_queries[art_tuple]))
        seed_id = "mseed:" + hashlib.sha256("|".join(art_tuple).encode()).hexdigest()[:24]

        counts_before_len[deg] += 1
        all_art_units: list[dict] = []
        missing_art = False
        articles_payload: list[dict] = []
        for ak in art_tuple:
            us = units_by_article.get(ak, [])
            if not us:
                missing_art = True
                break
            all_art_units.extend(us)
            u0 = us[0]
            doc_info = docs.get(str(u0["doc_id"]).lower(), {})
            label = ak.split(":", 1)[1]
            articles_payload.append(
                {
                    "article_key": ak,
                    "doc_id": u0["doc_id"],
                    "doc_number": u0.get("doc_number") or doc_info.get("number") or u0["doc_id"],
                    "doc_title": doc_info.get("title") or u0.get("doc_number") or u0["doc_id"],
                    "label": label,
                    "heading": u0.get("heading") or "",
                    "structure": _extract_structure(u0, label),
                    "text": "\n".join(u["text_raw"] for u in us),
                    "unit_ids": [u["unit_id"] for u in us],
                    "char_count": sum(len(u["text_raw"]) for u in us),
                }
            )

        if missing_art:
            dropped_counts["missing_article_units"] += 1
            dropped_details.append(
                {
                    "seed_id": seed_id,
                    "reason": "missing_article_units",
                    "article_keys": list(art_tuple),
                }
            )
            continue

        total_chars = sum(a["char_count"] for a in articles_payload)
        total_units = sum(len(a["unit_ids"]) for a in articles_payload)
        chars_before_by_deg[deg].append(total_chars)
        units_before_by_deg[deg].append(total_units)

        ar, latest_yr = _compute_anchor_and_latest_year(all_art_units, docs, cutoff)
        if ar is not None:
            anchorable_before_len += 1

        if set(art_tuple) & excluded:
            dropped_counts["excluded_article"] += 1
            dropped_details.append(
                {
                    "seed_id": seed_id,
                    "reason": "excluded_article",
                    "article_count": deg,
                    "article_keys": list(art_tuple),
                    "hit_keys": sorted(set(art_tuple) & excluded),
                }
            )
            continue

        equiv_hit = [
            [art_tuple[i], art_tuple[j]]
            for i in range(deg)
            for j in range(i + 1, deg)
            if (min(art_tuple[i], art_tuple[j]), max(art_tuple[i], art_tuple[j])) in equiv_pairs
        ]
        if equiv_hit:
            dropped_counts["equivalent_articles"] += 1
            dropped_details.append(
                {
                    "seed_id": seed_id,
                    "reason": "equivalent_articles",
                    "article_count": deg,
                    "article_keys": list(art_tuple),
                    "equiv_pairs": equiv_hit,
                }
            )
            continue

        if max_chars is not None and max_chars > 0 and total_chars > max_chars:
            dropped_counts["exceeds_max_chars"] += 1
            dropped_details.append(
                {
                    "seed_id": seed_id,
                    "reason": "exceeds_max_chars",
                    "article_count": deg,
                    "total_chars": total_chars,
                    "total_units": total_units,
                    "max_chars": max_chars,
                    "article_keys": list(art_tuple),
                }
            )
            continue

        seeds.append(
            {
                "seed_id": seed_id,
                "article_count": deg,
                "articles": articles_payload,
                "total_chars": total_chars,
                "total_units": total_units,
                "anchor_range": ar,
                "latest_year": latest_yr,
                "source_query_ids": qids,
            }
        )

    seeds.sort(key=lambda s: s["seed_id"])
    _write_jsonl(out / "seeds.jsonl", seeds)

    avail_after: collections.Counter[int] = collections.Counter(s["article_count"] for s in seeds)
    chars_after_by_deg: dict[int, list[int]] = collections.defaultdict(list)
    units_after_by_deg: dict[int, list[int]] = collections.defaultdict(list)
    for s in seeds:
        chars_after_by_deg[s["article_count"]].append(s["total_chars"])
        units_after_by_deg[s["article_count"]].append(s["total_units"])

    pilot_raw = allocate_quota(pilot_total, WEIGHTS)
    pilot_capped, pilot_cap_meta = cap_quota(pilot_raw, dict(avail_after), WEIGHTS)

    full_raw = allocate_quota(full_total, WEIGHTS)
    _full_capped, full_cap_meta = cap_quota(full_raw, dict(avail_after), WEIGHTS)

    # Lập pilot queue: chọn seed theo bậc, thứ tự băm cố định, vòng variant_index=0 trước rồi 1
    by_deg: dict[int, list[dict]] = collections.defaultdict(list)
    for s in seeds:
        by_deg[s["article_count"]].append(s)
    pilot_queue: list[dict] = []
    for deg in sorted(pilot_capped):
        needed = pilot_capped[deg]
        if needed <= 0:
            continue
        ranked = sorted(by_deg.get(deg, []), key=lambda s: _rank_hash(salt, s["seed_id"]))
        if not ranked:
            continue
        max_var = MAX_VARIANTS_PER_SEED.get(deg, 1)
        picked_for_deg = 0
        for vi in range(max_var):
            for s in ranked:
                if picked_for_deg >= needed:
                    break
                pilot_queue.append(
                    {
                        "queue_index": len(pilot_queue),
                        "attempt_id": f"{s['seed_id']}:v{vi}:{PROMPT_REVISION}",
                        "seed_id": s["seed_id"],
                        "variant_index": vi,
                        "article_count": deg,
                        "prompt_revision": PROMPT_REVISION,
                    }
                )
                picked_for_deg += 1
            if picked_for_deg >= needed:
                break

    _write_jsonl(out / "pilot_queue.jsonl", pilot_queue)

    # Đối chiếu sai khác so với nguồn kỳ vọng r7
    mismatches: list[str] = []
    for deg, exp in EXPECTED_R7_COUNTS_BEFORE_LEN.items():
        got = counts_before_len.get(deg, 0)
        if got != exp:
            mismatches.append(f"bậc {deg}: kỳ vọng {exp}, thực tế {got}")
    total_before = sum(counts_before_len.values())
    if total_before != EXPECTED_R7_TOTAL_SETS:
        mismatches.append(f"tổng bộ: kỳ vọng {EXPECTED_R7_TOTAL_SETS}, thực tế {total_before}")
    if anchorable_before_len != EXPECTED_R7_ANCHORABLE:
        mismatches.append(
            f"đủ cận anchor_range: kỳ vọng {EXPECTED_R7_ANCHORABLE}, thực tế {anchorable_before_len}"
        )

    receipt = {
        "schema_version": 1,
        "artifact_kind": "SYNTHETIC_MULTI_ARTICLE_SEEDS",
        "root": str(root),
        "cutoff": cutoff,
        "max_chars": max_chars,
        "salt": salt,
        "prompt_revision": PROMPT_REVISION,
        "official_train_queries": official_train_count,
        "official_multi_queries": official_multi_count,
        "invalid_positive_queries": invalid_pos_queries,
        "total_distinct_sets_before_length_filter": total_before,
        "counts_before_length_filter_by_degree": {
            str(k): counts_before_len.get(k, 0)
            for k in sorted(set(counts_before_len) | set(WEIGHTS))
        },
        "anchorable_before_length_filter": anchorable_before_len,
        "expected_r7_comparison": {
            "matches": not mismatches,
            "mismatches": mismatches,
            "expected_counts_by_degree": {
                str(k): v for k, v in EXPECTED_R7_COUNTS_BEFORE_LEN.items()
            },
            "expected_anchorable": f"{EXPECTED_R7_ANCHORABLE}/{EXPECTED_R7_TOTAL_SETS}",
        },
        "dropped_counts": dict(sorted(dropped_counts.items())),
        "dropped_details": dropped_details,
        "seeds_kept": len(seeds),
        "counts_after_filter_by_degree": {
            str(k): avail_after.get(k, 0) for k in sorted(avail_after)
        },
        "anchorable_after_filter": sum(s["anchor_range"] is not None for s in seeds),
        "char_stats_before_length_filter": {
            str(k): _dist_stats(v) for k, v in sorted(chars_before_by_deg.items())
        },
        "unit_stats_before_length_filter": {
            str(k): _dist_stats(v) for k, v in sorted(units_before_by_deg.items())
        },
        "char_stats_after_filter": {
            str(k): _dist_stats(v) for k, v in sorted(chars_after_by_deg.items())
        },
        "unit_stats_after_filter": {
            str(k): _dist_stats(v) for k, v in sorted(units_after_by_deg.items())
        },
        "pilot_quota": pilot_cap_meta,
        "full_quota_895": full_cap_meta,
        "pilot_queue_summary": {
            "total": len(pilot_queue),
            "by_degree": {
                str(k): v
                for k, v in sorted(
                    collections.Counter(x["article_count"] for x in pilot_queue).items()
                )
            },
            "attempt_ids": [x["attempt_id"] for x in pilot_queue],
        },
        "files_sha256": {
            "seeds.jsonl": _sha_file(out / "seeds.jsonl"),
            "pilot_queue.jsonl": _sha_file(out / "pilot_queue.jsonl"),
        },
        "responsible_person": "Trần Phúc Toàn",
    }
    (out / "seed_receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return receipt


# ---------------------------------------------------------------------------------------------
# Task 2 — Sinh, chấm bỏ từng Điều và lọc pilot
# ---------------------------------------------------------------------------------------------


def _extract_json(reply: str) -> dict:
    cleaned = reply.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE | re.DOTALL)
    found = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if not found:
        raise ValueError("Phản hồi không chứa đối tượng JSON")
    return json.loads(found.group(0))


def _format_articles_block(articles: Sequence[dict]) -> str:
    blocks = []
    for i, a in enumerate(articles, 1):
        blocks.append(
            f"[ĐIỀU {i} | article_key={a['article_key']}]\n"
            f"Văn bản: {a.get('doc_title') or a.get('doc_number') or ''}\n"
            f"Ngữ cảnh: {a.get('structure') or '(không có)'}\n"
            f'Nội dung:\n"""{a["text"]}"""'
        )
    return "\n\n".join(blocks)


def plan_multi(
    seed: dict,
    variant_index: int = 0,
    examples: Sequence[str] = (),
    *,
    prompt_revision: str = PROMPT_REVISION,
) -> dict:
    """Lựa chọn tất định dạng câu hỏi, góc tiếp cận, gợi ý bối cảnh và ngày hỏi cho một lượt."""
    profile = get_prompt_profile(prompt_revision)
    rr = random.Random(f"{seed['seed_id']}:v{variant_index}:{prompt_revision}")
    form_names = sorted(sq2.FORMS)
    if variant_index > 0:
        # Biến thể tiếp theo đổi dạng câu hỏi nếu random trùng với biến thể đầu
        p0_form = sq2.pick_form(random.Random(f"{seed['seed_id']}:v0:{prompt_revision}"))
        alt_forms = [f for f in form_names if f != p0_form]
        form = rr.choices(alt_forms, weights=[sq2.FORMS[n][0] for n in alt_forms])[0]
    else:
        form = sq2.pick_form(rr)
    hints = {
        "role": rr.choice(sq2.ROLES) if rr.random() < sq2.ROLE_RATE else None,
        "sector": rr.choice(sq2.SECTORS) if rr.random() < sq2.SECTOR_RATE else None,
        "place": rr.choice(sq2.PLACES) if rr.random() < sq2.PLACE_RATE else None,
    }
    angles = profile["angles"]
    angle = angles[variant_index % len(angles)]
    anchor = None
    if seed.get("anchor_range") and rr.random() < sq2.TIME_RATE:
        lo, hi = (dt.date.fromisoformat(x) for x in seed["anchor_range"])
        anchor = (lo + dt.timedelta(days=rr.randint(0, (hi - lo).days))).isoformat()
    low, high = sq2.FORMS[form][1]
    fitting = [q for q in examples if low <= len(q.split()) <= high]
    shots = rr.sample(fitting, 2) if len(fitting) >= 2 else []
    return {
        "form": form,
        "angle": angle,
        "hints": hints,
        "anchor": anchor,
        "examples": shots,
    }


def build_generation_prompt(
    seed: dict,
    p: dict,
    *,
    prompt_revision: str = PROMPT_REVISION,
) -> str:
    profile = get_prompt_profile(prompt_revision)
    hint_parts = [
        f"người hỏi là {p['hints']['role']}" if p["hints"]["role"] else "",
        f"lĩnh vực {p['hints']['sector']}" if p["hints"]["sector"] else "",
        f"ở {p['hints']['place']}" if p["hints"]["place"] else "",
    ]
    hint_list = [h for h in hint_parts if h]
    hints = (
        "Gợi ý bối cảnh (chỉ dùng nếu hợp lý với toàn bộ các Điều, nếu không thì bỏ qua): "
        + ", ".join(hint_list)
        + ".\n   "
        if hint_list
        else ""
    )
    if p["anchor"]:
        d = dt.date.fromisoformat(p["anchor"])
        time_line = f"Thời điểm sự việc: tháng {d.month}/{d.year}; hãy nêu mốc thời gian này trong câu hỏi.\n   "
    else:
        time_line = "Thời điểm: Không nêu năm hay ngày tháng cụ thể trong câu hỏi.\n   "
    form_map = profile["form_instructions"]
    if form_map and p["form"] in form_map:
        form_desc = form_map[p["form"]].format(k=seed["article_count"])
    else:
        form_desc = sq2.FORMS[p["form"]][2]
    return profile["user"].format(
        k=seed["article_count"],
        articles_block=_format_articles_block(seed["articles"]),
        form=form_desc,
        angle=p["angle"],
        hints=hints,
        time_line=time_line,
    )


def _parse_generation_payload(reply: str, expected_keys: list[str]) -> dict:
    stripped = reply.strip()
    if stripped == "BỎ_QUA" or (len(stripped) < 40 and "BỎ_QUA" in stripped):
        return {"skip": True, "reason": "BỎ_QUA"}
    data = _extract_json(stripped)
    if data.get("skip") is True:
        return {"skip": True, "reason": str(data.get("reason") or "skip")}
    query = str(data.get("query") or "").strip()
    conclusion = str(data.get("conclusion") or "").strip()
    raw_primary = str(data.get("primary_article") or "").strip()
    if not query or not conclusion or not raw_primary:
        raise ValueError("Thiếu query/conclusion/primary_article")
    primary = normalize_article_key(raw_primary)
    expected_set = set(expected_keys)
    if primary not in expected_set:
        raise ValueError(f"primary_article ngoài seed: {primary!r}")
    ev_list = data.get("evidence")
    if not isinstance(ev_list, list):
        raise TypeError("evidence không phải danh sách")
    by_key: dict[str, dict] = {}
    for item in ev_list:
        if not isinstance(item, dict):
            continue
        ak = normalize_article_key(str(item.get("article_key") or ""))
        if ak in expected_set and ak not in by_key:
            by_key[ak] = {
                "article_key": ak,
                "role": str(item.get("role") or "").strip(),
                "source_span": str(item.get("source_span") or "").strip(),
            }
    if set(by_key) != expected_set:
        raise ValueError(
            f"evidence thiếu hoặc sai khóa Điều: có {sorted(by_key)}, cần {sorted(expected_set)}"
        )
    out = {
        "skip": False,
        "query": query,
        "conclusion": conclusion,
        "primary_article": primary,
        "secondary_articles": [k for k in expected_keys if k != primary],
        "evidence": [by_key[k] for k in expected_keys],
    }
    if data.get("check"):
        out["gen_check"] = str(data["check"]).strip()
    return out


def _parse_judge_full(reply: str) -> dict:
    data = _extract_json(reply)
    req_bools = (
        "supported_with_all",
        "joint_conclusion",
        "secondary_hidden",
        "realistic",
        "leak",
    )
    for field in req_bools:
        if not isinstance(data.get(field), bool):
            raise TypeError(f"Trường judge {field} không phải bool: {data.get(field)!r}")
    return {
        **{f: data[f] for f in req_bools},
        "reason": str(data.get("reason") or "").strip(),
    }


def _parse_judge_without(reply: str) -> dict:
    data = _extract_json(reply)
    if not isinstance(data.get("supported"), bool):
        raise TypeError(f"Trường judge supported không phải bool: {data.get('supported')!r}")
    return {
        "supported": data["supported"],
        "reason": str(data.get("reason") or "").strip(),
    }


def generate_attempt(
    seed: dict,
    attempt_id: str,
    call: Callable,
    generator: str,
    judge: str,
    *,
    variant_index: int = 0,
    examples: Sequence[str] = (),
    prompt_revision: str = PROMPT_REVISION,
) -> dict:
    """Chạy 1 vòng sinh duy nhất cho `attempt_id`, chấm đủ nguồn rồi chấm bỏ từng Điều."""
    profile = get_prompt_profile(prompt_revision)
    articles = seed["articles"]
    expected_keys = [normalize_article_key(a["article_key"]) for a in articles]
    p = plan_multi(seed, variant_index, examples, prompt_revision=prompt_revision)
    base_record = {
        "attempt_id": attempt_id,
        "seed_id": seed["seed_id"],
        "variant_index": variant_index,
        "prompt_revision": prompt_revision,
        "article_count": seed["article_count"],
        "form": p["form"],
        "anchor": p["anchor"],
        "hints": p["hints"],
        "model": generator,
        "judge_model": judge,
    }
    api_calls = 0

    try:
        gen_reply = call(
            generator,
            [
                {"role": "system", "content": profile["system"]},
                {
                    "role": "user",
                    "content": build_generation_prompt(seed, p, prompt_revision=prompt_revision),
                },
            ],
            profile["gen_max_tokens"],
        )
        api_calls += 1
    except Exception as error:  # noqa: BLE001 - ghi lỗi gọi API để resume
        return {
            **base_record,
            "status": "ERROR",
            "error_type": "GENERATOR_CALL_ERROR",
            "err": str(error)[:240],
            "api_calls": api_calls,
        }

    try:
        parsed_gen = _parse_generation_payload(gen_reply, expected_keys)
    except Exception as error:  # noqa: BLE001 - lỗi JSON sinh ghi FAIL để giữ đúng 1 vòng sinh
        return {
            **base_record,
            "status": "FAIL",
            "fail_reason": "INVALID_GEN_JSON",
            "err": str(error)[:240],
            "raw_gen": gen_reply[:400],
            "api_calls": api_calls,
        }

    if parsed_gen["skip"]:
        return {
            **base_record,
            "status": "BO_QUA",
            "fail_reason": "GENERATOR_SKIP",
            "reason": parsed_gen.get("reason", ""),
            "api_calls": api_calls,
        }

    # Bước 2: Judge đủ nguồn (1 lượt)
    full_prompt = JUDGE_FULL_PROMPT.format(
        query=parsed_gen["query"],
        conclusion=parsed_gen["conclusion"],
        primary_article=parsed_gen["primary_article"],
        secondary_articles=", ".join(parsed_gen["secondary_articles"]),
        k=seed["article_count"],
        articles_block=_format_articles_block(articles),
    )
    try:
        full_reply = call(judge, [{"role": "user", "content": full_prompt}], 1500)
        api_calls += 1
        full_verdict = _parse_judge_full(full_reply)
    except Exception as error:  # noqa: BLE001 - lỗi API/parse judge ghi ERROR để resume
        return {
            **base_record,
            **parsed_gen,
            "status": "ERROR",
            "error_type": "JUDGE_FULL_ERROR",
            "err": str(error)[:240],
            "api_calls": api_calls,
        }

    if not full_verdict["joint_conclusion"]:
        fail_reason = "JUDGE_NOT_JOINT"
    elif not full_verdict["supported_with_all"]:
        fail_reason = "JUDGE_UNSUPPORTED_WITH_ALL"
    elif not full_verdict["secondary_hidden"]:
        fail_reason = "JUDGE_SECONDARY_EXPOSED"
    elif not full_verdict["realistic"]:
        fail_reason = "JUDGE_NOT_REALISTIC"
    elif full_verdict["leak"]:
        fail_reason = "JUDGE_LEAK"
    else:
        fail_reason = None

    if fail_reason is not None:
        return {
            **base_record,
            **parsed_gen,
            "status": "FAIL",
            "fail_reason": fail_reason,
            "supported_with_all": full_verdict["supported_with_all"],
            "joint_conclusion": full_verdict["joint_conclusion"],
            "secondary_hidden": full_verdict["secondary_hidden"],
            "realistic": full_verdict["realistic"],
            "leak": full_verdict["leak"],
            "judge_reason": full_verdict["reason"],
            "supported_without": {},
            "without_reasons": {},
            "api_calls": api_calls,
        }

    # Bước 3: Đối chiếu bỏ từng Điều (k lượt riêng, chỉ nhận nguồn còn lại)
    supported_without: dict[str, bool] = {}
    without_reasons: dict[str, str] = {}
    for omitted in articles:
        omitted_key = normalize_article_key(omitted["article_key"])
        remaining = [a for a in articles if normalize_article_key(a["article_key"]) != omitted_key]
        wo_prompt = JUDGE_WITHOUT_PROMPT.format(
            query=parsed_gen["query"],
            conclusion=parsed_gen["conclusion"],
            articles_block=_format_articles_block(remaining),
        )
        try:
            wo_reply = call(judge, [{"role": "user", "content": wo_prompt}], 1200)
            api_calls += 1
            wo_verdict = _parse_judge_without(wo_reply)
        except Exception as error:  # noqa: BLE001 - lỗi API/parse judge ghi ERROR để resume
            return {
                **base_record,
                **parsed_gen,
                "status": "ERROR",
                "error_type": "JUDGE_WITHOUT_ERROR",
                "err": str(error)[:240],
                "supported_with_all": full_verdict["supported_with_all"],
                "joint_conclusion": full_verdict["joint_conclusion"],
                "secondary_hidden": full_verdict["secondary_hidden"],
                "realistic": full_verdict["realistic"],
                "leak": full_verdict["leak"],
                "judge_reason": full_verdict["reason"],
                "supported_without": supported_without,
                "without_reasons": without_reasons,
                "api_calls": api_calls,
            }
        supported_without[omitted_key] = wo_verdict["supported"]
        without_reasons[omitted_key] = wo_verdict["reason"]

    if any(supported_without.values()):
        return {
            **base_record,
            **parsed_gen,
            "status": "FAIL",
            "fail_reason": "JUDGE_SUPPORTED_WITHOUT_ARTICLE",
            "supported_with_all": full_verdict["supported_with_all"],
            "joint_conclusion": full_verdict["joint_conclusion"],
            "secondary_hidden": full_verdict["secondary_hidden"],
            "realistic": full_verdict["realistic"],
            "leak": full_verdict["leak"],
            "judge_reason": full_verdict["reason"],
            "supported_without": supported_without,
            "without_reasons": without_reasons,
            "api_calls": api_calls,
        }

    return {
        **base_record,
        **parsed_gen,
        "status": "OK",
        "fail_reason": None,
        "supported_with_all": full_verdict["supported_with_all"],
        "joint_conclusion": full_verdict["joint_conclusion"],
        "secondary_hidden": full_verdict["secondary_hidden"],
        "realistic": full_verdict["realistic"],
        "leak": full_verdict["leak"],
        "judge_reason": full_verdict["reason"],
        "supported_without": supported_without,
        "without_reasons": without_reasons,
        "api_calls": api_calls,
    }


def run_generate(
    out: Path,
    *,
    model: str,
    judge_model: str,
    call: Callable | None = None,
    limit: int = 100,
    workers: int = 8,
    allow_self_judge: bool = False,
    examples: Sequence[str] = (),
    on_attempt: Callable[[str], None] | None = None,
    prompt_revision: str = PROMPT_REVISION,
) -> dict:
    """Chạy `pilot_queue.jsonl` (`limit <= 0` chạy toàn bộ), hỗ trợ resume theo `attempt_id`."""
    sq2.check_models(model, judge_model, allow_self_judge)
    profile = get_prompt_profile(prompt_revision)
    out = Path(out)
    seeds_path = out / "seeds.jsonl"
    queue_path = out / "pilot_queue.jsonl"
    if not seeds_path.exists() or not queue_path.exists():
        raise FileNotFoundError(f"Thiếu seeds.jsonl hoặc pilot_queue.jsonl trong {out}")

    seeds = {s["seed_id"]: s for s in _rows(seeds_path)}
    queue = _rows(queue_path)
    if limit > 0:
        queue = queue[:limit]

    manifest_path = out / "generate_manifest.json"
    seeds_sha = _sha_file(seeds_path)
    if manifest_path.exists():
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
        if (old["model"], old["judge_model"], old["seeds_sha256"], old["prompt_revision"]) != (
            model,
            judge_model,
            seeds_sha,
            prompt_revision,
        ):
            raise SystemExit(
                "Thư mục đã có manifest sinh với model, seeds hoặc prompt_revision khác"
            )

    attempts_path = out / "attempts.jsonl"
    latest: dict[str, dict] = {}
    for r in _rows(attempts_path):
        latest[r["attempt_id"]] = r
    done = {aid for aid, r in latest.items() if r.get("status") != "ERROR"}
    todo = [q for q in queue if q["attempt_id"] not in done]

    manifest = {
        "schema_version": 1,
        "model": model,
        "judge_model": judge_model,
        "prompt_revision": prompt_revision,
        "prompt_sha256": profile["sha256"],
        "seeds_sha256": seeds_sha,
        "queue_total": len(queue),
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "label_strength": "WEAK_TRAIN_LABEL",
        "use": "TRAIN_ONLY",
        "responsible_person": "Trần Phúc Toàn",
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    if call is None:
        key_file = Path(os.environ["KEY_FILE"])
        api_key = key_file.read_text(encoding="utf-8").strip()
        base = os.environ.get("LLM_BASE", "http://localhost:20128/v1/chat/completions")
        call = sq2.make_call(base, api_key)

    lock = threading.Lock()
    streak = [0]
    done_now = [0]
    started = time.time()

    def work(item: dict) -> None:
        aid = item["attempt_id"]
        if on_attempt is not None:
            on_attempt(aid)
        result = generate_attempt(
            seeds[item["seed_id"]],
            aid,
            call,
            model,
            judge_model,
            variant_index=int(item.get("variant_index", 0)),
            examples=examples,
            prompt_revision=item.get("prompt_revision", prompt_revision),
        )
        with lock:
            streak[0] = streak[0] + 1 if result["status"] == "ERROR" else 0
            with attempts_path.open("a", encoding="utf-8") as sink:
                sink.write(json.dumps(result, ensure_ascii=False) + "\n")
            done_now[0] += 1
            if done_now[0] % 10 == 0 or done_now[0] == len(todo):
                print(
                    f"[gen] {done_now[0]}/{len(todo)} | elapsed={round(time.time() - started)}s | last={result['status']}",
                    flush=True,
                )
            if streak[0] >= 25:
                raise RuntimeError("Dừng khẩn cấp: 25 lượt gọi lỗi liên tiếp")

    print(f"Cần chạy {len(todo)}/{len(queue)} lượt | đã xong {len(done)}", flush=True)
    if todo:
        with cf.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            list(pool.map(work, todo))

    final_latest = {r["attempt_id"]: r for r in _rows(attempts_path)}
    status_counts = collections.Counter(
        final_latest[q["attempt_id"]]["status"] for q in queue if q["attempt_id"] in final_latest
    )
    total_calls = sum(
        int(final_latest[q["attempt_id"]].get("api_calls", 0))
        for q in queue
        if q["attempt_id"] in final_latest
    )
    return {
        "queue_limit": len(queue),
        "resumed_skipped": len(done),
        "executed": len(todo),
        "status_counts": dict(sorted(status_counts.items())),
        "total_api_calls_recorded": total_calls,
    }


def _collect_protected_queries(root: Path) -> list[str]:
    queries: list[str] = []
    seen_files: set[Path] = set()
    candidates = [
        root / "train_package" / "train" / "pairs.jsonl",
        root / "datasets" / "final_fix_tv" / "train.jsonl",
        root / "datasets" / "final_fix_tv" / "train_external.jsonl",
        root / "datasets" / "final_fix_tv" / "train_syn.jsonl",
        root / "datasets" / "dev.jsonl",
        root / "datasets" / "test.jsonl",
        root / "datasets" / "test_indist.jsonl",
        root / "datasets" / "dev_b.jsonl",
        root / "datasets" / "test_b.jsonl",
        root / "datasets" / "eval_full.jsonl",
    ]
    for path in candidates:
        if not path.exists():
            continue
        resolved = path.resolve()
        if resolved in seen_files:
            continue
        seen_files.add(resolved)
        for r in _rows(path):
            q = r.get("query") or r.get("question")
            if q:
                queries.append(q)
    return queries


def _bm25_article_ranks(
    retriever,
    ids: list[str],
    unit_art: dict[str, str],
    unit_valid: dict[str, dict],
    queries: list[str],
    query_times: list[str | None],
    target_articles_list: list[list[str]],
) -> list[dict[str, int | None]]:
    """Truy vấn BM25 theo lô, lọc `in_force` tại `query_time` nếu có và gộp Điều để lấy hạng 1-based."""
    if not queries:
        return []
    k = min(BM25_RETRIEVE_K, len(ids))
    if k <= 0:
        return [{a: None for a in targets} for targets in target_articles_list]
    res, _ = retriever.retrieve(query_tokens(retriever, queries), k=k, show_progress=False)
    out: list[dict[str, int | None]] = []
    for row_idx, qt, targets in zip(res, query_times, target_articles_list, strict=True):
        ranked_arts: list[str] = []
        seen: set[str] = set()
        for idx in row_idx:
            uid = ids[int(idx)]
            art = unit_art.get(uid)
            if art is None:
                continue
            if qt is not None and not in_force(unit_valid[uid], qt):
                continue
            if art not in seen:
                seen.add(art)
                ranked_arts.append(art)
        pos = {art: rank for rank, art in enumerate(ranked_arts, 1)}
        out.append({a: pos.get(a) for a in targets})
    return out


def _secondary_bm25_metrics(
    items: list[dict],
    ranks_list: list[dict[str, int | None]],
) -> dict:
    """Tính chỉ số BM25:
    - kiểu `best_excluded`: coi 1 Điều có hạng tốt nhất là chính, các Điều còn lại là Điều phụ
      (cùng định nghĩa với mốc `OFFICIAL_QA` train nhiều Điều);
    - kiểu `assigned`: theo `secondary_articles` mà model gán (nếu có);
    - recall@10 / recall@100 trên tất cả các Điều của mỗi câu."""
    if not items:
        return {
            "queries": 0,
            "secondary_count": 0,
            "best_excluded": {
                "sec_top10_rate": None,
                "sec_top100_rate": None,
                "q_any_sec_top10_rate": None,
            },
            "assigned": {
                "sec_top10_rate": None,
                "sec_top100_rate": None,
                "q_any_sec_top10_rate": None,
            },
            "macro_r10": None,
            "macro_r100": None,
            "micro_r10": None,
            "micro_r100": None,
        }
    be_total, be_top10, be_top100, be_q_any10 = 0, 0, 0, 0
    as_total, as_top10, as_top100, as_q_any10 = 0, 0, 0, 0
    all_total, all_top10, all_top100 = 0, 0, 0
    macro_r10_vals, macro_r100_vals = [], []

    for item, ranks in zip(items, ranks_list, strict=True):
        arts = sorted(ranks)
        # Chọn đúng 1 Điều hạng tốt nhất; phần còn lại tính là Điều phụ cùng cách OFFICIAL_QA
        best_ak = min(arts, key=lambda a: (ranks[a] if ranks[a] is not None else 10**9, a))
        secs_be = [a for a in arts if a != best_ak]
        be_total += len(secs_be)
        be_t10 = [(rk := ranks[a]) is not None and rk <= 10 for a in secs_be]
        be_t100 = [(rk := ranks[a]) is not None and rk <= 100 for a in secs_be]
        be_top10 += sum(be_t10)
        be_top100 += sum(be_t100)
        if any(be_t10):
            be_q_any10 += 1

        if "secondary_articles" in item:
            secs_as = item["secondary_articles"]
            as_total += len(secs_as)
            as_t10 = [(rk := ranks.get(a)) is not None and rk <= 10 for a in secs_as]
            as_t100 = [(rk := ranks.get(a)) is not None and rk <= 100 for a in secs_as]
            as_top10 += sum(as_t10)
            as_top100 += sum(as_t100)
            if any(as_t10):
                as_q_any10 += 1

        t10 = sum((rk := ranks[a]) is not None and rk <= 10 for a in arts)
        t100 = sum((rk := ranks[a]) is not None and rk <= 100 for a in arts)
        all_total += len(arts)
        all_top10 += t10
        all_top100 += t100
        macro_r10_vals.append(t10 / len(arts))
        macro_r100_vals.append(t100 / len(arts))

    n = len(items)
    return {
        "queries": n,
        "secondary_count": be_total,
        "best_excluded": {
            "secondary_total": be_total,
            "secondary_top10": be_top10,
            "secondary_top100": be_top100,
            "sec_top10_rate": round(be_top10 / be_total, 4) if be_total else None,
            "sec_top100_rate": round(be_top100 / be_total, 4) if be_total else None,
            "q_any_sec_top10_rate": round(be_q_any10 / n, 4),
        },
        "assigned": {
            "secondary_total": as_total,
            "secondary_top10": as_top10,
            "secondary_top100": as_top100,
            "sec_top10_rate": round(as_top10 / as_total, 4) if as_total else None,
            "sec_top100_rate": round(as_top100 / as_total, 4) if as_total else None,
            "q_any_sec_top10_rate": round(as_q_any10 / n, 4) if as_total else None,
        },
        "macro_r10": round(sum(macro_r10_vals) / n, 4),
        "macro_r100": round(sum(macro_r100_vals) / n, 4),
        "micro_r10": round(all_top10 / all_total, 4) if all_total else None,
        "micro_r100": round(all_top100 / all_total, 4) if all_total else None,
    }


def _render_sample20_md(accepted: list[dict], seeds_by_id: dict[str, dict], out_path: Path) -> int:
    rng = random.Random(0)
    sample = rng.sample(accepted, min(20, len(accepted))) if accepted else []
    lines = [
        f"# Mẫu 20 câu đạt pilot ({PROMPT_REVISION}) để kiểm đọc thủ công (seed 0)",
        "",
        f"Tổng câu đạt toàn bộ cổng: {len(accepted)} | Số câu lấy mẫu: {len(sample)}",
        "",
        "Tiêu chí (c) đánh giá thủ công bởi Trần Phúc Toàn: tự nhiên, không nêu chủ đề Điều phụ, và cần đủ các Điều.",
        "",
    ]
    for idx, row in enumerate(sample, 1):
        seed = seeds_by_id.get(row["seed_id"], {})
        art_info = {normalize_article_key(a["article_key"]): a for a in seed.get("articles", [])}
        ev_map = {normalize_article_key(e["article_key"]): e for e in row.get("evidence", [])}
        lines.extend(
            [
                f"## Câu {idx} — `{row['query_id']}` (bậc {row['article_count']})",
                "",
                f"- `attempt_id`: `{row['attempt_id']}` | `seed_id`: `{row['seed_id']}` | `query_time`: `{row.get('query_time')}`",
                f"- **Câu hỏi**: {row['query']}",
                f"- **Kết luận**: {row.get('conclusion', '')}",
                "- **Các Điều và vai trò**:",
            ]
        )
        for ak in row["gold"]:
            info = art_info.get(ak, {})
            ev = ev_map.get(ak, {})
            kind = "CHÍNH" if ak == row["primary_article"] else "PHỤ"
            rank = (row.get("bm25_rank") or {}).get(ak)
            rank_str = str(rank) if rank is not None else f">{BM25_RETRIEVE_K} unit"
            doc_str = f"{info.get('doc_number', '')} — {info.get('doc_title', '')}".strip(" —")
            heading = info.get("heading") or ""
            lines.append(
                f"  - `[{kind}]` `{ak}` ({doc_str}; Điều {info.get('label', '')}: {heading}) "
                f"| BM25 rank: `{rank_str}` | vai trò: {ev.get('role', '')}"
            )
            lines.append(f'    - Trích: "{ev.get("source_span", "")}"')
        lines.append("")
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return len(sample)


def build_pilot2_queue(
    seeds_path: Path,
    exclude_attempts_paths: Sequence[Path],
    out: Path,
    *,
    pilot_total: int = 100,
    salt: str = "multi_r7_p2",
    prompt_revision: str = PROMPT_REVISION,
) -> dict:
    """Lập hàng đợi pilot vòng 2 với `pilot_total` `attempt_id` mới theo quota 71/21/5/2/1:
    ưu tiên dùng các seed chưa từng thử ở vòng trước (`variant_index=0`); nếu bậc nào không đủ
    seed chưa thử thì mới dùng lại seed cũ với `variant_index` mới chưa từng xuất hiện."""
    seeds_path = Path(seeds_path)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    seeds = _rows(seeds_path)
    if not seeds:
        raise ValueError(f"Không tìm thấy seed trong {seeds_path}")

    used_variants: dict[str, set[int]] = collections.defaultdict(set)
    for att_path in exclude_attempts_paths:
        p = Path(att_path)
        if not p.exists():
            raise FileNotFoundError(f"Không tìm thấy tệp attempts cần loại trừ: {p}")
        for r in _rows(p):
            used_variants[r["seed_id"]].add(int(r.get("variant_index", 0)))

    avail_all: collections.Counter[int] = collections.Counter(s["article_count"] for s in seeds)
    raw_quota = allocate_quota(pilot_total, WEIGHTS)
    capped_quota, cap_meta = cap_quota(raw_quota, dict(avail_all), WEIGHTS)

    by_deg: dict[int, list[dict]] = collections.defaultdict(list)
    for s in seeds:
        by_deg[s["article_count"]].append(s)

    queue: list[dict] = []
    picked_new_seeds: collections.Counter[int] = collections.Counter()
    picked_reused_seeds: collections.Counter[int] = collections.Counter()

    for deg in sorted(capped_quota):
        needed = capped_quota[deg]
        if needed <= 0:
            continue
        ranked = sorted(by_deg.get(deg, []), key=lambda s: _rank_hash(salt, s["seed_id"]))
        if not ranked:
            continue

        # Ưu tiên tuyệt đối các seed chưa từng xuất hiện trong bất kỳ vòng trước nào
        fresh = [s for s in ranked if s["seed_id"] not in used_variants]
        picked_for_deg = 0
        for s in fresh:
            if picked_for_deg >= needed:
                break
            queue.append(
                {
                    "queue_index": len(queue),
                    "attempt_id": f"{s['seed_id']}:v0:{prompt_revision}",
                    "seed_id": s["seed_id"],
                    "variant_index": 0,
                    "article_count": deg,
                    "prompt_revision": prompt_revision,
                    "is_fresh_seed": True,
                }
            )
            picked_for_deg += 1
            picked_new_seeds[deg] += 1

        # Chỉ dùng lại seed cũ khi bậc này không còn đủ seed mới, và bắt buộc tăng variant_index
        if picked_for_deg < needed:
            vi = 1
            while picked_for_deg < needed:
                progressed = False
                for s in ranked:
                    if picked_for_deg >= needed:
                        break
                    if vi in used_variants.get(s["seed_id"], set()):
                        continue
                    queue.append(
                        {
                            "queue_index": len(queue),
                            "attempt_id": f"{s['seed_id']}:v{vi}:{prompt_revision}",
                            "seed_id": s["seed_id"],
                            "variant_index": vi,
                            "article_count": deg,
                            "prompt_revision": prompt_revision,
                            "is_fresh_seed": False,
                        }
                    )
                    used_variants[s["seed_id"]].add(vi)
                    picked_for_deg += 1
                    picked_reused_seeds[deg] += 1
                    progressed = True
                vi += 1
                if not progressed and vi > 100:
                    raise RuntimeError(f"Không đủ biến thể để lấp quota bậc {deg}")

    out_seeds_path = out / "seeds.jsonl"
    if seeds_path.resolve() != out_seeds_path.resolve():
        _write_jsonl(out_seeds_path, seeds)
    _write_jsonl(out / "pilot_queue.jsonl", queue)

    receipt = {
        "schema_version": 1,
        "artifact_kind": "SYNTHETIC_MULTI_ARTICLE_PILOT2_QUEUE",
        "source_seeds_path": str(seeds_path),
        "exclude_attempts_paths": [str(Path(p)) for p in exclude_attempts_paths],
        "salt": salt,
        "prompt_revision": prompt_revision,
        "prompt_sha256": get_prompt_profile(prompt_revision)["sha256"],
        "quota": cap_meta,
        "queue_total": len(queue),
        "fresh_seeds_by_degree": {str(k): v for k, v in sorted(picked_new_seeds.items())},
        "reused_seeds_by_degree": {str(k): v for k, v in sorted(picked_reused_seeds.items())},
        "attempt_ids": [q["attempt_id"] for q in queue],
        "files_sha256": {
            "seeds.jsonl": _sha_file(out_seeds_path),
            "pilot_queue.jsonl": _sha_file(out / "pilot_queue.jsonl"),
        },
        "responsible_person": "Trần Phúc Toàn",
    }
    (out / "pilot2_queue_receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return receipt


def build_full_queue(
    seeds_path: Path,
    exclude_attempts_paths: Sequence[Path],
    out: Path,
    *,
    variants_by_degree: dict[int, int] | None = None,
    salt: str = "multi_r7_full",
    prompt_revision: str = PROMPT_REVISION,
) -> dict:
    """Lập hàng đợi lô đầy đủ trên toàn bộ seed sau lọc: mặc định `variant_index` `0..5` cho
    bậc 2-3 và `0..2` cho bậc 4-6, loại bỏ các `attempt_id` đã hoàn tất (`status != 'ERROR'`)
    ở các vòng trước để tái dùng kết quả không tốn API."""
    profile = get_prompt_profile(prompt_revision)
    var_map = variants_by_degree or DEFAULT_FULL_VARIANTS
    seeds_path = Path(seeds_path)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    seeds = _rows(seeds_path)
    if not seeds:
        raise ValueError(f"Không tìm thấy seed trong {seeds_path}")

    done_attempt_ids: set[str] = set()
    for att_path in exclude_attempts_paths:
        p = Path(att_path)
        if not p.exists():
            raise FileNotFoundError(f"Không tìm thấy tệp attempts cần tái dùng: {p}")
        latest: dict[str, dict] = {}
        for r in _rows(p):
            latest[r["attempt_id"]] = r
        done_attempt_ids.update(aid for aid, r in latest.items() if r.get("status") != "ERROR")

    by_deg: dict[int, list[dict]] = collections.defaultdict(list)
    for s in seeds:
        by_deg[s["article_count"]].append(s)
    ranked_by_deg = {
        deg: sorted(items, key=lambda s: _rank_hash(salt, s["seed_id"]))
        for deg, items in by_deg.items()
    }

    max_var = max((var_map.get(d, 0) for d in ranked_by_deg), default=0)
    total_combinations = 0
    excluded_done = 0
    queue: list[dict] = []

    for vi in range(max_var):
        for deg in sorted(ranked_by_deg):
            if vi >= var_map.get(deg, 0):
                continue
            for s in ranked_by_deg[deg]:
                total_combinations += 1
                aid = f"{s['seed_id']}:v{vi}:{prompt_revision}"
                if aid in done_attempt_ids:
                    excluded_done += 1
                    continue
                queue.append(
                    {
                        "queue_index": len(queue),
                        "attempt_id": aid,
                        "seed_id": s["seed_id"],
                        "variant_index": vi,
                        "article_count": deg,
                        "prompt_revision": prompt_revision,
                    }
                )

    out_seeds_path = out / "seeds.jsonl"
    if seeds_path.resolve() != out_seeds_path.resolve():
        _write_jsonl(out_seeds_path, seeds)
    _write_jsonl(out / "pilot_queue.jsonl", queue)

    queued_by_deg = collections.Counter(q["article_count"] for q in queue)
    total_by_deg = {
        str(d): len(ranked_by_deg.get(d, [])) * var_map.get(d, 0) for d in sorted(ranked_by_deg)
    }
    receipt = {
        "schema_version": 1,
        "artifact_kind": "SYNTHETIC_MULTI_ARTICLE_FULL_QUEUE",
        "source_seeds_path": str(seeds_path),
        "exclude_attempts_paths": [str(Path(p)) for p in exclude_attempts_paths],
        "salt": salt,
        "prompt_revision": prompt_revision,
        "prompt_sha256": profile["sha256"],
        "seeds_count": len(seeds),
        "variants_by_degree": {str(k): int(v) for k, v in sorted(var_map.items())},
        "total_combinations": total_combinations,
        "total_combinations_by_degree": total_by_deg,
        "excluded_done_attempts": excluded_done,
        "queue_total": len(queue),
        "queued_by_degree": {str(k): queued_by_deg.get(k, 0) for k in sorted(ranked_by_deg)},
        "files_sha256": {
            "seeds.jsonl": _sha_file(out_seeds_path),
            "pilot_queue.jsonl": _sha_file(out / "pilot_queue.jsonl"),
        },
        "responsible_person": "Trần Phúc Toàn",
    }
    (out / "full_queue_receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return receipt


def apply_final_caps(
    accepted: Sequence[dict],
    *,
    per_seed_caps: dict[int, int] | None = None,
    degree_caps: dict[int, int] | None = None,
) -> tuple[list[dict], dict]:
    """Áp trần mỗi bộ Điều (`MAX_VARIANTS_PER_SEED`: tối đa 2 ở bậc 2-3, 1 ở bậc 4-6; ưu tiên
    `variant_index` nhỏ rồi `attempt_id`) và trần theo bậc (`FULL_DEGREE_CAPS`: 390/144/15/8/2)."""
    seed_lim = per_seed_caps or MAX_VARIANTS_PER_SEED
    deg_lim = degree_caps or FULL_DEGREE_CAPS
    ordered = sorted(
        accepted,
        key=lambda r: (int(r.get("variant_index", 0)), str(r.get("attempt_id", ""))),
    )

    seen_per_seed: collections.Counter[str] = collections.Counter()
    after_seed_cap: list[dict] = []
    dropped_per_seed = 0
    for row in ordered:
        deg = int(row["article_count"])
        sid = row["seed_id"]
        if seen_per_seed[sid] >= seed_lim.get(deg, 1):
            dropped_per_seed += 1
            continue
        seen_per_seed[sid] += 1
        after_seed_cap.append(row)

    seen_per_deg: collections.Counter[int] = collections.Counter()
    final_items: list[dict] = []
    dropped_by_deg: collections.Counter[int] = collections.Counter()
    for row in after_seed_cap:
        deg = int(row["article_count"])
        cap = deg_lim.get(deg)
        if cap is not None and seen_per_deg[deg] >= cap:
            dropped_by_deg[deg] += 1
            continue
        seen_per_deg[deg] += 1
        final_items.append(row)

    meta = {
        "accepted_before_caps": len(accepted),
        "dropped_per_seed": dropped_per_seed,
        "after_per_seed_cap": len(after_seed_cap),
        "dropped_by_degree_quota": sum(dropped_by_deg.values()),
        "dropped_by_degree_breakdown": {str(k): int(v) for k, v in sorted(dropped_by_deg.items())},
        "final_accepted_count": len(final_items),
        "final_counts_by_degree": {
            str(k): int(seen_per_deg.get(k, 0)) for k in sorted(set(deg_lim) | set(seen_per_deg))
        },
        "per_seed_caps": {str(k): int(v) for k, v in sorted(seed_lim.items())},
        "degree_caps": {str(k): int(v) for k, v in sorted(deg_lim.items())},
    }
    return final_items, meta


def _diff_counter_maps(prev_map: dict, curr_map: dict) -> dict[str, dict]:
    keys = sorted(set(prev_map) | set(curr_map))
    return {
        k: {
            "pilot1": int(prev_map.get(k, 0)),
            "pilot2": int(curr_map.get(k, 0)),
            "delta": int(curr_map.get(k, 0)) - int(prev_map.get(k, 0)),
        }
        for k in keys
    }


def _build_pilot_comparison(prev: dict, curr: dict, prev_path: Path) -> dict:
    prev_deg = prev.get("by_degree") or {}
    curr_deg = curr.get("by_degree") or {}
    deg_cmp: dict[str, dict] = {}
    for deg in sorted(set(prev_deg) | set(curr_deg), key=int):
        p = prev_deg.get(deg) or {}
        c = curr_deg.get(deg) or {}
        p_rate = float(p.get("pass_rate", 0.0))
        c_rate = float(c.get("pass_rate", 0.0))
        deg_cmp[deg] = {
            "pilot1_tried": int(p.get("tried", 0)),
            "pilot1_accepted": int(p.get("accepted", 0)),
            "pilot1_pass_rate": p_rate,
            "pilot2_tried": int(c.get("tried", 0)),
            "pilot2_accepted": int(c.get("accepted", 0)),
            "pilot2_pass_rate": c_rate,
            "delta_pass_rate": round(c_rate - p_rate, 4),
        }

    p_pre = (prev.get("bm25") or {}).get("pilot_pre_dieu_phu_de") or {}
    c_pre = (curr.get("bm25") or {}).get("pilot_pre_dieu_phu_de") or {}
    p_crit = prev.get("acceptance_criteria") or {}
    c_crit = curr.get("acceptance_criteria") or {}

    return {
        "pilot1_report_path": str(prev_path),
        "pilot1_attempts_total": int(prev.get("attempts_total", 0)),
        "pilot2_attempts_total": int(curr.get("attempts_total", 0)),
        "pilot1_accepted_count": int(prev.get("accepted_count", 0)),
        "pilot2_accepted_count": int(curr.get("accepted_count", 0)),
        "delta_accepted": int(curr.get("accepted_count", 0)) - int(prev.get("accepted_count", 0)),
        "pilot1_pass_rate": prev.get("pass_rate"),
        "pilot2_pass_rate": curr.get("pass_rate"),
        "delta_pass_rate": round(
            float(curr.get("pass_rate", 0.0)) - float(prev.get("pass_rate", 0.0)), 4
        ),
        "pilot1_total_api_calls": int(prev.get("total_api_calls", 0)),
        "pilot2_total_api_calls": int(curr.get("total_api_calls", 0)),
        "delta_api_calls": int(curr.get("total_api_calls", 0))
        - int(prev.get("total_api_calls", 0)),
        "status_counts": _diff_counter_maps(
            prev.get("status_counts") or {}, curr.get("status_counts") or {}
        ),
        "fail_subreasons": _diff_counter_maps(
            prev.get("fail_subreasons") or {}, curr.get("fail_subreasons") or {}
        ),
        "drop_reasons": _diff_counter_maps(
            prev.get("drop_reasons") or {}, curr.get("drop_reasons") or {}
        ),
        "by_degree": deg_cmp,
        "bm25_pre_dieu_phu_de": {
            "official_sec_top10_rate": (c_crit.get("criterion_b") or {}).get(
                "official_baseline_sec_top10_rate"
            ),
            "pilot1_best_excluded_sec_top10_rate": (p_pre.get("best_excluded") or {}).get(
                "sec_top10_rate"
            ),
            "pilot2_best_excluded_sec_top10_rate": (c_pre.get("best_excluded") or {}).get(
                "sec_top10_rate"
            ),
            "pilot1_assigned_sec_top10_rate": (p_pre.get("assigned") or {}).get("sec_top10_rate"),
            "pilot2_assigned_sec_top10_rate": (c_pre.get("assigned") or {}).get("sec_top10_rate"),
        },
        "criteria": {
            "criterion_a_passed": {
                "pilot1": (p_crit.get("criterion_a") or {}).get("passed"),
                "pilot2": (c_crit.get("criterion_a") or {}).get("passed"),
            },
            "criterion_b_passed": {
                "pilot1": (p_crit.get("criterion_b") or {}).get("passed"),
                "pilot2": (c_crit.get("criterion_b") or {}).get("passed"),
            },
            "auto_criteria_passed": {
                "pilot1": p_crit.get("auto_criteria_passed"),
                "pilot2": c_crit.get("auto_criteria_passed"),
            },
        },
    }


def filter_candidates(
    root: Path,
    run: Path,
    *,
    min_span_chars: int = MIN_SPAN_CHARS,
    bm25_index=None,
    report_filename: str = "pilot_report.json",
    sample_filename: str = "pilot_sample20.md",
    compare_report: Path | None = None,
    extra_attempts: Sequence[Path] = (),
    prioritize_accepted: Sequence[Path] = (),
    final_filename: str | None = None,
    per_seed_caps: dict[int, int] | None = None,
    degree_caps: dict[int, int] | None = None,
) -> dict:
    """Lọc toàn bộ lượt sinh trong `run/attempts.jsonl` (và `extra_attempts` nếu gộp vòng trước)
    qua các cổng chất lượng, khử trùng hai tầng, đo mốc `OFFICIAL_QA` train nhiều Điều và cổng
    BM25 `dieu_phu_de`; ghi `accepted.jsonl`, báo cáo JSON, tệp mẫu và tùy chọn `final_accepted`
    sau khi áp trần per-seed và trần theo bậc."""
    root = Path(root)
    run = Path(run)

    seeds = {s["seed_id"]: s for s in _rows(run / "seeds.jsonl")}
    # Nạp vòng trước (nếu gộp) trước, rồi mới nạp lượt mới của `run` để bản mới ghi đè nếu trùng ID
    by_attempt_id: dict[str, dict] = {}
    is_reused_by_aid: dict[str, bool] = {}
    for extra_path in extra_attempts:
        ep = Path(extra_path)
        if not ep.exists():
            raise FileNotFoundError(f"Không tìm thấy tệp extra_attempts: {ep}")
        for r in _rows(ep):
            aid = r["attempt_id"]
            by_attempt_id[aid] = r
            is_reused_by_aid[aid] = True

    for r in _rows(run / "attempts.jsonl"):
        aid = r["attempt_id"]
        by_attempt_id[aid] = r
        is_reused_by_aid[aid] = False

    prioritized_aids: set[str] = set()
    for p_acc in prioritize_accepted:
        ap = Path(p_acc)
        if not ap.exists():
            raise FileNotFoundError(f"Không tìm thấy tệp prioritize_accepted: {ap}")
        for r in _rows(ap):
            if r.get("attempt_id"):
                prioritized_aids.add(str(r["attempt_id"]))

    by_variant_key: dict[tuple[str, int, str], dict] = {}
    for r in by_attempt_id.values():
        key = (
            r["seed_id"],
            int(r.get("variant_index", 0)),
            str(r.get("prompt_revision", PROMPT_REVISION)),
        )
        by_variant_key[key] = r
    attempts = list(by_variant_key.values())
    if extra_attempts or prioritized_aids or final_filename:
        attempts.sort(
            key=lambda r: (
                0 if r.get("attempt_id") in prioritized_aids else 1,
                int(r.get("variant_index", 0)),
                str(r.get("attempt_id", "")),
            )
        )

    excluded = _load_excluded_articles(root)
    equiv_pairs = _load_equiv_pairs(root)
    needed_articles = {
        normalize_article_key(a["article_key"]) for s in seeds.values() for a in s["articles"]
    }

    unit_art: dict[str, str] = {}
    unit_valid: dict[str, dict] = {}
    units_by_art: dict[str, list[dict]] = collections.defaultdict(list)
    with (root / "units.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            u = json.loads(line)
            uid = u["unit_id"]
            prov_id = u["provision_id"]
            unit_valid[uid] = {
                "valid_from": u.get("valid_from"),
                "valid_to": u.get("valid_to"),
                "end_known": u.get("end_known"),
            }
            if u.get("kind") == "article" or ":article:" in prov_id:
                label = prov_id.split(":", 2)[2]
                ak = normalize_article_key(f"{u['doc_id']}:{label}")
                unit_art[uid] = ak
                if ak in needed_articles:
                    units_by_art[ak].append(u)
            else:
                rest = prov_id.split(":", 1)[1] if ":" in prov_id else prov_id
                unit_art[uid] = f"{str(u['doc_id']).lower()}:{rest}"

    for unit_list in units_by_art.values():
        unit_list.sort(key=lambda x: (int(x.get("part", 0)), x["unit_id"]))

    reasons: collections.Counter[str] = collections.Counter()
    status_counts: collections.Counter[str] = collections.Counter()
    fail_subreasons: collections.Counter[str] = collections.Counter()
    stage1_kept: list[dict] = []

    for r in attempts:
        st = r.get("status", "UNKNOWN")
        status_counts[st] += 1
        if st != "OK":
            reasons[f"STATUS_{st}"] += 1
            if r.get("fail_reason"):
                fail_subreasons[r["fail_reason"]] += 1
            continue

        seed = seeds.get(r["seed_id"])
        if seed is None:
            reasons["MISSING_SEED"] += 1
            continue

        seed_keys = [normalize_article_key(a["article_key"]) for a in seed["articles"]]
        k_deg = len(seed_keys)

        # Kiểm lại toàn bộ cờ judge phòng trường hợp dữ liệu attempts đọc từ ngoài
        sw = r.get("supported_without") or {}
        if not (
            r.get("supported_with_all") is True
            and r.get("joint_conclusion") is True
            and r.get("secondary_hidden") is True
            and r.get("realistic") is True
            and r.get("leak") is False
            and {normalize_article_key(x) for x in sw} == set(seed_keys)
            and all(v is False for v in sw.values())
        ):
            reasons["INVALID_JUDGE_STATE"] += 1
            continue

        if set(seed_keys) & excluded:
            reasons["EXCLUDED_ARTICLE"] += 1
            continue

        if any(
            (min(seed_keys[i], seed_keys[j]), max(seed_keys[i], seed_keys[j])) in equiv_pairs
            for i in range(k_deg)
            for j in range(i + 1, k_deg)
        ):
            reasons["EQUIVALENT_ARTICLES"] += 1
            continue

        text = sq2.clean(r.get("query") or "")
        if not sq2.MIN_WORDS <= len(text.split()) <= sq2.MAX_WORDS:
            reasons["LENGTH"] += 1
            continue
        if sq2.REFERENCE.search(text):
            reasons["CITES_REFERENCE"] += 1
            continue
        combined_seed_text = "\n".join(a["text"] for a in seed["articles"])
        if sq2.copies_seed(text, combined_seed_text) or any(
            sq2.copies_seed(text, a["text"]) for a in seed["articles"]
        ):
            reasons["COPIES_SEED"] += 1
            continue

        # Kiểm tra năm và ngày hỏi + hiệu lực từng Điều tại query_time
        years = [int(y) for y in sq2.YEAR.findall(text)]
        anchor = r.get("anchor")
        if seed.get("anchor_range") is None or anchor is None:
            if years:
                reasons["YEAR_ON_UNANCHORED_SEED"] += 1
                continue
            query_time = None
        else:
            if years and max(years) > int(seed["latest_year"]):
                reasons["YEAR_AFTER_VALIDITY"] += 1
                continue
            query_time = anchor if int(anchor[:4]) in years else None
            if anchor and query_time is None:
                reasons["ANCHOR_NOT_STATED"] += 1

        # Kiểm tra số Điều và lấy unit còn hiệu lực nếu có query_time
        live_units_by_art: dict[str, list[dict]] = {}
        not_in_force = False
        for ak in seed_keys:
            us = units_by_art.get(ak, [])
            if query_time is not None:
                us = [u for u in us if in_force(unit_valid[u["unit_id"]], query_time)]
            if not us:
                not_in_force = True
                break
            live_units_by_art[ak] = us
        if not_in_force or len(live_units_by_art) != seed["article_count"]:
            reasons["ARTICLE_NOT_IN_FORCE"] += 1
            continue

        # Kiểm tra source_span trên từng Điều sau NFC + gộp khoảng trắng + độ dài tối thiểu
        ev_list = r.get("evidence") or []
        ev_by_key: dict[str, dict] = {}
        span_bad = False
        for ev in ev_list:
            try:
                ak = normalize_article_key(str(ev.get("article_key") or ""))
            except (TypeError, ValueError):
                span_bad = True
                break
            if ak in ev_by_key:
                span_bad = True
                break
            ev_by_key[ak] = ev
        if span_bad or set(ev_by_key) != set(seed_keys):
            reasons["INVALID_SOURCE_SPAN"] += 1
            continue

        for ak in seed_keys:
            span_norm = sq2.normalized(str(ev_by_key[ak].get("source_span") or ""))
            if len(span_norm) < min_span_chars:
                span_bad = True
                break
            art_norm = sq2.normalized(" ".join(u["text_raw"] for u in live_units_by_art[ak]))
            if span_norm not in art_norm:
                span_bad = True
                break
        if span_bad:
            reasons["INVALID_SOURCE_SPAN"] += 1
            continue

        primary = normalize_article_key(str(r.get("primary_article") or ""))
        if primary not in live_units_by_art:
            reasons["INVALID_PRIMARY_ARTICLE"] += 1
            continue
        secondary = [ak for ak in seed_keys if ak != primary]
        positives = [u["unit_id"] for ak in seed_keys for u in live_units_by_art[ak]]

        stage1_kept.append(
            {
                "attempt": r,
                "seed": seed,
                "text": text,
                "query_time": query_time,
                "gold": sorted(seed_keys),
                "primary_article": primary,
                "secondary_articles": secondary,
                "positives": positives,
                "evidence": [
                    {
                        "article_key": ak,
                        "role": str(ev_by_key[ak].get("role") or ""),
                        "source_span": str(ev_by_key[ak].get("source_span") or ""),
                        "unit_ids": [u["unit_id"] for u in live_units_by_art[ak]],
                    }
                    for ak in sorted(seed_keys)
                ],
            }
        )

    # Tầng 1 dedup: Khử trùng nội bộ (chính xác + gần trùng giữa các câu mới sinh với nhau)
    seen_internal: set[str] = set()
    internal_exact_kept: list[dict] = []
    for item in stage1_kept:
        nt = sq2.normalized(item["text"])
        if nt in seen_internal:
            reasons["DUPLICATE_INTERNAL"] += 1
            continue
        seen_internal.add(nt)
        internal_exact_kept.append(item)

    internal_texts = [sq2.normalized(x["text"]) for x in internal_exact_kept]
    dropped_internal_idx: set[int] = set()
    for i, j in sq2.near_duplicate_pairs(internal_texts):
        if i not in dropped_internal_idx:
            dropped_internal_idx.add(j)
    reasons["NEAR_DUPLICATE_INTERNAL"] += len(dropped_internal_idx)
    internal_kept = [
        item for idx, item in enumerate(internal_exact_kept) if idx not in dropped_internal_idx
    ]

    # Tầng 2 dedup: Khử trùng với tập protected (train hiện có + toàn bộ các tập đánh giá)
    protected_queries = _collect_protected_queries(root)
    protected_norm_unique = list(
        {sq2.normalized(q) for q in protected_queries if sq2.normalized(q)}
    )
    exact_protected = set(protected_norm_unique)

    survivors_pre_prot: list[dict] = []
    for item in internal_kept:
        if sq2.normalized(item["text"]) in exact_protected:
            reasons["NEAR_DUPLICATE_PROTECTED"] += 1
        else:
            survivors_pre_prot.append(item)

    n_surv = len(survivors_pre_prot)
    combined_texts = [sq2.normalized(x["text"]) for x in survivors_pre_prot] + protected_norm_unique
    near_prot_idx = {i for i, j in sq2.near_duplicate_pairs(combined_texts) if i < n_surv <= j}
    reasons["NEAR_DUPLICATE_PROTECTED"] += len(near_prot_idx)
    pre_bm25_candidates = [
        item for idx, item in enumerate(survivors_pre_prot) if idx not in near_prot_idx
    ]

    # Nạp BM25 r7 để chấm cả ứng viên pilot trước cổng dieu_phu_de và mốc OFFICIAL_QA nhiều Điều
    retriever, ids = load_bm25(root) if bm25_index is None else bm25_index

    pre_gate_ranks = _bm25_article_ranks(
        retriever,
        ids,
        unit_art,
        unit_valid,
        [x["text"] for x in pre_bm25_candidates],
        [x["query_time"] for x in pre_bm25_candidates],
        [x["gold"] for x in pre_bm25_candidates],
    )
    pre_gate_bm25_metrics = _secondary_bm25_metrics(pre_bm25_candidates, pre_gate_ranks)

    # Áp cổng độ khó BM25 `dieu_phu_de`
    accepted: list[dict] = []
    accepted_ranks: list[dict[str, int | None]] = []
    for item, ranks in zip(pre_bm25_candidates, pre_gate_ranks, strict=True):
        if any(
            (rk := ranks.get(sec)) is not None and rk <= SECONDARY_BM25_MAX_RANK_DROP
            for sec in item["secondary_articles"]
        ):
            reasons["dieu_phu_de"] += 1
            continue
        r = item["attempt"]
        seed = item["seed"]
        pv = str(r.get("prompt_revision", PROMPT_REVISION))
        vi = int(r.get("variant_index", 0))
        qid = (
            "synthetic_multi:"
            + hashlib.sha256(f"{seed['seed_id']}:{vi}:{pv}".encode()).hexdigest()[:24]
        )
        pv_sha = PROMPT_PROFILES[pv]["sha256"] if pv in PROMPT_PROFILES else PROMPT_SHA256
        accepted.append(
            {
                "query_id": qid,
                "attempt_id": r["attempt_id"],
                "query": item["text"],
                "query_time": item["query_time"],
                "origin": "SYNTHETIC",
                "split": "train",
                "seed_id": seed["seed_id"],
                "variant_index": vi,
                "prompt_revision": pv,
                "article_count": seed["article_count"],
                "gold": item["gold"],
                "primary_article": item["primary_article"],
                "secondary_articles": item["secondary_articles"],
                "positives": item["positives"],
                "evidence": item["evidence"],
                "conclusion": r.get("conclusion", ""),
                "form": r.get("form"),
                "bm25_rank": ranks,
                "judge_tier": "FULL",
                "label_strength": "WEAK_TRAIN_LABEL",
                "use": "TRAIN_ONLY",
                "generator": {
                    "model": r.get("model"),
                    "judge_model": r.get("judge_model"),
                    "prompt_revision": pv,
                    "prompt_sha256": pv_sha,
                },
            }
        )
        accepted_ranks.append(ranks)

    post_gate_bm25_metrics = _secondary_bm25_metrics(accepted, accepted_ranks)

    # Nếu chạy chế độ lô đầy đủ (`final_filename`), áp trần per-seed và trần từng bậc
    final_items: list[dict] | None = None
    cap_meta: dict | None = None
    final_bm25_metrics: dict | None = None
    if final_filename:
        final_items, cap_meta = apply_final_caps(
            accepted,
            per_seed_caps=per_seed_caps,
            degree_caps=degree_caps,
        )
        if cap_meta["dropped_per_seed"] > 0:
            reasons["CAPPED_PER_SEED"] += cap_meta["dropped_per_seed"]
        if cap_meta["dropped_by_degree_quota"] > 0:
            reasons["CAPPED_BY_DEGREE_QUOTA"] += cap_meta["dropped_by_degree_quota"]
        final_bm25_metrics = _secondary_bm25_metrics(
            final_items, [x["bm25_rank"] for x in final_items]
        )
        _write_jsonl(run / final_filename, final_items)

    # Đo mốc tham chiếu OFFICIAL_QA train nhiều Điều cùng cách (BM25 r7, lọc hiệu lực)
    pairs_path = root / "train_package" / "train" / "pairs.jsonl"
    if not pairs_path.exists():
        pairs_path = root / "datasets" / "final_fix_tv" / "train.jsonl"
    off_multi_items: list[dict] = []
    for r in _rows(pairs_path):
        if r.get("split", "train") != "train" or r.get("origin") != "OFFICIAL_QA":
            continue
        arts = sorted({unit_art[u] for u in r.get("positives", []) if u in unit_art})
        if len(arts) >= 2:
            off_multi_items.append(
                {
                    "query_id": r["query_id"],
                    "query": r["query"],
                    "query_time": r.get("query_time"),
                    "gold": arts,
                }
            )
    off_ranks = _bm25_article_ranks(
        retriever,
        ids,
        unit_art,
        unit_valid,
        [x["query"] for x in off_multi_items],
        [x["query_time"] for x in off_multi_items],
        [x["gold"] for x in off_multi_items],
    )
    official_baseline_metrics = _secondary_bm25_metrics(off_multi_items, off_ranks)

    # Thống kê lượt thử/đạt/bộ phân biệt theo bậc và số lượt gọi
    tried_by_deg = collections.Counter(a.get("article_count") for a in attempts)
    accepted_by_deg = collections.Counter(a["article_count"] for a in accepted)
    final_by_deg = (
        collections.Counter(a["article_count"] for a in final_items)
        if final_items is not None
        else collections.Counter()
    )
    distinct_seeds_tried = len({a["seed_id"] for a in attempts})
    distinct_seeds_accepted = len({a["seed_id"] for a in accepted})
    total_api_calls = sum(int(a.get("api_calls", 0)) for a in attempts)
    reused_attempts = [a for a in attempts if is_reused_by_aid.get(a.get("attempt_id", ""))]
    new_attempts = [a for a in attempts if not is_reused_by_aid.get(a.get("attempt_id", ""))]
    reused_api_calls = sum(int(a.get("api_calls", 0)) for a in reused_attempts)
    new_api_calls = sum(int(a.get("api_calls", 0)) for a in new_attempts)

    deg_caps_map = degree_caps or FULL_DEGREE_CAPS
    by_degree_summary: dict[str, dict] = {}
    for deg in sorted(d for d in (set(tried_by_deg) | set(accepted_by_deg)) if d is not None):
        t = tried_by_deg.get(deg, 0)
        acc = accepted_by_deg.get(deg, 0)
        deg_entry = {
            "tried": t,
            "accepted": acc,
            "pass_rate": round(acc / t, 4) if t else 0.0,
            "distinct_seeds_tried": len(
                {a["seed_id"] for a in attempts if a.get("article_count") == deg}
            ),
            "distinct_seeds_accepted": len(
                {a["seed_id"] for a in accepted if a["article_count"] == deg}
            ),
            "note": ("Mẫu thử quá ít để dự báo tỷ lệ đạt" if deg >= 4 else ""),
        }
        if final_items is not None:
            deg_entry["final_accepted"] = final_by_deg.get(deg, 0)
            deg_entry["distinct_seeds_final"] = len(
                {a["seed_id"] for a in final_items if a["article_count"] == deg}
            )
            if deg in deg_caps_map:
                deg_entry["degree_cap"] = deg_caps_map[deg]
        by_degree_summary[str(deg)] = deg_entry

    # Đánh giá tiêu chí nhận pilot (a), (b); tuyệt đối KHÔNG tự chấm (c)
    n_attempts = len(attempts)
    pass_rate = len(accepted) / n_attempts if n_attempts else 0.0
    crit_a_pass = pass_rate >= PILOT_MIN_PASS_RATE

    off_sec_top10 = (official_baseline_metrics.get("best_excluded") or {}).get("sec_top10_rate")
    pilot_pre_sec_top10 = (pre_gate_bm25_metrics.get("best_excluded") or {}).get("sec_top10_rate")
    if off_sec_top10 is not None and pilot_pre_sec_top10 is not None:
        threshold_b = round(off_sec_top10 + PILOT_MAX_SEC_TOP10_MARGIN, 4)
        crit_b_pass: bool | None = pilot_pre_sec_top10 <= threshold_b
    else:
        threshold_b = None
        crit_b_pass = None

    _write_jsonl(run / "accepted.jsonl", accepted)
    sample_path = run / sample_filename
    sample_count = _render_sample20_md(accepted, seeds, sample_path)

    active_revs = sorted({str(a.get("prompt_revision", PROMPT_REVISION)) for a in attempts})
    report_rev = active_revs[0] if len(active_revs) == 1 else ",".join(active_revs)
    report_sha = (
        PROMPT_PROFILES[report_rev]["sha256"] if report_rev in PROMPT_PROFILES else PROMPT_SHA256
    )

    bm25_block = {
        "official_qa_train_multi": official_baseline_metrics,
        "pilot_pre_dieu_phu_de": pre_gate_bm25_metrics,
        "pilot_post_dieu_phu_de_accepted": post_gate_bm25_metrics,
    }
    if final_bm25_metrics is not None:
        bm25_block["final_accepted_capped"] = final_bm25_metrics

    report = {
        "schema_version": 1,
        "artifact_kind": (
            "SYNTHETIC_MULTI_ARTICLE_FULL_REPORT"
            if final_items is not None
            else "SYNTHETIC_MULTI_ARTICLE_PILOT_REPORT"
        ),
        "root": str(root),
        "run_dir": str(run),
        "prompt_revision": report_rev,
        "prompt_sha256": report_sha,
        "attempts_total": n_attempts,
        "reused_attempts_count": len(reused_attempts),
        "new_attempts_count": len(new_attempts),
        "accepted_count": len(accepted),
        "pass_rate": round(pass_rate, 4),
        "distinct_seeds_tried": distinct_seeds_tried,
        "distinct_seeds_accepted": distinct_seeds_accepted,
        "total_api_calls": total_api_calls,
        "reused_api_calls": reused_api_calls,
        "new_api_calls": new_api_calls,
        "status_counts": dict(sorted(status_counts.items())),
        "fail_subreasons": dict(sorted(fail_subreasons.items())),
        "drop_reasons": dict(sorted(reasons.items())),
        "by_degree": by_degree_summary,
        "pre_dieu_phu_de_count": len(pre_bm25_candidates),
        "bm25": bm25_block,
        "acceptance_criteria": {
            "criterion_a": {
                "description": "Tỷ lệ đạt toàn bộ cổng >= 25% số lượt thử",
                "threshold": PILOT_MIN_PASS_RATE,
                "measured": round(pass_rate, 4),
                "passed": crit_a_pass,
            },
            "criterion_b": {
                "description": "Trước cổng dieu_phu_de, tỷ lệ Điều phụ trong top 10 BM25 <= mốc OFFICIAL_QA nhiều Điều + 10 điểm %",
                "official_baseline_sec_top10_rate": off_sec_top10,
                "threshold": threshold_b,
                "measured_pilot_pre_gate": pilot_pre_sec_top10,
                "passed": crit_b_pass,
            },
            "criterion_c": {
                "description": "Đọc 20 câu đạt ngẫu nhiên (seed 0), >= 16 câu tự nhiên, không nêu chủ đề Điều phụ và cần đủ các Điều",
                "status": "PENDING_HUMAN_REVIEW",
                "sample_file": str(sample_path),
                "sample_size": sample_count,
                "seed": 0,
            },
            "auto_criteria_passed": bool(crit_a_pass and crit_b_pass),
        },
        "protected_queries_count": len(protected_norm_unique),
        "responsible_person": "Trần Phúc Toàn",
    }
    if final_items is not None and cap_meta is not None and final_filename is not None:
        report["final_accepted_file"] = str(run / final_filename)
        report["final_accepted_count"] = len(final_items)
        report["distinct_seeds_final"] = len({x["seed_id"] for x in final_items})
        report["final_counts_by_degree"] = cap_meta["final_counts_by_degree"]
        report["capping_summary"] = cap_meta
    if compare_report is not None:
        prev_path = Path(compare_report)
        prev = json.loads(prev_path.read_text(encoding="utf-8"))
        report["comparison_with_pilot1"] = _build_pilot_comparison(prev, report, prev_path)

    (run / report_filename).write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return report


# ---------------------------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------------------------


def _cmd_seeds(args: argparse.Namespace) -> None:
    max_chars = args.max_chars if args.max_chars > 0 else None
    receipt = build_seeds(
        args.root,
        args.out,
        max_chars=max_chars,
        cutoff=args.cutoff,
        pilot_total=args.pilot_total,
        full_total=args.full_total,
        salt=args.salt,
    )
    print(
        json.dumps(
            {
                "seeds_kept": receipt["seeds_kept"],
                "counts_before_length_filter_by_degree": receipt[
                    "counts_before_length_filter_by_degree"
                ],
                "anchorable_before_length_filter": receipt["anchorable_before_length_filter"],
                "expected_r7_comparison": receipt["expected_r7_comparison"],
                "dropped_counts": receipt["dropped_counts"],
                "pilot_quota": receipt["pilot_quota"],
                "full_quota_895": receipt["full_quota_895"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def _cmd_pilot2_queue(args: argparse.Namespace) -> None:
    receipt = build_pilot2_queue(
        args.seeds,
        args.exclude_attempts,
        args.out,
        pilot_total=args.pilot_total,
        salt=args.salt,
        prompt_revision=args.prompt_revision,
    )
    print(
        json.dumps(
            {
                "queue_total": receipt["queue_total"],
                "prompt_revision": receipt["prompt_revision"],
                "quota": receipt["quota"]["after_cap"],
                "fresh_seeds_by_degree": receipt["fresh_seeds_by_degree"],
                "reused_seeds_by_degree": receipt["reused_seeds_by_degree"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def _cmd_full_queue(args: argparse.Namespace) -> None:
    receipt = build_full_queue(
        args.seeds,
        args.exclude_attempts,
        args.out,
        salt=args.salt,
        prompt_revision=args.prompt_revision,
    )
    print(
        json.dumps(
            {
                "seeds_count": receipt["seeds_count"],
                "prompt_revision": receipt["prompt_revision"],
                "prompt_sha256": receipt["prompt_sha256"],
                "total_combinations": receipt["total_combinations"],
                "excluded_done_attempts": receipt["excluded_done_attempts"],
                "queue_total": receipt["queue_total"],
                "queued_by_degree": receipt["queued_by_degree"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def _cmd_generate(args: argparse.Namespace) -> None:
    examples = sq2.load_examples(args.examples) if args.examples else []
    summary = run_generate(
        args.out,
        model=args.model,
        judge_model=args.judge_model,
        limit=args.limit,
        workers=args.workers,
        allow_self_judge=args.allow_self_judge,
        examples=examples,
        prompt_revision=args.prompt_revision,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def _cmd_filter(args: argparse.Namespace) -> None:
    report = filter_candidates(
        args.root,
        args.out,
        min_span_chars=args.min_span_chars,
        report_filename=args.report_name,
        sample_filename=args.sample_name,
        compare_report=args.compare_report,
        extra_attempts=args.extra_attempts,
        prioritize_accepted=args.prioritize_accepted,
        final_filename=args.final_name,
    )
    out_summary = {
        "attempts_total": report["attempts_total"],
        "accepted_count": report["accepted_count"],
        "pass_rate": report["pass_rate"],
        "total_api_calls": report["total_api_calls"],
        "drop_reasons": report["drop_reasons"],
        "by_degree": report["by_degree"],
    }
    if "final_accepted_count" in report:
        out_summary["final_accepted_count"] = report["final_accepted_count"]
        out_summary["final_counts_by_degree"] = report["final_counts_by_degree"]
        out_summary["capping_summary"] = report["capping_summary"]
    else:
        out_summary["acceptance_criteria"] = report["acceptance_criteria"]
    if "comparison_with_pilot1" in report:
        out_summary["comparison_with_pilot1"] = report["comparison_with_pilot1"]
    print(json.dumps(out_summary, ensure_ascii=False, indent=2))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_seeds = sub.add_parser("seeds", help="Lập bộ seed nhiều Điều và pilot queue từ r7")
    p_seeds.add_argument("--root", type=Path, required=True)
    p_seeds.add_argument("--out", type=Path, required=True)
    p_seeds.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS)
    p_seeds.add_argument("--cutoff", default=DEFAULT_CUTOFF)
    p_seeds.add_argument("--pilot-total", type=int, default=100)
    p_seeds.add_argument("--full-total", type=int, default=895)
    p_seeds.add_argument("--salt", default="multi_r7")
    p_seeds.set_defaults(func=_cmd_seeds)

    p_p2 = sub.add_parser(
        "pilot2-queue",
        help="Lập hàng đợi pilot vòng 2 với attempt_id mới, ưu tiên seed chưa từng thử",
    )
    p_p2.add_argument("--seeds", type=Path, required=True)
    p_p2.add_argument("--exclude-attempts", type=Path, nargs="+", required=True)
    p_p2.add_argument("--out", type=Path, required=True)
    p_p2.add_argument("--pilot-total", type=int, default=100)
    p_p2.add_argument("--salt", default="multi_r7_p2")
    p_p2.add_argument(
        "--prompt-revision",
        choices=sorted(PROMPT_PROFILES),
        default=PROMPT_REVISION,
    )
    p_p2.set_defaults(func=_cmd_pilot2_queue)

    p_full = sub.add_parser(
        "full-queue",
        help="Lập hàng đợi lô đầy đủ trên toàn bộ seed (bỏ các attempt_id đã hoàn tất ở vòng trước)",
    )
    p_full.add_argument("--seeds", type=Path, required=True)
    p_full.add_argument("--exclude-attempts", type=Path, nargs="*", default=[])
    p_full.add_argument("--out", type=Path, required=True)
    p_full.add_argument("--salt", default="multi_r7_full")
    p_full.add_argument(
        "--prompt-revision",
        choices=sorted(PROMPT_PROFILES),
        default=PROMPT_REVISION,
    )
    p_full.set_defaults(func=_cmd_full_queue)

    p_gen = sub.add_parser("generate", help="Sinh và chấm bỏ từng Điều (có resume theo attempt_id)")
    p_gen.add_argument("--root", type=Path, required=False, help="Giữ tương thích lệnh CLI")
    p_gen.add_argument("--out", type=Path, required=True)
    p_gen.add_argument("--limit", type=int, default=100)
    p_gen.add_argument("--model", required=True)
    p_gen.add_argument("--judge-model", required=True)
    p_gen.add_argument("--workers", type=int, default=8)
    p_gen.add_argument("--allow-self-judge", action="store_true")
    p_gen.add_argument("--examples", type=Path)
    p_gen.add_argument(
        "--prompt-revision",
        choices=sorted(PROMPT_PROFILES),
        default=PROMPT_REVISION,
    )
    p_gen.set_defaults(func=_cmd_generate)

    p_flt = sub.add_parser(
        "filter",
        help="Lọc ứng viên và lập báo cáo + mẫu đọc thủ công (hỗ trợ gộp và áp trần lô đầy đủ)",
    )
    p_flt.add_argument("--root", type=Path, required=True)
    p_flt.add_argument("--out", type=Path, required=True)
    p_flt.add_argument("--min-span-chars", type=int, default=MIN_SPAN_CHARS)
    p_flt.add_argument("--report-name", default="pilot_report.json")
    p_flt.add_argument("--sample-name", default="pilot_sample20.md")
    p_flt.add_argument("--compare-report", type=Path)
    p_flt.add_argument("--extra-attempts", type=Path, nargs="*", default=[])
    p_flt.add_argument("--prioritize-accepted", type=Path, nargs="*", default=[])
    p_flt.add_argument("--final-name")
    p_flt.set_defaults(func=_cmd_filter)

    args = parser.parse_args(argv)
    args.func(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
