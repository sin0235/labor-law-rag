"""Retrieval metrics over explicitly ranked candidates and independently labelled gold.

This module accepts already retrieved candidates. It never loads an index, invents
article mappings, or turns fixture labels into corpus gold.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence


def _unavailable(reason: str) -> dict:
    return {"status": "NOT_COMPUTED", "value": None, "reason": reason}


def _measured(value: float, numerator: int | None = None, denominator: int | None = None) -> dict:
    result = {"status": "COMPUTED", "value": value, "reason": None}
    if numerator is not None:
        result.update(numerator=numerator, denominator=denominator)
    return result


def _typed_key(row: dict) -> tuple[str, str]:
    kind, entity_id = row.get("entity_type"), row.get("entity_id")
    if not isinstance(kind, str) or not kind or not isinstance(entity_id, str) or not entity_id:
        raise ValueError("entity_type and entity_id must be nonempty strings")
    return kind, entity_id


def _gold_keys(value: object, field: str) -> set[tuple[str, str]] | None:
    if value is None:
        return None
    if not isinstance(value, list):
        raise TypeError(f"{field} must be a list when supplied")
    keys = {_typed_key(row) for row in value if isinstance(row, dict)}
    if len(keys) != len(value):
        raise ValueError(f"{field} contains malformed or duplicate entities")
    return keys


def _gold_articles(value: object, field: str) -> set[str] | None:
    if value is None:
        return None
    if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
        raise ValueError(f"{field} must be a list of article-version IDs")
    if len(set(value)) != len(value):
        raise ValueError(f"{field} contains duplicate IDs")
    return set(value)


def _ranked_articles(candidates: Sequence[dict]) -> list[str] | None:
    if any(
        not isinstance(row.get("parent_article_version_id"), str)
        or not row["parent_article_version_id"]
        for row in candidates
    ):
        return None
    best: dict[str, float] = {}
    for row in candidates:
        article = row["parent_article_version_id"]
        best[article] = max(best.get(article, -math.inf), float(row["score"]))
    return sorted(best, key=lambda article: (-best[article], article))


def _recall(ranked: Sequence, gold: set, cutoff: int) -> dict:
    if not gold:
        return _unavailable("ZERO_RELEVANT_GOLD")
    found = len(set(ranked[:cutoff]) & gold)
    return _measured(found / len(gold), found, len(gold))


def _mrr(ranked: Sequence[str], gold: set[str], cutoff: int) -> dict:
    if not gold:
        return _unavailable("ZERO_RELEVANT_GOLD")
    first = next((index for index, item in enumerate(ranked[:cutoff], 1) if item in gold), None)
    return _measured(1 / first if first else 0.0, int(first is not None), 1)


def _ndcg(ranked: Sequence[str], grades: dict[str, int], cutoff: int) -> dict:
    def dcg(values: Sequence[int]) -> float:
        return sum((2**grade - 1) / math.log2(rank + 1) for rank, grade in enumerate(values, 1))

    ideal = dcg(sorted(grades.values(), reverse=True)[:cutoff])
    if ideal == 0:
        return _unavailable("NO_POSITIVE_RELEVANCE")
    actual = dcg([grades.get(article, 0) for article in ranked[:cutoff]])
    return _measured(actual / ideal)


def evaluate_ranked_retrieval(
    candidates: Sequence[dict], gold: Mapping, cutoffs: Sequence[int] = (10, 50, 100)
) -> dict:
    """Compute only metrics whose gold and parent-article mapping are supplied.

    Candidates have sequential ranks, finite scores, typed entity IDs, and an
    optional parent_article_version_id supplied by upstream metadata. Gold may
    contain relevant_entities, relevant_articles, article_grades,
    correct_versions, and complete_article_sets. Missing labels yield
    NOT_COMPUTED, never a fabricated zero.
    """
    if not isinstance(candidates, (list, tuple)) or not isinstance(gold, Mapping):
        raise TypeError("candidates must be a sequence and gold must be a mapping")
    if (
        not cutoffs
        or any(type(k) is not int or k < 1 for k in cutoffs)
        or len(set(cutoffs)) != len(cutoffs)
    ):
        raise ValueError("cutoffs must be distinct positive integers")
    native: list[tuple[str, str]] = []
    for rank, row in enumerate(candidates, 1):
        if not isinstance(row, dict) or type(row.get("rank")) is not int or row["rank"] != rank:
            raise ValueError("candidates must have sequential ranks starting at 1")
        score = row.get("score")
        if (
            isinstance(score, bool)
            or not isinstance(score, (int, float))
            or not math.isfinite(score)
        ):
            raise ValueError("candidate scores must be finite numbers")
        native.append(_typed_key(row))
    if len(set(native)) != len(native):
        raise ValueError("duplicate typed candidate entity")
    relevant_native = _gold_keys(gold.get("relevant_entities"), "relevant_entities")
    relevant_articles = _gold_articles(gold.get("relevant_articles"), "relevant_articles")
    correct_versions = _gold_keys(gold.get("correct_versions"), "correct_versions")
    articles = _ranked_articles(candidates)
    result = {
        "candidate_count": len(candidates),
        "article_candidate_count": len(articles) if articles is not None else None,
        "article_collapse_rule": "max_score_then_article_id",
        "metrics": {},
    }
    metrics = result["metrics"]
    for k in cutoffs:
        metrics[f"native_recall@{k}"] = (
            _recall(native, relevant_native, k)
            if relevant_native is not None
            else _unavailable("MISSING_NATIVE_GOLD")
        )
        metrics[f"article_recall@{k}"] = (
            _recall(articles, relevant_articles, k)
            if articles is not None and relevant_articles is not None
            else _unavailable(
                "MISSING_ARTICLE_MAPPING" if articles is None else "MISSING_ARTICLE_GOLD"
            )
        )
    metrics["article_mrr@10"] = (
        _mrr(articles, relevant_articles, 10)
        if articles is not None and relevant_articles is not None
        else _unavailable("MISSING_ARTICLE_MAPPING" if articles is None else "MISSING_ARTICLE_GOLD")
    )
    mode = gold.get("ndcg_relevance_mode")
    if mode not in (None, "binary", "graded"):
        raise ValueError("ndcg_relevance_mode must be binary or graded")
    raw_grades = gold.get("article_grades")
    if raw_grades is not None:
        if (
            not isinstance(raw_grades, dict)
            or not raw_grades
            or any(
                not isinstance(article, str) or not article or type(grade) is not int or grade < 0
                for article, grade in raw_grades.items()
            )
        ):
            raise ValueError(
                "article_grades must map article-version IDs to nonnegative integer grades"
            )
        if mode == "binary" and any(grade not in (0, 1) for grade in raw_grades.values()):
            raise ValueError("binary nDCG accepts only grades 0 and 1")
        grades = raw_grades if mode is not None else None
    elif relevant_articles is not None and mode == "binary":
        grades = {article: 1 for article in relevant_articles}
    else:
        grades = None
    metrics["article_ndcg@10"] = (
        _ndcg(articles, grades, 10)
        if articles is not None and grades is not None
        else _unavailable(
            "MISSING_ARTICLE_MAPPING" if articles is None else "MISSING_NDCG_GRADES_OR_MODE"
        )
    )
    metrics["correct_version@1"] = (
        _measured(
            float(bool(native and native[0] in correct_versions)),
            int(bool(native and native[0] in correct_versions)),
            1,
        )
        if correct_versions
        else _unavailable(
            "MISSING_CORRECT_VERSION_GOLD" if correct_versions is None else "ZERO_RELEVANT_GOLD"
        )
    )
    raw_sets = gold.get("complete_article_sets")
    alternatives: list[set[str]] | None
    if raw_sets is not None:
        if not isinstance(raw_sets, list):
            raise ValueError("complete_article_sets must be a list")
        alternatives = []
        for option in raw_sets:
            parsed = _gold_articles(option, "complete_article_sets option")
            if not parsed:
                raise ValueError("complete_article_sets cannot contain an empty alternative")
            alternatives.append(parsed)
    else:
        alternatives = None
    for k in cutoffs:
        metrics[f"article_complete_evidence_recall@{k}"] = (
            _measured(
                float(any(option.issubset(set(articles[:k])) for option in alternatives)),
                int(any(option.issubset(set(articles[:k])) for option in alternatives)),
                1,
            )
            if articles is not None and alternatives
            else _unavailable(
                "MISSING_ARTICLE_MAPPING" if articles is None else "MISSING_COMPLETE_EVIDENCE_GOLD"
            )
        )
    return result
