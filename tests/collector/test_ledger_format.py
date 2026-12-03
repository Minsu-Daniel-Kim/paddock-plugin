"""ADR-023 [023.2] (M11-22) and the safety review of 2026-12-03: a collector ledger this build does not read is not
carried over. A file that is not SQLite, a SQLite file without this build's schema version or tables, or one with
another version stops the collector with one line that says what the file holds, that nothing was changed, and how to
set it aside (a rename with a time stamp; never a deletion). The file is left exactly as it was. Every text here is
synthetic (BAN-24)."""
import hashlib
import os
import sqlite3

import pytest

from fixtures.sessions import write_claude
from paddock_member import cli
from paddock_member.collector import config, pipeline
from paddock_member.collector.ledger import SCHEMA_VERSION, Ledger, LedgerFormatError, check_format

# A ledger with tables but no schema version (the shape the removed upgrade used to convert).
OLD_SHAPE = """
CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE sessions (agent TEXT, sid TEXT, arm TEXT, cursor INTEGER DEFAULT 0, PRIMARY KEY (agent, sid));
INSERT INTO sessions VALUES ('claude_code', 's-old', 'native', 42);
"""


def write_foreign_ledger(kind: str = "v0") -> str:
    """A ledger file this build does not read: `v0` / `v1` / `v3` (tables, that schema version), `not_sqlite` (any
    other bytes), `v2_other_tables` (this version number, someone else's tables)."""
    config.ensure_data_home()
    path = config.ledger_path()
    if kind == "not_sqlite":
        with open(path, "wb") as f:
            f.write(b"not a database, just some bytes\n" * 8)
        return path
    db = sqlite3.connect(path)
    if kind == "v2_other_tables":
        db.executescript("CREATE TABLE something_else (x TEXT);")
        db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    else:
        db.executescript(OLD_SHAPE)
        db.execute(f"PRAGMA user_version = {int(kind[1:])}")
    db.commit()
    db.close()
    return path


def _digest(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def assert_stop_line(msg: str, path: str) -> None:
    assert "\n" not in msg and path in msg
    assert "mv " in msg and ".aside-" in msg                       # set aside with a time stamp
    assert "rm " not in msg and "delete" not in msg.lower() and "uninstall" not in msg


@pytest.mark.parametrize("kind", ["v0", "v1", "v3", "not_sqlite", "v2_other_tables"])
def test_MBR_11_ledger_in_another_format_stops_with_one_line(env, kind):
    path = write_foreign_ledger(kind)
    before = _digest(path)
    assert_stop_line(check_format(path), path)
    with pytest.raises(LedgerFormatError) as e:
        Ledger()
    assert_stop_line(str(e.value), path)
    assert _digest(path) == before                     # not migrated, not rewritten, not removed


def test_MBR_11_collector_run_stops_before_reading_any_session(env, capsys):
    write_claude(env, sid="s1")
    path = write_foreign_ledger("not_sqlite")
    before = _digest(path)
    stats = pipeline.run()
    assert set(stats) == {"stopped"} and "\n" not in stats["stopped"]
    assert env.fake.calls == 0                         # no extraction
    assert os.listdir(config.marks_dir()) == []
    assert _digest(path) == before
    assert cli.main(["run"]) == 1                      # `paddock run` (the hooks' background run) says the same
    assert '"stopped"' in capsys.readouterr().out


def test_MBR_11_doctor_reports_not_ok_and_preview_shows_the_line(env, capsys):
    path = write_foreign_ledger("v2_other_tables")
    before = _digest(path)
    assert cli.main(["preview"]) == 1
    out = capsys.readouterr().out
    assert sum(1 for line in out.splitlines() if path in line) == 1
    assert cli.main(["doctor"]) == 1                   # reported as not OK
    out = capsys.readouterr().out
    lines = [line for line in out.splitlines() if path in line]
    assert len(lines) == 1 and "NOT OK" in lines[0] and lines[0].startswith("Problems: ")
    assert "Collector running now" not in out
    assert cli.main(["doctor", "--verbose"]) == 1
    assert "Collector running now" not in capsys.readouterr().out
    assert _digest(path) == before


def test_MBR_11_a_new_ledger_is_created_at_the_current_schema(env):
    assert check_format() is None                      # no file yet
    led = Ledger()
    try:
        assert led.one("PRAGMA user_version")[0] == SCHEMA_VERSION
    finally:
        led.close()
    assert check_format() is None
    Ledger().close()                                   # and opened again without a stop
