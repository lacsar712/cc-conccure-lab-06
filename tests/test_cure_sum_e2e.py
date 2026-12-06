# -*- coding: utf-8 -*-
"""端到端：强度评定→龄期台账→报告签发 全链经 HTTP 走通，且假绿处处被拒。"""
from __future__ import annotations

from conftest import calc_payload


PASS = "已完成"


def _token():
    from auth import login
    return login("dispatcher", "conccure")


def _post(path, body, token):
    from http_core import handle
    st, b, *_ = handle("POST", path, body, {}, {"X-Conccure-Token": token})
    return st, b


def _get(path, token):
    from http_core import handle
    st, b, *_ = handle("GET", path, None, {}, {"X-Conccure-Token": token})
    return st, b


def test_full_chain_over_http(lab):
    import json
    tok = _token()

    # 上游五页造数：破型 → 评定 → 龄期 → 报告
    lab.make_break("BREA-E1", field_no="FIEL-E1", kn=720.0)
    g = lab.make_grade("GRAD-E1", "BREA-E1")
    a = lab.make_age("AGE-E1", "GRAD-E1")
    r = lab.make_report("REPO-E1", "AGE-E1")

    # 1. 无摘要先挂红：台账待办含该龄期，门闩暴露假绿=0 但未通过在待办
    st, b = _get("/api/ages/pending", tok)
    assert st == 200
    todos = json.loads(b)["items"]
    assert [t for t in todos if t["age_no"] == "AGE-E1"]

    # 2. 空摘要通过被 HTTP 拒，通过条数不增
    st, b = _post(f"/api/grades/{g['id']}/approve", {}, tok)
    assert st == 400 and ("摘要" in b.decode() or "算式" in b.decode())

    # 3. 带齐摘要原子通过
    st, b = _post(
        f"/api/grades/{g['id']}/approve", {"calc_summary": calc_payload()}, tok
    )
    assert st == 200
    item = json.loads(b)["item"]
    assert item["status"] == PASS and item["calc_summary_id"]

    # 4. 摘要附页可查、不可变
    st, b = _get("/api/grades/summaries", tok)
    snaps = json.loads(b)["items"]
    assert len(snaps) == 1 and snaps[0]["formula"].startswith("mpa")

    # 5. 龄期台账联读到钉死摘要，待办清空，可入账
    st, b = _get("/api/ages/with-summary", tok)
    joined = {x["age_no"]: x for x in json.loads(b)["items"]}
    assert joined["AGE-E1"]["calc_summary_id"] == item["calc_summary_id"]
    st, b = _get("/api/ages/pending", tok)
    assert all(t["age_no"] != "AGE-E1" for t in json.loads(b)["items"])
    st, b = _post(f"/api/ages/{a['id']}/book", {}, tok)
    assert st == 200 and json.loads(b)["item"]["status"] == "已完成"

    # 6. 报告可签链成立并签发
    st, b = _get(f"/api/reports/{r['id']}/signable", tok)
    chain = json.loads(b)
    assert chain["signable"] is True and chain["calc_summary_id"]
    st, b = _post(f"/api/reports/{r['id']}/issue", {}, tok)
    assert st == 200 and json.loads(b)["item"]["status"] == "已签发"

    # 7. 门闩对账平衡
    st, b = _get("/api/gate/snapshot", tok)
    snap = json.loads(b)
    assert snap["summary_reconcile"]["balanced"] is True
    titles = {c["title"] for c in snap["readiness"]["checks"]}
    assert "calc_summary" in titles


def test_false_green_blocked_everywhere_over_http(lab):
    import json
    tok = _token()
    lab.make_break("BREA-E2")
    g = lab.make_grade("GRAD-E2", "BREA-E2")
    lab.make_age("AGE-E2", "GRAD-E2")
    r = lab.make_report("REPO-E2", "AGE-E2")

    # 旁路/半修：直接刷绿不钉摘要
    from db import connect, now_iso
    with connect() as conn:
        conn.execute(
            "UPDATE strength_grade SET status=?, calc_summary_id=NULL, updated_at=? WHERE id=?",
            (PASS, now_iso(), g["id"]),
        )
        conn.commit()

    # 门闩 triage 抓假绿
    st, b = _get("/api/gate/triage", tok)
    triage = json.loads(b)
    assert [i for i in triage["items"] if i["ref"] == "GRAD-E2" and i["kind"] == "摘要漏钉"]

    # 台账入账被拒
    age_id = None
    with connect() as conn:
        age_id = conn.execute("SELECT id FROM age_ledger WHERE age_no=?", ("AGE-E2",)).fetchone()["id"]
    st, b = _post(f"/api/ages/{age_id}/book", {}, tok)
    assert st == 400 and "摘要" in b.decode()

    # 报告不可签、签发被拒
    st, b = _get(f"/api/reports/{r['id']}/signable", tok)
    assert json.loads(b)["signable"] is False
    st, b = _post(f"/api/reports/{r['id']}/issue", {}, tok)
    assert st == 400 and "摘要" in b.decode()
