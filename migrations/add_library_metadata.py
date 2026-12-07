"""Safely back up school.db and add Library metadata columns."""

import sqlite3
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATABASE = ROOT / "school.db"
NEW_COLUMNS = {
    "description": "TEXT",
    "chapter": "VARCHAR(150)",
    "cover_path": "VARCHAR(300)",
    "index_status": "VARCHAR(20) NOT NULL DEFAULT 'pending'",
    "index_error": "VARCHAR(300)",
    "indexed_at": "DATETIME",
}


def migrate(database=DATABASE):
    database = Path(database).resolve()
    if not database.is_file():
        raise FileNotFoundError("Database not found: {}".format(database))

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = database.with_name(
        "{}.backup-library-metadata-{}.sqlite".format(database.name, timestamp)
    )
    if backup.exists():
        raise FileExistsError("Refusing to overwrite database backup: {}".format(backup))

    source = sqlite3.connect(str(database))
    destination = sqlite3.connect(str(backup))
    try:
        source.backup(destination)
        destination.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        mode = destination.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
        if mode.lower() != "delete":
            raise RuntimeError("Could not finalize the SQLite backup journal.")
    finally:
        destination.close()
        source.close()
    saved = sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True)
    try:
        if saved.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("Database backup failed its integrity check.")
    finally:
        saved.close()

    connection = sqlite3.connect(str(database))
    try:
        connection.execute("BEGIN IMMEDIATE")
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='resource'"
        ).fetchone()
        if not exists:
            raise RuntimeError("The resource table does not exist; migration stopped.")

        before = connection.execute("SELECT COUNT(*) FROM resource").fetchone()[0]
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(resource)")
        }
        for name, column_type in NEW_COLUMNS.items():
            if name not in columns:
                connection.execute(
                    "ALTER TABLE resource ADD COLUMN {} {}".format(name, column_type)
                )
        chunks_exist = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='resource_chunk'"
        ).fetchone()
        if chunks_exist:
            connection.execute(
                "UPDATE resource SET index_status='indexed', "
                "indexed_at=COALESCE(indexed_at, CURRENT_TIMESTAMP), index_error=NULL "
                "WHERE EXISTS (SELECT 1 FROM resource_chunk "
                "WHERE resource_chunk.resource_id=resource.id)"
            )
        after = connection.execute("SELECT COUNT(*) FROM resource").fetchone()[0]
        if before != after:
            raise RuntimeError("Resource record count changed during migration.")
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

    migrated = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)
    try:
        integrity = migrated.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError("Migrated database failed its integrity check: {}".format(integrity))
    finally:
        migrated.close()
    return backup


if __name__ == "__main__":
    print("Database backup created: {}".format(migrate()))
