/* 混凝土试块养护台 · 强度评定 */
(function () {
  const api = "/api/grades";
  const title = "强度评定";
  const PASS = "已完成";

  function passBadge(r) {
    if (r.status !== PASS) return `<span class="badge idle">${r.status ?? ""}</span>`;
    // 摘要未钉则通过徽标不亮（假绿挂红）
    if (!r.calc_summary_id) return '<span class="badge fake">通过·摘要漏钉(假绿)</span>';
    return `<span class="badge pass">通过·已钉摘要#${r.calc_summary_id}</span>`;
  }

  function renderGrades(rows) {
    const el = document.getElementById("data-table");
    if (!rows.length) { el.innerHTML = '<p class="muted">暂无数据</p>'; return; }
    const keys = ["id", "grade_no", "break_no", "mpa", "通过态", "calc_summary_id", "note"];
    el.innerHTML = "<table><thead><tr>" + keys.map(k => `<th>${k}</th>`).join("") + "</tr></thead><tbody>" +
      rows.map(r => "<tr>" + [
        r.id, r.grade_no, r.break_no, r.mpa, passBadge(r),
        r.calc_summary_id ?? '<span class="chip bad">空</span>', r.note ?? ""
      ].map(v => `<td>${v ?? ""}</td>`).join("") + "</tr>").join("") +
      "</tbody></table>";
  }

  function renderSummaries(rows) {
    const el = document.getElementById("summary-table");
    if (!rows.length) { el.innerHTML = '<p class="muted">尚无摘要快照</p>'; return; }
    const keys = ["id", "grade_no", "break_no", "formula", "inputs_json", "result_json", "created_at"];
    CU.renderTable(el, rows, keys);
  }

  async function refresh() {
    const rows = await CU.get(api);
    renderGrades(rows.items || []);
    const sum = await CU.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
    try {
      const snaps = await CU.get(api + "/summaries");
      renderSummaries(snaps.items || []);
    } catch (_) { /* 附页可选 */ }
  }

  function bind() {
    CU.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => CU.flash(e, true));
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        await CU.post(api, body);
        CU.flash(title + "已写入", false);
        e.target.reset();
        await refresh();
      } catch (ex) { CU.flash(ex, true); }
    };
    document.getElementById("approve-form").onsubmit = async (e) => {
      e.preventDefault();
      const rejectBox = document.getElementById("reject-box");
      rejectBox.textContent = "";
      try {
        const fd = new FormData(e.target);
        const id = Number(fd.get("id"));
        let inputs = {};
        let result = {};
        try { inputs = JSON.parse(fd.get("inputs") || "{}"); } catch (_) { throw new Error("inputs 不是合法 JSON"); }
        try { result = JSON.parse(fd.get("result") || "{}"); } catch (_) { throw new Error("result 不是合法 JSON"); }
        const calc_summary = {
          formula: (fd.get("formula") || "").trim(),
          inputs: inputs,
          result: result,
          basis: (fd.get("basis") || "").trim()
        };
        await CU.post(`${api}/${id}/approve`, { calc_summary });
        CU.flash("通过已落库并钉死算式摘要", false);
        e.target.reset();
        await refresh();
      } catch (ex) {
        // 拒因在评定详情同步呈现
        CU.flash(ex, true);
        rejectBox.innerHTML = '<span class="chip bad">拒因</span> ' + (ex.message || String(ex));
      }
    };
    document.getElementById("btn-cross").onclick = async () => {
      try {
        const ref = document.getElementById("cross-ref").value.trim();
        const out = await CU.get("/api/gate/snapshot?ref=" + encodeURIComponent(ref));
        document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
        CU.renderReadiness(document.getElementById("readiness-box"), out.readiness);
      } catch (ex) { CU.flash(ex, true); }
    };
  }
  function start() {
    bind();
    setTimeout(async () => {
      try { await CU.boot(title); await refresh(); }
      catch (e) { CU.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
