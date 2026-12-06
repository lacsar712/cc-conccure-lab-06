# 混凝土试块养护台 · cc-conccure-lab

其他垂类 · 混凝土试块养护台（从零新建，禁同皮换骨）。

- 端口：**14200**
- 栈：sanic
- 导航壳：right / 主题 slate
- 主链：试块浇筑 → 拆模编号 → 标养入池 → 同条件养护 → 抗压破型 → 强度评定 → 龄期台账 → 报告签发
- 登录：`dispatcher` / `conccure`；`observer` / `conccure`
- 禁同骨：入窑/釉系/适航/测厚/溶样/扣留匣
- 15 切口：`题库/conccure_15切口规划_20261204.md`

```powershell
cd claude-workspace/scripts
python _smoke_lab_access.py --dir ..\cc-conccure-lab --keep-up
```

## 算式摘要钉死（通过铁律）

评定员点“通过”时，**通过态与算式摘要指针必须同一事务落库**；指针空则通过不成立。

- 通过写口：`POST /api/grades/{id}/approve`，体含 `calc_summary`（须齐备 `formula`/`inputs`/`result`）。
  - 空摘要/缺公式 → 400 拒绝，通过条数不增，拒因可取 `grades_svc.reject_reason(id)`。
  - 同事务物化不可变快照到 `calc_summary`（库层触发器禁改禁删），并把 `calc_summary_id` 钉到结果行；断钉整笔回滚。
  - 同破型双通过只一路：库层部分唯一索引 `ux_grade_pass_break` + `ux_summary_grade` 兜底，落败方拿明确拒因。
- 算式附页（只读）：`GET /api/grades/summaries`。
- 龄期台账只读钉死摘要集合：`GET /api/ages/pending`（无摘要通过按假绿挂红）、`GET /api/ages/with-summary`、`POST /api/ages/{id}/book`（假绿拒绝入账）。
- 报告可签链：`GET /api/reports/{id}/signable`、`POST /api/reports/{id}/issue`；链上无钉死摘要即不可签、拒发。
- 门闩对账：`cure_gate.unpinned_passes()` 暴露假绿，`reconcile_summary_pointers()` 做跨表双写联查账实对账，结果并入 `/api/gate/snapshot` 与 `/api/gate/triage`。

并发双请求验收脚本：`.venv/bin/python scripts/concurrent_approve_check.py`。
测试：`.venv/bin/python -m pytest tests/test_cure_sum_alpha.py tests/test_cure_sum_beta.py tests/test_cure_sum_race.py`。
