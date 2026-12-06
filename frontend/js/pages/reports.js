/* 混凝土试块养护台 · 报告签发 */
(function () {
  const api = "/api/reports";
  const title = "报告签发";

  async function refresh() {
    const rows = await CU.get(api);
    CU.renderTable(document.getElementById("data-table"), rows.items || [], ["id", "report_no", "age_no", "status", "doc_code"]);
    const sum = await CU.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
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
    async function chainId() {
      const v = Number(document.getElementById("sign-id").value);
      if (!v) throw new Error("请填写报告记录 id");
      return v;
    }
    document.getElementById("btn-chain").onclick = async () => {
      try {
        const id = await chainId();
        const chain = await CU.get(`${api}/${id}/signable`);
        const head = chain.signable
          ? '<span class="badge pass">可签</span>'
          : '<span class="badge fake">不可签</span>';
        document.getElementById("chain-out").innerHTML = "";
        document.getElementById("chain-out").textContent =
          head + "\n" + JSON.stringify(chain, null, 2);
      } catch (ex) { CU.flash(ex, true); }
    };
    document.getElementById("btn-issue").onclick = async () => {
      try {
        const id = await chainId();
        const out = await CU.post(`${api}/${id}/issue`, {});
        CU.flash("已签发：" + out.item.report_no, false);
        await refresh();
      } catch (ex) {
        CU.flash(ex, true);
        document.getElementById("chain-out").textContent =
          "签发被拒：" + (ex.message || String(ex));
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
