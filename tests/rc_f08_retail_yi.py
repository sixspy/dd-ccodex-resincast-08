"""失败测乙：影子量产草案与正式量产栏两边不得混用。

红因：试铸被写成可出时直接推进正式「合格待出」，既不落影子草案，也不把
指标台 / 工单对账 / 报表的合格块与影子草案分开，影子草案被误标成可出。
"""
from __future__ import annotations

from tests import rc_f08_common as C
from tests.test_smoke import _login, client  # noqa: F401


def _metrics(api, headers) -> dict:
    r = api.get("/api/metrics/summary", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_yi_trial_release_attempt_lands_in_shadow_not_release(client):
    """试铸被写成可出时只进影子量产草案，确认不是试铸才原子升正。"""
    C.reset_trial_job(C.main_conn())
    h = _login(client)
    assert _metrics(client, h)["tiles"]["合格待出"] == 1

    r = client.post(f"/api/qa/release/{C.TRIAL_JOB_ID}", headers=h)
    assert r.status_code == 200, r.text
    payload = r.json()
    assert payload.get("shadow_draft") is True, "试铸放行只允许落影子量产草案"

    job = client.get(f"/api/jobs/{C.TRIAL_JOB_ID}", headers=h).json()["job"]
    assert job["status"] == "待脱模", "正式量产栏须维持试铸，不得改成合格待出"
    assert int(job["is_trial"]) == 1
    assert C.TRIAL_NOTE in (job["note"] or "")

    shadows = C.shadow_rows(C.main_conn())
    assert [row["job_id"] for row in shadows] == [C.TRIAL_JOB_ID]


def test_yi_metrics_and_job_reconcile_do_not_mark_shadow_releasable(client):
    """指标台与工单对账时不得把影子草案误标成可出。"""
    C.reset_trial_job(C.main_conn())
    h = _login(client)
    client.post(f"/api/qa/release/{C.TRIAL_JOB_ID}", headers=h)

    after = _metrics(client, h)
    assert after["tiles"]["合格待出"] == 1, "影子草案不得进入指标台绿块"
    assert after["buckets"]["release_ready"] == 1

    listed = client.get("/api/jobs", params={"status": "合格待出"}, headers=h).json()["items"]
    assert all(j["job_code"] != C.TRIAL_CODE for j in listed), "工单对账把影子草案列成可出"

    detail = client.get(f"/api/jobs/{C.TRIAL_JOB_ID}", headers=h).json()
    assert detail["job"]["status"] == "待脱模"
    assert detail.get("shadow_draft") is not None, "影子草案须显式可见且不可当正式可出"

    rep = client.get("/api/reports/shift", headers=h).json()["report"]
    assert rep["summary"]["buckets"]["release_ready"] == 1
    assert rep["summary"]["trial_jobs"] >= 1


def test_yi_declared_retail_atomically_promotes_and_clears_shadow(client):
    """确认不是试铸后才原子升正；升正前正式量产栏维持试铸。"""
    C.reset_trial_job(C.main_conn())
    h = _login(client)
    # 先落一次影子草案。
    first = client.post(f"/api/qa/release/{C.TRIAL_JOB_ID}", headers=h)
    assert first.status_code == 200 and first.json().get("shadow_draft") is True
    assert C.shadow_rows(C.main_conn())

    promo = client.post(
        f"/api/qa/release/{C.TRIAL_JOB_ID}", headers=h, json={"retail_ok": True}
    )
    assert promo.status_code == 200, promo.text
    job = client.get(f"/api/jobs/{C.TRIAL_JOB_ID}", headers=h).json()["job"]
    assert job["status"] == "合格待出"
    assert int(job["is_trial"]) == 0
    assert C.TRIAL_NOTE not in (job["note"] or "")

    assert C.shadow_rows(C.main_conn()) == [], "升正后影子草案须清零"
    assert _metrics(client, h)["tiles"]["合格待出"] == 2
    rows = C.qualified_release_rows(C.main_conn())
    assert {r["job_code"] for r in rows} == {C.TRIAL_CODE, C.PRODUCTION_RELEASE_CODE}


def test_yi_retail_job_release_has_no_shadow_draft(client):
    """量产身份（无黄绳）放行不应产生影子草案。"""
    conn = C.main_conn()
    C.reset_trial_job(conn)
    h = _login(client)
    conn.execute(
        "UPDATE casting_jobs SET is_trial = 0, note = '' WHERE id = ?", (C.TRIAL_JOB_ID,)
    )
    conn.commit()
    r = client.post(f"/api/qa/release/{C.TRIAL_JOB_ID}", headers=h)
    assert r.status_code == 200, r.text
    assert r.json().get("shadow_draft") is not True
    job = client.get(f"/api/jobs/{C.TRIAL_JOB_ID}", headers=h).json()["job"]
    assert job["status"] == "合格待出"
    assert C.shadow_rows(conn) == []


def test_yi_retail_declaration_cannot_skip_hardness_gate(client):
    """量产宣告也不能绕过硬质门：门禁未过则整单撤回，试铸身份原样保留。"""
    C.reset_trial_job(C.main_conn())
    C.main_conn().execute(
        "UPDATE casting_jobs SET hardness_prefilled = 1 WHERE id = ?", (C.TRIAL_JOB_ID,)
    )
    C.main_conn().commit()
    h = _login(client)
    r = client.post(
        f"/api/qa/release/{C.TRIAL_JOB_ID}", headers=h, json={"retail_ok": True}
    )
    assert r.status_code == 400, "硬度门禁未过却整单升正"
    job = client.get(f"/api/jobs/{C.TRIAL_JOB_ID}", headers=h).json()["job"]
    assert job["status"] != "合格待出"
    assert int(job["is_trial"]) == 1 and C.TRIAL_NOTE in (job["note"] or "")
    assert C.shadow_rows(C.main_conn()) == [], "门禁未过时不应落影子草案"