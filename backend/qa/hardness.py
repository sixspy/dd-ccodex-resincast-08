"""硬度样采集、结果回填与放行戳。"""
from __future__ import annotations

import sqlite3
import threading
from typing import Any

from backend.config import JOB_STATUS_DEMOLD, JOB_STATUS_RELEASE
from backend.db import row_to_dict, utc_now
from backend.rules import RuleError, require_non_empty, require_positive
from backend import validators as vld

# 同一进程内共享一条 SQLite 连接，放行改写须串行；数据库侧再用 CAS 兜底。
_RELEASE_LOCK = threading.RLock()

TRIAL_NOTE_MARK = "试铸"


def has_trial_identity(job: Any) -> bool:
    """试铸身份 = 试铸旗 或 工单抬头仍有「试铸」备注（黄绳耳标）。"""
    return bool(int(job["is_trial"])) or TRIAL_NOTE_MARK in (job["note"] or "")


def _strip_trial_note(note: str | None) -> str:
    text = note or ""
    text = text.replace("试铸批次", "").replace(TRIAL_NOTE_MARK, "").strip()
    return text


def shadow_draft_for(conn: sqlite3.Connection, job_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM shadow_release_drafts WHERE job_id = ?", (job_id,)
    ).fetchone()
    return row_to_dict(row)


def _stage_shadow_draft(
    conn: sqlite3.Connection, job: sqlite3.Row, operator: str, reason: str
) -> dict[str, Any]:
    now = utc_now()
    conn.execute(
        """
        INSERT INTO shadow_release_drafts (job_id, reason, requested_by, requested_at)
        VALUES (?,?,?,?)
        ON CONFLICT(job_id) DO UPDATE SET
            reason = excluded.reason,
            requested_by = excluded.requested_by,
            requested_at = excluded.requested_at
        """,
        (int(job["id"]), reason, operator, now),
    )
    conn.execute(
        "INSERT INTO job_timeline (job_id, phase, message, at) VALUES (?,?,?,?)",
        (
            int(job["id"]),
            "影子量产草案",
            f"试铸耳标仍在，可出写入仅落影子草案：{reason}",
            now,
        ),
    )
    conn.commit()
    return shadow_draft_for(conn, int(job["id"])) or {}


def list_samples(
    conn: sqlite3.Connection, job_id: int | None = None
) -> list[dict[str, Any]]:
    """硬度页只报样检结果，不替库页放行；须显式带出试铸身份。"""
    sql_where = "WHERE s.job_id = ? " if job_id else ""
    rows = conn.execute(
        f"""
        SELECT s.*, j.job_code,
               CASE WHEN j.is_trial = 1 OR COALESCE(j.note, '') LIKE '%试铸%'
                    THEN 1 ELSE 0 END AS is_trial,
               j.status AS job_status,
               j.note AS job_note
        FROM hardness_samples s
        JOIN casting_jobs j ON j.id = s.job_id
        {sql_where}ORDER BY s.id DESC
        LIMIT 120
        """,
        ((job_id,) if job_id else ()),
    ).fetchall()
    items = [row_to_dict(r) for r in rows]  # type: ignore[misc]
    for item in items:
        trial = bool(int(item["is_trial"]))
        item["release_ok"] = (not trial) and item.get("job_status") == JOB_STATUS_RELEASE
        item["release_blocked_reason"] = (
            "试铸件：样检合格不等于可当量产出库" if trial else ""
        )
    return items


def take_sample(
    conn: sqlite3.Connection,
    *,
    sample_code: str,
    job_id: int,
    operator: str,
) -> dict[str, Any]:
    code = vld.lint_sample_code(require_non_empty(sample_code, "样号不能为空"))
    job = conn.execute(
        "SELECT * FROM casting_jobs WHERE id = ?", (job_id,)
    ).fetchone()
    if not job:
        raise RuleError("工单不存在")
    dup = conn.execute(
        "SELECT id FROM hardness_samples WHERE sample_code = ?", (code,)
    ).fetchone()
    if dup:
        raise RuleError("样号重复")
    now = utc_now()
    cur = conn.execute(
        """
        INSERT INTO hardness_samples
        (sample_code, job_id, taken_at, operator, result)
        VALUES (?,?,?,?, '待检')
        """,
        (code, job_id, now, operator),
    )
    conn.commit()
    row = conn.execute(
        "SELECT * FROM hardness_samples WHERE id = ?", (cur.lastrowid,)
    ).fetchone()
    return row_to_dict(row)  # type: ignore[return-value]


def record_result(
    conn: sqlite3.Connection,
    *,
    sample_id: int,
    shored_hb: float,
    passed: bool,
    operator: str,
) -> dict[str, Any]:
    hb = vld.check_hardness(require_positive(shored_hb, "硬度读数须为正"))
    row = conn.execute(
        "SELECT * FROM hardness_samples WHERE id = ?", (sample_id,)
    ).fetchone()
    if not row:
        raise RuleError("硬度样不存在")
    result = "合格" if passed else "不合格"
    now = utc_now()
    conn.execute(
        """
        UPDATE hardness_samples
        SET shored_hb = ?, result = ?, resulted_at = ?, operator = ?
        WHERE id = ?
        """,
        (hb, result, now, operator, sample_id),
    )
    conn.commit()
    return row_to_dict(
        conn.execute(
            "SELECT * FROM hardness_samples WHERE id = ?", (sample_id,)
        ).fetchone()
    )  # type: ignore[return-value]


def _release_gate(conn: sqlite3.Connection, job: sqlite3.Row) -> None:
    """量产合格的前置门禁；不含试铸身份判断。"""
    if job["status"] != JOB_STATUS_DEMOLD:
        raise RuleError("须先进入待脱模才可盖脱模合格")
    pending = conn.execute(
        """
        SELECT COUNT(*) FROM hardness_samples
        WHERE job_id = ? AND result = '待检'
        """,
        (int(job["id"]),),
    ).fetchone()[0]
    if pending:
        raise RuleError("硬度样未全部回传，禁止盖脱模合格")
    if int(job["hardness_prefilled"]):
        raise RuleError("存在未盖章的硬度预填")
    stamp = conn.execute(
        "SELECT * FROM release_stamps WHERE job_id = ?", (int(job["id"]),)
    ).fetchone()
    if not stamp or not int(stamp["vacuum_stamp"]) or not int(stamp["hardness_stamp"]):
        raise RuleError("出库戳记不完整：须同时具备真空与硬度双戳")


def try_mark_release(
    conn: sqlite3.Connection,
    job_id: int,
    operator: str,
    *,
    retail_ok: bool = False,
    clear_trial: bool = False,
    reason: str = "",
) -> dict[str, Any]:
    """库页可出写入的单一入口。

    - 无试铸身份：量产合格，CAS 推进。
    - 有试铸身份且未同时递交「清除试铸+量产宣告」：只落影子量产草案，正式栏不动。
    - 有试铸身份且明确宣告：门禁通过后在**同一数据库事务**内清试铸旗、摘试铸备注、
      改合格待出并清影子草案；任一步失败整单撤回。
    """
    from backend.casting import jobs as job_svc

    with _RELEASE_LOCK:
        began = False
        try:
            conn.execute("BEGIN IMMEDIATE")
            began = True
        except sqlite3.OperationalError:
            # 已在外层事务中（例如同进程调用），沿用该事务。
            began = False
        try:
            job = conn.execute(
                "SELECT * FROM casting_jobs WHERE id = ?", (job_id,)
            ).fetchone()
            if not job:
                raise RuleError("工单不存在")

            trial = has_trial_identity(job)
            # retail_ok 即「已确认这不是试铸」的显式宣告：同事务摘黄绳并升正。
            declare_retail = bool(retail_ok)

            if trial and not declare_retail:
                shadow = _stage_shadow_draft(
                    conn,
                    job,
                    operator,
                    reason=reason or "试铸件被要求写成可出，仅落影子量产草案",
                )
                return {
                    "job": job_svc.get_job(conn, job_id),
                    "shadow_draft": True,
                    "shadow": shadow,
                    "message": "试铸身份仍在：只进影子量产草案，正式量产栏维持试铸",
                }

            try:
                _release_gate(conn, job)
            except RuleError:
                if began:
                    conn.rollback()
                raise

            now = utc_now()
            if trial:
                note = _strip_trial_note(job["note"])
                cur = conn.execute(
                    """
                    UPDATE casting_jobs
                    SET status = ?, is_trial = 0, note = ?, updated_at = ?, operator = ?
                    WHERE id = ? AND status = ?
                      AND (is_trial = 1 OR COALESCE(note, '') LIKE '%试铸%')
                    """,
                    (JOB_STATUS_RELEASE, note, now, operator, job_id, JOB_STATUS_DEMOLD),
                )
            else:
                cur = conn.execute(
                    """
                    UPDATE casting_jobs
                    SET status = ?, updated_at = ?, operator = ?
                    WHERE id = ? AND status = ?
                    """,
                    (JOB_STATUS_RELEASE, now, operator, job_id, JOB_STATUS_DEMOLD),
                )
            if cur.rowcount != 1:
                if began:
                    conn.rollback()
                raise RuleError("工单已被他人改写，本次可出未落账")

            if trial:
                conn.execute(
                    "DELETE FROM shadow_release_drafts WHERE job_id = ?", (job_id,)
                )
            job_svc.append_timeline(
                conn,
                job_id,
                "合格待出",
                "试铸身份已清除并原子升正为量产合格" if trial else "脱模合格并进入待出库",
            )
            conn.commit()
            return {
                "job": job_svc.get_job(conn, job_id),
                "shadow_draft": False,
                "shadow": None,
                "message": "量产合格已落账" if trial else "合格待出",
            }
        except Exception:
            if began:
                try:
                    conn.rollback()
                except sqlite3.Error:
                    pass
            raise


def stamp_release(
    conn: sqlite3.Connection,
    job_id: int,
    *,
    vacuum: bool,
    hardness: bool,
    operator: str,
) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM release_stamps WHERE job_id = ?", (job_id,)
    ).fetchone()
    if not row:
        conn.execute("INSERT INTO release_stamps (job_id) VALUES (?)", (job_id,))
        row = conn.execute(
            "SELECT * FROM release_stamps WHERE job_id = ?", (job_id,)
        ).fetchone()
    now = utc_now()
    conn.execute(
        """
        UPDATE release_stamps
        SET vacuum_stamp = ?, hardness_stamp = ?, stamped_at = ?, operator = ?
        WHERE job_id = ?
        """,
        (
            1 if vacuum else int(row["vacuum_stamp"]),
            1 if hardness else int(row["hardness_stamp"]),
            now,
            operator,
            job_id,
        ),
    )
    conn.commit()
    return row_to_dict(
        conn.execute(
            "SELECT * FROM release_stamps WHERE job_id = ?", (job_id,)
        ).fetchone()
    )  # type: ignore[return-value]