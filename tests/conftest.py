# -*- coding: utf-8 -*-
"""功能题测试共用夹具：隔离 sqlite 库 + 主链造数。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


def _reset_db_state(tmp_path: Path) -> None:
    """每个用例独立库：重绑定 db.DB_PATH 并清掉 sqlite 按路径缓存的连接。"""
    import db

    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db.DATA = data_dir
    db.DB_PATH = data_dir / "conccure.sqlite3"


@pytest.fixture()
def lab(tmp_path, monkeypatch):
    monkeypatch.setenv("CONCCURE_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("LAB_FRONTEND", str(BACKEND.parent / "frontend"))
    _reset_db_state(tmp_path)
    from seed import seed_data
    from db import connect, ensure_db

    seed_data()
    ensure_db()

    class _Lab:
        def connect(self):
            return connect()

        def make_break(self, break_no: str, field_no: str = "FIEL-X", kn: float = 720.0):
            from services import breaks_svc
            return breaks_svc.create_item(
                {"break_no": break_no, "field_no": field_no, "kn": kn, "status": "未记"},
                "tester",
            )

        def make_grade(self, grade_no: str, break_no: str, mpa: float = 32.5, status: str = "未评"):
            from services import grades_svc
            return grades_svc.create_item(
                {"grade_no": grade_no, "break_no": break_no, "mpa": mpa, "status": status},
                "rater",
            )

        def make_age(self, age_no: str, grade_no: str, days: float = 28.0, status: str = "待记"):
            from services import ages_svc
            return ages_svc.create_item(
                {"age_no": age_no, "grade_no": grade_no, "days": days, "status": status},
                "ledger",
            )

        def make_report(self, report_no: str, age_no: str, doc_code: str = "DOC-X", status: str = "草稿"):
            from services import reports_svc
            return reports_svc.create_item(
                {"report_no": report_no, "age_no": age_no, "doc_code": doc_code, "status": status},
                "issuer",
            )

    return _Lab()


def calc_payload(extra: dict | None = None) -> dict:
    """一份完整算式摘要负载（公式/输入/结果齐备）。"""
    base = {
        "formula": "mpa = kn / 22.5",
        "inputs": {"kn": 720.0, "area_mm2": 22500.0},
        "result": {"mpa": 32.0},
        "basis": "GB/T 50081 抗压破型算式",
    }
    if extra:
        base.update(extra)
    return base
