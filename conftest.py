# -*- coding: utf-8 -*-
"""仓库根 pytest 引导：把 backend 加入 sys.path，支持裸 pytest 调用。"""
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
