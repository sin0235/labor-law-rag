"""Điều tra vì sao Điều gold không vào top 10 sau rerank trên panel thống nhất 143 câu (C1, P1 v3-812, C1-AITeamVN).

Chỉ đọc kết quả replay đã có và corpus C1 v49; không gọi model, không sửa nhãn. Mọi thứ ở cấp Điều, gold gốc của
`label_audit.jsonl`; nhãn gắn lại (TEXTUAL/DATE) chỉ dùng để phân loại cái gì chiếm chỗ. Kết quả là chẩn đoán, không phải
số liệu báo cáo: panel đã được xem kết quả nhiều lần.

Các phép đo:
1. `chiem_cho`: với mỗi cặp (câu, Điều gold) nằm ở hạng 11..20 sau rerank, 10 Điều xếp trên thuộc loại nào.
2. `da_dang_top10`: số Điều và số văn bản khác nhau trong top 10; số unit phải đi qua để đủ 10 Điều.
3. `do_dai`: trung vị số từ của unit gold (text_raw, retrieval_text) và của câu hỏi theo nhóm trúng/kẹt/bị hạ/được nâng.
4. `tuong_duong`: cặp gold trượt mà top 10 đã có Điều của văn bản khác trùng nội dung (shingle 5 từ) hoặc trùng tiêu đề.
5. `hieu_luc_top10`: unit trong top 10 Điều có `legal_interval` chứa `legal_as_of` hay không (đọc trường temporal của unit).
6. Gói đọc tay: các câu có gold trượt sát nút của C1, kèm top 10 và cột trống để người đọc chấm mức liên quan.

Chạy: PYTHONPATH=src python diagnose_rerank_loss.py --out <thư mục chưa tồn tại>
"""

import argparse
import collections
import csv
import json
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "artifacts/runs/expand/eval_luna_2026-11-09/replay_pub"))
import score_replay as sr

BASE = ROOT / "artifacts/runs/expand/eval_luna_2026-11-09"
REBOUND = (
    ROOT / "data/processed/expand/evaluation/label_rebinding_2026-11-11_v1/rebound_labels.jsonl"
)
_PUB = ("replay_pub/output_new/out/results.jsonl", "replay_a29/output_new/out/results.jsonl")
SYSTEMS = {
    "C1": (_PUB, "C1"),
    "P1": (_PUB, "P1"),
    "C1-AITeamVN": (("q2_pub/aiteamvn/output/out/results.jsonl",), "C1-AITeamVN"),
}
TOP, NEAR = 10, 20


def doc(key):
    return key.split("::")[0]


def shingles(text, n=5):
    words = re.findall(r"\w+", text.casefold())
    return {hash(tuple(words[i : i + n])) for i in range(len(words) - n + 1)}


def load(paths, system):
    out = {}
    for path in paths:
        for line in (BASE / path).open(encoding="utf-8"):
            row = json.loads(line)
            if row["system"] != system:
                continue
            if row["query_id"] in out:
                raise ValueError(f"Trùng lượt: {system}/{row['query_id']}")
            if row["run_status"] != "COMPLETED":
                raise ValueError(f"RUN_FAILURE không được bỏ: {system}/{row['query_id']}")
            out[row["query_id"]] = row
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        raise SystemExit(f"{args.out} đã tồn tại; không ghi đè")

    unit_article = {r["unit_id"]: sr._article_key(r) for r in sr.rows(sr.METADATA)}
    units, article_shingles, article_title = {}, collections.defaultdict(set), {}
    for line in sr.UNITS.open(encoding="utf-8"):
        unit = json.loads(line)
        units[unit["unit_id"]] = unit
        key = unit_article.get(unit["unit_id"])
        if key:
            article_shingles[key] |= shingles(unit["text_raw"])
            match = re.match(r"(Điều\s+\S+\.?[^\n]{0,110})", unit["text_raw"])
            if match and key not in article_title:
                article_title[key] = match.group(1)
    audit = {r["query_id"]: r for r in map(json.loads, sr.AUDIT.open(encoding="utf-8"))}
    gold = {q: {g["article_key"] for g in a["gold"]} for q, a in audit.items()}
    added = collections.defaultdict(set)
    for line in REBOUND.open(encoding="utf-8"):
        row = json.loads(line)
        for item in row["added"]:
            if item["in_corpus"] and item["tier"] in ("TEXTUAL", "DATE"):
                added[row["query_id"]].add(item["article_key"])
    records = {r["query_id"]: r for r in map(json.loads, sr.RECORDS.open(encoding="utf-8"))}
    data = {name: load(*spec) for name, spec in SYSTEMS.items()}
    ids = sorted(set.intersection(*(set(d) for d in data.values())))

    def title_key(key):
        return re.sub(r"^điều\s+\S+\s*", "", article_title.get(key, "").casefold())[:60]

    report = {
        "status": "DIAGNOSTIC_NOT_FOR_REPORTING",
        "queries": len(ids),
        "gold": "label_audit gốc",
        "systems": {},
    }
    for name, rows in data.items():
        occupy, pairs_doc = collections.Counter(), collections.Counter()
        lengths = collections.defaultdict(list)
        n_articles, n_docs, unit_slots = [], [], []
        validity = collections.Counter()
        miss = equiv50 = equiv30 = same_title = near = near_equiv = 0
        for q in ids:
            row = rows[q]
            post = sr.ranked(row["retrieval"]["post_rerank"])
            pre = sr.ranked(row["retrieval"]["pre_rerank"])
            top = post[:TOP]
            real = [k for k in top if k]
            n_articles.append(len(real))
            n_docs.append(len({doc(k) for k in real}))
            seen, count = set(), 0
            for key in row["retrieval"]["post_rerank"]:
                count += 1
                seen.add(key if key is not None else ("none", count))
                if len(seen) >= TOP:
                    break
            unit_slots.append(count)
            day, top_set = row["legal_as_of"], set(real)
            for item in row["reranked_top"]:
                if unit_article.get(item["unit_id"]) not in top_set:
                    continue
                interval = units[item["unit_id"]]["temporal"].get("legal_interval") or {}
                start, end = interval.get("valid_from"), interval.get("valid_to")
                if interval.get("start_bound_state") != "KNOWN" or not start:
                    validity["START_UNKNOWN"] += 1
                elif start > day:
                    validity["CHUA_CO_HIEU_LUC_TAI_NGAY_HOI"] += 1
                elif interval.get("end_bound_state") != "KNOWN":
                    validity["DA_BAT_DAU_END_UNKNOWN"] += 1
                elif end and end < day:
                    validity["DA_HET_HIEU_LUC_TAI_NGAY_HOI"] += 1
                else:
                    validity["TRONG_KHOANG_DA_BIET"] += 1
            gold_docs = {doc(x) for x in gold[q] | added[q]}
            for g in gold[q]:
                final = post.index(g) + 1 if g in post else None
                rrf = pre.index(g) + 1 if g in pre else None
                if final and final <= TOP:
                    group = "nang" if rrf is None or rrf > TOP else "trung"
                elif not final:
                    group = "khong_vao_pool"
                else:
                    group = "bi_ha" if rrf and rrf <= TOP else "ket"
                best = [u for u in row["reranked_top"] if unit_article.get(u["unit_id"]) == g]
                if best:
                    unit = units[best[0]["unit_id"]]
                    lengths[group].append(
                        (
                            len(unit["text_raw"].split()),
                            len(unit["retrieval_text"].split()),
                            len(records[q]["question"].split()),
                        )
                    )
                if final and final <= TOP:
                    continue
                miss += 1
                overlap = max(
                    (
                        len(article_shingles[g] & article_shingles[k])
                        / max(1, min(len(article_shingles[g]), len(article_shingles[k])))
                        for k in real
                        if doc(k) != doc(g)
                    ),
                    default=0,
                )
                titled = any(
                    title_key(k) and title_key(k) == title_key(g) and doc(k) != doc(g) for k in real
                )
                equiv50 += overlap >= 0.5
                equiv30 += overlap >= 0.3
                same_title += titled
                if not final or final > NEAR:
                    continue
                near += 1
                near_equiv += overlap >= 0.5 or titled
                for k in top:
                    if k is None:
                        occupy["UNIT_KHONG_CO_DIEU"] += 1
                    elif k in gold[q]:
                        occupy["GOLD_GOC_KHAC"] += 1
                    elif k in added[q]:
                        occupy["GOLD_GAN_LAI"] += 1
                    elif doc(k) == doc(g):
                        occupy["CUNG_VAN_BAN_VOI_GOLD_NAY"] += 1
                    elif doc(k) in gold_docs:
                        occupy["VAN_BAN_CUA_GOLD_KHAC"] += 1
                    else:
                        occupy["VAN_BAN_KHONG_CO_GOLD"] += 1
                        pairs_doc[f"{doc(g)} <- {doc(k)}"] += 1
        report["systems"][name] = {
            "chiem_cho": {
                "cap_gold_hang_11_20": near,
                "loai_vi_tri_top10": dict(occupy.most_common()),
                "van_ban_khong_co_gold_theo_cap": dict(pairs_doc.most_common(15)),
            },
            "da_dang_top10": {
                "so_Dieu_trung_binh": round(statistics.mean(n_articles), 2),
                "so_van_ban_trung_binh": round(statistics.mean(n_docs), 2),
                "so_unit_de_du_10_Dieu_trung_vi": statistics.median(unit_slots),
            },
            "do_dai_trung_vi_tu": {
                group: {
                    "n": len(values),
                    "text_raw": statistics.median(v[0] for v in values),
                    "retrieval_text": statistics.median(v[1] for v in values),
                    "cau_hoi": statistics.median(v[2] for v in values),
                }
                for group, values in lengths.items()
            },
            "tuong_duong": {
                "cap_gold_truot": miss,
                "top10_co_Dieu_van_ban_khac_trung_noi_dung_ge_0.5": equiv50,
                "ge_0.3": equiv30,
                "trung_tieu_de_Dieu": same_title,
                "truot_sat_nut_co_tuong_duong": near_equiv,
            },
            "hieu_luc_top10_theo_unit": dict(validity.most_common()),
        }

    # Gói đọc tay: câu có gold trượt hạng 11..20 của C1. Lựa chọn tự động theo output C1; người đọc chấm, script không chấm.
    rows = data["C1"]
    packet_md, packet_csv = [], []
    for q in ids:
        post = sr.ranked(rows[q]["retrieval"]["post_rerank"])
        slipped = sorted(g for g in gold[q] if g in post and TOP < post.index(g) + 1 <= NEAR)
        if not slipped:
            continue
        case = len({r[0] for r in packet_csv}) + 1
        packet_md.append(f"\n## Ca {case}: {q} (legal_as_of {rows[q]['legal_as_of']})\n")
        packet_md.append(f"**Câu hỏi.** {records[q]['question'].strip()}\n")
        packet_md.append(f"**Trả lời chính thức.** {records[q]['reference_answer'].strip()}\n")
        packet_md.append(f"**Nguồn.** {records[q].get('source_url', '')}\n")
        for g in sorted(gold[q]):
            rank = post.index(g) + 1 if g in post else "ngoài pool"
            packet_md.append(f"- Gold gốc `{g}` (hạng {rank}): {article_title.get(g, '')}")
        for g in sorted(added[q] - gold[q]):
            rank = post.index(g) + 1 if g in post else "ngoài pool"
            packet_md.append(f"- Gold gắn lại `{g}` (hạng {rank}): {article_title.get(g, '')}")
        packet_md.append("\n| Hạng | Nhãn | Điều | Tiêu đề |\n|---|---|---|---|")
        for rank, key in enumerate(post[:NEAR], 1):
            if key is None:
                continue
            tag = "GOLD" if key in gold[q] else "GAN_LAI" if key in added[q] else ""
            packet_md.append(
                f"| {rank} | {tag} | `{key}` | {article_title.get(key, '').replace('|', '/')} |"
            )
            if rank <= TOP or key in gold[q]:
                packet_csv.append([case, q, rank, key, tag, article_title.get(key, ""), "", ""])

    args.out.mkdir(parents=True)
    (args.out / "rerank_loss_diagnosis.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    header = (
        "# Gói đọc tay: Điều gold của C1 trượt ở hạng 11 đến 20 sau rerank\n\n"
        "Lựa chọn ca hoàn toàn tự động từ output C1 trên panel 143 câu; chưa ai chấm. Người đọc (Trần Phúc Toàn) điền cột "
        "`lien_quan` trong `reading_packet_labels.csv` cho từng Điều: `TRA_LOI_TRUC_TIEP`, `LIEN_QUAN_PHU`, "
        "`KHONG_LIEN_QUAN`, kèm ghi chú nếu Điều tương đương Điều gold. Bảng dưới liệt kê tới hạng 20 để thấy vị trí gold.\n"
    )
    (args.out / "reading_packet.md").write_text(
        header + "\n".join(packet_md) + "\n", encoding="utf-8"
    )
    with (args.out / "reading_packet_labels.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "ca",
                "query_id",
                "hang",
                "article_key",
                "nhan_hien_co",
                "tieu_de",
                "lien_quan",
                "ghi_chu",
            ]
        )
        writer.writerows(packet_csv)
    print(json.dumps(report["systems"], ensure_ascii=False, indent=1))
    print("ca đọc tay:", len({r[0] for r in packet_csv}), "dòng:", len(packet_csv))


if __name__ == "__main__":
    main()
