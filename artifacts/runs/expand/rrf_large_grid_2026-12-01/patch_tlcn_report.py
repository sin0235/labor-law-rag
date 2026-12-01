"""Phẫu thuật XML cục bộ trên bản sao của TLCN_report.docx:
- CHỈ sửa mục 4.5.4, Bảng 4.25, Hình 4.7 (+ ảnh image27.png / image270.png) và 3 dòng tương ứng trong Mục lục / Danh mục Hình / Danh mục Bảng.
- Bảo toàn 100% mọi nội dung, định dạng, bookmark, citation và chỉnh sửa tay của Toàn ở toàn bộ các phần còn lại.
"""

from __future__ import annotations

import copy
import re
import shutil
import struct
import sys
import zipfile
from pathlib import Path

from lxml import etree

REPO = Path("/home/sin235/Projects/TLCN")
sys.path.insert(0, str(REPO / "docs/drafts/build"))
import tex_omml

BACKUP_DOCX = REPO / "docs/drafts/build/TLCN_report_backup_2026-12-01.docx"
OUT_DOCX = REPO / "docs/drafts/build/TLCN_report_patched_2026-12-01.docx"
NEW_FIG = REPO / "docs/drafts/figures/hinh_v2_4_rrf.png"
WORK_DIR = Path("/tmp/tlcn_report_patch_work")

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
V_NS = "urn:schemas-microsoft-com:vml"
XML_NS = "http://www.w3.org/XML/1998/namespace"

W = f"{{{W_NS}}}"
WP = f"{{{WP_NS}}}"
A = f"{{{A_NS}}}"
V = f"{{{V_NS}}}"

WRAP_NS = f'xmlns:w="{W_NS}" xmlns:m="{M_NS}"'


def png_size(path: Path) -> tuple[int, int]:
    with path.open("rb") as f:
        h = f.read(24)
    return struct.unpack(">II", h[16:24])


def make_run(text: str, bold: bool = False, italic: bool = False) -> etree._Element:
    r = etree.Element(f"{W}r")
    if bold or italic:
        rpr = etree.SubElement(r, f"{W}rPr")
        if bold:
            etree.SubElement(rpr, f"{W}b")
        if italic:
            etree.SubElement(rpr, f"{W}i")
    t = etree.SubElement(r, f"{W}t")
    if text.startswith(" ") or text.endswith(" ") or "  " in text:
        t.set(f"{{{XML_NS}}}space", "preserve")
    t.text = text
    return r


def make_omml(tex: str) -> etree._Element:
    omml_str = tex_omml.omml(tex, display=False)
    wrapped = f"<root {WRAP_NS}>{omml_str}</root>"
    el = etree.fromstring(wrapped.encode("utf-8"))
    return el[0]


def make_cormack_citation() -> list[etree._Element]:
    """Tạo đúng trường Word CITATION Cormack2009RRF hiển thị [18] như trong TLCN_report.docx."""
    frag = (
        f"<root {WRAP_NS}>"
        f'<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        f'<w:r><w:instrText xml:space="preserve"> CITATION Cormack2009RRF \\l 1066 </w:instrText></w:r>'
        f'<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        f"<w:r><w:t>[18]</w:t></w:r>"
        f'<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        f"</root>"
    )
    return list(etree.fromstring(frag.encode("utf-8")))


def build_rich_nodes(
    spec: list[tuple[str, str]], italic_default: bool = False, bold_default: bool = False
) -> list[etree._Element]:
    """Biên dịch chuỗi phân đoạn [('t', ...), ('b', ...), ('i', ...), ('m', tex), ('cit', 'cormack')] thành danh sách phần tử XML."""
    out: list[etree._Element] = []
    for kind, val in spec:
        if kind == "t":
            out.append(make_run(val, bold=bold_default, italic=italic_default))
        elif kind == "b":
            out.append(make_run(val, bold=True, italic=italic_default))
        elif kind == "i":
            out.append(make_run(val, bold=bold_default, italic=True))
        elif kind == "m":
            out.append(make_omml(val))
        elif kind == "cit":
            assert val == "cormack"
            out.extend(make_cormack_citation())
        else:
            raise ValueError(kind)
    return out


def replace_para_content(p: etree._Element, nodes: list[etree._Element]) -> None:
    """Giữ nguyên <w:pPr> của đoạn p, thay toàn bộ nội dung con còn lại bằng nodes."""
    for ch in list(p):
        if ch.tag != f"{W}pPr":
            p.remove(ch)
    for n in nodes:
        p.append(n)


def replace_caption_tail(p: etree._Element, tail_nodes: list[etree._Element]) -> None:
    """Trong CaptionBang/CaptionHinh: giữ nguyên mọi phần tử tới hết bookmarkEnd đầu tiên (gồm 'Bảng 4. SEQ 25'),
    chỉ thay phần mô tả đứng trước bookmarkEnd cuối cùng (_Toc...).
    """
    children = list(p)
    # Tìm bookmarkEnd cuối cùng (đóng _Toc...) và bookmarkEnd trước đó (đóng _Ref_...)
    bm_ends = [i for i, c in enumerate(children) if c.tag == f"{W}bookmarkEnd"]
    assert len(bm_ends) >= 2, f"Caption cấu trúc lạ: {len(bm_ends)} bookmarkEnd"
    first_end_idx = bm_ends[0]
    last_end_idx = bm_ends[-1]
    keep_head = children[: first_end_idx + 1]
    keep_tail = children[last_end_idx:]
    for ch in children:
        p.remove(ch)
    for c in keep_head:
        p.append(c)
    for n in tail_nodes:
        p.append(n)
    for c in keep_tail:
        p.append(c)


def update_toc_entry_text(
    p: etree._Element, new_text: str, keep_first_run_num: bool = False
) -> None:
    """Cập nhật text của dòng TOC/Danh mục mà giữ nguyên hyperlink, tab, PAGEREF và số trang."""
    hl = p.find(f"{W}hyperlink")
    assert hl is not None
    runs = hl.findall(f"{W}r")
    if keep_first_run_num:
        # [0]: '4.5.4', [1]: <tab/><t>Old title</t>
        t_el = runs[1].find(f"{W}t")
        assert t_el is not None
        t_el.text = new_text
    else:
        # [0]: <t>Hình 4.7. Old caption</t>
        t_el = runs[0].find(f"{W}t")
        assert t_el is not None
        t_el.text = new_text


def main() -> None:
    if WORK_DIR.exists():
        shutil.rmtree(WORK_DIR)
    WORK_DIR.mkdir(parents=True)
    with zipfile.ZipFile(BACKUP_DOCX, "r") as z:
        z.extractall(WORK_DIR)

    doc_path = WORK_DIR / "word/document.xml"
    parser = etree.XMLParser(remove_blank_text=False)
    tree = etree.parse(str(doc_path), parser)
    root = tree.getroot()
    body = root.find(f"{W}body")
    children = list(body)

    # Xác minh đúng vị trí các node trước khi sửa
    p_toc_454 = children[144]
    p_lof_47 = children[189]
    p_lot_425 = children[253]
    p_h_454 = children[778]
    p_intro1 = children[779]
    p_intro2 = children[780]
    p_cap_tbl = children[781]
    tbl_425 = children[782]
    # children[783] là đoạn trống đệm sau bảng -> giữ nguyên
    p_note = children[784]
    p_fig = children[785]
    p_cap_fig = children[786]
    p_ana1 = children[787]
    p_ana2 = children[788]
    p_next_46 = children[789]

    assert "So sánh trọng số hợp nhất RRF" in "".join(p_h_454.itertext())
    assert "Khả năng tổng quát trên các bộ dữ liệu ngoài miền" in "".join(p_next_46.itertext())
    assert tbl_425.tag == f"{W}tbl"

    NEW_TITLE_454 = "Khảo sát trọng số hợp nhất RRF trên toàn bộ đơn hình ba kênh"
    NEW_CAP_TBL_PLAIN = (
        "Bảng 4.25. Đối chiếu RRF cố định 3:2:1 và tâm vùng bình nguyên ba kênh "
        "(k=60, lưới 180.901 tổ hợp trên tập phát triển) của bốn bộ mã hóa trên tập kiểm tra trước xếp hạng lại"
    )
    NEW_CAP_FIG_PLAIN = (
        "Hình 4.7. Bản đồ nhiệt đơn hình ba kênh trên tập phát triển (180.901 tổ hợp, k=60) "
        "và đối chiếu R@10, MRR@10 trên tập kiểm tra giữa cấu hình cố định 3:2:1 với tâm vùng bình nguyên"
    )

    # 1. Cập nhật 3 dòng Mục lục / Danh mục Hình / Danh mục Bảng
    update_toc_entry_text(p_toc_454, NEW_TITLE_454, keep_first_run_num=True)
    update_toc_entry_text(p_lof_47, NEW_CAP_FIG_PLAIN, keep_first_run_num=False)
    update_toc_entry_text(p_lot_425, NEW_CAP_TBL_PLAIN, keep_first_run_num=False)

    # 2. Cập nhật Heading 4.5.4 [778] (giữ nguyên bookmarkStart/End và pPr)
    for r in p_h_454.findall(f"{W}r"):
        t_el = r.find(f"{W}t")
        if t_el is not None:
            t_el.text = NEW_TITLE_454
            break

    # 3. Cập nhật 2 đoạn mở đầu [779] và [780]
    replace_para_content(
        p_intro1,
        build_rich_nodes(
            [
                (
                    "t",
                    "Trong các bảng so sánh chính ở trên, mọi hệ giữ chung tỉ lệ trọng số hợp nhất RRF cố định 3:2:1 theo thứ tự tra cứu tham chiếu chính xác, dense và BM25 với hằng số làm mượt ",
                ),
                ("m", "k=60"),
                ("t", " "),
                ("cit", "cormack"),
                (
                    "t",
                    " để đối chứng công bằng. Do chênh lệch sức mạnh giữa kênh dense và BM25 thay đổi lớn giữa các bộ mã hóa, một tỉ lệ cố định có thể hỗ trợ mô hình cần bổ trợ từ khóa nhưng kìm hãm mô hình dense đã tinh chỉnh sâu.",
                ),
            ]
        ),
    )

    replace_para_content(
        p_intro2,
        build_rich_nodes(
            [
                (
                    "t",
                    "Vì thứ tự RRF bất biến theo phép nhân dương, chuẩn hóa ba trọng số không âm trên đơn hình ",
                ),
                ("m", r"w_{\mathrm{exact}} + w_{\mathrm{dense}} + w_{\mathrm{bm25}} = 1"),
                (
                    "t",
                    " phủ trọn không gian tỉ lệ ba kênh mà không ghim cố định bất kỳ kênh nào. Tại ",
                ),
                ("m", "k=60"),
                ("t", ", mỗi bộ mã hóa có kênh dense được quét trên lưới đơn hình bước "),
                ("m", "1/600"),
                (
                    "t",
                    " gồm 180.901 tổ hợp trên 400 câu tập phát triển. Quanh đỉnh R@10 của cả bốn hệ đều hình thành vùng bình nguyên rộng 2,0% đến 6,4% diện tích đơn hình nằm trong biên độ 0,005 so với đỉnh; thay vì lấy đơn điểm cực đại dễ khớp nhiễu mẫu nhỏ trên 400 câu, mỗi hệ chọn ",
                ),
                ("b", "tâm vùng bình nguyên 0,5%"),
                (
                    "t",
                    " rồi đánh giá cố định trên 1.155 câu tập kiểm tra ở tầng trước xếp hạng lại, giữ nguyên lọc hiệu lực, mask và mở rộng đồ thị. Song song đó, phép quét mở rộng trên 60 giá trị ",
                ),
                ("m", r"k \in [1, 1.000]"),
                (
                    "t",
                    " (10.854.060 cấu hình mỗi hệ, tổng 43.416.240 cấu hình) kèm kiểm chứng chéo 5-fold được chạy để kiểm tra độ nhạy theo ",
                ),
                ("m", "k"),
                (
                    "t",
                    ". Đây là phép phân tích độ nhạy thực hiện sau khi xem bảng chính trên một seed, chưa chạy lại bộ xếp hạng lại 4 tỷ tham số trên tập ứng viên mới, không thay thế bảng so sánh chính.",
                ),
            ]
        ),
    )

    # 4. Cập nhật Caption Bảng 4.25 [781]
    replace_caption_tail(
        p_cap_tbl,
        build_rich_nodes(
            [
                ("t", ". Đối chiếu RRF cố định 3:2:1 và tâm vùng bình nguyên ba kênh ("),
                ("m", "k=60"),
                (
                    "t",
                    ", lưới 180.901 tổ hợp trên tập phát triển) của bốn bộ mã hóa trên tập kiểm tra trước xếp hạng lại",
                ),
            ]
        ),
    )

    # 5. Cập nhật Bảng 4.25 [782] (giữ nguyên style bảng/cell, cập nhật độ rộng tổng 9071 DXA và nội dung từng ô)
    new_widths = [1520, 1320, 750, 840, 1901, 1060, 880, 800]
    assert sum(new_widths) == 9071
    grid = tbl_425.find(f"{W}tblGrid")
    for col, wv in zip(grid.findall(f"{W}gridCol"), new_widths, strict=True):
        col.set(f"{W}w", str(wv))

    table_rows_data: list[list[tuple[list[tuple[str, str]], bool]]] = [
        # (rich_spec, is_bold_cell)
        [
            ([("t", "Hệ")], True),
            ([("t", "Trọng số (e; d; b)")], True),
            ([("t", "R@10 cố định")], True),
            ([("t", "R@10 bình nguyên")], True),
            ([("t", "Hiệu R@10 (CI 95%)")], True),
            ([("t", "MRR@10")], True),
            ([("t", "R@100")], True),
            ([("t", "R@10 MR*")], True),
        ],
        [
            ([("t", "C1")], False),
            ([("t", "0,585; 0,358; 0,057")], False),
            ([("t", "0,381")], False),
            ([("t", "0,392")], False),
            ([("t", "+0,011 [−0,003; +0,024]")], False),
            ([("t", "0,243")], False),
            ([("t", "0,667")], False),
            ([("t", "0,416")], False),
        ],
        [
            ([("t", "C1-AITeamVN")], False),
            ([("t", "0,582; 0,327; 0,092")], False),
            ([("t", "0,399")], False),
            ([("t", "0,411")], False),
            ([("t", "+0,012 [+0,002; +0,022]")], False),
            ([("t", "0,261")], False),
            ([("t", "0,710")], False),
            ([("t", "0,437")], False),
        ],
        [
            ([("t", "C1-mmBERT")], False),
            ([("t", "0,573; 0,293; 0,133")], False),
            ([("t", "0,501")], False),
            ([("t", "0,502")], False),
            ([("t", "+0,001 [−0,004; +0,006]")], False),
            ([("t", "0,316")], False),
            ([("t", "0,768")], False),
            ([("t", "0,520")], False),
        ],
        [
            ([("t", "P1")], False),
            ([("t", "0,345; 0,562; 0,093")], False),
            ([("t", "0,550")], False),
            ([("t", "0,566")], True),
            ([("t", "+0,016 [+0,002; +0,030]")], False),
            ([("t", "0,364")], True),
            ([("t", "0,862")], True),
            ([("t", "0,607")], True),
        ],
    ]

    trs = tbl_425.findall(f"{W}tr")
    assert len(trs) == 5
    for ri, (tr, row_spec) in enumerate(zip(trs, table_rows_data, strict=True)):
        tcs = tr.findall(f"{W}tc")
        assert len(tcs) == 8
        for ci, (tc, wv, (cell_spec, is_bold)) in enumerate(
            zip(tcs, new_widths, row_spec, strict=True)
        ):
            tcw = tc.find(f"{W}tcPr/{W}tcW")
            if tcw is not None:
                tcw.set(f"{W}w", str(wv))
            p = tc.find(f"{W}p")
            assert p is not None
            # Lấy mẫu rPr (cỡ chữ, phông) từ run cũ đầu tiên nếu có
            orig_rpr = p.find(f"{W}r/{W}rPr")
            nodes = build_rich_nodes(cell_spec, bold_default=is_bold)
            if orig_rpr is not None:
                for n in nodes:
                    if n.tag == f"{W}r":
                        rpr = copy.deepcopy(orig_rpr)
                        # Điều chỉnh bold đúng theo is_bold
                        b_el = rpr.find(f"{W}b")
                        if is_bold and b_el is None:
                            rpr.insert(0, etree.Element(f"{W}b"))
                        elif not is_bold and b_el is not None:
                            rpr.remove(b_el)
                        old_rpr = n.find(f"{W}rPr")
                        if old_rpr is not None:
                            n.remove(old_rpr)
                        n.insert(0, rpr)
            replace_para_content(p, nodes)

    # 6. Cập nhật Ghi chú dưới bảng [784] (giữ in nghiêng)
    replace_para_content(
        p_note,
        build_rich_nodes(
            [
                (
                    "t",
                    "Ghi chú: Tỉ lệ cố định 3:2:1 tương ứng (0,500; 0,333; 0,167). MRR@10, R@100 và R@10 MR đo tại tâm bình nguyên 0,5% (",
                ),
                ("m", "k=60"),
                (
                    "t",
                    "); tỉ lệ vị trí top 10 chưa chấm ở cột R@10 MR lần lượt là 10,5% ở C1, 7,1% ở C1-AITeamVN, 32,4% ở C1-mmBERT và 14,5% ở P1, không suy là không liên quan.",
                ),
            ],
            italic_default=True,
        ),
    )

    # 7. Thay ảnh Hình 4.7 (cả image27.png cho DrawingML và image270.png cho VML Fallback) + cập nhật đúng tỷ lệ cx, cy
    w_px, h_px = png_size(NEW_FIG)
    cx = 5425440  # giữ nguyên chiều rộng 427,20 pt (~15,07 cm) của TLCN_report.docx
    cy = round(cx * h_px / w_px)
    w_pt = cx / 12700.0
    h_pt = cy / 12700.0
    print(f"Hình 4.7 mới: {w_px}x{h_px} px -> EMU {cx}x{cy} ({w_pt:.2f}pt x {h_pt:.2f}pt)")

    shutil.copy2(NEW_FIG, WORK_DIR / "word/media/image27.png")
    shutil.copy2(NEW_FIG, WORK_DIR / "word/media/image270.png")

    for ext in p_fig.findall(f".//{WP}extent"):
        ext.set("cx", str(cx))
        ext.set("cy", str(cy))
    for ext in p_fig.findall(f".//{A}ext"):
        ext.set("cx", str(cx))
        ext.set("cy", str(cy))
    for docpr in p_fig.findall(f".//{WP}docPr"):
        docpr.set("descr", NEW_CAP_FIG_PLAIN)
    for shape in p_fig.findall(f".//{V}shape"):
        st = shape.get("style", "")
        st = re.sub(r"width:[0-9.]+pt", f"width:{w_pt:.2f}pt", st)
        st = re.sub(r"height:[0-9.]+pt", f"height:{h_pt:.2f}pt", st)
        shape.set("style", st)
        shape.set("alt", NEW_CAP_FIG_PLAIN)

    # 8. Cập nhật Caption Hình 4.7 [786]
    replace_caption_tail(
        p_cap_fig,
        build_rich_nodes(
            [
                ("t", ". Bản đồ nhiệt đơn hình ba kênh trên tập phát triển (180.901 tổ hợp, "),
                ("m", "k=60"),
                (
                    "t",
                    ") và đối chiếu R@10, MRR@10 trên tập kiểm tra giữa cấu hình cố định 3:2:1 với tâm vùng bình nguyên",
                ),
            ]
        ),
    )

    # 9. Cập nhật 2 đoạn phân tích [787], [788] và chèn thêm đoạn phân tích thứ 3 ngay sau [788]
    replace_para_content(
        p_ana1,
        build_rich_nodes(
            [
                (
                    "t",
                    "Bản đồ nhiệt đơn hình và số liệu đối chiếu bộc lộ ba quy luật rõ rệt. Thứ nhất, tỉ lệ ",
                ),
                ("m", "w_d/w_b"),
                (
                    "t",
                    " tại tâm bình nguyên tăng đơn điệu theo năng lực ngữ nghĩa: C1-mmBERT dừng ở ",
                ),
                ("m", r"w_d/w_b \approx 2{,}2"),
                (
                    "t",
                    " (sát tỉ lệ 3:2:1 nên hiệu trên tập kiểm tra chỉ +0,001, khoảng tin cậy chứa 0), C1-AITeamVN dịch sang ",
                ),
                ("m", r"w_d/w_b \approx 3{,}6"),
                ("t", " (+0,012 R@10, +0,011 MRR@10), còn P1 đẩy vùng bình nguyên sát cạnh "),
                ("m", r"w_{\mathrm{dense}}"),
                ("t", " với "),
                ("m", r"w_d/w_b \approx 6{,}0"),
                (
                    "t",
                    ", tăng có ý nghĩa thống kê cả R@10 thêm +0,016 [+0,002; +0,030] lên 0,566 lẫn MRR@10 thêm +0,033 [+0,024; +0,043] từ 0,331 lên 0,364 và R@100 lên 0,862. Ở cả bốn hệ, bình nguyên kéo dài dọc trục ",
                ),
                ("m", r"w_{\mathrm{exact}}"),
                ("t", " do chỉ 13,3% câu hỏi có tham chiếu tường minh; miễn "),
                ("m", r"w_{\mathrm{exact}}"),
                ("t", " đủ đẩy Điều trích đích danh lên đầu, thứ hạng phần lớn câu do tỉ lệ "),
                ("m", "w_d/w_b"),
                ("t", " quyết định."),
            ]
        ),
    )

    replace_para_content(
        p_ana2,
        build_rich_nodes(
            [
                ("t", "Thứ hai, tâm bình nguyên ở "),
                ("m", "k=60"),
                ("t", " bền vững hơn cực đại đơn điểm lẫn thả tự do "),
                ("m", "k"),
                (
                    "t",
                    " trên tập phát triển 400 câu: trên tập kiểm tra, nó đạt R@10 và MRR@10 cao hơn hoặc bằng cực đại đơn điểm ở cả bốn hệ (đơn điểm cho R@10 0,392; 0,410; 0,501 và 0,566). Khi quét thêm 60 giá trị ",
                ),
                ("m", r"k \in [1, 1.000]"),
                (
                    "t",
                    ", kiểm chứng chéo 5-fold giảm ở ba trên bốn hệ (C1-AITeamVN 0,402 → 0,398; C1-mmBERT 0,508 → 0,504; P1 0,599 → 0,590), và R@10 tập kiểm tra tụt ở ba trên bốn hệ (C1 0,387 ở ",
                ),
                ("m", "k=400"),
                ("t", "; C1-AITeamVN 0,406 ở "),
                ("m", "k=75"),
                ("t", "; P1 0,560 ở "),
                ("m", "k=450"),
                ("t", "; C1-mmBERT giữ 0,502 ở "),
                ("m", "k=30"),
                ("t", " nhưng R@100 giảm còn 0,762), củng cố việc giữ "),
                ("m", "k=60"),
                ("t", " "),
                ("cit", "cormack"),
                ("t", "."),
            ]
        ),
    )

    # Tạo đoạn thứ 3 sao chép cấu trúc vỏ <w:p> từ p_ana2 (đổi paraId mới để không trùng!)
    p_ana3 = copy.deepcopy(p_ana2)
    W14 = "{http://schemas.microsoft.com/office/word/2010/wordml}"
    if f"{W14}paraId" in p_ana3.attrib:
        p_ana3.set(f"{W14}paraId", "5A9E4543")
    replace_para_content(
        p_ana3,
        build_rich_nodes(
            [
                (
                    "t",
                    "Thứ ba, khi mỗi hệ đặt đúng tâm bình nguyên ba kênh của mình, thứ tự xếp hạng giữ nguyên tuyệt đối và P1 nới rộng khoảng cách vượt C1-mmBERT +0,065 [+0,043; +0,086] ở R@10, +0,049 [+0,032; +0,065] ở MRR@10 và +0,095 [+0,074; +0,114] ở R@100, vượt C1-AITeamVN +0,155 và C1 +0,175 ở R@10, đạt R@10 mở rộng 0,607 ngay trước khi xếp hạng lại.",
                ),
            ]
        ),
    )
    body.insert(body.index(p_ana2) + 1, p_ana3)

    # Ghi lại word/document.xml bảo toàn XML declaration chuẩn
    tree.write(str(doc_path), xml_declaration=True, encoding="UTF-8", standalone=True)

    # Đóng gói ZIP lại đúng thứ tự file của bản gốc (giữ nguyên nén DEFLATED cho XML, giữ nguyên mọi entry khác)
    if OUT_DOCX.exists():
        OUT_DOCX.unlink()
    with (
        zipfile.ZipFile(BACKUP_DOCX, "r") as zin,
        zipfile.ZipFile(OUT_DOCX, "w", compression=zipfile.ZIP_DEFLATED) as zout,
    ):
        for info in zin.infolist():
            fpath = WORK_DIR / info.filename
            zout.write(fpath, arcname=info.filename, compress_type=info.compress_type)

    with zipfile.ZipFile(OUT_DOCX, "r") as zchk:
        assert zchk.testzip() is None
        print(
            f"Đóng gói thành công: {OUT_DOCX} ({OUT_DOCX.stat().st_size} bytes, {len(zchk.namelist())} entries, testzip=None)"
        )


if __name__ == "__main__":
    main()
