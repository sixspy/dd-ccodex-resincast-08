"""浇注工单查询、建档与时间线。"""
from __future__ import annotations

import sqlite3
from typing import Any

from backend.config import (
    JOB_STATUS_CURING,
    JOB_STATUS_DEMOLD,
    JOB_STATUS_DRAFT,
    JOB_STATUS_POURING,
    JOB_STATUS_RELEASE,
)
from backend.db import row_to_dict, utc_now
from backend.rules import RuleError, require_non_empty
from backend import validators as vld

# 试铸身份的唯一口径：试铸旗或工单抬头仍有「试铸」备注（黄绳耳标）。
def trial_identity_sql(alias: str = "") -> str:
    p = f"{alias}." if alias else ""
    return f"({p}is_trial = 1 OR COALESCE({p}note, '') LIKE '%试铸%')"


def _job_row(conn: sqlite3.Connection, job_id: int) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT j.*, m.mold_code, m.cavity_name, r.recipe_code, p.pail_code, b.bay_code
        FROM casting_jobs j
        JOIN molds m ON m.id = j.mold_id
        JOIN resin_recipes r ON r.id = j.recipe_id
        LEFT JOIN resin_pails p ON p.id = j.pail_id
        LEFT JOIN cure_bays b ON b.id = j.bay_id
        WHERE j.id = ?
        """,
        (job_id,),
    ).fetchone()
    if not row:
        raise RuleError("工单不存在")
    return row_to_dict(row)  # type: ignore[return-value]


def list_jobs(
    conn: sqlite3.Connection,
    *,
    status: str | None = None,
    limit: int = 80,
) -> list[dict[str, Any]]:
    limit = max(1, min(limit, 200))
    # 工单对账：合格待出只列正式量产行；试铸身份即便状态被误置也须标出。
    release_filter = (
        f" AND NOT {trial_identity_sql('j')}" if status == JOB_STATUS_RELEASE else ""
    )
    if status:
        rows = conn.execute(
            f"""
            SELECT j.*, m.mold_code, r.recipe_code,
                   CASE WHEN {trial_identity_sql('j')} THEN 1 ELSE 0 END AS is_trial_identity
            FROM casting_jobs j
            JOIN molds m ON m.id = j.mold_id
            JOIN resin_recipes r ON r.id = j.recipe_id
            WHERE j.status = ?{release_filter}
            ORDER BY j.updated_at DESC
            LIMIT ?
            """,
            (status, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT j.*, m.mold_code, r.recipe_code,
                   CASE WHEN j.is_trial = 1 OR COALESCE(j.note, '') LIKE '%试铸%'
                        THEN 1 ELSE 0 END AS is_trial_identity
            FROM casting_jobs j
            JOIN molds m ON m.id = j.mold_id
            JOIN resin_recipes r ON r.id = j.recipe_id
            ORDER BY j.updated_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [row_to_dict(r) for r in rows]  # type: ignore[misc]


def get_job(conn: sqlite3.Connection, job_id: int) -> dict[str, Any]:
    return _job_row(conn, job_id)


def timeline(conn: sqlite3.Connection, job_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM job_timeline WHERE job_id = ? ORDER BY id ASC",
        (job_id,),
    ).fetchall()
    return [row_to_dict(r) for r in rows]  # type: ignore[misc]


def append_timeline(
    conn: sqlite3.Connection, job_id: int, phase: str, message: str
) -> None:
    conn.execute(
        "INSERT INTO job_timeline (job_id, phase, message, at) VALUES (?,?,?,?)",
        (job_id, phase, message, utc_now()),
    )


def create_draft_job(
    conn: sqlite3.Connection,
    *,
    job_code: str,
    mold_id: int,
    recipe_id: int,
    pail_id: int | None,
    is_trial: bool,
    operator: str,
    note: str = "",
) -> dict[str, Any]:
    code = vld.lint_job_code(require_non_empty(job_code, "工单号不能为空"))
    mold = conn.execute("SELECT * FROM molds WHERE id = ?", (mold_id,)).fetchone()
    if not mold:
        raise RuleError("模具不存在")
    recipe = conn.execute(
        "SELECT * FROM resin_recipes WHERE id = ?", (recipe_id,)
    ).fetchone()
    if not recipe:
        raise RuleError("配方不存在")
    if pail_id:
        pail = conn.execute(
            "SELECT * FROM resin_pails WHERE id = ?", (pail_id,)
        ).fetchone()
        if not pail:
            raise RuleError("料桶不存在")
        if int(pail["recipe_id"]) != int(recipe_id):
            raise RuleError("料桶配方与工单配方不一致")
    dup = conn.execute(
        "SELECT id FROM casting_jobs WHERE job_code = ?", (code,)
    ).fetchone()
    if dup:
        raise RuleError("工单号已存在")
    now = utc_now()
    cur = conn.execute(
        """
        INSERT INTO casting_jobs
        (job_code, mold_id, recipe_id, pail_id, status, is_trial,
         created_at, updated_at, operator, note)
        VALUES (?,?,?,?,?,?,?,?,?,?)
        """,
        (
            code,
            mold_id,
            recipe_id,
            pail_id,
            JOB_STATUS_DRAFT,
            1 if is_trial else 0,
            now,
            now,
            operator,
            note,
        ),
    )
    job_id = int(cur.lastrowid)
    append_timeline(conn, job_id, "建档", f"冷铸工单 {code} 已登记")
    conn.commit()
    return get_job(conn, job_id)


def metrics_buckets(conn: sqlite3.Connection) -> dict[str, int]:
    """仪表盘 KPI 分桶：合格待出只计正式量产行，试铸身份一律不计入。"""
    mapping = {
        "pouring": JOB_STATUS_POURING,
        "curing": JOB_STATUS_CURING,
        "demold_pending": JOB_STATUS_DEMOLD,
        "release_ready": JOB_STATUS_RELEASE,
    }
    out: dict[str, int] = {}
    for key, st in mapping.items():
        if st == JOB_STATUS_RELEASE:
            n = conn.execute(
                f"SELECT COUNT(*) FROM casting_jobs WHERE status = ? AND NOT {trial_identity_sql()}",
                (st,),
            ).fetchone()[0]
        else:
            n = conn.execute(
                "SELECT COUNT(*) FROM casting_jobs WHERE status = ?", (st,)
            ).fetchone()[0]
        out[key] = int(n)
    out["draft"] = conn.execute(
        "SELECT COUNT(*) FROM casting_jobs WHERE status = ?", (JOB_STATUS_DRAFT,)
    ).fetchone()[0]
    out["trial_held"] = conn.execute(
        f"SELECT COUNT(*) FROM casting_jobs WHERE {trial_identity_sql()}"
    ).fetchone()[0]
    out["shadow_drafts"] = conn.execute(
        "SELECT COUNT(*) FROM shadow_release_drafts"
    ).fetchone()[0]
    out["total_active"] = sum(
        out[k] for k in ("pouring", "curing", "demold_pending", "release_ready")
    )
    return out


def mark_demold_checked(conn: sqlite3.Connection, job_id: int, operator: str) -> dict[str, Any]:
    job = _job_row(conn, job_id)
    if job["status"] != JOB_STATUS_DEMOLD:
        raise RuleError("仅待脱模工单可点检")
    conn.execute(
        "UPDATE casting_jobs SET demold_checked = 1, updated_at = ?, operator = ? WHERE id = ?",
        (utc_now(), operator, job_id),
    )
    append_timeline(conn, job_id, "脱模点检", "脱模点检已完成")
    conn.commit()
    return get_job(conn, job_id)


def archive_job(conn: sqlite3.Connection, job_id: int, operator: str) -> dict[str, Any]:
    job = _job_row(conn, job_id)
    if job["status"] not in (JOB_STATUS_POURING, JOB_STATUS_CURING):
        raise RuleError("仅浇注或固化中的工单可归档浇注段")
    conn.execute(
        "UPDATE casting_jobs SET archived = 1, updated_at = ?, operator = ? WHERE id = ?",
        (utc_now(), operator, job_id),
    )
    append_timeline(conn, job_id, "浇注归档", "浇注段已归档，配比点锁定")
    conn.commit()
    return get_job(conn, job_id)