# -*- coding: utf-8 -*-
"""争用：同破型双通过只一路；半修（只改 grades 状态）仍红；摘要指针跨表双写联查对账。"""
from __future__ import annotations

import threading

import pytest

from conftest import calc_payload


PASS = "已完成"


def test_concurrent_double_approve_only_one_wins(lab):
    lab.make_break("BREA-R1")
    g = lab.make_grade("GRAD-R1", "BREA-R1")
    from services import grades_svc

    errors: list[Exception] = []
    results: list[dict] = []
    barrier = threading.Barrier(2)

    def worker() -> None:
        try:
            try:
                barrier.wait()
            except threading.BrokenBarrierError:
                pass
            results.append(grades_svc.approve(g["id"], calc_payload(), "rater"))
        except Exception as e:  # 落败方必须拿到明确拒因
            errors.append(e)
        finally:
            barrier.abort()

    t1 = threading.Thread(target=worker)
    t2 = threading.Thread(target=worker)
    t1.start(); t2.start()
    t1.join(); t2.join()

    assert len(results) == 1, "同破型双通过只一路"
    assert len(errors) == 1
    assert "破型" in str(errors[0]) or "重复" in str(errors[0]) or "已" in str(errors[0])

    with lab.connect() as conn:
        row = conn.execute(
            "SELECT status, calc_summary_id FROM strength_grade WHERE id=?", (g["id"],)
        ).fetchone()
        snaps = conn.execute(
            "SELECT COUNT(*) AS c FROM calc_summary WHERE grade_id=?", (g["id"],)
        ).fetchone()["c"]
        passes = conn.execute(
            "SELECT COUNT(*) AS c FROM strength_grade WHERE break_no=? AND status=?",
            ("BREA-R1", PASS),
        ).fetchone()["c"]
    assert row["status"] == PASS and row["calc_summary_id"]
    assert snaps == 1, "落败请求不得留下第二份摘要"
    assert passes == 1


def test_two_grades_same_break_cannot_both_pass(lab):
    lab.make_break("BREA-R2")
    g1 = lab.make_grade("GRAD-R2A", "BREA-R2")
    g2 = lab.make_grade("GRAD-R2B", "BREA-R2")
    from services import grades_svc

    grades_svc.approve(g1["id"], calc_payload(), "rater")
    with pytest.raises(ValueError) as ei:
        grades_svc.approve(g2["id"], calc_payload(), "rater")
    assert "破型" in str(ei.value) or "重复" in str(ei.value)

    with lab.connect() as conn:
        passes = conn.execute(
            "SELECT COUNT(*) AS c FROM strength_grade WHERE break_no=? AND status=?",
            ("BREA-R2", PASS),
        ).fetchone()["c"]
    assert passes == 1
    assert not grades_svc.get_item(g2["id"]).get("calc_summary_id")


def test_half_fix_status_only_keeps_red(lab):
    """半修：只把 grades 状态改绿、不钉摘要 —— 假绿与争用红必须仍红。"""
    lab.make_break("BREA-R3")
    g = lab.make_grade("GRAD-R3", "BREA-R3")
    lab.make_age("AGE-R3", "GRAD-R3")
    from db import connect, now_iso
    from services import ages_svc, cure_gate

    with connect() as conn:
        conn.execute(
            "UPDATE strength_grade SET status=?, calc_summary_id=NULL, updated_at=? WHERE id=?",
            (PASS, now_iso(), g["id"]),
        )
        conn.commit()

    # 假绿红：门闩与龄期待办都要抓到
    assert [b for b in cure_gate.unpinned_passes() if b["grade_no"] == "GRAD-R3"]
    assert [t for t in ages_svc.pending_todos() if t["age_no"] == "AGE-R3"]


def test_cross_table_pointer_reconciliation(lab):
    """摘要指针跨表双写联查：grades 指针与 calc_summary.grade_id 账实相符。"""
    lab.make_break("BREA-R4")
    g = lab.make_grade("GRAD-R4", "BREA-R4")
    lab.make_age("AGE-R4", "GRAD-R4")
    from services import grades_svc, cure_gate

    out = grades_svc.approve(g["id"], calc_payload(), "rater")

    recon = cure_gate.reconcile_summary_pointers()
    assert recon["dangling"] == 0
    assert recon["unpinned_passes"] == 0
    assert recon["pinned"] >= 1

    # 联查能从龄期一路追到摘要快照
    with lab.connect() as conn:
        join_row = conn.execute(
            """
            SELECT a.age_no, g.grade_no, g.status AS grade_status, g.calc_summary_id,
                   s.formula, s.break_no
              FROM age_ledger a
              JOIN strength_grade g ON g.grade_no = a.grade_no
              JOIN calc_summary s ON s.id = g.calc_summary_id
             WHERE a.age_no = ?
            """,
            ("AGE-R4",),
        ).fetchone()
    assert join_row is not None
    assert join_row["calc_summary_id"] == out["calc_summary_id"]
    assert join_row["break_no"] == "BREA-R4"
    assert "mpa" in join_row["formula"]


def test_reconcile_detects_manually_broken_pointer(lab):
    lab.make_break("BREA-R5")
    g = lab.make_grade("GRAD-R5", "BREA-R5")
    from services import grades_svc, cure_gate

    grades_svc.approve(g["id"], calc_payload(), "rater")
    with lab.connect() as conn:
        conn.execute("UPDATE strength_grade SET calc_summary_id=NULL WHERE id=?", (g["id"],))
        conn.commit()

    recon = cure_gate.reconcile_summary_pointers()
    assert recon["unpinned_passes"] >= 1
    assert [x for x in recon["unpinned"] if x["grade_no"] == "GRAD-R5"]
