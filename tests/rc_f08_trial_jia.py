"""失败测甲：报表/指标正式合格块不得把试铸件计成量产合格。

红因：放行链路不核验 is_trial 与「试铸」备注，对 RC-251130-T1 调用放行
即把它推进「合格待出」；报表服务的合格块与指标台绿块同时 +1。
"""
from __future__ import annotations

from tests import rc_f08_common as C
from tests.test_smoke import _login, client  # noqa: F401


def _metrics(api, headers) -> dict:
    r = api.get("/api/metrics/summary", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _assert_not_formal_release(api, headers) -> None:
    job = api.get(f"/api/jobs/{C.TRIAL_JOB_ID}", headers=headers).json()["job"]
    assert job["status"] != "合格待出", "试铸身份仍在时不得出现量产合格"
    assert int(job["is_trial"]) == 1 or C.TRIAL_NOTE in (job["note"] or "")
    assert all(
        row["job_code"] != C.TRIAL_CODE
        for row in C.qualified_release_rows(C.main_conn())
    )


def test_jia_metrics_do_not_count_trial_as_release_ready(client):
    """指标台「合格待出」绿块在试铸身份仍在时不得加一。"""
    C.reset_trial_job(C.main_conn())
    h = _login(client)
    before = _metrics(client, h)
    assert before["tiles"]["合格待出"] == C.qualified_release_count(C.main_conn()) == 1
    assert before["buckets"]["release_ready"] == 1

    demold = client.get("/api/jobs", params={"status": "待脱模"}, headers=h)
    assert demold.status_code == 200
    assert C.TRIAL_CODE in {j["job_code"] for j in demold.json()["items"]}

    # 对试铸件发起「可出」写入：无论走整单撤回还是影子草案，正式栏都不得出现量产合格。
    rel = client.post(f"/api/qa/release/{C.TRIAL_JOB_ID}", headers=h)
    if rel.status_code == 200:
        assert rel.json().get("shadow_draft") is True, (
            "试铸被写成可出却直接进入正式量产合格："
            f"{rel.json().get('job', {}).get('status')}"
        )
    elif rel.status_code == 400:
        assert "试铸" in rel.json().get("error", "") or "量产" in rel.json().get("error", "")
    else:
        raise AssertionError(f"放行门禁返回意外状态 {rel.status_code}: {rel.text}")

    _assert_not_formal_release(client, h)
    after = _metrics(client, h)
    assert after["tiles"]["合格待出"] == 1, "试铸身份仍在时合格待出不得加一"
    assert after["buckets"]["release_ready"] == C.qualified_release_count(C.main_conn())


def test_jia_retail_upgrade_requires_declared_retail(client):
    """库页把试铸升正前必须先显式宣告量产；正式量产合格行零改。"""
    C.reset_trial_job(C.main_conn())
    h = _login(client)

    # 未显式宣告量产 → 只允许影子草案或整单撤回，测试旗/备注一律不动。
    r = client.post(
        f"/api/qa/release/{C.TRIAL_JOB_ID}", headers=h, json={"retail_ok": False}
    )
    assert r.status_code in (200, 400), r.text
    if r.status_code == 200:
        assert r.json().get("shadow_draft") is True
    job = client.get(f"/api/jobs/{C.TRIAL_JOB_ID}", headers=h).json()["job"]
    assert job["status"] != "合格待出"
    assert int(job["is_trial"]) == 1
    assert C.TRIAL_NOTE in (job["note"] or "")

    # 显式宣告量产：同一事务里试铸旗清除、备注摘除黄绳，之后才允许量产合格。
    r2 = client.post(
        f"/api/qa/release/{C.TRIAL_JOB_ID}", headers=h, json={"retail_ok": True}
    )
    assert r2.status_code == 200, r2.text
    job2 = client.get(f"/api/jobs/{C.TRIAL_JOB_ID}", headers=h).json()["job"]
    assert job2["status"] == "合格待出"
    assert int(job2["is_trial"]) == 0, "升正必须与合格标记同事务清试铸旗"
    assert C.TRIAL_NOTE not in (job2["note"] or ""), "升正不得把试铸备注留在工单抬头"

    # 升正后合格待出只计一次，原量产合格行 RC-251125-07 未被误改。
    assert _metrics(client, h)["tiles"]["合格待出"] == 2
    rows = C.qualified_release_rows(C.main_conn())
    assert {r["job_code"] for r in rows} == {C.TRIAL_CODE, C.PRODUCTION_RELEASE_CODE}
    keep = next(r for r in rows if r["job_code"] == C.PRODUCTION_RELEASE_CODE)
    assert int(keep["is_trial"]) == 0 and keep["status"] == "合格待出"


def test_jia_trial_note_alone_blocks_formal_release(client):
    """只靠试铸备注（黄绳）也算试铸身份：备注仍在工单抬头时绿块应空着。"""
    C.reset_trial_job(C.main_conn(), is_trial=0, note=C.TRIAL_NOTE)
    h = _login(client)
    assert _metrics(client, h)["tiles"]["合格待出"] == 1

    r = client.post(f"/api/qa/release/{C.TRIAL_JOB_ID}", headers=h, json={"retail_ok": False})
    assert r.status_code in (200, 400), r.text
    if r.status_code == 200:
        assert r.json().get("shadow_draft") is True
    job = client.get(f"/api/jobs/{C.TRIAL_JOB_ID}", headers=h).json()["job"]
    assert job["status"] != "合格待出"
    assert _metrics(client, h)["tiles"]["合格待出"] == 1, "试铸备注还在工单抬头时绿块应空着"


def test_jia_hardness_pass_is_not_output_approval(client):
    """硬度样本已合格 ≠ 这件可以当量产出库。"""
    C.reset_trial_job(C.main_conn())
    h = _login(client)
    samples = client.get("/api/qa/samples", params={"job_id": C.TRIAL_JOB_ID}, headers=h).json()
    assert samples["items"], "夹具应已提供合格硬度样"
    assert all(s["result"] == "合格" for s in samples["items"])
    # 硬度页的数据须自带试铸身份与「非量产出库」提示，不能把合格样冒充放行。
    assert all(int(s.get("is_trial", 0)) == 1 for s in samples["items"])
    assert all(s.get("release_ok") is not True for s in samples["items"])

    r = client.post(f"/api/qa/release/{C.TRIAL_JOB_ID}", headers=h, json={"retail_ok": False})
    assert r.status_code in (200, 400), r.text
    if r.status_code == 200:
        assert r.json().get("shadow_draft") is True
    assert client.get(f"/api/jobs/{C.TRIAL_JOB_ID}", headers=h).json()["job"]["status"] != "合格待出"


def test_jia_report_service_qualified_block(client):
    """报表服务的合格块不得把试铸计入正式合格待出。"""
    C.reset_trial_job(C.main_conn())
    h = _login(client)
    client.post(f"/api/qa/release/{C.TRIAL_JOB_ID}", headers=h, json={"retail_ok": False})
    rep = client.get("/api/reports/shift", headers=h).json()["report"]
    summary = rep["summary"]
    assert summary["buckets"]["release_ready"] == 1
    assert summary["trial_jobs"] >= 1
    assert summary["buckets"]["release_ready"] == C.qualified_release_count(C.main_conn())


def test_jia_handbook_and_inventory_pages_hold_trial_line(client):
    """须知页须写明试铸不得出厂；料桶不得因试铸写成可出而扣量产料。"""
    conn = C.main_conn()
    C.reset_trial_job(conn)
    h = _login(client)
    hand = client.get("/api/handbook", headers=h).json()["sections"]
    text = "\n".join(s["body"] for s in hand)
    assert "试铸" in text and "不得出厂" in text, "须知页缺试铸不得出厂的硬约束"

    before = C.pail_remain(conn)
    client.post(f"/api/qa/release/{C.TRIAL_JOB_ID}", headers=h, json={"retail_ok": False})
    after = C.pail_remain(conn)
    assert after == before, "试铸被写成可出时料桶扣了量产料"