(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const ST = { ok: "✅", gap: "⚠️", none: "➖", na: "不适用" };
  const ST_T = { ok: "有数据、有标准、达标", gap: "有缺口", none: "没覆盖", na: "不适用" };
  const st = (s) => `<span class="st ${s}" title="${ST_T[s]}">${s === "na" ? "—" : ST[s]}</span>`;
  const S = { agent: "entry", page: "ov", me: null, agents: [], trF: "", trSel: null, poll: null };

  async function api(path, body) {
    const r = await fetch(path, body === undefined ? { credentials: "same-origin" } : {
      method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) {
      const e = new Error(j.error || `出错了（${r.status}）`);
      e.status = r.status;
      throw e;
    }
    return j;
  }

  function cites(list) {
    return (list || []).map((c) => `<div class="cite">${esc(c.label)}：「${esc(c.quote)}」 <a href="${esc(c.url)}" target="_blank" rel="noopener">原文</a></div>`).join("");
  }

  function evidence(ev) {
    if (!ev || !ev.length) return "";
    return `<ul class="ev">${ev.map((e) => {
      if (e.kind === "turn") return `<li><a data-turn="${e.turn_id}">第 ${e.turn_id} 轮</a> ${esc(e.q)}</li>`;
      if (e.kind === "test") return `<li><span class="${e.ok ? "ok-t" : "bad-t"}">${e.ok ? "过" : "没过"}</span> ${esc(e.name)} <span class="tag">${esc(e.fn)}</span></li>`;
      if (e.kind === "say") return `<li><span class="bad-t">「${esc(e.say)}」</span> → 交给了 ${esc(e.got)}</li>`;
      return `<li>${esc(e.text)}</li>`;
    }).join("")}</ul>`;
  }

  function modal(html) {
    $("modal").innerHTML = html;
    $("mask").hidden = false;
  }
  function closeModal() { $("mask").hidden = true; }
  $("mask").addEventListener("click", (e) => { if (e.target === $("mask") || e.target.closest("[data-close]")) closeModal(); });
  document.addEventListener("click", (e) => {
    const t = e.target.closest("[data-turn]");
    if (t) { e.preventDefault(); closeModal(); S.trSel = +t.dataset.turn; S.trF = ""; go("tr"); }
  });

  // ---------- 登录 ----------
  async function login() {
    try {
      S.me = await api("/api/obs/me");
    } catch (e) {
      const users = await api("/api/obs/users");
      $("loginUsers").innerHTML = users.map((u) => `<button type="button" data-u="${esc(u.id)}"><b>${esc(u.name)}</b> · ${esc(u.role)}${u.perms.includes("obs.approve") ? "（能审批改动建议）" : ""}</button>`).join("");
      $("login").hidden = false;
      return new Promise((res) => {
        $("loginUsers").onclick = async (ev) => {
          const b = ev.target.closest("[data-u]");
          if (!b) return;
          S.me = await api("/api/obs/login", { uid: b.dataset.u });
          $("login").hidden = true;
          res();
        };
      });
    }
  }
  function who() {
    $("who").innerHTML = `${esc(S.me.name)}（${esc(S.me.role)}）<a id="swUser">换人</a>`;
    $("swUser").onclick = async () => {
      document.cookie = "obs_uid=; Path=/; Max-Age=0";
      await login();
      who();
      render();
    };
    const canRun = S.me.perms.includes("obs.run");
    $("runReg").disabled = !canRun;
    $("runLlm").disabled = !canRun;
  }

  // ---------- 切换 ----------
  function switcher(cells) {
    $("sw").innerHTML = S.agents.map((a) => `<button type="button" role="tab" data-a="${a.key}" class="${a.key === S.agent ? "on" : ""}" title="${esc(a.what)}">${esc(a.name)}</button>`).join("");
  }
  $("sw").addEventListener("click", (e) => {
    const b = e.target.closest("[data-a]");
    if (!b) return;
    S.agent = b.dataset.a;
    S.trSel = null;
    [...$("sw").children].forEach((x) => x.classList.toggle("on", x.dataset.a === S.agent));
    render();
  });
  $("nav").addEventListener("click", (e) => {
    const b = e.target.closest("[data-p]");
    if (b) go(b.dataset.p);
  });
  function go(p) {
    S.page = p;
    [...$("nav").querySelectorAll("[data-p]")].forEach((x) => x.classList.toggle("on", x.dataset.p === p));
    render();
  }

  async function render() {
    const m = $("main");
    try {
      if (S.page === "ov") await pOverview(m);
      else if (S.page === "cov") await pCoverage(m);
      else if (S.page === "tr") await pTurns(m);
      else if (S.page === "fd") await pFindings(m);
      else await pRuns(m);
    } catch (e) {
      m.innerHTML = `<div class="card"><p class="msg err">${esc(e.message)}</p></div>`;
    }
  }

  // ---------- 大盘 ----------
  function dimDetail(d, c, agentName) {
    modal(`<h2>${esc(d.id)} ${esc(d.name)} · ${esc(agentName)}</h2>
      <p class="sub">${esc(d.layer)}层</p>
      <h4>评什么</h4><p class="sub">${esc(d.what)}</p>
      <h4>判定标准</h4><p class="sub">${esc(d.standard)}</p>
      <h4>数据来源</h4><p class="sub">${esc(d.source)}</p>
      <h4>当前</h4><p class="sub">${st(c.status)} ${esc(c.value)}${c.n != null ? ` · 样本 ${c.n}` : ""}${c.structural ? ` · <span class="tag struct">流程未建</span>` : ""} · ${esc(c.why)}</p>
      ${evidence(c.evidence)}
      <h4>依据（原文）</h4>${cites(d.cites)}
      <div class="acts"><button type="button" class="ob-btn ghost" data-close>关闭</button></div>`);
  }

  async function pOverview(m) {
    const o = await api(`/api/obs/overview?agent=${S.agent}`);
    S.agents = o.agents;
    switcher();
    foot(o);
    const cnt = o.count;
    const reg = o.metrics[0];
    const dims = Object.fromEntries(o.dims.map((d) => [d.id, d]));
    let rows = "";
    for (const L of o.layers) {
      rows += `<tr class="layer"><td colspan="4">${esc(L.name)}<span>${esc(L.q)}</span></td></tr>`;
      for (const c of o.cells.filter((x) => dims[x.dim].layer === L.name)) {
        const d = dims[c.dim];
        rows += `<tr class="dim" data-d="${d.id}"><td>${st(c.status)}</td><td><b>${d.id}</b> ${esc(d.name)}</td><td class="val">${esc(c.value)}${c.n != null ? ` <span class="tag">n=${c.n}</span>` : ""}</td><td class="why">${c.structural ? `<span class="tag struct">流程未建</span> ` : ""}${esc(c.why)}</td></tr>`;
      }
    }
    m.innerHTML = `
      <div class="card">
        <h3>${esc(o.agent.name)} <small>${esc(o.agent.what)}</small></h3>
        <p class="head-line">回归 <b>${esc(reg.value)}</b> · ${o.dims.length} 个维度：✅ <b>${cnt.ok || 0}</b>　⚠️ <b>${cnt.gap || 0}</b>　➖ <b>${cnt.none || 0}</b>　不适用 ${cnt.na || 0} · 优化候选 <b>${o.findings_n}</b> 条${o.pending ? `（待审建议 ${o.pending}）` : ""}</p>
        <p class="sub">上次回归评测：${esc(o.reg_at || "还没跑")} · 大模型语料评测：${esc(o.llm_at || "还没跑")}${o.llm_on ? "" : "（大模型未启用）"} · 指标样本少于 ${o.min_n} 标「样本不足」</p>
      </div>
      <div class="kpis">${o.metrics.map((k) => `<div class="kpi"><div class="l">${esc(k.label)}<span class="tag">${esc(k.dim)}</span></div><div class="v">${esc(k.value)}</div><div class="n ${k.n < o.min_n ? "few" : ""}">样本 ${k.n}${k.n < o.min_n ? " · 样本不足" : ""}</div></div>`).join("")}</div>
      <div class="cols">
        <div class="card"><h3>评测维度 <small>点一行看判定标准、数据来源和原文依据</small></h3>
          <table class="dimtab"><thead><tr><th></th><th>维度</th><th>当前</th><th>原因</th></tr></thead><tbody>${rows}</tbody></table></div>
        <div>
          <div class="card"><h3>优化方向 · 前 3 条 <small>共 ${o.findings_n} 条</small></h3>
            ${o.findings.map((f) => fdCard(f, true)).join("") || `<p class="empty">没有候选</p>`}
            <button type="button" class="ob-btn" id="toFd">看全部优化方向</button></div>
          <div class="card"><h3>评测分层依据</h3>${o.layers.map((L) => `<p class="sub"><b>${esc(L.name)}</b>：${esc(L.q)}</p>${cites([L.cite])}`).join("")}</div>
        </div>
      </div>`;
    m.querySelectorAll("tr.dim").forEach((tr) => tr.onclick = () => dimDetail(dims[tr.dataset.d], o.cells.find((c) => c.dim === tr.dataset.d), o.agent.name));
    $("toFd").onclick = () => go("fd");
    bindFd(m);
  }

  function foot(o) {
    $("navFoot").innerHTML = `定时：回归评测 每日 07:10<br>上次：${esc((o.reg_at || "还没跑").slice(5, 16))}`;
  }

  // ---------- 维度覆盖 ----------
  async function pCoverage(m) {
    const c = await api("/api/obs/coverage");
    S.agents = c.agents;
    switcher();
    let body = "";
    for (const L of c.layers) {
      body += `<tr class="layer"><td colspan="${c.agents.length + 1}">${esc(L.name)} · ${esc(L.q)}</td></tr>`;
      for (const r of c.rows.filter((x) => x.dim.layer === L.name)) {
        body += `<tr><td class="dn"><b>${r.dim.id}</b> ${esc(r.dim.name)}</td>${c.agents.map((a) => {
          const x = r.cells[a.key];
          return `<td class="c" data-d="${r.dim.id}" data-a="${a.key}" title="${esc(x.why)}">${st(x.status)}<small>${esc(x.value)}</small></td>`;
        }).join("")}</tr>`;
      }
    }
    const gaps = c.rows.map((r) => {
      const bad = c.agents.filter((a) => ["gap", "none"].includes(r.cells[a.key].status));
      return bad.length ? `<li><b>${r.dim.id} ${esc(r.dim.name)}</b>：${bad.map((a) => `${esc(a.name)}（${esc(r.cells[a.key].why)}）`).join("；")}</li>` : "";
    }).join("");
    m.innerHTML = `
      <div class="card"><h3>维度覆盖 <small>${c.rows.length} 个维度 × ${c.agents.length} 个评测对象；格子里的状态由规则从真实数据算出，不手填</small></h3>
        <p class="head-line">✅ <b>${c.count.ok || 0}</b>　⚠️ <b>${c.count.gap || 0}</b>　➖ <b>${c.count.none || 0}</b>　不适用 ${c.count.na || 0}</p>
        <div class="legend"><span>${st("ok")} 有数据、有标准、达标</span><span>${st("gap")} 有缺口（没过 / 样本不足 / 标准未签认）</span><span><span class="tag struct">流程未建</span> 结构性缺口（流程还没建，不是从数据算出来的）</span><span>${st("none")} 没覆盖</span><span>${st("na")} 不适用</span></div></div>
      <div class="card" style="overflow:auto"><table class="mx"><thead><tr><th>维度</th>${c.agents.map((a) => `<th>${esc(a.name)}</th>`).join("")}</tr></thead><tbody>${body}</tbody></table></div>
      <div class="card"><h3>缺口清单 <small>⚠️ 和 ➖ 的格子逐项说明</small></h3><ul class="ev">${gaps}</ul></div>`;
    const dims = Object.fromEntries(c.rows.map((r) => [r.dim.id, r]));
    m.querySelectorAll("td.c").forEach((td) => td.onclick = () => {
      const r = dims[td.dataset.d];
      dimDetail(r.dim, r.cells[td.dataset.a], c.agents.find((a) => a.key === td.dataset.a).name);
    });
  }

  // ---------- 轨迹与 Badcase ----------
  async function pTurns(m) {
    if (!S.agents.length) S.agents = (await api(`/api/obs/overview?agent=${S.agent}`)).agents;
    switcher();
    const d = await api(`/api/obs/turns?agent=${S.agent}&f=${S.trF}`);
    const F = [["", "全部"], ["fail", "有失败步骤 / 越权"], ["ask", "追问"], ["slow", "慢（> 6 秒）"], ["tok", "用量高（> 600 tok）"], ["mark", "已标 Badcase"]];
    m.innerHTML = `
      <div class="on-dark"><p class="sub">真实轮次按当前对象列出（${d.total} 轮）。点一轮看逐步过程；觉得做得不对就标为 Badcase，选归因、写期望行为——第 19 章：先分清没理解需求、没找到材料、还是没正确使用材料。</p></div>
      <div class="filters">${F.map(([k, t]) => `<button type="button" data-f="${k}" class="${S.trF === k ? "on" : ""}">${t}</button>`).join("")}</div>
      <div class="tr-wrap">
        <div class="card" style="overflow:auto"><table class="tt"><thead><tr><th>轮</th><th>时间</th><th>谁问</th><th>问题</th><th>交给</th><th>耗时</th><th>用量</th><th>标记</th></tr></thead><tbody>
          ${d.rows.map((r) => `<tr class="r ${S.trSel === r.turn_id ? "on" : ""}" data-t="${r.turn_id}"><td>${r.turn_id}</td><td>${esc((r.created_at || "").slice(5, 16))}</td><td>${esc(r.user_id)}</td><td>${esc(r.question.slice(0, 26))}</td><td>${esc(r.agent_name)}</td><td>${r.ms}</td><td>${r.tok}</td><td>${flags(r)}</td></tr>`).join("") || `<tr><td colspan="8" class="empty">没有符合条件的轮次</td></tr>`}
        </tbody></table></div>
        <div class="card" id="trDetail"><p class="empty">点左边一轮查看过程</p></div>
      </div>`;
    m.querySelectorAll("[data-f]").forEach((b) => b.onclick = () => { S.trF = b.dataset.f; pTurns(m); });
    m.querySelectorAll("tr.r").forEach((tr) => tr.onclick = () => { S.trSel = +tr.dataset.t; m.querySelectorAll("tr.r").forEach((x) => x.classList.toggle("on", x === tr)); turnDetail(d.causes); });
    if (S.trSel) turnDetail(d.causes);
  }
  function flags(r) {
    let s = "";
    if (r.failed.length || r.degrade) s += `<span class="flag bad">失败步骤</span>`;
    if (r.denied) s += `<span class="flag warn">越权拦截</span>`;
    if (r.ask) s += `<span class="flag warn">追问</span>`;
    if (r.mark) s += `<span class="flag bc">Badcase</span>`;
    return s;
  }
  async function turnDetail(causes) {
    const box = $("trDetail");
    let t;
    try { t = await api(`/api/obs/turns/${S.trSel}`); } catch (e) { box.innerHTML = `<p class="msg err">${esc(e.message)}</p>`; return; }
    const canRun = S.me.perms.includes("obs.run");
    box.innerHTML = `<h3>第 ${t.turn_id} 轮 <small>${esc(t.agent_name)} · ${esc(t.user_id)} · ${esc(t.created_at)} · ${t.ms} 毫秒 · ${t.tok} tok</small></h3>
      <p class="sub"><b>问：</b>${esc(t.question)}</p>
      <p class="sub"><b>结论：</b>${esc(t.conclusion || "（无）")}</p>
      <h4 style="margin:10px 0 0;font-size:12.5px">逐步过程（${t.trace.length} 步）</h4>
      <ul class="steps">${t.trace.map((s) => `<li class="${s.ok === false ? "no" : ""}"><b>${esc(s.step)}</b>：${esc(s.detail)}</li>`).join("")}</ul>
      ${t.mark ? `<div class="cite">已标 Badcase · 归因：<b>${esc(t.mark.cause)}</b> · 期望：${esc(t.mark.expect)} · ${esc(t.mark.by_user)} ${esc(t.mark.at)}</div>
        ${canRun ? `<button type="button" class="ob-btn ghost" id="unmark" style="color:#334155;border-color:#cbd5e1">撤销 Badcase</button>` : ""}`
      : canRun ? `<div class="form"><b style="font-size:12.5px">标为 Badcase</b>
          <select id="mkCause"><option value="">选归因…</option>${causes.map((c) => `<option>${esc(c)}</option>`).join("")}</select>
          <textarea id="mkExpect" placeholder="期望行为：应该在哪一步做什么（第 23 章 23.6）"></textarea>
          <button type="button" class="ob-btn" id="mkGo">标为 Badcase</button><div class="msg" id="mkMsg"></div></div>` : ""}`;
    if ($("mkGo")) $("mkGo").onclick = async () => {
      try {
        await api("/api/obs/mark", { turn_id: t.turn_id, cause: $("mkCause").value, expect: $("mkExpect").value });
        pTurns($("main"));
      } catch (e) { $("mkMsg").className = "msg err"; $("mkMsg").textContent = e.message; }
    };
    if ($("unmark")) $("unmark").onclick = async () => { await api("/api/obs/unmark", { turn_id: t.turn_id }); pTurns($("main")); };
  }

  // ---------- 优化方向 ----------
  function fdCard(f, brief) {
    return `<div class="card fd s${f.sev}">
      <h3><span class="sev s${f.sev}">${f.sev}</span> ${esc(f.title)} ${S.agent === "entry" && f.agent !== "entry" ? `<span class="tag">${esc(f.agent_name)}</span>` : ""}</h3>
      <div class="row"><span class="tag">${esc(f.dim)} ${esc(f.dim_name)}</span> 归因 <b>${esc(f.cause)}</b> → 建议改 <b>${esc(f.asset)}</b> · 涉及 ${esc(f.layers.join("、"))}</div>
      <p class="sym">${esc(f.symptom)}</p>
      ${brief ? "" : `${evidence(f.evidence)}<p class="sub"><b>怎么验证：</b>${esc(f.verify)}</p>${cites([f.cite])}`}
      ${brief ? "" : `<button type="button" class="ob-btn" data-prop="${esc(f.key)}" ${S.me.perms.includes("obs.run") ? "" : "disabled"}>生成改动建议</button>`}
    </div>`;
  }
  function bindFd(m) {
    m.querySelectorAll("[data-prop]").forEach((b) => b.onclick = async () => {
      try { propModal(await api("/api/obs/propose", { fkey: b.dataset.prop })); } catch (e) { alert(e.message); }
    });
  }
  function propModal(p) {
    const f = p.body.finding;
    const can = S.me.perms.includes("obs.approve");
    const open = p.status === "待审";
    modal(`<h2>改动建议 ${esc(p.pid)} · ${esc(p.status)}</h2>
      <p class="sub">${esc(p.agent_name)} · ${esc(f.title)} · 提出人 ${esc(p.by_user)} ${esc(p.created_at)}</p>
      <h4>现象</h4><p class="sub">${esc(f.symptom)}</p>${evidence(f.evidence)}
      <h4>要改哪里</h4><ul><li>改哪一层：<b>${esc(p.body.layers.join("、"))}</b></li><li>改哪类：<b>${esc(p.body.asset)}</b>（归因：${esc(f.cause)}）</li><li>从哪里看起：${esc(p.body.hint)}</li></ul>
      <h4>不改什么</h4><ul>${p.body.keep.map((k) => `<li>${esc(k)}</li>`).join("")}</ul>
      <h4>怎么验证</h4><p class="sub">${esc(p.body.verify)}</p>
      <h4>采用前要确认的四件事（第 23 章 23.7）</h4><ul>${p.body.four.map((k) => `<li>${esc(k)}</li>`).join("")}</ul>
      ${cites([f.cite])}
      ${p.status !== "待审" ? `<p class="sub">审批：${esc(p.decided_by || "")} ${esc(p.decided_at || "")} ${p.opinion ? "· 意见：" + esc(p.opinion) : ""}${p.packet ? `<br>改动包：${esc(p.packet)}` : ""}</p>` : ""}
      ${open ? `<div class="form"><textarea id="opinion" placeholder="审批意见（驳回必须写理由）"></textarea></div>` : ""}
      <div class="acts"><span class="note">${open ? (can ? "同意后只生成一份给开发的改动包，不会自动改任何文件" : "只有系统管理员能同意或驳回；你可以先把这条建议留在待审") : ""}</span>
        ${open ? `<button type="button" class="ob-btn warn" id="pNo" ${can ? "" : "disabled"}>驳回</button><button type="button" class="ob-btn" id="pYes" ${can ? "" : "disabled"}>同意，生成改动包</button>` : ""}
        <button type="button" class="ob-btn ghost" data-close>关闭</button></div><div class="msg" id="pMsg"></div>`);
    const act = async (ok) => {
      try {
        const r = await api(`/api/obs/proposals/${p.pid}/decide`, { ok, opinion: $("opinion").value });
        propModal(r);
        if (S.page === "fd") pFindings($("main"));
      } catch (e) { $("pMsg").className = "msg err"; $("pMsg").textContent = e.message; }
    };
    if ($("pYes")) $("pYes").onclick = () => act(true);
    if ($("pNo")) $("pNo").onclick = () => act(false);
  }
  async function pFindings(m) {
    const d = await api(`/api/obs/findings?agent=${S.agent}`);
    if (!S.agents.length) S.agents = (await api(`/api/obs/overview?agent=${S.agent}`)).agents;
    switcher();
    const cnt = { 高: 0, 中: 0, 低: 0 };
    d.rows.forEach((f) => cnt[f.sev]++);
    m.innerHTML = `
      <div class="on-dark"><p class="sub">由规则从回归结果、语料路由、真实轨迹、人工纠正和 Badcase 推出。归因按第 19 章分（没理解需求 / 没找到材料 / 没正确使用材料 / 工具 / 流程），改法按第 23 章 23.1 表（经验 / Skill / 规则与脚本 / 工作流 / Harness）。点「生成改动建议」先出弹窗，管理员同意后才生成改动包。</p>
      <p class="head-line">${esc(d.agent.name)}：高 <b>${cnt.高}</b> · 中 <b>${cnt.中}</b> · 低 <b>${cnt.低}</b></p></div>
      ${d.rows.map((f) => fdCard(f, false)).join("") || `<div class="card"><p class="empty">没有候选</p></div>`}
      <div class="card"><h3>改动建议 <small>${d.proposals.length} 条</small></h3>
        ${d.proposals.length ? `<table class="tt"><thead><tr><th>编号</th><th>对象</th><th>建议</th><th>状态</th><th>提出</th><th>审批</th></tr></thead><tbody>
          ${d.proposals.map((p) => `<tr class="r" data-pid="${esc(p.pid)}"><td>${esc(p.pid)}</td><td>${esc(p.agent_name)}</td><td>${esc(p.title)}</td><td>${esc(p.status)}</td><td>${esc(p.by_user)} ${esc((p.created_at || "").slice(5, 16))}</td><td>${esc(p.decided_by || "")} ${esc((p.decided_at || "").slice(5, 16))}</td></tr>`).join("")}
        </tbody></table>` : `<p class="empty">还没有</p>`}</div>`;
    bindFd(m);
    m.querySelectorAll("[data-pid]").forEach((tr) => tr.onclick = () => propModal(d.proposals.find((p) => p.pid === tr.dataset.pid)));
  }

  // ---------- 评测记录 ----------
  async function pRuns(m) {
    const [d, jobs] = await Promise.all([api("/api/obs/runs"), api("/api/obs/jobs")]);
    S.agents = d.agents;
    switcher();
    const ev = jobs.jobs.find((j) => j.job === "eval");
    m.innerHTML = `
      <div class="card"><h3>定时评测</h3><p class="sub">回归评测 · ${esc(ev ? ev.when : "")} · 上次 ${esc(ev && ev.last ? ev.last.at : "还没跑")}${ev && ev.last && ev.last.trigger ? `（${esc(ev.last.trigger)}）` : ""} · 定时器${jobs.scheduler_on ? "运行中" : "未启动"}。回归在独立临时库里跑，不碰业务库；大模型语料评测只手动跑。</p></div>
      <div class="card"><h3>评测记录</h3>
        <table class="tt"><thead><tr><th>编号</th><th>类型</th><th>触发</th><th>开始</th><th>用时</th><th>状态</th><th>结果</th></tr></thead><tbody>
        ${d.rows.map((r) => `<tr class="r" data-rid="${esc(r.run_id)}"><td>${esc(r.run_id)}</td><td>${r.kind === "llm" ? "大模型语料" : "回归"}</td><td>${esc(r.trigger)} · ${esc(r.by_user)}</td><td>${esc((r.started_at || "").slice(5, 19))}</td><td>${r.seconds} 秒</td><td>${esc(r.status)}</td><td>${r.summary.total != null ? `${r.summary.ok}/${r.summary.total}${r.summary.tok != null ? ` · ${r.summary.tok} tok` : ""}${r.summary.corpus ? ` · 规则语料 ${r.summary.corpus.ok}/${r.summary.corpus.total}` : ""}` : esc(r.summary.msg || "")}</td></tr>`).join("") || `<tr><td colspan="7" class="empty">还没有记录</td></tr>`}
        </tbody></table></div>
      <div class="card" id="runDetail"><p class="empty">点一次评测看逐条结果</p></div>`;
    m.querySelectorAll("[data-rid]").forEach((tr) => tr.onclick = async () => {
      const r = await api(`/api/obs/runs/${tr.dataset.rid}`);
      const box = $("runDetail");
      if (r.kind === "llm") {
        box.innerHTML = `<h3>${esc(r.run_id)} · 大模型语料 <small>${r.summary.ok}/${r.summary.total} · ${r.summary.tok} tok · P95 ${r.summary.p95_ms} 毫秒</small></h3>
          <table class="tt"><thead><tr><th>说法</th><th>应交给</th><th>实际</th><th>用量</th><th>耗时</th></tr></thead><tbody>
          ${r.results.map((x) => `<tr><td>${esc(x.say)}</td><td>${esc(x.agent_name)}</td><td class="${x.ok ? "ok-t" : "bad-t"}">${esc(x.got_name)}</td><td>${x.tok}</td><td>${x.ms}</td></tr>`).join("")}</tbody></table>`;
      } else {
        const by = r.summary.by_agent || {};
        box.innerHTML = `<h3>${esc(r.run_id)} · 回归 <small>${r.summary.ok}/${r.summary.total} 过 · ${esc(Object.entries(by).map(([k, v]) => `${(S.agents.find((a) => a.key === k) || {}).name} ${v[0]}/${v[1]}`).join("　"))}</small></h3>
          <table class="tt"><thead><tr><th></th><th>用例</th><th>归到</th><th>维度</th><th>用时</th></tr></thead><tbody>
          ${r.results.map((x) => `<tr><td class="${x.ok ? "ok-t" : "bad-t"}">${x.ok ? "过" : "没过"}</td><td>${esc(x.name)}${x.err ? `<div class="msg err">${esc(x.err.split("\n")[0])}</div>` : ""}</td><td>${esc((x.agent_names || []).join("、") || "未归档")}</td><td>${esc((x.dims || []).join(" "))}</td><td>${x.seconds}</td></tr>`).join("")}</tbody></table>`;
      }
    });
  }

  // ---------- 跑评测 ----------
  async function startRun(kind) {
    try {
      const r = await api("/api/obs/run", { kind });
      if (!r.ok) { alert(r.msg); return; }
      watch();
    } catch (e) { alert(e.message); }
  }
  $("runReg").onclick = () => startRun("regress");
  $("runLlm").onclick = () => {
    modal(`<h2>用大模型跑一遍语料？</h2><p class="sub">会把「能问什么」里的每一句（约 47 句）各发给大模型一次，看它交给哪个智能体，并记下用量和耗时。会产生大模型费用，所以不进定时任务。</p>
      <div class="acts"><button type="button" class="ob-btn ghost" data-close>不跑</button><button type="button" class="ob-btn" id="llmGo">开始跑</button></div>`);
    $("llmGo").onclick = () => { closeModal(); startRun("llm"); };
  };
  async function watch() {
    clearInterval(S.poll);
    const tick = async () => {
      const r = await api("/api/obs/runs").catch(() => null);
      if (!r) return;
      if (r.running) {
        $("runBar").hidden = false;
        $("runBar").textContent = `正在跑「${r.running}」……跑完自动刷新（回归约 30 秒）`;
        $("runReg").disabled = $("runLlm").disabled = true;
      } else {
        $("runBar").hidden = true;
        clearInterval(S.poll);
        who();
        render();
      }
    };
    S.poll = setInterval(tick, 2000);
    tick();
  }

  (async () => {
    await login();
    who();
    await render();
    const r = await api("/api/obs/runs").catch(() => null);
    if (r && r.running) watch();
  })();
})();
