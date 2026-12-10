#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLite 历史记录：保存每次检查的属地，用于对比是否发生变化。"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


class Storage:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS records (
                    id             INTEGER PRIMARY KEY AUTOINCREMENT,
                    name           TEXT NOT NULL,
                    sec_uid        TEXT NOT NULL,
                    url            TEXT,
                    location       TEXT,
                    followers      INTEGER,
                    followings     INTEGER,
                    likes          INTEGER,
                    status         TEXT,
                    change_summary TEXT,
                    screenshot     TEXT,
                    api_candidates TEXT,
                    error          TEXT,
                    checked_at     TEXT NOT NULL
                )
                """
            )
            # 兼容旧数据库：缺列则补齐
            columns = {row[1] for row in conn.execute("PRAGMA table_info(records)").fetchall()}
            for column, decl in (
                ("followers", "INTEGER"),
                ("followings", "INTEGER"),
                ("likes", "INTEGER"),
                ("status", "TEXT"),
                ("change_summary", "TEXT"),
                ("screenshot", "TEXT"),
            ):
                if column not in columns:
                    conn.execute(f"ALTER TABLE records ADD COLUMN {column} {decl}")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_records_sec_uid ON records(sec_uid, id)")

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def insert(
        self,
        *,
        name: str,
        sec_uid: str,
        url: str,
        location: str | None,
        api_candidates: str,
        error: str | None,
        checked_at: str,
        followers: int | None = None,
        followings: int | None = None,
        likes: int | None = None,
        status: str = "normal",
        change_summary: str | None = None,
        screenshot: str | None = None,
    ) -> int:
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO records
                    (name, sec_uid, url, location, followers, followings, likes,
                     status, change_summary, screenshot, api_candidates, error, checked_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (name, sec_uid, url, location, followers, followings, likes,
                 status, change_summary, screenshot, api_candidates, error, checked_at),
            )
            return int(cur.lastrowid)

    def get_last(self, sec_uid: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM records WHERE sec_uid = ? ORDER BY id DESC LIMIT 1", (sec_uid,)
            ).fetchone()
            return dict(row) if row else None

    def recent(self, sec_uid: str, limit: int = 20) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM records WHERE sec_uid = ? ORDER BY id DESC LIMIT ?", (sec_uid, limit)
            ).fetchall()
            return [dict(row) for row in rows]

    def backfill_status(self) -> int:
        """一次性回填：历史记录的状态按相邻记录重新计算（升级新规则后使用）。

        返回更新条数。只处理 status 为空或 normal 且无变更摘要的记录，
        不会覆盖已经标记为 abnormal 的记录。
        """
        updated = 0
        with self._conn() as conn:
            sec_uids = [r[0] for r in conn.execute("SELECT DISTINCT sec_uid FROM records").fetchall()]
            for sec_uid in sec_uids:
                rows = conn.execute(
                    """
                    SELECT id, location, followers, followings, status, change_summary
                    FROM records WHERE sec_uid = ? ORDER BY id ASC
                    """,
                    (sec_uid,),
                ).fetchall()
                previous: dict[str, Any] | None = None
                for row in rows:
                    item = dict(row)
                    if item.get("status") == "abnormal" and item.get("change_summary"):
                        previous = item
                        continue

                    if previous is None:
                        status, summary = "normal", None
                    else:
                        changes: list[str] = []
                        before_loc, current_loc = previous.get("location"), item.get("location")
                        if before_loc and current_loc and before_loc != current_loc:
                            changes.append(f"属地 {before_loc}→{current_loc}")
                        for field, label in (("followers", "粉丝"), ("followings", "关注")):
                            before, current = previous.get(field), item.get(field)
                            if before is not None and current is not None and before != current:
                                changes.append(f"{label} {before}→{current}")
                        if changes:
                            status, summary = "abnormal", "；".join(changes)
                        else:
                            status, summary = "normal", None

                    conn.execute(
                        "UPDATE records SET status = ?, change_summary = ? WHERE id = ?",
                        (status, summary, item["id"]),
                    )
                    updated += 1
                    previous = item
        return updated

    def changes(self, sec_uid: str, limit: int = 20) -> list[dict[str, Any]]:
        """返回标记为非正常的记录（属地/粉丝/关注发生变更）。"""
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT id, checked_at, status, change_summary, screenshot, location, followers, followings
                FROM records
                WHERE sec_uid = ? AND status = 'abnormal'
                ORDER BY id DESC LIMIT ?
                """,
                (sec_uid, limit),
            ).fetchall()
            return [dict(row) for row in rows]
