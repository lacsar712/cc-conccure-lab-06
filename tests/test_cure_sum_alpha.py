# -*- coding: utf-8 -*-
"""甲路径：通过写口原子钉死算式摘要；断钉整笔回滚；指针空则通过不成立。"""
from __future__ import annotations

import pytest

from conftest import calc_payload


PASS = "已完成"


def _approved_count(lab) -> int:
    with lab.connect() as conn:
        return conn.execute(
            "SELECT COUNT(*) AS c FROM strength_grade WHERE status=?", (PASS,)
        ).fetchone()["c"]


def test_approve_writes_pass_and_pins_summary_atomically(lab):
    lab.make_break("BREA-A1")
    g = lab.make_grade("GRAD-A1", "BREA-A1")

    from services import grades_svc

    out = grades_svc.approve(g["id"], calc_payload(), "rater")

    # 通过态与摘要指针同一笔落库
    assert out["status"] == PASS
    assert out["calc_summary_id"], "结果行必须钉住算式摘要指针"
    with lab.connect() as conn:
        row = conn.execute(
            "SELECT status, calc_summary_id FROM strength_grade WHERE id=?", (g["id"],)
        ).fetchone()
        snap = conn.execute(
            "SELECT * FROM calc_summary WHERE id=?", (out["calc_summary_id"],)
        ).fetchone()
    assert row["status"] == PASS
    assert row["calc_summary_id"] == out["calc_summary_id"]
    assert snap is not None
    # 摘要内容与通过时的算式一致（不可变快照）
    assert "mpa = kn / 22.5" in snap["formula"]
    assert snap["grade_id"] == g["id"]
    assert snap["break_no"] == "BREA-A1"


def test_approve_without_summary_rejected_and_no_pass_row(lab):
    lab.make_break("BREA-A2")
    g = lab.make_grade("GRAD-A2", "BREA-A2")
    before = _approved_count(lab)

    from services import grades_svc

    # 空摘要 / 缺公式都必须拒
    for bad in (None, {}, {"formula": ""}, {"formula": "mpa = kn / 22.5"}):
        with pytest.raises(ValueError) as ei:
            grades_svc.approve(g["id"], bad, "rater")
        assert "摘要" in str(ei.value) or "算式" in str(ei.value)

    # 通过条数不增
    assert _approved_count(lab) == before
    cur = grades_svc.get_item(g["id"])
    assert cur["status"] != PASS
    assert not cur.get("calc_summary_id")

    # 拒因在评定详情可取
    detail = grades_svc.reject_reason(g["id"])
    assert detail and ("摘要" in detail or "算式" in detail)


def test_broken_pin_rolls_back_whole_approval(lab):
    lab.make_break("BREA-A3")
    g = lab.make_grade("GRAD-A3", "BREA-A3")
    before = _approved_count(lab)

    from services import grades_svc

    # 模拟“钉指针”阶段断钉：一旦回填非空摘要指针即由库层中止，
    # 验证通过态与摘要插入必须在同一事务里整笔回滚。
    with lab.connect() as conn:
        conn.execute(
            """
            CREATE TRIGGER trg_break_pin BEFORE UPDATE ON strength_grade
            WHEN NEW.calc_summary_id IS NOT NULL
            BEGIN SELECT RAISE(ABORT, 'simulated broken pin'); END
            """
        )
        conn.commit()

    with pytest.raises(Exception):
        grades_svc.approve(g["id"], calc_payload(), "rater")

    # 摘除断钉触发器，避免污染同库后续用例
    with lab.connect() as conn:
        conn.execute("DROP TRIGGER IF EXISTS trg_break_pin")
        conn.commit()

    # 整笔回滚：通过态不在、指针空、通过条数不增、无游离摘要
    assert _approved_count(lab) == before
    cur = grades_svc.get_item(g["id"])
    assert cur["status"] == "未评"
    assert not cur.get("calc_summary_id")
    with lab.connect() as conn:
        orphan = conn.execute("SELECT COUNT(*) AS c FROM calc_summary").fetchone()["c"]
    assert orphan == 0


def test_summary_snapshot_is_immutable(lab):
    lab.make_break("BREA-A4")
    g = lab.make_grade("GRAD-A4", "BREA-A4")
    from services import grades_svc

    payload = calc_payload()
    out = grades_svc.approve(g["id"], payload, "rater")
    sid = out["calc_summary_id"]

    # 物化后的快照不允许改写
    with pytest.raises(Exception):
        grades_svc.rewrite_summary(sid, {"formula": "tampered"}, "rater")

    with lab.connect() as conn:
        snap = conn.execute("SELECT formula FROM calc_summary WHERE id=?", (sid,)).fetchone()
    assert "tampered" not in snap["formula"]


def test_approve_via_http_rejects_empty_summary(lab):
    lab.make_break("BREA-A5")
    g = lab.make_grade("GRAD-A5", "BREA-A5")
    from http_core import handle
    from auth import login

    token = login("dispatcher", "conccure")
    headers = {"X-Conccure-Token": token}

    st, body, *_ = handle("POST", f"/api/grades/{g['id']}/approve", {}, {}, headers)
    assert st == 400
    assert "摘要" in body.decode("utf-8") or "算式" in body.decode("utf-8")

    st, body, *_ = handle(
        "POST", f"/api/grades/{g['id']}/approve", {"calc_summary": calc_payload()}, {}, headers
    )
    assert st == 200
    from services import grades_svc
    item = grades_svc.get_item(g["id"])
    assert item["status"] == PASS and item["calc_summary_id"]
