"""争用失败测：两人同时把试铸件改成量产，无锁不得双双成功。

红因：放行动作直接 UPDATE status，无锁、无行级 CAS，两个并发请求
都能读到「试铸待脱模」并各自推进成功，第二次把痕迹留在原处。
"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

from tests import rc_f08_common as C
from tests.test_smoke import _login, client  # noqa: F401


def _attempt(api, headers, *, retail_ok: bool) -> tuple[int, dict]:
    r = api.post(
        f"/api/qa/release/{C.TRIAL_JOB_ID}", headers=headers, json={"retail_ok": retail_ok}
    )
    try:
        body = r.json()
    except Exception:  # noqa: BLE001
        body = {"raw": r.text}
    return r.status_code, body


def test_tag_race_dual_retail_attempts_no_both_success(client):
    """两个并发请求都递交 clear_trial+retail_ok，至多一个升正。"""
    C.reset_trial_job(C.main_conn())
    h = _login(client)
    started = threading.Barrier(2)

    def worker(worker_no: int) -> tuple[int, dict]:
        started.wait(timeout=5)
        return _attempt(client, h, retail_ok=True)

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(worker, (1, 2)))

    wins = [o for o in outcomes if o[0] == 200]
    assert len(wins) <= 1, f"两人同时把试铸改成量产且无锁双双成功：{outcomes}"

    conn = C.main_conn()
    rows = C.qualified_release_rows(conn)
    assert sum(1 for r in rows if r["job_code"] == C.TRIAL_CODE) <= 1
    job = conn.execute(
        "SELECT status, is_trial, note FROM casting_jobs WHERE id = ?", (C.TRIAL_JOB_ID,)
    ).fetchone()
    # 升正成功的那一侧必须清掉试铸身份；失败侧不得留下半套标记。
    assert job["status"] != "合格待出" or (int(job["is_trial"]) == 0 and C.TRIAL_NOTE not in (job["note"] or ""))

    # 正式合格行不得因争用重复计数。
    assert C.qualified_release_count(conn) <= 2


def test_tag_race_mixed_retail_attempts_exclusive(client):
    """一个宣告量产、一个只落影子草案：不得一边正式可出、一边又留影子。"""
    C.reset_trial_job(C.main_conn())
    h = _login(client)
    started = threading.Barrier(2)

    def retail() -> tuple[int, dict]:
        started.wait(timeout=5)
        return _attempt(client, h, retail_ok=True)

    def shadow() -> tuple[int, dict]:
        started.wait(timeout=5)
        return _attempt(client, h, retail_ok=False)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(retail)
        f2 = pool.submit(shadow)
        outcomes = [f1.result(), f2.result()]

    conn = C.main_conn()
    job = conn.execute(
        "SELECT status, is_trial, note FROM casting_jobs WHERE id = ?", (C.TRIAL_JOB_ID,)
    ).fetchone()
    formal = job["status"] == "合格待出" and int(job["is_trial"]) == 0
    shadows = C.shadow_rows(conn)
    # 两边不得混用：要么正式升正且无影子草案，要么维持试铸+影子草案。
    assert not (formal and shadows), "正式量产合格行与影子草案同时存在，两边混用"
    assert formal or C.TRIAL_NOTE in (job["note"] or "")