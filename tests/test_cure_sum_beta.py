# -*- coding: utf-8 -*-
"""乙路径：龄期台账只读钉死摘要集合；无摘要通过=假绿必须挂红；报告签发只看可签链。"""
from __future__ import annotations

import pytest

from conftest import calc_payload


PASS = "已完成"


def _raw_approve_without_summary(lab, grade_id: int):
    """复刻“半修/旁路”事故：只把 grades 刷成通过，不钉摘要指针（禁止的假绿）。"""
    from db import connect, now_iso

    with connect() as conn:
        conn.execute(
            "UPDATE strength_grade SET status=?, calc_summary_id=NULL, updated_at=? WHERE id=?",
            (PASS, now_iso(), grade_id),
        )
        conn.commit()


def test_age_ledger_reads_only_pinned_summaries(lab):
    lab.make_break("BREA-B1")
    g = lab.make_grade("GRAD-B1", "BREA-B1")
    lab.make_age("AGE-B1", "GRAD-B1")
    from services import grades_svc, ages_svc

    # 先挂红：没有任何钉摘要的通过，台账待办里必须含该龄期且原因指向摘要空
    todos = ages_svc.pending_todos()
    hit = [t for t in todos if t["age_no"] == "AGE-B1"]
    assert hit and ("摘要" in hit[0]["reason"] or "算式" in hit[0]["reason"])

    grades_svc.approve(g["id"], calc_payload(), "rater")

    # 升正后台账改读钉死摘要集合：待办移除，且能联读到摘要指针
    todos2 = ages_svc.pending_todos()
    assert all(t["age_no"] != "AGE-B1" for t in todos2)
    rows = ages_svc.list_with_summary()
    mine = [r for r in rows if r["age_no"] == "AGE-B1"]
    assert mine and mine[0]["calc_summary_id"]
    assert mine[0]["grade_status"] == PASS


def test_false_green_pass_without_summary_is_flagged(lab):
    lab.make_break("BREA-B2")
    g = lab.make_grade("GRAD-B2", "BREA-B2")
    lab.make_age("AGE-B2", "GRAD-B2")
    from services import ages_svc, cure_gate

    _raw_approve_without_summary(lab, g["id"])

    # ages 灯不得把无摘要通过刷成可入账假绿
    todos = ages_svc.pending_todos()
    hit = [t for t in todos if t["age_no"] == "AGE-B2"]
    assert hit, "无摘要通过必须挂红进待办"
    assert "摘要" in hit[0]["reason"] or "算式" in hit[0]["reason"]

    # 门闩联读同样判红
    bad = cure_gate.unpinned_passes()
    assert [b for b in bad if b["grade_no"] == "GRAD-B2"], "门闩必须暴露无摘要假绿"

    # 试图把该龄期入账（正式）必须被拒
    with pytest.raises(ValueError) as ei:
        ages_svc.book(_age_id(lab, "AGE-B2"), "ledger")
    assert "摘要" in str(ei.value) or "算式" in str(ei.value)


def _age_id(lab, age_no: str) -> int:
    with lab.connect() as conn:
        return conn.execute(
            "SELECT id FROM age_ledger WHERE age_no=?", (age_no,)
        ).fetchone()["id"]


def test_report_signable_chain_requires_pinned_summary(lab):
    lab.make_break("BREA-B3")
    g = lab.make_grade("GRAD-B3", "BREA-B3")
    lab.make_age("AGE-B3", "GRAD-B3")
    r = lab.make_report("REPO-B3", "AGE-B3")
    from services import grades_svc, reports_svc

    # 无钉摘要通过 -> 看不到可签链
    chain = reports_svc.signable_chain(r["id"])
    assert chain["signable"] is False
    assert any("摘要" in x or "算式" in x for x in chain["blockers"])

    grades_svc.approve(g["id"], calc_payload(), "rater")

    chain2 = reports_svc.signable_chain(r["id"])
    assert chain2["signable"] is True
    assert chain2["calc_summary_id"]
    assert chain2["grade_no"] == "GRAD-B3" and chain2["age_no"] == "AGE-B3"

    # 未在可签链上的报告禁止签发
    lab.make_break("BREA-B4")
    g4 = lab.make_grade("GRAD-B4", "BREA-B4")
    lab.make_age("AGE-B4", "GRAD-B4")
    r4 = lab.make_report("REPO-B4", "AGE-B4")
    _raw_approve_without_summary(lab, g4["id"])
    with pytest.raises(ValueError) as ei:
        reports_svc.issue(r4["id"], "issuer")
    assert "摘要" in str(ei.value) or "算式" in str(ei.value)


def test_live_formula_becomes_readonly_archive_after_approval(lab):
    lab.make_break("BREA-B5")
    g = lab.make_grade("GRAD-B5", "BREA-B5")
    from services import grades_svc

    out = grades_svc.approve(g["id"], calc_payload(), "rater")
    sid = out["calc_summary_id"]

    # 活算式在通过后降只读归档：再 approve 同一行不得产生第二份摘要/第二次通过
    with pytest.raises(ValueError):
        grades_svc.approve(g["id"], calc_payload({"formula": "mpa = kn / 20"}), "rater")
    with lab.connect() as conn:
        n = conn.execute(
            "SELECT COUNT(*) AS c FROM calc_summary WHERE grade_id=?", (g["id"],)
        ).fetchone()["c"]
    assert n == 1
