# -*- coding: utf-8 -*-
"""摘要钉死并发双请求脚本。

起一个隔离库的真实 HTTP 服务，对同一条强度评定并发发两个“通过+摘要”请求，
验证：同破型双通过只一路、落败方拿到明确拒因、只物化一份摘要、跨表指针对账平衡。

用法（仓库根）：
  .venv/bin/python scripts/concurrent_approve_check.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PORT = 14299


def _request(method: str, url: str, token: str, body: dict | None = None):
    data = json.dumps(body or {}).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("X-Conccure-Token", token)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def _wait_ready(token: str, attempts: int = 40) -> bool:
    for _ in range(attempts):
        try:
            st, _ = _request("GET", f"http://127.0.0.1:{PORT}/api/me", token)
            if st in (200, 401):
                return True
        except Exception:
            time.sleep(0.25)
    return False


def main() -> int:
    data_dir = tempfile.mkdtemp(prefix="conccure-race-")
    env = dict(os.environ)
    env["CONCCURE_DATA"] = data_dir
    env["CONCCURE_PORT"] = str(PORT)
    env["PYTHONPATH"] = str(ROOT / "backend")

    # 隔离库内先造一条待评记录
    setup = (
        "import db; from pathlib import Path; "
        f"db.DATA=Path(r'{data_dir}'); db.DB_PATH=Path(r'{data_dir}')/'conccure.sqlite3'; "
        "from seed import seed_data; seed_data(); "
        "from services import breaks_svc, grades_svc; "
        "breaks_svc.create_item({'break_no':'BREA-CONC','field_no':'FIEL-CONC','kn':720.0,'status':'未记'},'tester'); "
        "g=grades_svc.create_item({'grade_no':'GRAD-CONC','break_no':'BREA-CONC','mpa':32.0,'status':'未评'},'rater'); "
        "print(g['id'])"
    )
    out = subprocess.run(
        [sys.executable, "-c", setup], env=env, capture_output=True, text=True, check=True
    )
    grade_id = int(out.stdout.strip().splitlines()[-1])

    server = subprocess.Popen(
        [sys.executable, str(ROOT / "backend" / "main.py")],
        env=env, cwd=str(ROOT / "backend"),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        # 服务进程内存里的会话：通过登录接口拿 token
        login_body = json.dumps({"username": "dispatcher", "password": "conccure"}).encode()
        token = None
        for _ in range(40):
            try:
                req = urllib.request.Request(
                    f"http://127.0.0.1:{PORT}/api/login", data=login_body, method="POST"
                )
                req.add_header("Content-Type", "application/json")
                with urllib.request.urlopen(req, timeout=5) as resp:
                    token = json.loads(resp.read().decode())["token"]
                break
            except Exception:
                time.sleep(0.25)
        if not token:
            print("服务未就绪/登录失败")
            return 2

        url = f"http://127.0.0.1:{PORT}/api/grades/{grade_id}/approve"
        payload = {
            "calc_summary": {
                "formula": "mpa = kn / 22.5",
                "inputs": {"kn": 720.0, "area_mm2": 22500.0},
                "result": {"mpa": 32.0},
                "basis": "GB/T 50081",
            }
        }

        outcomes: list[tuple[int, dict]] = []
        barrier = threading.Barrier(2)

        def worker():
            barrier.wait()
            outcomes.append(_request("POST", url, token, payload))

        w1 = threading.Thread(target=worker)
        w2 = threading.Thread(target=worker)
        w1.start(); w2.start()
        w1.join(); w2.join()

        ok = [o for o in outcomes if o[0] == 200]
        rejected = [o for o in outcomes if o[0] == 400]
        print("== 并发双请求结果 ==")
        for code, body in outcomes:
            print(f"  HTTP {code}: {body.get('error') or body.get('item', {}).get('status')}")

        # 用独立只读进程做跨表双写联查账实对账
        recon_code = (
            "import db, json; from pathlib import Path; "
            f"db.DATA=Path(r'{data_dir}'); db.DB_PATH=Path(r'{data_dir}')/'conccure.sqlite3'; "
            "from services import cure_gate; print(json.dumps(cure_gate.reconcile_summary_pointers(), ensure_ascii=False))"
        )
        recon_out = subprocess.run(
            [sys.executable, "-c", recon_code], env=env, capture_output=True, text=True, check=True
        )
        recon = json.loads(recon_out.stdout.strip().splitlines()[-1])
        print("== 跨表双写联查对账 ==")
        print(json.dumps(recon, ensure_ascii=False, indent=2))

        err = rejected[0][1].get("error", "") if rejected else ""
        # 落败可能是库层争用（破型/争用），也可能是后到者读到已钉摘要的二次通过拒绝
        rejected_for_right_reason = any(
            k in err for k in ("破型", "争用", "重复", "已通过", "二次通过")
        )
        passed = (
            len(ok) == 1
            and len(rejected) == 1
            and rejected_for_right_reason
            and recon["pinned"] == 1
            and recon["unpinned_passes"] == 0
            and recon["dangling"] == 0
            and recon["calc_summaries"] == 1
        )
        print("RESULT:", "PASS" if passed else "FAIL")
        return 0 if passed else 1
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()


if __name__ == "__main__":
    raise SystemExit(main())
