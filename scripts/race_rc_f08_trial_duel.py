#!/usr/bin/env python3
"""race_rc_f08_trial_duel.py — 两人同时把 RC-251130-T1 改成量产的对打脚本。

用法（在项目根目录）:
    PYTHONPATH=. python3 scripts/race_rc_f08_trial_duel.py            # 双零售宣告对打
    PYTHONPATH=. python3 scripts/race_rc_f08_trial_duel.py --mixed    # 量产宣告 vs 影子草案

脚本直接复位试铸工单、开两个线程同时打放行接口，并打印正式栏/影子栏
与指标台计数，供人工核对「无锁双双成功」与「两边混用」两类假绿。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests import rc_f08_common as C  # noqa: E402


def _login(api) -> dict:
    r = api.post("/api/login", json={"username": "cast01", "password": "cast01"})
    r.raise_for_status()
    return {"X-Token": r.json()["token"]}


def _hit(api, headers, retail_ok: bool):
    r = api.post(
        f"/api/qa/release/{C.TRIAL_JOB_ID}", headers=headers, json={"retail_ok": retail_ok}
    )
    return r.status_code, r.json() if r.headers.get("content-type", "").startswith("application/json") else r.text


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mixed", action="store_true", help="量产宣告 vs 影子草案混打")
    parser.add_argument("--rounds", type=int, default=5)
    args = parser.parse_args()

    from backend.main import app
    from fastapi.testclient import TestClient

    failures = 0
    with TestClient(app) as api:
        headers = _login(api)
        for i in range(args.rounds):
            C.reset_trial_job(C.main_conn())
            tasks = [
                lambda: _hit(api, headers, True),
                (lambda: _hit(api, headers, False)) if args.mixed else (lambda: _hit(api, headers, True)),
            ]
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(t) for t in tasks]
                outcomes = [f.result() for f in futures]

            conn = C.main_conn()
            job = conn.execute(
                "SELECT status, is_trial, note FROM casting_jobs WHERE id = ?", (C.TRIAL_JOB_ID,)
            ).fetchone()
            shadows = [dict(r) for r in C.shadow_rows(conn)]
            formal = [dict(r) for r in C.qualified_release_rows(conn)]
            wins = sum(1 for code, _ in outcomes if code == 200)
            print(json.dumps({
                "round": i + 1,
                "outcomes": outcomes,
                "wins_200": wins,
                "job": dict(job),
                "shadow_drafts": len(shadows),
                "formal_release_rows": [r["job_code"] for r in formal],
            }, ensure_ascii=False))

            if not args.mixed and wins > 1:
                print(f"  !! round {i+1}: 两个并发量产改写双双 200 —— 无锁双赢")
                failures += 1
            if args.mixed and wins > 1 and shadows and formal:
                print(f"  !! round {i+1}: 正式合格行与影子草案同时存在")
                failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
