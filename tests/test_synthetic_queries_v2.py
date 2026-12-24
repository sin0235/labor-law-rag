"""Bộ sinh synthetic v2: seed theo Điều, prompt có ngữ cảnh Điều, mốc thời gian chỉ khi khoảng hiệu lực đã xác minh,
bộ chấm khác generator, lọc tất định. Không gọi API thật."""

import datetime as dt
import json
from email.message import Message

import pytest

from scripts.synthetic import synthetic_queries_v2 as sq

CUTOFF = "2026-09-04"


def _text(tag, n=30):
    return f"Người lao động thuộc nhóm {tag} " + " ".join(f"nội dung{tag}x{i}" for i in range(n))


def _interval(start="2021-01-01", end=None, start_state="KNOWN", end_state="UNKNOWN"):
    return {
        "legal_interval": {
            "valid_from": start,
            "valid_to": end,
            "start_bound_state": start_state,
            "end_bound_state": end_state,
        }
    }


def _unit(uid, text, article, number="45/2019/QH14", temporal=None):
    header = (
        f"[DOCUMENT] {number} — Bộ luật Lao động\n[STRUCTURE] ARTICLE:{article} > CLAUSE:1\n"
        "[VALID_FROM] 2021-01-01\n[STRUCTURAL_CONTEXT]\n"
        f"Chương II HỢP ĐỒNG\nĐiều {article}. Tiêu đề Điều {article}"
    )
    unit = {
        "unit_id": uid,
        "unit_type": "PROVISION_VERSION",
        "text_raw": text,
        "context_header": header,
        "snapshot_cutoff": CUTOFF,
        "temporal": temporal or _interval(),
    }
    meta = {
        "unit_id": uid,
        "document": {"number": number, "title": f"Văn bản {number}"},
        "structure": {"path": ["CHAPTER:II", f"ARTICLE:{article}", "CLAUSE:1"]},
    }
    return unit, meta


def _corpus():
    pairs = [_unit(f"u-a{i}", _text(f"a{i}"), 5) for i in range(5)]
    pairs += [_unit(f"u-b{i}", _text(f"b{i}"), 7) for i in range(2)]
    # cùng văn bản với một unit của Điều 7 (bị loại) nên cả nhóm phải bị bỏ
    pairs.append(_unit("u-d0", _text("b0"), 9, number="10/2012/QH13"))
    # cùng văn bản với một unit của Điều 5, ở văn bản khác: một seed, hai positive
    pairs.append(_unit("u-z0", _text("a0"), 3, number="10/2012/QH13"))
    units, metadata = zip(*pairs, strict=True)
    return list(units), list(metadata)


def test_seeds_cap_per_article_and_drop_excluded_text_groups():
    units, metadata = _corpus()
    exclude = frozenset({"45/2019/QH14::article:7"})
    seeds, stats = sq.build_seeds(units, metadata, exclude, per_article=2)
    per_article = {}
    for s in seeds:
        per_article[s["article_key"]] = per_article.get(s["article_key"], 0) + 1
        assert not set(s["article_keys"]) & exclude
        assert "[VALID_FROM]" not in s["structure"]
        assert "Điều" in s["structure"]
    assert max(per_article.values()) <= 2
    assert all(u not in {"u-b0", "u-b1", "u-d0"} for s in seeds for u in s["unit_ids"])
    shared = [s for s in seeds if "u-a0" in s["unit_ids"]]
    if shared:  # nhóm trùng văn bản giữ đủ unit làm positive
        assert shared[0]["unit_ids"] == ["u-a0", "u-z0"]
    assert stats["excluded_article"] == 2 and stats["seeds"] == len(seeds)
    again, _ = sq.build_seeds(units, metadata, exclude, per_article=2)
    assert again == seeds


def test_anchor_range_only_with_verified_bounds():
    known = {
        "snapshot_cutoff": CUTOFF,
        "temporal": _interval("2016-06-26", "2025-07-01", end_state="KNOWN"),
    }
    assert sq.anchor_range(known) == ["2016-06-26", "2025-06-30"]
    assert sq.latest_year(known) == 2025
    open_ended = {"snapshot_cutoff": CUTOFF, "temporal": _interval(end_state="OPEN_ENDED_VERIFIED")}
    assert sq.anchor_range(open_ended) == ["2021-01-01", CUTOFF]
    unknown = {"snapshot_cutoff": CUTOFF, "temporal": _interval()}
    assert sq.anchor_range(unknown) is None
    assert sq.latest_year(unknown) == 2026
    no_start = {"snapshot_cutoff": CUTOFF, "temporal": _interval(start_state="UNKNOWN")}
    assert sq.anchor_range(no_start) is None


def _seed(seed_id="seed:x", anchor=("2016-06-26", "2025-06-30")):
    return {
        "seed_id": seed_id,
        "article_key": "45/2019/QH14::article:5",
        "article_keys": ["45/2019/QH14::article:5"],
        "unit_ids": ["u-1"],
        "document_title": "Bộ luật Lao động",
        "structure": "Chương II HỢP ĐỒNG\nĐiều 5. Thời giờ làm việc",
        "text": _text("t"),
        "tokens": 31,
        "anchor_range": list(anchor) if anchor else None,
        "latest_year": 2025 if anchor else 2026,
    }


def test_prompt_shows_article_context_and_states_time_only_when_anchored():
    anchored = None
    for i in range(50):
        seed = _seed(f"seed:{i}")
        plan = sq.plan(seed, 0)
        if plan["anchor"]:
            anchored = (seed, plan)
            break
    assert anchored is not None
    seed, plan = anchored
    day = dt.date.fromisoformat(plan["anchor"])
    assert "2016-06-26" <= plan["anchor"] <= "2025-06-30"
    prompt = sq.build_prompt(seed, plan)
    assert f"tháng {day.month}/{day.year}" in prompt
    assert "Điều 5. Thời giờ làm việc" in prompt and "[VALID_FROM]" not in prompt
    bare = _seed("seed:bare", anchor=None)
    plan = sq.plan(bare, 0)
    assert plan["anchor"] is None
    assert "Không nêu năm hay ngày tháng cụ thể" in sq.build_prompt(bare, plan)


def test_hint_and_form_rates_follow_constants():
    plans = [sq.plan(_seed(f"seed:{i}"), 0) for i in range(4000)]
    place = sum(p["hints"]["place"] is not None for p in plans) / len(plans)
    role = sum(p["hints"]["role"] is not None for p in plans) / len(plans)
    forms = {p["form"] for p in plans}
    assert 0.07 < place < 0.13 and 0.45 < role < 0.55
    assert forms == set(sq.FORMS)


def test_examples_match_form_length_and_come_from_train(tmp_path):
    path = tmp_path / "ex.jsonl"
    rows = [{"query": " ".join(["từ"] * 20), "split": "train"} for _ in range(3)]
    rows += [{"query": " ".join(["dài"] * 60), "split": "train"} for _ in range(3)]
    rows += [{"query": " ".join(["dev"] * 20), "split": "dev"} for _ in range(3)]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    examples = sq.load_examples(path)
    assert len(examples) == 6
    for i in range(200):
        plan = sq.plan(_seed(f"seed:{i}"), 0, examples)
        low, high = sq.FORMS[plan["form"]][1]
        assert all(low <= len(q.split()) <= high for q in plan["examples"])


def _judge(answerable="FULL", leak=False, realistic=True):
    return json.dumps(
        {"answerable": answerable, "leak": leak, "realistic": realistic, "reason": "r"}
    )


def test_run_uses_separate_judge_and_requires_realistic():
    calls = []
    replies = iter(["câu một", _judge(realistic=False), "câu hai", _judge()])

    def call(model, messages, max_tokens):
        calls.append(model)
        return next(replies)

    result = sq.run(_seed(), call, "gen", "judge")
    assert calls == ["gen", "judge", "gen", "judge"]
    assert result["status"] == "OK" and result["query"] == "câu hai" and result["round"] == 2
    assert result["rounds"][0]["realistic"] is False and "examples" not in result["rounds"][0]


def test_run_drops_partial_and_skips():
    replies = iter(["q1", _judge("PARTIAL"), "q2", _judge("PARTIAL")])
    result = sq.run(_seed(), lambda *a: next(replies), "gen", "judge")
    assert result["status"] == "FAIL"
    result = sq.run(_seed(), lambda *a: "BỎ_QUA", "gen", "judge")
    assert result["status"] == "BO_QUA"
    bad = iter(["q1", "không phải json"])
    assert sq.run(_seed(), lambda *a: next(bad), "gen", "judge")["status"] == "ERROR"


def test_self_judge_refused_unless_allowed():
    with pytest.raises(SystemExit):
        sq.check_models("cx/gpt-6-luna", "cx/gpt-6-luna")
    sq.check_models("cx/gpt-6-luna", "cx/gpt-6-luna", allow_self_judge=True)
    sq.check_models("cx/gpt-6-luna", "cx/gpt-6-sol")


def _ok(seed_id, query, anchor=None, form="NGAN"):
    return {"seed_id": seed_id, "status": "OK", "query": query, "form": form, "anchor": anchor}


def test_filter_results_checks_copy_year_exclusion_and_protected():
    seed = _seed("seed:s")
    seeds = {"seed:s": seed, "seed:e": {**_seed("seed:e"), "article_keys": ["X::article:1"]}}
    copied = " ".join(seed["text"].split()[2:12])
    protected = (
        "Tôi làm ở công ty may từ năm 2018 và muốn hỏi về việc nghỉ phép năm có được cộng dồn không"
    )
    results = [
        _ok(
            "seed:s",
            "Tháng 3/2019 công ty bắt tôi làm thêm giờ liên tục, như vậy có đúng không ạ?",
            "2019-03-10",
        ),
        _ok(
            "seed:s",
            "Công ty tôi chưa trả lương thử việc thì tôi phải làm gì để được giải quyết?",
            "2020-01-02",
        ),
        _ok("seed:s", f"Cho tôi hỏi {copied} có áp dụng với tôi không?"),
        _ok("seed:s", "Năm 2026 tôi nghỉ việc thì công ty có phải trả trợ cấp cho tôi không vậy?"),
        _ok(
            "seed:s",
            "Theo Điều 5 thì công ty tôi có được tự ý giảm lương của người lao động không?",
        ),
        _ok(
            "seed:e",
            "Công ty tôi có được tự ý điều chuyển người lao động sang làm việc khác không?",
        ),
        _ok("seed:s", protected + " ạ"),
        {"seed_id": "seed:s", "status": "FAIL", "rounds": []},
    ]
    out, reasons = sq.filter_results(results, seeds, [protected], frozenset({"X::article:1"}))
    assert [x["query_time"] for x in out] == ["2019-03-10", None]
    assert reasons == {
        "COPIES_SEED": 1,
        "YEAR_AFTER_VALIDITY": 1,
        "CITES_REFERENCE": 1,
        "EXCLUDED_ARTICLE": 1,
        "NEAR_DUPLICATE_PROTECTED": 1,
        "STATUS_FAIL": 1,
        "ANCHOR_NOT_STATED": 1,
    }
    assert all(x["origin"] == "SYNTHETIC" and x["positives"] == ["u-1"] for x in out)
    assert out[0]["family_id"] == "synthetic:45/2019/QH14::article:5"


def test_audit_reports_concentration_and_surface_rates():
    synthetic = [
        {
            "query": f"Tôi ở Nghệ An hỏi việc số {i}",
            "article_key": "A" if i < 6 else f"B{i}",
            "form": "NGAN",
        }
        for i in range(10)
    ]
    real = [f"Xin hỏi người lao động nghỉ việc {i} có được trợ cấp không" for i in range(10)]
    report = sq.audit(synthetic, real, with_auc=False)
    assert report["per_article"] == {"articles": 5, "max": 6, "top10pct_share": 0.6}
    assert report["synthetic"]["rate_place"] == 1.0 and report["real"]["rate_place"] == 0.0
    assert report["real"]["rate_term:xin hỏi"] == 1.0
    assert report["forms"] == {"NGAN": 10}


def test_build_seeds_v2_drops_dev_test_text_and_merges_duplicates(tmp_path):
    body = _text("a", 40)
    other = _text("b", 40)

    def prov(doc, label, text):
        return {"kind": "article", "doc_id": doc, "label": label, "text": text}

    def seed(doc, label, text):
        return {
            "provision_id": f"{doc}:article:{label}",
            "doc_id": doc,
            "doc_title": "VB",
            "valid_from": "2020-01-01",
            "valid_to": None,
            "text": text,
        }

    def write(name, items):
        (tmp_path / name).write_text("".join(json.dumps(x) + "\n" for x in items), encoding="utf-8")

    write("provisions.jsonl", [prov("1", "1", body)])
    write("documents.jsonl", [{"id": d, "end_known": True} for d in ("1", "2", "3", "4")])
    write(
        "syn_seeds.jsonl",
        [seed("2", "1", body), seed("3", "1", other), seed("4", "1", other)],
    )
    write(
        "units.jsonl",
        [
            {"kind": "article", "provision_id": f"{d}:article:1", "unit_id": f"{d}:article:1#0"}
            for d in ("2", "3", "4")
        ],
    )
    (tmp_path / "split_articles.json").write_text(json.dumps({"a_dev": ["1:1"], "a_test": []}))
    stats = sq.build_seeds_v2(tmp_path)
    seeds = [
        json.loads(x) for x in (tmp_path / "syn_seeds_generator.jsonl").read_text().splitlines()
    ]
    assert stats["same_text_as_dev_test"] == 1 and stats["merged_duplicates"] == 1
    assert len(seeds) == 1 and seeds[0]["unit_ids"] == ["3:article:1#0", "4:article:1#0"]
    assert json.loads((tmp_path / "exclude_articles.json").read_text())["article_keys"] == ["1:1"]


def test_pick_batch_takes_cited_then_core_and_skips_neighbors(tmp_path):
    def write(name, items):
        (tmp_path / name).write_text("".join(json.dumps(x) + "\n" for x in items), encoding="utf-8")

    docs = [
        {"id": "c", "majors": [], "agency": "Sở X"},
        {"id": "k", "majors": ["Nội vụ"], "agency": ""},
        {"id": "n", "majors": ["Tài chính"], "agency": "Bộ Tài chính"},
    ]
    write("documents.jsonl", docs)
    write("gold_candidates.jsonl", [{"citations": [{"doc_id": "c"}]}])
    seeds = [
        {"seed_id": f"s{d}{i}", "article_key": f"{d}:{i}"}
        for d in ("c", "k", "n")
        for i in range(3)
    ]
    write("syn_seeds_generator.jsonl", seeds)
    result = sq.pick_batch(tmp_path, cited=2, core=1)
    picked = [json.loads(x) for x in (tmp_path / "syn_seeds_batch1.jsonl").read_text().splitlines()]
    assert result["available"] == {"cited": 3, "core": 3} and len(picked) == 3
    assert {s["article_key"].split(":")[0] for s in picked} == {"c", "k"}


def test_make_call_does_not_retry_permanent_400_but_retries_transient_errors(monkeypatch):
    import io
    import urllib.error

    calls = []

    def permanent(req, timeout):
        calls.append(1)
        raise urllib.error.HTTPError(
            "u", 503, "x", Message(), io.BytesIO(b'{"error":"[codex/m] [400]: not supported"}')
        )

    monkeypatch.setattr(sq.urllib.request, "urlopen", permanent)
    monkeypatch.setattr(sq.time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError, match="400"):
        sq.make_call("http://x", "k")("m", [], 10)
    assert len(calls) == 1

    calls.clear()

    def transient(req, timeout):
        calls.append(1)
        raise urllib.error.HTTPError(
            "u",
            503,
            "x",
            Message(),
            io.BytesIO(b'{"error":"[antigravity/m] [404]: reset after 2m"}'),
        )

    monkeypatch.setattr(sq.urllib.request, "urlopen", transient)
    with pytest.raises(RuntimeError, match="404"):
        sq.make_call("http://x", "k")("m", [], 10)
    assert len(calls) == 6


def test_reset_seconds_reads_proxy_unlock_time():
    assert sq.reset_seconds('[429]: {"detail":"Rate limit exceeded"} (reset after 3m 29s)') == 209
    assert sq.reset_seconds("reset after 45s") == 45
    assert sq.reset_seconds("reset after 2m") == 120
    assert sq.reset_seconds("reset after 1h 2m 3s") == 3723
    assert sq.reset_seconds("Rate limit exceeded") is None


def test_make_call_waits_for_proxy_unlock_on_429_and_halves_concurrency(monkeypatch):
    import io
    import urllib.error

    clock, calls = [1000.0], []
    monkeypatch.setattr(sq.time, "time", lambda: clock[0])
    monkeypatch.setattr(sq.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    locked = b'{"error":"[codex/m] [429]: Rate limit exceeded (reset after 3m 29s)"}'

    def flaky(req, timeout):
        calls.append(clock[0])
        if len(calls) < 3:
            raise urllib.error.HTTPError("u", 503, "x", Message(), io.BytesIO(locked))
        return io.BytesIO(json.dumps({"choices": [{"message": {"content": " ok "}}]}).encode())

    monkeypatch.setattr(sq.urllib.request, "urlopen", flaky)
    gate = sq.Gate(start=8)
    assert sq.make_call("http://x", "k", gate)("m", [], 10) == "ok"
    assert len(calls) == 3
    assert calls[1] - calls[0] >= 209 and calls[2] - calls[1] >= 209  # chờ tới lúc proxy mở khóa
    assert gate.limit == 2 and gate.active == 0  # hai đợt khóa: 8 -> 4 -> 2


def test_make_call_fails_fast_on_long_quota_lock(monkeypatch):
    import io
    import urllib.error

    calls = []

    def exhausted(req, timeout):
        calls.append(1)
        raise urllib.error.HTTPError(
            "u",
            503,
            "x",
            Message(),
            io.BytesIO(b'{"error":"[codex/m] [429]: quota (reset after 2h 0m 0s)"}'),
        )

    monkeypatch.setattr(sq.urllib.request, "urlopen", exhausted)
    monkeypatch.setattr(sq.time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError, match="429"):
        sq.make_call("http://x", "k")("m", [], 10)
    assert len(calls) == 1
