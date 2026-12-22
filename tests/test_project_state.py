import datetime as dt
import json
import threading

import pytest

from scripts.workspace import project_state as ps


def run(tmp_path, *argv):
    return ps.main(["--dir", str(tmp_path), *argv])


def test_set_merges_fields_stamps_time_and_renders(tmp_path):
    run(
        tmp_path,
        "set",
        "kernels.p1-r8",
        json.dumps({"status": "RUNNING", "account": "phctontrn"}),
        "--verified",
    )
    run(tmp_path, "set", "kernels.p1-r8.status", "COMPLETE")
    state = json.loads((tmp_path / "state.json").read_text("utf-8"))
    item = state["kernels"]["p1-r8"]
    assert (
        item["status"] == "COMPLETE" and item["account"] == "phctontrn"
    )  # gộp, không mất trường cũ
    assert "updated_at" in item and "verified_at" in item
    view = (tmp_path / "CURRENT_STATE.md").read_text("utf-8")
    assert (
        "TỆP SINH TỰ ĐỘNG" in view
        and "**p1-r8** [COMPLETE]" in view
        and "account: phctontrn" in view
    )


def test_replace_and_remove(tmp_path):
    run(tmp_path, "set", "jobs.a", json.dumps({"text": "cũ", "extra": 1}))
    run(tmp_path, "set", "jobs.a", json.dumps({"text": "mới"}), "--replace")
    assert (
        json.loads((tmp_path / "state.json").read_text("utf-8"))["jobs"]["a"].get("extra") is None
    )
    run(tmp_path, "rm", "jobs.a")
    assert json.loads((tmp_path / "state.json").read_text("utf-8"))["jobs"] == {}
    with pytest.raises(SystemExit):
        run(tmp_path, "rm", "jobs.a")


def test_bad_paths_are_rejected(tmp_path):
    for path in ("kernels", "nope.x", "kernels.a.b.c", "kernels..x"):
        with pytest.raises(SystemExit):
            run(tmp_path, "set", path, "1")
    with pytest.raises(SystemExit):
        run(tmp_path, "set", "kernels.a", "chuỗi không phải đối tượng")


def test_log_is_append_only_supersedes_hides_old_entry_in_view(tmp_path):
    first = ps.append_log(tmp_path, "result", "số cũ 0,5", refs=["a.json"], by="fork")
    ps.append_log(tmp_path, "correction", "số đúng 0,6", supersedes=[first["id"]])
    log = ps.read_log(tmp_path)
    assert [e["kind"] for e in log] == ["result", "correction"] and log[0]["by"] == "fork"
    run(tmp_path, "render")
    view = (tmp_path / "CURRENT_STATE.md").read_text("utf-8")
    assert "số đúng 0,6" in view and "số cũ 0,5" not in view  # dòng bị thay không hiện ở bản đọc
    assert "số cũ 0,5" in (tmp_path / "log.jsonl").read_text("utf-8")  # nhưng vẫn còn trong nhật ký
    with pytest.raises(SystemExit):
        ps.append_log(tmp_path, "linh tinh", "x")
    with pytest.raises(SystemExit):
        ps.append_log(tmp_path, "note", "  ")


def test_concurrent_log_appends_keep_every_line_valid(tmp_path):
    def work(i):
        for j in range(25):
            ps.append_log(tmp_path, "note", f"dòng {i}-{j} " + "x" * 400, by=f"t{i}")

    threads = [threading.Thread(target=work, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    log = ps.read_log(tmp_path)  # json hỏng thì read_log nổ
    assert len(log) == 150 and len({e["id"] for e in log}) == 150


def test_check_reports_structure_errors_and_stale_live_items(tmp_path):
    state = ps.empty_state()
    state["kernels"]["k.dot"] = {"status": "COMPLETE"}
    state["kernels"]["ok"] = {"status": "RUNNING", "updated_at": "2026-11-20T00:00:00+07:00"}
    state["jobs"]["j"] = {"refs": "không phải danh sách", "verified_at": "hôm qua"}
    state["lạ"] = {}
    errors, warnings = ps.check_state(state, at=dt.datetime(2026, 11, 23, tzinfo=ps.TZ))
    text = "\n".join(errors)
    assert (
        "dấu chấm" in text
        and "refs phải là danh sách" in text
        and "ISO" in text
        and "bộ sưu tập lạ" in text
    )
    assert any("kernels.ok" in w and "RUNNING" in w for w in warnings)
    fresh = ps.empty_state()
    fresh["kernels"]["ok"] = {"status": "RUNNING", "verified_at": "2026-11-23T00:00:00+07:00"}
    assert ps.check_state(fresh, at=dt.datetime(2026, 11, 23, 1, tzinfo=ps.TZ)) == ([], [])


def test_check_command_exit_codes(tmp_path):
    run(
        tmp_path,
        "set",
        "kernels.k",
        json.dumps({"status": "RUNNING", "verified_at": "2020-01-01T00:00:00+07:00"}),
        "--no-render",
    )
    assert run(tmp_path, "check") == 0  # chỉ cảnh báo
    assert run(tmp_path, "check", "--strict") == 1


def test_hand_edited_view_is_backed_up_before_overwrite(tmp_path):
    run(tmp_path, "set", "todo.t", json.dumps({"text": "việc 1"}))
    view = tmp_path / "CURRENT_STATE.md"
    view.write_text(view.read_text("utf-8") + "\n- ghi tay nằm ngoài script\n", encoding="utf-8")
    run(tmp_path, "set", "todo.u", json.dumps({"text": "việc 2"}))
    backups = list((tmp_path / "archive").glob("CURRENT_STATE_sua_tay_*.md"))
    assert len(backups) == 1 and "ghi tay nằm ngoài script" in backups[0].read_text("utf-8")
    assert "ghi tay" not in view.read_text("utf-8") and "việc 2" in view.read_text("utf-8")
    run(
        tmp_path, "set", "todo.v", json.dumps({"text": "việc 3"})
    )  # bản sinh sạch: không sao lưu thêm
    assert len(list((tmp_path / "archive").glob("CURRENT_STATE_sua_tay_*.md"))) == 1
