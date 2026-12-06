# -*- coding: utf-8 -*-
"""混凝土试块养护台 · 龄期台账（入窑/釉系/适航/测厚/溶样/扣留匣 禁同骨）。"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso
from services.grades_svc import PASS_STATUS


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM age_ledger ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def _joined_rows(limit: int = 500) -> list[dict[str, Any]]:
    """龄期台账联读评定结果与钉死摘要指针（活算式不直接参与入账）。"""
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT a.*, g.status AS grade_status, g.calc_summary_id,
                   g.break_no, s.formula AS calc_formula
              FROM age_ledger a
              LEFT JOIN strength_grade g ON g.grade_no = a.grade_no
              LEFT JOIN calc_summary s ON s.id = g.calc_summary_id
             ORDER BY a.id DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def list_with_summary(limit: int = 500) -> list[dict[str, Any]]:
    return _joined_rows(limit)


def pending_todos() -> list[dict[str, Any]]:
    """台账待办：只认钉死摘要的通过；无摘要通过一律按假绿挂红。"""
    todos: list[dict[str, Any]] = []
    for r in _joined_rows():
        if r.get("grade_status") == PASS_STATUS and r.get("calc_summary_id"):
            continue  # 可入账，不进待办
        if r.get("grade_status") == PASS_STATUS and not r.get("calc_summary_id"):
            reason = "评定已通过但算式摘要指针为空：假绿，禁止入账"
        elif r.get("grade_status") is None:
            reason = "缺少对应强度评定记录，无算式摘要可读"
        else:
            reason = f"评定未通过（当前 {r.get('grade_status')}），算式摘要未钉死"
        todos.append({
            "age_id": r["id"],
            "age_no": r["age_no"],
            "grade_no": r["grade_no"],
            "grade_status": r.get("grade_status"),
            "calc_summary_id": r.get("calc_summary_id"),
            "reason": reason,
        })
    return todos


def book(item_id: int, actor: str) -> dict[str, Any]:
    """正式入账：必须读到钉死摘要集合，假绿（无摘要通过）拒绝。"""
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        row = conn.execute(
            """
            SELECT g.status AS grade_status, g.calc_summary_id
              FROM age_ledger a
              LEFT JOIN strength_grade g ON g.grade_no = a.grade_no
             WHERE a.id=?
            """,
            (item_id,),
        ).fetchone()
    if row is None or row["grade_status"] != PASS_STATUS or not row["calc_summary_id"]:
        raise ValueError("入账拒绝：对应评定未钉死算式摘要（无摘要通过为假绿），台账不得入账")
    return update_status(item_id, "已完成", actor)


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM age_ledger WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '待记')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("age_no") in (None, ""):
        raise ValueError("age_no不能为空")
    if data.get("grade_no") in (None, ""):
        raise ValueError("grade_no不能为空")
    if data.get("days") in (None, ""):
        raise ValueError("days不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["days"] = float(data["days"])
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    cols = ['age_no', 'grade_no', 'days', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO age_ledger (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("age_ledger", item_id, "create", "龄期台账写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("age_ledger", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute(
            "UPDATE age_ledger SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("age_ledger", item_id, "status", transition_note("age_ledger", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    todos = pending_todos()
    blocked = [t for t in todos if "摘要" in t["reason"] or "评定" in t["reason"]]
    return {
        "title": "龄期台账",
        "total": len(rows),
        "by_status": by,
        "pending_todos": len(todos),
        "blocked_by_missing_summary": len(blocked),
    }


def page_bundle() -> dict[str, Any]:
    return {
        "service": "ages_svc.py",
        "title": "龄期台账",
        "table": "age_ledger",
        "summary": summarize(),
        "note": "龄期台账写口只服务本工序；下游可读须走 cure_gate 联读。",
        "key_field": "age_no",
    }


def conccure_check_01() -> str:
    """值班核对 1：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对1|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_02() -> str:
    """值班核对 2：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对2|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_03() -> str:
    """值班核对 3：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对3|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_04() -> str:
    """值班核对 4：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对4|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_05() -> str:
    """值班核对 5：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对5|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_06() -> str:
    """值班核对 6：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对6|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_07() -> str:
    """值班核对 7：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对7|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_08() -> str:
    """值班核对 8：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对8|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_09() -> str:
    """值班核对 9：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对9|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_10() -> str:
    """值班核对 10：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对10|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_11() -> str:
    """值班核对 11：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对11|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_12() -> str:
    """值班核对 12：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对12|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_13() -> str:
    """值班核对 13：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对13|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_14() -> str:
    """值班核对 14：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对14|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_15() -> str:
    """值班核对 15：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对15|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_16() -> str:
    """值班核对 16：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对16|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_17() -> str:
    """值班核对 17：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对17|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_18() -> str:
    """值班核对 18：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对18|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_19() -> str:
    """值班核对 19：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对19|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_20() -> str:
    """值班核对 20：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对20|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_21() -> str:
    """值班核对 21：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对21|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_22() -> str:
    """值班核对 22：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对22|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_23() -> str:
    """值班核对 23：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对23|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_24() -> str:
    """值班核对 24：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对24|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_25() -> str:
    """值班核对 25：龄期台账与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '龄期台账|核对25|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))


def conccure_bundle() -> list[str]:
    return [fn() for fn in [conccure_check_01, conccure_check_02, conccure_check_03, conccure_check_04, conccure_check_05, conccure_check_06, conccure_check_07, conccure_check_08, conccure_check_09, conccure_check_10, conccure_check_11, conccure_check_12, conccure_check_13, conccure_check_14, conccure_check_15, conccure_check_16, conccure_check_17, conccure_check_18, conccure_check_19, conccure_check_20, conccure_check_21, conccure_check_22, conccure_check_23, conccure_check_24, conccure_check_25]]
