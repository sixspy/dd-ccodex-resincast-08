"""resincast-08 共用夹具：试铸工单 RC-251130-T1 的复位与计数助手。

只触碰既有表；影子量产草案表在修复前尚不存在，删除时容错。
"""
from __future__ import annotations

import sqlite3

TRIAL_CODE = "RC-251130-T1"
TRIAL_JOB_ID = 3
PRODUCTION_RELEASE_CODE = "RC-251125-07"
PRODUCTION_RELEASE_ID = 4
TRIAL_NOTE = "试铸批次"


def main_conn() -> sqlite3.Connection:
    from backend.main import conn

    return conn()


def _drop_shadow_drafts(conn: sqlite3.Connection) -> None:
    try:
        conn.execute("DELETE FROM shadow_release_drafts WHERE job_id = ?", (TRIAL_JOB_ID,))
    except sqlite3.OperationalError:
        # 修复前没有影子草案表；这正是红测要暴露的缺口之一。
        pass


def reset_trial_job(
    conn: sqlite3.Connection,
    *,
    status: str = "待脱模",
    note: str = TRIAL_NOTE,
    is_trial: int = 1,
    with_sample: bool = True,
    with_stamps: bool = True,
) -> None:
    """把 RC-251130-T1 复位成黄绳耳标仍在的试铸件。"""
    conn.execute("DELETE FROM hardness_samples WHERE job_id = ?", (TRIAL_JOB_ID,))
    conn.execute("DELETE FROM release_stamps WHERE job_id = ?", (TRIAL_JOB_ID,))
    _drop_shadow_drafts(conn)
    conn.execute(
        """
        UPDATE casting_jobs
        SET status = ?, is_trial = ?, note = ?, hardness_prefilled = 0,
            demold_checked = 1, bay_id = NULL
        WHERE id = ?
        """,
        (status, is_trial, note, TRIAL_JOB_ID),
    )
    if with_sample:
        conn.execute(
            """
            INSERT INTO hardness_samples
            (sample_code, job_id, shored_hb, result, taken_at, resulted_at, operator)
            VALUES ('HB-RC08-01', ?, 78.0, '合格', '2025-12-01T00:00:00+00:00',
                    '2025-12-01T04:00:00+00:00', 'qa02')
            """,
            (TRIAL_JOB_ID,),
        )
    if with_stamps:
        conn.execute(
            """
            INSERT INTO release_stamps (job_id, vacuum_stamp, hardness_stamp, stamped_at, operator)
            VALUES (?, 1, 1, '2025-12-01T05:00:00+00:00', 'qa02')
            """,
            (TRIAL_JOB_ID,),
        )
    conn.commit()


def qualified_release_rows(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """正式量产合格待出：试铸旗与试铸备注都不得混入。"""
    return conn.execute(
        """
        SELECT * FROM casting_jobs
        WHERE status = '合格待出'
          AND is_trial = 0
          AND COALESCE(note, '') NOT LIKE '%试铸%'
        """
    ).fetchall()


def qualified_release_count(conn: sqlite3.Connection) -> int:
    return len(qualified_release_rows(conn))


def trial_rows(conn: sqlite3.Connection, status: str | None = None) -> list[sqlite3.Row]:
    sql = """
        SELECT * FROM casting_jobs
        WHERE is_trial = 1 OR COALESCE(note, '') LIKE '%试铸%'
    """
    if status is not None:
        sql += " AND status = ?"
        return conn.execute(sql, (status,)).fetchall()
    return conn.execute(sql).fetchall()


def pail_remain(conn: sqlite3.Connection, pail_id: int = 1) -> float:
    row = conn.execute("SELECT remain_kg FROM resin_pails WHERE id = ?", (pail_id,)).fetchone()
    return float(row["remain_kg"])


def shadow_rows(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    try:
        return conn.execute("SELECT * FROM shadow_release_drafts").fetchall()
    except sqlite3.OperationalError:
        return []
