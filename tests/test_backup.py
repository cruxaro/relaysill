from relaysill.cli import main
from relaysill.db import Database


def test_restore_from_cli_backup(populated, tmp_path):
    original = populated.path
    saved = tmp_path / "restorable.sqlite"
    args = ["--db", str(original), "backup", str(saved)]
    assert main(args) == 0
    before = saved.read_bytes()
    assert main(args) == 1
    assert saved.read_bytes() == before
    restored = Database(saved)
    restored.migrate()
    with restored.connect() as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT count(*) FROM observations").fetchone()[0] == 22
        assert conn.execute("SELECT count(*) FROM sources").fetchone()[0] == 3


def test_backup_refuses_a_dangling_destination_symlink(populated, tmp_path, capsys):
    target = tmp_path / "never-created.sqlite"
    shortcut = tmp_path / "backup.sqlite"
    shortcut.symlink_to(target)

    assert main(["--db", str(populated.path), "backup", str(shortcut)]) == 1
    assert shortcut.is_symlink()
    assert not target.exists()
    assert "File exists" in capsys.readouterr().err
