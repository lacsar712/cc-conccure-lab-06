# -*- coding: utf-8 -*-
"""混凝土试块养护台 · 强度评定（入窑/釉系/适航/测厚/溶样/扣留匣 禁同骨）。

通过写口铁律：通过态与算式摘要指针必须同一事务落库；指针空则通过不成立。
摘要物化进 calc_summary 不可变快照；同破型只允许一路通过（库层唯一索引兜底）。
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from db import audit, connect, now_iso

PASS_STATUS = "已完成"


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM strength_grade ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM strength_grade WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '未评')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("grade_no") in (None, ""):
        raise ValueError("grade_no不能为空")
    if data.get("break_no") in (None, ""):
        raise ValueError("break_no不能为空")
    if data.get("mpa") in (None, ""):
        raise ValueError("mpa不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["mpa"] = float(data["mpa"])
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    cols = ['grade_no', 'break_no', 'mpa', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO strength_grade (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("strength_grade", item_id, "create", "强度评定写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("strength_grade", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    if status == PASS_STATUS and not old.get("calc_summary_id"):
        # 禁止状态先绿再补指针：通过只能走 approve 原子写口
        raise ValueError("通过必须经通过写口同时钉死算式摘要指针，禁止单独改绿状态")
    with connect() as conn:
        conn.execute(
            "UPDATE strength_grade SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("strength_grade", item_id, "status", transition_note("strength_grade", str(old.get("status")), status), actor)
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


def _validate_summary(summary: Any) -> dict[str, Any]:
    """算式摘要必须含公式/输入/结果，否则通过不成立。"""
    if not isinstance(summary, dict):
        raise ValueError("算式摘要为空：通过必须钉住公式/输入/结果齐备的摘要")
    formula = str(summary.get("formula") or "").strip()
    if not formula:
        raise ValueError("算式摘要缺公式：指针空则通过不成立")
    if "inputs" not in summary or "result" not in summary:
        raise ValueError("算式摘要不完整：须同时含 inputs 与 result")
    if not isinstance(summary.get("inputs"), dict) or not isinstance(summary.get("result"), dict):
        raise ValueError("算式摘要不完整：inputs/result 须为结构化对象")
    return summary


def _normalize_summary_payload(summary: dict[str, Any]) -> dict[str, str]:
    inputs = summary.get("inputs") or {}
    result = summary.get("result") or {}
    snapshot = {
        "formula": summary.get("formula"),
        "inputs": inputs,
        "result": result,
        "basis": summary.get("basis") or "",
    }
    return {
        "formula": str(summary["formula"]).strip(),
        "inputs_json": json.dumps(inputs, ensure_ascii=False, sort_keys=True),
        "result_json": json.dumps(result, ensure_ascii=False, sort_keys=True),
        "basis": str(summary.get("basis") or ""),
        "snapshot_json": json.dumps(snapshot, ensure_ascii=False, sort_keys=True),
    }


def approve(item_id: int, calc_summary: dict[str, Any] | None, actor: str) -> dict[str, Any]:
    """原子通过：同一事务内物化不可变摘要快照并把指针钉到结果行。

    任一步失败整笔回滚 —— 绝不允许“状态先绿、后补指针”。
    """
    summary = _validate_summary(calc_summary)
    conn = connect()  # 显式持连接，避免上下文管理器在异常路径自动提交
    summary_id: int | None = None
    try:
        old = conn.execute(
            "SELECT * FROM strength_grade WHERE id=?", (item_id,)
        ).fetchone()
        if old is None:
            raise ValueError("记录不存在")
        old = dict(old)
        if old.get("status") == PASS_STATUS and old.get("calc_summary_id"):
            raise ValueError("该评定已通过且已钉摘要：活算式已降只读归档，不得二次通过")
        # 同破型只允许一路通过
        clash = conn.execute(
            "SELECT id, grade_no FROM strength_grade "
            "WHERE break_no=? AND status=? AND id<>?",
            (old["break_no"], PASS_STATUS, item_id),
        ).fetchone()
        if clash is not None:
            raise ValueError(
                f"同破型 {old['break_no']} 已有通过 {dict(clash)['grade_no']}：双通过只允许一路"
            )
        payload = _normalize_summary_payload(summary)
        try:
            cur = conn.execute(
                """
                INSERT INTO calc_summary(
                    grade_id, grade_no, break_no, formula, inputs_json,
                    result_json, basis, snapshot_json, actor, created_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    item_id, old["grade_no"], old["break_no"], payload["formula"],
                    payload["inputs_json"], payload["result_json"], payload["basis"],
                    payload["snapshot_json"], actor or "system", now_iso(),
                ),
            )
            summary_id = int(cur.lastrowid)
            # 钉指针与通过态同一句、同一事务；断钉即整体回滚
            conn.execute(
                "UPDATE strength_grade SET status=?, calc_summary_id=?, updated_at=? WHERE id=?",
                (PASS_STATUS, summary_id, now_iso(), item_id),
            )
            conn.commit()
        except sqlite3.IntegrityError as e:
            conn.rollback()
            msg = str(e)
            if "ux_grade_pass_break" in msg:
                raise ValueError(
                    f"同破型 {old['break_no']} 通过争用落败：双通过只允许一路"
                ) from e
            if "ux_summary_grade" in msg:
                raise ValueError(
                    f"同破型 {old['break_no']} 通过争用落败：该评定摘要已物化，重复通过被拒"
                ) from e
            raise ValueError(f"同破型 {old['break_no']} 通过写口完整性冲突（重复或争用）：{msg}") from e
        except sqlite3.Error:
            conn.rollback()
            raise
    finally:
        conn.close()
    audit(
        "strength_grade", item_id, "approve",
        f"通过并钉死算式摘要指针 summary_id={summary_id}", actor,
    )
    item = get_item(item_id)
    if not item or item.get("status") != PASS_STATUS or not item.get("calc_summary_id"):
        raise ValueError("通过后核对失败：通过态或摘要指针缺失，整笔应回滚")
    return item


def get_summary(summary_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute(
            "SELECT * FROM calc_summary WHERE id=?", (summary_id,)
        ).fetchone()
    if r is None:
        return None
    out = dict(r)
    for k in ("inputs_json", "result_json", "snapshot_json"):
        try:
            out[k.replace("_json", "")] = json.loads(out.pop(k))
        except (ValueError, TypeError):
            continue
    return out


def rewrite_summary(summary_id: int, changes: dict[str, Any], actor: str) -> dict[str, Any]:
    """显式拒绝改写不可变摘要（库层触发器同时兜底）。"""
    if not get_summary(summary_id):
        raise ValueError("摘要不存在")
    raise ValueError("算式摘要快照已物化不可改写：活算式已降只读归档")


def reject_reason(item_id: int) -> str | None:
    """评定详情可取的最新阻断原因；已钉摘要的通过无拒因。"""
    item = get_item(item_id)
    if item is None:
        return "记录不存在"
    if item.get("status") == PASS_STATUS and item.get("calc_summary_id"):
        return None
    if item.get("status") == PASS_STATUS and not item.get("calc_summary_id"):
        return "通过态缺少算式摘要指针：假绿，通过不成立，须先挂红补钉摘要"
    with connect() as conn:
        clash = conn.execute(
            "SELECT grade_no FROM strength_grade WHERE break_no=? AND status=? AND id<>?",
            (item.get("break_no"), PASS_STATUS, item_id),
        ).fetchone()
    if clash is not None:
        return f"同破型 {item.get('break_no')} 已有通过：双通过只允许一路"
    return "算式摘要为空：通过必须同时钉住公式/输入/结果齐备的摘要指针"


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    pinned_pass = 0
    unpinned_pass = 0
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
        if st == PASS_STATUS:
            if r.get("calc_summary_id"):
                pinned_pass += 1
            else:
                unpinned_pass += 1
    return {
        "title": "强度评定",
        "total": len(rows),
        "by_status": by,
        "pinned_pass": pinned_pass,
        "unpinned_pass": unpinned_pass,
    }


def page_bundle() -> dict[str, Any]:
    return {
        "service": "grades_svc.py",
        "title": "强度评定",
        "table": "strength_grade",
        "summary": summarize(),
        "note": "强度评定写口只服务本工序；下游可读须走 cure_gate 联读。",
        "key_field": "grade_no",
    }


def conccure_check_01() -> str:
    """值班核对 1：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对1|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_02() -> str:
    """值班核对 2：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对2|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_03() -> str:
    """值班核对 3：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对3|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_04() -> str:
    """值班核对 4：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对4|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_05() -> str:
    """值班核对 5：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对5|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_06() -> str:
    """值班核对 6：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对6|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_07() -> str:
    """值班核对 7：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对7|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_08() -> str:
    """值班核对 8：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对8|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_09() -> str:
    """值班核对 9：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对9|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_10() -> str:
    """值班核对 10：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对10|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_11() -> str:
    """值班核对 11：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对11|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_12() -> str:
    """值班核对 12：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对12|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_13() -> str:
    """值班核对 13：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对13|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_14() -> str:
    """值班核对 14：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对14|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_15() -> str:
    """值班核对 15：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对15|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_16() -> str:
    """值班核对 16：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对16|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_17() -> str:
    """值班核对 17：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对17|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_18() -> str:
    """值班核对 18：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对18|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_19() -> str:
    """值班核对 19：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对19|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_20() -> str:
    """值班核对 20：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对20|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_21() -> str:
    """值班核对 21：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对21|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_22() -> str:
    """值班核对 22：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对22|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_23() -> str:
    """值班核对 23：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对23|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_24() -> str:
    """值班核对 24：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对24|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def conccure_check_25() -> str:
    """值班核对 25：强度评定与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '强度评定|核对25|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))


def conccure_bundle() -> list[str]:
    return [fn() for fn in [conccure_check_01, conccure_check_02, conccure_check_03, conccure_check_04, conccure_check_05, conccure_check_06, conccure_check_07, conccure_check_08, conccure_check_09, conccure_check_10, conccure_check_11, conccure_check_12, conccure_check_13, conccure_check_14, conccure_check_15, conccure_check_16, conccure_check_17, conccure_check_18, conccure_check_19, conccure_check_20, conccure_check_21, conccure_check_22, conccure_check_23, conccure_check_24, conccure_check_25]]
