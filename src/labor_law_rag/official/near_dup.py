"""Nhóm unit gần trùng văn bản (Jaccard trên tập 3-gram từ >= ngưỡng) cho toàn corpus, dùng lọc false negative khi train.

Văn bản pháp luật lặp nội dung giữa các văn bản (nghị định hướng dẫn chép lại luật, bản hợp nhất, văn bản sửa đổi), nên một
Điều gần như giống gold không được làm negative. Thuật toán: băm 3-gram từ thành số nguyên, lọc tiền tố theo tần suất (giữ các
3-gram hiếm nhất, đủ để mọi cặp đạt ngưỡng chung ít nhất một phần tử), sinh cặp ứng viên, rồi tính Jaccard đúng trên mảng đã
sắp xếp. Kết quả là các nhóm liên thông (hợp hai unit nếu cặp đạt ngưỡng).
"""

from __future__ import annotations

import math
import re
import unicodedata

import numpy as np

WORD = re.compile(r"\w+")


def shingle_ids(text: str) -> np.ndarray:
    words = WORD.findall(unicodedata.normalize("NFKC", text).casefold())
    grams = {hash(" ".join(words[i : i + 3])) for i in range(max(0, len(words) - 2))}
    return np.array(sorted(grams), dtype=np.int64)


def near_duplicate_pairs(
    texts: list[str], threshold: float = 0.8, min_grams: int = 5
) -> list[tuple[int, int]]:
    sets = [shingle_ids(t) for t in texts]
    alln = np.concatenate([s for s in sets if len(s)]) if sets else np.array([], dtype=np.int64)
    uniq, counts = np.unique(alln, return_counts=True)
    owners, grams = [], []
    for i, s in enumerate(sets):
        n = len(s)
        if n < min_grams:
            continue
        idx = np.searchsorted(uniq, s)
        order = np.argsort(counts[idx], kind="stable")  # hiếm trước
        prefix = n - math.ceil(threshold * n) + 1
        chosen = s[order[:prefix]]
        owners.append(np.full(len(chosen), i, dtype=np.int64))
        grams.append(chosen)
    if not owners:
        return []
    owners = np.concatenate(owners)
    grams = np.concatenate(grams)
    sort = np.argsort(grams, kind="stable")
    grams, owners = grams[sort], owners[sort]
    bounds = np.flatnonzero(np.diff(grams)) + 1
    starts = np.concatenate([[0], bounds])
    ends = np.concatenate([bounds, [len(grams)]])
    candidates = set()
    for a, b in zip(starts.tolist(), ends.tolist(), strict=True):
        if b - a < 2:
            continue
        members = owners[a:b].tolist()
        if len(members) > 2000:  # 3-gram "hiếm" vẫn phổ biến bất thường: bỏ để tránh bùng nổ cặp
            continue
        for x in range(len(members)):
            for y in range(x + 1, len(members)):
                u, v = members[x], members[y]
                if u != v:
                    candidates.add((min(u, v), max(u, v)))
    pairs = []
    for u, v in candidates:
        su, sv = sets[u], sets[v]
        small, large = sorted((len(su), len(sv)))
        if small < threshold * large:
            continue
        inter = len(np.intersect1d(su, sv, assume_unique=True))
        if inter / (len(su) + len(sv) - inter) >= threshold:
            pairs.append((u, v))
    return pairs


def groups(n: int, pairs: list[tuple[int, int]]) -> list[list[int]]:
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for u, v in pairs:
        parent[find(u)] = find(v)
    out: dict[int, list[int]] = {}
    for i in range(n):
        out.setdefault(find(i), []).append(i)
    return [g for g in out.values() if len(g) > 1]
