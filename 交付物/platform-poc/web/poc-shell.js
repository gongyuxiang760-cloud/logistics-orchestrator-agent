/**
 * POC 共享壳：接口调用 · 侧栏（任务历史读库）· 个人中心切换岗位 · 左右栏伸缩
 */
(function () {
  const KEY_RAIL = "p0_rail_collapsed";
  const KEY_C = "p0_c_collapsed";
  const MOD = { doc: "单据处理", recon: "单据处理", dispatch: "单据处理", vehicle: "车辆档案", calc: "经营测算",
    query: "经营问数", lead: "货源发现", policy: "政策监测", match: "车货匹配", clarify: "待澄清" };

  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  async function call(method, url, body) {
    const r = await fetch(url, {
      method, headers: { "Content-Type": "application/json" }, credentials: "same-origin",
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const data = await r.json().catch(() => ({ error: "服务没有响应" }));
    if (!r.ok) throw new Error(data.error || "处理出错");
    return data;
  }
  const API = { get: (u) => call("GET", u), post: (u, b) => call("POST", u, b || {}) };

  function toast(msg, tone) {
    let el = document.getElementById("pocToast");
    if (!el) {
      el = document.createElement("div");
      el.id = "pocToast";
      el.className = "poc-toast";
      document.body.appendChild(el);
    }
    el.textContent = msg;
    el.className = "poc-toast on " + (tone || "");
    clearTimeout(el._t);
    el._t = setTimeout(() => { el.className = "poc-toast"; }, 3600);
  }

  function dayLabel(at) {
    const d = (at || "").slice(0, 10);
    const today = new Date().toISOString().slice(0, 10);
    return d === today ? "今天" : d.slice(5).replace("-", "月") + "日";
  }

  function railHtml(active) {
    return `<aside class="rail-a" id="p0Rail">
    <div class="rail-top">
      <div class="brand">星港物流 AGENT<small>统一入口</small></div>
      <button type="button" class="btn-collapse" id="btnRailCollapse" title="收缩侧栏">«</button>
    </div>
    <a class="btn-new" href="app.html" id="btnNew"><span>新任务</span></a>
    <div class="nav-mini">
      <a href="board.html" data-nav="board"${active === "board" ? ' class="on"' : ""}><span>看板</span><b class="nav-badge" id="boardBadge" hidden></b></a>
      <a href="match.html" data-nav="match"${active === "match" ? ' class="on"' : ""}><span>车货匹配</span></a>
      <a href="recon.html" data-nav="recon"${active === "recon" ? ' class="on"' : ""}><span>对账报账</span></a>
      <a href="vehicle.html" data-nav="vehicle"${active === "vehicle" ? ' class="on"' : ""}><span>车辆运行与维保</span></a>
      <a href="ask.html" data-nav="ask"${active === "ask" ? ' class="on"' : ""}><span>能问什么</span></a>
      <a href="admin.html" data-nav="admin"${active === "admin" ? ' class="on"' : ""}><span>管理中心</span></a>
    </div>
    <div class="hist-label">任务历史</div>
    <div class="hist-slot" id="histSlot"></div>
    <div class="user" id="p0User">
      <span class="u-text" id="uText">…</span><span class="chev">▴</span>
      <div class="user-pop" id="userPop">
        <h5>个人中心</h5>
        <div class="row">
          <label>切换岗位（权限随岗位变化）</label>
          <select id="userSwitch"></select>
        </div>
        <div class="token" id="uPerm"></div>
      </div>
    </div>
  </aside>`;
  }

  async function paintHistory(currentTask) {
    const slot = document.getElementById("histSlot");
    if (!slot) return;
    const rows = await API.get("/api/sessions");
    slot.innerHTML = rows.length ? rows.map((s) => `<a class="task${s.task_id === currentTask ? " on" : ""}" href="app.html?task=${encodeURIComponent(s.task_id)}"
        style="display:block;text-decoration:none;color:inherit"><div>${esc(s.title)}</div>
        <div class="sub">${esc(MOD[s.module] || "任务")} · ${dayLabel(s.updated_at)}</div></a>`).join("")
      : `<div class="task" style="cursor:default"><div class="sub">还没有任务，从「新任务」开始</div></div>`;
  }

  async function paintUser() {
    const [me, users] = await Promise.all([API.get("/api/me"), API.get("/api/users")]);
    document.getElementById("uText").textContent = `${me.name} · ${me.role}`;
    const sel = document.getElementById("userSwitch");
    sel.innerHTML = users.map((u) => `<option value="${u.id}"${u.id === me.id ? " selected" : ""}>${esc(u.name)} · ${esc(u.role)}（${esc(u.org)}）</option>`).join("");
    sel.onchange = async () => {
      await API.post("/api/login", { uid: sel.value });
      location.href = location.pathname.endsWith("app.html") ? "app.html" : location.pathname;
    };
    const PERM = { "doc.confirm": "回单确认", "doc.sample": "抽检", "dispatch.confirm": "确认派车", "recon.review": "对账复核",
      "recon.export": "导出对账表", "vehicle.edit": "档案入档", "vehicle.writeback.apply": "申请回写运输系统",
      "approval.vehicle_writeback": "审批车辆回写", "lead.edit": "货源跟进与监测范围", "calc": "经营测算", "query": "经营问数",
      "match": "车货匹配", "match.apply": "发起承运商委派", "approval.match_delegate": "审批承运商委派", "audit.view": "看审计" };
    const can = me.perms.filter((p) => PERM[p]).map((p) => PERM[p]);
    document.getElementById("uPerm").innerHTML = `可操作：${can.join("、") || "只读"}`;
    paintBadge(me.unread);
    window.POC_ME = me;
    return me;
  }

  function paintBadge(n) {
    const b = document.getElementById("boardBadge");
    if (!b) return;
    b.hidden = !n;
    b.textContent = n > 99 ? "99+" : String(n || "");
    b.title = n ? `${n} 条推送未读` : "";
  }

  function applyRail() {
    const on = localStorage.getItem(KEY_RAIL) === "1";
    document.body.classList.toggle("rail-collapsed", on);
    const btn = document.getElementById("btnRailCollapse");
    if (btn) { btn.title = on ? "展开侧栏" : "收缩侧栏"; btn.textContent = on ? "»" : "«"; }
  }
  function applyC() {
    const on = localStorage.getItem(KEY_C) === "1";
    document.body.classList.toggle("c-collapsed", on);
    const b = document.getElementById("btnCSettings");
    if (b) { b.title = on ? "展开右侧栏" : "收起右侧栏"; b.setAttribute("aria-label", b.title); b.textContent = on ? "«" : "»"; }
  }

  async function init(opts) {
    const mount = document.getElementById("p0RailMount");
    if (mount) mount.outerHTML = railHtml(opts && opts.active);
    applyRail();
    applyC();
    document.getElementById("btnRailCollapse").addEventListener("click", () => {
      localStorage.setItem(KEY_RAIL, localStorage.getItem(KEY_RAIL) === "1" ? "0" : "1");
      applyRail();
    });
    const cBtn = document.getElementById("btnCSettings");
    if (cBtn) cBtn.addEventListener("click", () => {
      localStorage.setItem(KEY_C, localStorage.getItem(KEY_C) === "1" ? "0" : "1");
      applyC();
    });
    const user = document.getElementById("p0User");
    const pop = document.getElementById("userPop");
    user.addEventListener("click", (e) => { e.stopPropagation(); pop.classList.add("on"); });
    document.addEventListener("click", () => pop.classList.remove("on"));
    pop.addEventListener("click", (e) => e.stopPropagation());
    const me = await paintUser();
    await paintHistory(opts && opts.task);
    return me;
  }

  window.POC = { API, esc, toast, init, paintHistory, paintBadge, MOD };
})();
