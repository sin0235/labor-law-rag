"""InfoNCE trung bình trên positive, mask negative theo từng câu (proposal mục 2.4.4).

Một luật loss cho mọi backbone và cả hai công thức dữ liệu. Module chỉ làm toán trên ma trận điểm nên
không phụ thuộc encoder: trainer encode query và các unit trong batch, gộp window về unit bằng
`aggregate_windows`, dựng `neg_type` bằng `build_neg_type`, rồi gọi `masked_infonce`.

Quy ước `neg_type[i, j]` (câu i, unit j trong pool của batch):
    0 = không được làm negative (positive của chính câu i, hoặc bị mask in-batch)
    1/2/3 = hard negative của chính câu i (N_LEX / N_STRUCT / N_TEMP)
    4 = unit của câu khác, không bị mask, làm in-batch negative
    5 = hard negative của chính câu i do dense retriever zero-shot chọn (N_DENSE)
Câu không có hard negative vẫn dùng in-batch negative; câu không còn negative nào bị đánh dấu `valid=False`
và không đóng góp vào loss.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import torch
import torch.nn.functional as F

NEG_NONE, NEG_LEX, NEG_STRUCT, NEG_TEMP, NEG_INBATCH, NEG_DENSE = 0, 1, 2, 3, 4, 5
NEG_CODES = {"N_LEX": NEG_LEX, "N_STRUCT": NEG_STRUCT, "N_TEMP": NEG_TEMP, "N_DENSE": NEG_DENSE}
NEG_NAMES = {
    NEG_LEX: "N_LEX",
    NEG_STRUCT: "N_STRUCT",
    NEG_TEMP: "N_TEMP",
    NEG_INBATCH: "IN_BATCH",
    NEG_DENSE: "N_DENSE",
}
# Mã của hard negative riêng từng câu (khác in-batch); dùng để đếm câu không có hard negative.
HARD_CODES = (NEG_LEX, NEG_STRUCT, NEG_TEMP, NEG_DENSE)
# Giá trị đệm hữu hạn thay -inf để logsumexp và đạo hàm không ra NaN khi một câu không có negative.
_MASKED = -1e30


def cosine_scores(query_emb: torch.Tensor, unit_emb: torch.Tensor) -> torch.Tensor:
    """Cosine giữa query [B, H] và unit [D, H], chuẩn hóa L2 ở đây để điểm luôn nằm trong [-1, 1]."""
    return F.normalize(query_emb.float(), dim=-1) @ F.normalize(unit_emb.float(), dim=-1).T


def aggregate_windows(
    window_scores: torch.Tensor, window_unit: torch.Tensor, num_units: int
) -> torch.Tensor:
    """Điểm unit = max qua các window của nó, khớp cách gộp lúc suy luận (`[B, W]` thành `[B, U]`).

    Gradient chỉ chảy qua window có điểm cao nhất. Mỗi unit phải có ít nhất một window.
    """
    index = window_unit.unsqueeze(0).expand_as(window_scores)
    out = window_scores.new_full((window_scores.shape[0], num_units), float("-inf"))
    out = out.scatter_reduce(1, index, window_scores, reduce="amax", include_self=True)
    if torch.isinf(out).any():
        raise ValueError("Có unit không có window nào")
    return out


def window_stats(window_unit: torch.Tensor, num_units: int) -> dict[str, float]:
    """Số window mỗi unit và tỷ lệ unit bị chia window (đặc tính của model, báo theo proposal 2.4.5)."""
    counts = torch.bincount(window_unit, minlength=num_units).float()
    return {
        "windows_per_unit": float(counts.mean()),
        "split_unit_frac": float((counts > 1).float().mean()),
    }


def build_neg_type(
    unit_ids: list[str],
    positives: list[list[str]],
    hard: list[list[dict]],
    masked: Callable[[list[str], str], bool],
    extra_masks: list[set[str]] | None = None,
) -> tuple[torch.Tensor, dict[str, float]]:
    """Dựng `neg_type` cho một batch.

    `unit_ids` là pool unit không trùng của batch; `positives[i]` và `hard[i]` (dạng
    `{"unit_id", "type"}` như `train/pairs.jsonl`) là của câu i; `masked(positives_i, unit_id)` là
    `train_mining.in_batch_masked(view, positives_i, unit_id)`. `extra_masks[i]` (nếu có) là các unit
    không được làm in-batch negative của câu i (`mask_units` của dòng train: nghi false negative).
    Trả thêm tỷ lệ in-batch bị mask.
    """
    column = {uid: j for j, uid in enumerate(unit_ids)}
    if len(column) != len(unit_ids):
        raise ValueError("unit_ids có phần tử trùng")
    neg_type = torch.zeros(len(positives), len(unit_ids), dtype=torch.long)
    if extra_masks is not None and len(extra_masks) != len(positives):
        raise ValueError("extra_masks phải có một tập cho mỗi câu")
    masked_count = allowed_count = 0
    for i, (pos, negatives) in enumerate(zip(positives, hard, strict=True)):
        pos_set = set(pos)
        extra = extra_masks[i] if extra_masks is not None else set()
        hard_codes = {}
        for item in negatives:
            if item["type"] not in NEG_CODES:
                raise ValueError(f"Loại negative không hợp lệ: {item['type']}")
            if item["unit_id"] in pos_set:
                raise ValueError("Hard negative trùng positive của cùng câu")
            if item["unit_id"] in extra:
                raise ValueError("Hard negative nằm trong mask_units của cùng câu")
            hard_codes[item["unit_id"]] = NEG_CODES[item["type"]]
        for uid, code in hard_codes.items():
            neg_type[i, column[uid]] = code
        for uid, j in column.items():
            if uid in pos_set or uid in hard_codes:
                continue
            if uid in extra or masked(pos, uid):
                masked_count += 1
            else:
                neg_type[i, j] = NEG_INBATCH
                allowed_count += 1
    total = masked_count + allowed_count
    return neg_type, {"inbatch_masked_frac": masked_count / total if total else 0.0}


@dataclass
class InfoNCEResult:
    loss: torch.Tensor  # vô hướng, có gradient
    per_query: torch.Tensor  # [B], 0 cho câu không hợp lệ
    valid: torch.Tensor  # [B] bool: câu có ít nhất một negative
    stats: dict[str, float]


def masked_infonce(
    scores: torch.Tensor,
    positive_mask: torch.Tensor,
    neg_type: torch.Tensor,
    temperature: float,
    sample_weight: torch.Tensor | None = None,
    positive_pooling: str = "mean",
    positive_group: torch.Tensor | None = None,
) -> InfoNCEResult:
    """Positive-averaged InfoNCE: với mỗi positive p của câu i, loss = -log(e^{s_p/t} / (e^{s_p/t} + sum_n e^{s_n/t})).

    n chạy trên negative của riêng câu i (`neg_type > 0`); các positive khác của câu i không vào mẫu số.
    Loss câu i là trung bình trên positive, loss batch là trung bình có trọng số trên câu hợp lệ.
    Dùng softplus(logsumexp(neg) - s_p), bằng đúng công thức trên nhưng ổn định số.

    `positive_pooling="lse"` (multiple-instance): các positive của câu i gộp thành một "bag" có điểm
    logsumexp(s_p/t); loss = softplus(logsumexp(neg) - logsumexp(pos)). Chỉ cần một positive trong bag điểm cao,
    nên nhãn cấp Điều (mọi unit của Điều) không ép các unit khác phải khớp câu hỏi.
    """
    if positive_pooling not in ("mean", "lse", "article"):
        raise ValueError("positive_pooling phải là mean, lse hoặc article")
    if positive_pooling == "article" and (
        positive_group is None or positive_group.shape != positive_mask.shape
    ):
        raise ValueError("positive_pooling=article cần positive_group cùng shape với positive_mask")
    if temperature <= 0:
        raise ValueError("temperature phải dương")
    if scores.shape != positive_mask.shape or scores.shape != neg_type.shape:
        raise ValueError("scores, positive_mask, neg_type phải cùng shape")
    if not positive_mask.any(dim=1).all():
        raise ValueError("Mỗi câu phải có ít nhất một positive")
    negative = neg_type > 0
    if (negative & positive_mask).any():
        raise ValueError("Một unit không thể vừa là positive vừa là negative của cùng câu")

    logits = scores.float() / temperature
    neg_logits = logits.masked_fill(~negative, _MASKED)
    valid = negative.any(dim=1)
    lse = torch.logsumexp(neg_logits, dim=1)
    if positive_pooling == "lse":
        bag = torch.logsumexp(logits.masked_fill(~positive_mask, _MASKED), dim=1)
        per_query = F.softplus(lse - bag)
    elif positive_pooling == "article":
        # mỗi Điều gold là một bag riêng (logsumexp trên unit của Điều đó), loss trung bình trên các Điều: mọi Điều
        # được dẫn đều phải xếp trên negative (22/11/2026; bag chung cho cả câu chỉ cần một Điều điểm cao)
        assert positive_group is not None
        group = positive_group.to(logits.device)
        total = torch.zeros_like(lse)
        count = torch.zeros_like(lse)
        for g in range(int(group.max().item()) + 1):
            member = positive_mask & (group == g)
            has = member.any(dim=1)
            bag = torch.logsumexp(logits.masked_fill(~member, _MASKED), dim=1)
            total = total + torch.where(has, F.softplus(lse - bag), torch.zeros_like(lse))
            count = count + has.float()
        per_query = total / count.clamp_min(1.0)
    else:
        per_positive = F.softplus(lse.unsqueeze(1) - logits)
        n_pos = positive_mask.sum(dim=1)
        per_query = (per_positive * positive_mask).sum(dim=1) / n_pos
    per_query = torch.where(valid, per_query, torch.zeros_like(per_query))

    weight = valid.float()
    if sample_weight is not None:
        weight = weight * sample_weight.float()
    loss = (per_query * weight).sum() / weight.sum().clamp_min(1e-12)
    return InfoNCEResult(
        loss,
        per_query.detach(),
        valid,
        _stats(
            scores.detach(), positive_mask, neg_type, logits.detach(), valid, per_query.detach()
        ),
    )


def _stats(scores, positive_mask, neg_type, logits, valid, per_query) -> dict[str, float]:
    negative = neg_type > 0
    stats = {
        "n_queries": float(scores.shape[0]),
        "n_valid": float(valid.sum()),
        "frac_zero_hard": float(
            (torch.isin(neg_type, torch.tensor(HARD_CODES, device=neg_type.device)).sum(dim=1) == 0)
            .float()
            .mean()
        ),
        "pos_cos": float(scores[positive_mask].mean()),
    }
    if not valid.any():
        return stats
    softmax = torch.softmax(logits.masked_fill(~negative, _MASKED), dim=1)
    for code, name in NEG_NAMES.items():
        of_type = neg_type == code
        stats[f"neg_count/{name}"] = float(of_type.sum(dim=1).float().mean())
        stats[f"neg_mass/{name}"] = float((softmax * of_type).sum(dim=1)[valid].mean())
        if of_type.any():
            stats[f"neg_cos/{name}"] = float(scores[of_type].mean())
    hardest = scores.masked_fill(~negative, float("-inf")).max(dim=1).values
    pos_mean = (scores * positive_mask).sum(dim=1) / positive_mask.sum(dim=1)
    stats["margin"] = float((pos_mean - hardest)[valid].mean())
    wins = (scores > hardest.unsqueeze(1)) & positive_mask
    stats["top1_acc"] = float((wins.sum(dim=1).float() / positive_mask.sum(dim=1))[valid].mean())
    # Với bag (positive_pooling=lse) chỉ cần MỘT positive thắng; top1_acc đếm mọi positive nên bị chặn ở ~1/k.
    best = scores.masked_fill(~positive_mask, float("-inf")).max(dim=1).values
    stats["bag_top1_acc"] = float((best > hardest)[valid].float().mean())
    stats["bag_size"] = float(positive_mask.sum(dim=1).float()[valid].mean())
    return stats


def group_mean(values: torch.Tensor, valid: torch.Tensor, groups: list[str]) -> dict[str, float]:
    """Trung bình loss từng câu theo nhóm (ví dụ `origin`) để báo OFFICIAL_QA và SYNTHETIC riêng."""
    out = {}
    for group in sorted(set(groups)):
        picked = torch.tensor([g == group for g in groups], device=valid.device) & valid
        if picked.any():
            out[group] = float(values[picked].mean())
    return out
