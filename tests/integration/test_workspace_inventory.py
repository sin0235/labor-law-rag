"""Kiểm kê phải thấy hidden/ignored nhưng không theo symlink ra ngoài root."""

from scripts.workspace.inventory_workspace import inventory


def test_inventory_sees_hidden_and_ignored_files(tmp_path):
    (tmp_path / ".gitignore").write_text("data/\n.hidden/\n")
    (tmp_path / "data").mkdir()
    (tmp_path / "data/ignored.json").write_text("{}")
    (tmp_path / ".hidden").mkdir()
    (tmp_path / ".hidden/state.json").write_text("{}")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git/internal").write_text("ignore git internals")
    (tmp_path / "external").symlink_to(tmp_path.parent, target_is_directory=True)
    names = {row["path"] for row in inventory(tmp_path)}
    assert "external" in names
    assert "data/ignored.json" in names
    assert ".hidden/state.json" in names
    assert ".git/internal" not in names
