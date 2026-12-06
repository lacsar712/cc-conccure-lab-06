# -*- coding: utf-8 -*-
"""联读门闩 · 混凝土试块养护台。"""
from __future__ import annotations
from typing import Any
from db import connect

PASS_STATUS = "已完成"


def unpinned_passes() -> list[dict[str, Any]]:
    """假绿清单：通过态在而算式摘要指针空。"""
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT id, grade_no, break_no, status, calc_summary_id, updated_at
              FROM strength_grade
             WHERE status=? AND (calc_summary_id IS NULL OR calc_summary_id='')
             ORDER BY id
            """,
            (PASS_STATUS,),
        ).fetchall()
    return [dict(r) for r in rows]


def reconcile_summary_pointers() -> dict[str, Any]:
    """摘要指针跨表双写联查账实对账。"""
    with connect() as conn:
        unpinned = [
            dict(r) for r in conn.execute(
                """
                SELECT id, grade_no, break_no FROM strength_grade
                 WHERE status=? AND calc_summary_id IS NULL
                """,
                (PASS_STATUS,),
            ).fetchall()
        ]
        dangling_rows = conn.execute(
            """
            SELECT g.id, g.grade_no, g.calc_summary_id FROM strength_grade g
             LEFT JOIN calc_summary s ON s.id = g.calc_summary_id
             WHERE g.calc_summary_id IS NOT NULL AND s.id IS NULL
            """
        ).fetchall()
        dangling = [dict(r) for r in dangling_rows]
        pinned = conn.execute(
            "SELECT COUNT(*) AS c FROM strength_grade "
            "WHERE status=? AND calc_summary_id IS NOT NULL",
            (PASS_STATUS,),
        ).fetchone()["c"]
        summaries = conn.execute("SELECT COUNT(*) AS c FROM calc_summary").fetchone()["c"]
    return {
        "pinned": pinned,
        "unpinned_passes": len(unpinned),
        "unpinned": unpinned,
        "dangling": len(dangling),
        "dangling_pointers": dangling,
        "calc_summaries": summaries,
        "balanced": not unpinned and not dangling,
    }


def _summary_checks() -> list[dict[str, Any]]:
    recon = reconcile_summary_pointers()
    return [
        {
            "title": "grades",
            "ok": recon["unpinned_passes"] == 0,
            "detail": (
                f"通过 {recon['pinned'] + recon['unpinned_passes']} 条，"
                f"钉摘要 {recon['pinned']} 条，无摘要假绿 {recon['unpinned_passes']} 条"
            ),
        },
        {
            "title": "calc_summary",
            "ok": recon["dangling"] == 0,
            "detail": f"物化摘要 {recon['calc_summaries']} 份，悬空指针 {recon['dangling']} 个",
        },
    ]


def snapshot(ref: str = "") -> dict[str, Any]:
    with connect() as conn:
        packs = {
        "casts": conn.execute("SELECT * FROM cast_batch ORDER BY id DESC LIMIT 8").fetchall(),
        "demolds": conn.execute("SELECT * FROM demold_mark ORDER BY id DESC LIMIT 8").fetchall(),
        "pools": conn.execute("SELECT * FROM std_pool ORDER BY id DESC LIMIT 8").fetchall(),
        "fields": conn.execute("SELECT * FROM field_cure ORDER BY id DESC LIMIT 8").fetchall(),
        "breaks": conn.execute("SELECT * FROM break_test ORDER BY id DESC LIMIT 8").fetchall(),
        "grades": conn.execute("SELECT * FROM strength_grade ORDER BY id DESC LIMIT 8").fetchall(),
        "ages": conn.execute("SELECT * FROM age_ledger ORDER BY id DESC LIMIT 8").fetchall(),
        "reports": conn.execute("SELECT * FROM report_issue ORDER BY id DESC LIMIT 8").fetchall(),
        }
    out = {k: [dict(r) for r in rows] for k, rows in packs.items()}
    checks = []
    for k, rows in out.items():
        ok = bool(rows)
        checks.append({
            "title": k,
            "ok": ok,
            "detail": ("已有记录" if ok else "尚无记录") + (f" · 引用={ref}" if ref else ""),
        })
    # 算式摘要钉死门闩并入联读就绪检查
    checks.extend(_summary_checks())
    from services.rules import rules_bundle
    return {
        "ref": ref,
        "pages": out,
        "rules": rules_bundle(),
        "readiness": {
            "summary_zh": "联读齐套概览（通过须钉死算式摘要，无摘要通过判假绿）",
            "checks": checks,
        },
        "summary_reconcile": reconcile_summary_pointers(),
    }


def triage() -> dict[str, Any]:
    items = []
    snap = snapshot()
    for c in snap["readiness"]["checks"]:
        if not c["ok"]:
            items.append({"kind": "缺册", "ref": c["title"], "text": c["detail"]})
    # 假绿逐条挂红，评定列表/算式附页/台账待办同拒
    for bad in unpinned_passes():
        items.append({
            "kind": "摘要漏钉",
            "ref": bad["grade_no"],
            "text": f"通过态在而算式摘要指针空（破型 {bad['break_no']}）：通过不成立",
        })
    recon = reconcile_summary_pointers()
    for d in recon["dangling_pointers"]:
        items.append({
            "kind": "悬空指针",
            "ref": d["grade_no"],
            "text": f"摘要指针 {d['calc_summary_id']} 查无快照，账实不符",
        })
    from services.rules import all_rule_entries
    for e in all_rule_entries():
        if e.get("status") in {"草稿", "试焙", "试煮", "试凝", "试拆", "试配", "失败"}:
            items.append({"kind": "规则提示", "ref": e["slug"], "text": e["hint"]})
    return {"count": len(items), "items": items}


def board() -> dict[str, Any]:
    t = triage()
    from services.rules import rules_bundle
    return {"title": '混凝土试块养护台', "triage": t, "chain": '试块浇筑 → 拆模编号 → 标养入池 → 同条件养护 → 抗压破型 → 强度评定 → 龄期台账 → 报告签发', "rules": rules_bundle()}
