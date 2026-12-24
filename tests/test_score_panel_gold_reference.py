"""Corpus mới thiếu Điều gold phải bị tính mất recall, không được tự thu nhỏ gold."""

import hashlib
import json
from argparse import Namespace
from typing import Any, cast

import pytest

from scripts import score_panel as scorer


def test_incomplete_gold_reference_binding_is_rejected():
    with pytest.raises(scorer.PanelScoringError, match="cả metadata và units"):
        scorer.gold_validity(
            cast(Any, {"gold_reference_units": None}), "2026-09-04", lambda _: set()
        )


def test_missing_runtime_article_remains_in_frozen_gold(tmp_path, monkeypatch):
    def write(name, data, jsonl=True):
        path = tmp_path / name
        path.write_text("".join(json.dumps(r) + "\n" for r in data) if jsonl else json.dumps(data))
        return {"path": name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}

    inputs = {
        "metadata": write("meta.jsonl", [{"unit_id": "u1", "key": "G1"}]),
        "units": write("units.jsonl", []),
        "gold_reference_metadata": write("gold_meta.jsonl", [{"key": "G1"}, {"key": "G2"}]),
        "gold_reference_units": write("gold_units.jsonl", []),
        "label_audit": write("audit.jsonl", [{"query_id": "q1", "gold": [{"article_key": "G1"}]}]),
        "gold_overlay": write(
            "overlay.jsonl",
            [
                {
                    "query_id": "q1",
                    "added": [
                        {
                            "article_key": "G2",
                            "tier": "TEXTUAL",
                            "in_corpus": True,
                            "rule": "ANTECEDENT",
                        }
                    ],
                }
            ],
        ),
    }
    row = {
        "system": "C1",
        "query_id": "q1",
        "run_status": "COMPLETED",
        "legal_as_of": "2024-01-01",
        "result": {
            "models": {
                "dense": {"name": "bge", "revision": "r1"},
                "reranker": {"name": "rr", "revision": "r2"},
            },
            "index_input_hashes": {"logical_retrieval_units_sha256": inputs["units"]["sha256"]},
            "graph_binding": {
                "manifest_sha256": "g1",
                "logical_units_sha256": inputs["units"]["sha256"],
            },
        },
        "retrieval": {"pre_rerank": ["G1"], "post_rerank": ["G1"]},
    }
    inputs["b0_frozen"] = write("b0.jsonl", [{**row, "system": "B0"}])
    write("c1.jsonl", [row])
    config = {
        "panel": "UNIFIED",
        "snapshot_cutoff": "2026-09-04",
        "inputs": inputs,
        "queries": [
            {
                "query_id": "q1",
                "legal_as_of": "2024-01-01",
                "split_family_id": "f1",
                "event_after_publication": False,
                "in_panel_a_current_verified": True,
            }
        ],
        "b0_frozen_system": "B0",
        "required_systems": ["B0", "C1@pub"],
        "baseline_system": "C1@pub",
        "bootstrap": {"n": 10, "seed": 7},
        "gold_overlay_tiers": ["TEXTUAL"],
    }
    write("config.json", config, jsonl=False)
    monkeypatch.setattr(
        scorer, "verified_articles", lambda meta, *_: lambda _: {r["key"] for r in meta}
    )
    monkeypatch.setattr(scorer, "versions_by_article", lambda _: {})
    monkeypatch.setattr(scorer, "_article_key", lambda r: r["key"])
    args = Namespace(
        data_root=tmp_path,
        config=tmp_path / "config.json",
        results=[tmp_path / "c1.jsonl"],
        require=[],
        allow_incomplete=False,
        overlay_exclude=None,
        system_ci=False,
        legacy_gold_article_ci=False,
        train_seen=None,
        extra_pair=[],
        out=tmp_path / "report.json",
    )
    scorer.score(args)
    result = json.loads(args.out.read_text())
    assert result["checks"]["gold_overlay"]["gold_pairs_after"] == 2
    assert result["panels"][0]["systems"]["C1@pub/pre_rerank"]["recall10"] == 0.5
    assert result["checks"]["gold_reference"]["missing_from_runtime"] == [
        {"query_id": "q1", "article_keys": ["G2"]}
    ]
