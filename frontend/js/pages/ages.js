/* 混凝土试块养护台 · 龄期台账 */
(function () {
  const api = "/api/ages";
  const title = "龄期台账";
  const PASS = "已完成";

  function renderLedger(rows) {
    const el = document.getElementById("data-table");
    if (!rows.length) { el.innerHTML = '<p class="muted">暂无数据</p>'; return; }
    const keys = ["id", "age_no", "grade_no", "days", "grade_status", "calc_summary_id", "calc_formula", "status"];
    el.innerHTML = "<table><thead><tr>" + keys.map(k => `<th>${k}</th>`).join("") + "</tr></thead><tbody>" +
      rows.map(r => "<tr>" + keys.map(k => {
        if (k === "calc_summary_id") return `<td>${r.calc_summary_id ?? '<span class="chip bad">空</span>'}</td>`;
        if (k === "grade_status") {
          if (r.grade_status === PASS && r.calc_summary_id) return `<td><span class="badge pass">${r.grade_status}</span></td>`;
          if (r.grade_status === PASS) return '<td><span class="badge fake">通过·假绿</span></td>';
          return `<td>${r.grade_status ?? ""}</td>`;
        }
        return `<td>${r[k] ?? ""}</td>`;
      }).join("") + "</tr>").join("") + "</tbody></table>";
  }

  async function renderTodos() {
    const box = document.getElementById("todo-box");
    const todos = await CU.get(api + "/pending");
    const items = todos.items || [];
    if (!items.length) {
      box.innerHTML = '<span class="chip ok">无待办：龄期均已读到钉死摘要，可入账</span>';
      return;
    }
    box.innerHTML = `<p class="muted">共 ${items.length} 条</p><ul>` +
      items.map(t => {
        const fake = t.grade_status === PASS && !t.calc_summary_id;
        const tag = fake ? '<span class="chip bad">假绿</span>' : '<span class="chip warn">待办</span>';
        return `<li>${tag} ${t.age_no} · ${t.grade_no} · <span class="muted">${t.reason}</span></li>`;
      }).join("") + "</ul>";
  }

  async function refresh() {
    const joined = await CU.get(api + "/with-summary");
    renderLedger(joined.items || []);
    const sum = await CU.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
    await renderTodos();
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
