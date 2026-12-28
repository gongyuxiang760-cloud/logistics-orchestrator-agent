/**
 * 工作台：一个对话框多轮；每轮内容都来自服务端结果包；写操作只走问答卡 → 草稿接口。
 */
(function () {
  const { API, esc, toast } = window.POC;
  const $ = (id) => document.getElementById(id);
  const stream = $("stream");
  const S = { task: null, turns: [], quote: null, ask: null, busy: false, focus: 0, hold: false, pending: null };

  const fmtMs = (ms) => (ms < 1000 ? `${ms} 毫秒` : `${(ms / 1000).toFixed(1)} 秒`);
  const MOD = window.POC.MOD;

  // —— 欢迎页 ——
  const CAPS = [
    ["单据录入", "微信群导出的磅单、司机在运输系统小程序上传的回单，或直接把图片拖进来：本机识别、装卸配对，你复核后写入运输系统并回读核对；开单群信息也能筛出自家车，出派车草稿、确认后指派车辆。"],
    ["对账报账", "承运商对账表对台账和运输系统重算，列出差异；你逐条处理、换人复核，生成运输系统导入文件，账单在运输系统里走生成、发送、承运商确认；对账行可发微信给司机确认并留电子凭证。"],
    ["车辆档案管理", "车辆缺件、证照与保险到期提醒，资料入档、自动套表迎检、回写运输系统（要审批）。"],
    ["车辆运行与维保", "一期（维保）：维保资料到位台账、工单结构事实校验、绕车检查辅助初标与预警；出车巡检群图片按车牌与出车归集，缺图与模糊提示，车管岗人工确认。"],
    ["经营测算", "一趟货至少收多少：空返、确定回货、回程不确定三种方案对比，公式和代入数字可逐项展开。"],
    ["经营问数", "五车两路线可研四组合利润、对账与车队进度，按指标口径回答；未授权指标拒答并给待核清单。"],
    ["车货匹配", "一批货自有车接不接得住、走法怎么选、缺口拆给哪几家承运商、每圈补几次电；委派承运商要审批。运力紧张时可发布应急发单，附近运力抢单 / 竞价后确认成交。"],
    ["货源发现", "每天采集公开网站的新货源与变化，按关注词推送，可标记跟进。"],
    ["政策监测", "政策新增、修订、失效与接续提示，逐字摘录并关联相关货源。"],
  ];
  async function welcome() {
    const me = window.POC_ME;
    const h = new Date().getHours();
    const greet = h < 12 ? "上午好" : h < 18 ? "下午好" : "晚上好";
    stream.innerHTML = `<div class="insight">
      <h3>${greet}，${esc(me.name)}（${esc(me.role)}）。直接说要办的事就行。</h3>
      <p>比如说说哪批单据要录、哪个承运商哪一期的账要对；我会判断该找哪个智能体，问不清的会先问你。确认之前不写入任何系统。</p>
      <div class="caps">${CAPS.map(([t, d]) => `<div><b>${esc(t)}</b>${esc(d)}</div>`).join("")}</div>
      <div class="mod-links"><b>模块工作台</b>：<a href="match.html">车货匹配 · 应急调度</a>　<a href="recon.html">对账报账 · 司机对账确认</a>　<a href="vehicle.html">车辆运行与维保 · 出车巡检</a></div>
      <div class="drop" id="dropHint"><b>传单据</b>：把磅单照片或扫描件、承运商对账表（.xlsx）拖到这里，或点这里选文件</div>
      <p id="inboxLine" style="margin-top:10px;font-size:12px;color:var(--faint)"></p>
      <p style="margin-top:4px;font-size:12px;color:var(--faint)">不知道还能问什么？看左侧 <a href="ask.html">能问什么</a>，按智能体列了能办的事和各种问法。不同岗位能做的事不同：点左下角个人中心切换岗位。司机端在 <a href="driver.html" target="_blank">司机小程序</a>，写入结果在 <a href="tms.html" target="_blank">运输系统</a> 里核对。</p>
    </div>`;
    $("dropHint").onclick = () => $("fileIn").click();
    $("turnRail").classList.remove("on");
    $("dockStats").textContent = "";
    paintConds();
    try {
      const ib = await API.get("/api/inbox");
      const parts = [];
      if (ib.wechat.length) parts.push(`微信群导出收件夹里有 ${ib.wechat.length} 张图还没录`);
      if (ib.recon.length) parts.push(`对账收件夹里有 ${ib.recon.length} 个表`);
      $("inboxLine").textContent = parts.length ? `${parts.join("；")}。识别方式：${ib.ocr}。` : `识别方式：${ib.ocr}。`;
    } catch (e) { /* 无单据权限的岗位不显示收件夹 */ }
  }

  // —— 传单据：图片进单据录入，xlsx 进对账 ——
  const readAsData = (f) => new Promise((ok, bad) => {
    const r = new FileReader();
    r.onload = () => ok({ name: f.name, data: r.result });
    r.onerror = () => bad(new Error(`${f.name} 读不出来`));
    r.readAsDataURL(f);
  });
  async function uploadFiles(list) {
    const files = [...list].filter((f) => /\.(png|jpe?g|heic|webp|xlsx|xls)$/i.test(f.name));
    if (!files.length) return toast("只收图片（磅单照片、扫描件）和 .xlsx 对账表", "bad");
    if (S.busy) return;
    const imgs = files.filter((f) => !/\.xlsx?$/i.test(f.name));
    const books = files.filter((f) => /\.xlsx?$/i.test(f.name));
    S.pending = `上传 ${files.map((f) => f.name).join("、")}`;
    paint();
    let out;
    try {
      out = await API.post("/api/intake/upload", { files: await Promise.all(files.map(readAsData)) });
    } catch (e) {
      S.pending = null;
      paint();
      if (!S.turns.length) welcome();
      return toast(e.message, "bad");
    }
    S.pending = null;
    if (imgs.length) {
      const miss = out.unknown && out.unknown.length ? `（其中 ${out.unknown.join("、")} 没认出单据）` : "";
      await send(`我刚传了 ${imgs.length} 张单据${miss}，帮我录一下`, { intent: "doc", params: { batch: out.batch_id } });
    }
    if (books.length) await send(`我刚传了对账表 ${books.map((f) => f.name).join("、")}，帮我对一下`, { intent: "recon" });
  }

  // —— 轮次 ——
  function turnHtml(t, i) {
    const quote = t.quote ? `<span class="qq">❝ ${esc(t.quote)}</span>` : "";
    const bub = t.question ? `<div class="ubub"><div class="uq">${quote}${esc(t.question)}</div></div>` : "";
    const steps = t.trace || [];
    const think = steps.length ? `<details class="think" data-think="${i}"${t._open ? " open" : ""}><summary>思考与执行过程 · ${steps.length} 步 · 点此展开或收起</summary>
      <ol>${steps.map((s) => `<li class="${s.ok ? "" : "fail"}"><b>${esc(s.step)}</b>　${esc(s.detail)}</li>`).join("")}</ol></details>` : "";
    const body = window.R.envelope(t.envelope) + (t.expansions || []).map((e) => window.R.expansion(e)).join("");
    const canPin = t.envelope && t.envelope.module !== "clarify" && !t.envelope.status.degraded;
    const meta = `<div class="turn-meta">
      <button type="button" data-copy="${i}">复制</button>
      ${canPin ? `<button type="button" data-pin="${i}">钉到看板</button>` : ""}
      <span class="pill">用量 ${t.usage_tok} tok</span><span>用时 ${fmtMs(t.elapsed_ms)}</span><span>${esc((t.at || "").slice(5, 16))}</span></div>`;
    return `<div class="turnbox" data-turn="${i}">${bub}${think}<div class="tbody">${body}</div>${meta}</div>`;
  }

  function paint(scrollTo) {
    window.R.reset();
    const pending = S.pending ? `<div class="turnbox"><div class="ubub"><div class="uq">${esc(S.pending)}</div></div>
      <div class="think"><summary><span class="loading-dot"></span>正在处理…</summary></div></div>` : "";
    stream.innerHTML = S.turns.map(turnHtml).join("") + pending;
    paintRail();
    paintStats();
    paintConds();
    if (window.P0Fx) requestAnimationFrame(() => window.P0Fx.enhanceStream());
    if (scrollTo) {
      requestAnimationFrame(() => scrollTo.scrollIntoView ? scrollTo.scrollIntoView({ behavior: "smooth", block: "start" }) : null);
    } else if (!S.hold) {
      S.focus = Math.max(0, S.turns.length - 1);
      stream.scrollTop = stream.scrollHeight;
      paintRail();
    }
    S.hold = false;
  }

  function paintRail() {
    const rail = $("turnRail");
    const n = S.turns.length;
    if (n < 2) { rail.classList.remove("on"); rail.innerHTML = ""; return; }
    rail.classList.add("on");
    const ticks = S.turns.map((t, i) => `<button type="button" class="tick${i === S.focus ? " on" : ""}" data-jump="${i}">${i + 1}</button>`).join("");
    const tips = S.turns.map((t, i) => `<button type="button" class="${i === S.focus ? "on" : ""}" data-jump="${i}"><b>第 ${i + 1} 轮 · ${esc(t.question || "结果")}</b>
      <span>${esc(t.envelope ? t.envelope.conclusion.slice(0, 42) : "")}</span></button>`).join("");
    rail.innerHTML = ticks + `<div class="tip">${tips}</div>`;
    rail.querySelectorAll("[data-jump]").forEach((b) => { b.onclick = () => jump(Number(b.dataset.jump)); });
  }

  function jump(i) {
    const box = stream.querySelector(`.turnbox[data-turn="${i}"]`);
    if (!box) return;
    S.focus = i;
    box.scrollIntoView({ behavior: "smooth", block: "start" });
    box.classList.add("flash");
    setTimeout(() => box.classList.remove("flash"), 900);
    paintRail();
  }

  function paintStats() {
    if (!S.turns.length) { $("dockStats").textContent = ""; return; }
    const tok = S.turns.reduce((s, t) => s + (t.usage_tok || 0), 0);
    const ms = S.turns.reduce((s, t) => s + (t.elapsed_ms || 0), 0);
    $("dockStats").textContent = `本会话 ${S.turns.length} 轮 · 合计 ${tok} tok · 合计用时 ${fmtMs(ms)}`;
  }

  // —— 右侧：当前条件 ——
  function lastEnv() {
    for (let i = S.turns.length - 1; i >= 0; i--) {
      const e = S.turns[i].envelope;
      if (e && e.module !== "clarify" && !(e.status || {}).degraded && e.blocks.length > 1) return e;
    }
    return null;
  }

  function paintConds() {
    const box = $("conds");
    const env = lastEnv();
    if (!env) { box.innerHTML = `<div class="cond">还没有条件<span class="hint">问一件事后，这里列出本轮用到的条件</span></div>`; return; }
    if (env.conditions) {
      const c = env.conditions;
      const field = (f) => {
        const ctl = f.type === "select"
          ? `<select name="${f.key}">${f.options.map(([v, l]) => `<option value="${esc(v)}"${String(v) === String(f.value) ? " selected" : ""}>${esc(l)}</option>`).join("")}</select>`
          : `<input name="${f.key}" value="${esc(f.value)}"${f.default != null ? ` data-default="${esc(f.default)}"` : ""} />`;
        const note = f.changed ? `<span class="cf-note chg">已改 · ${esc(f.orig || "")}</span>` : f.orig ? `<span class="cf-note">${esc(f.orig)}</span>` : "";
        return `<label class="${f.changed ? "chg" : ""}">${esc(f.label)}${f.changed ? '<em class="cf-tag">已改</em>' : ""}${ctl}${note}</label>`;
      };
      const groups = c.groups || [[null, "", true]];
      const body = groups.map(([g, title, open]) => {
        const fs = c.fields.filter((f) => (f.group || null) === g);
        if (!g) return fs.map(field).join("");
        const n = fs.filter((f) => f.changed).length;
        if (g === "turn") return `<div class="cf-grp"><div class="cf-h">${esc(title)}</div>${fs.map(field).join("")}</div>`;
        const gn = (c.group_notes || {})[g];
        return `<details class="cf-grp"${open ? " open" : ""}><summary class="cf-h">${esc(title)}${n ? ` · 已改 ${n} 项` : ""}</summary>${fs.map(field).join("")}${gn ? `<span class="cf-note cf-lock">${esc(gn)}</span>` : ""}</details>`;
      }).join("");
      box.innerHTML = `<div class="cond-form" id="condForm">${body}
        <button type="button" id="btnRecalc">按这些条件重算</button>
        ${c.changed ? `<button type="button" id="btnReset" class="ghost">恢复原表值（${c.changed} 项）</button>` : ""}
        <span class="hint">重算生成新的一轮，旧轮保留；金额都是估算。${c.groups ? "换线路后，里程、吨工资、通行费等随线路的参数回到新线路的原表值。" : ""}</span></div>`;
      const collect = (reset) => {
        const params = {};
        $("condForm").querySelectorAll("[name]").forEach((el) => {
          const v = el.value.trim();
          if (el.dataset.default != null) params[el.name] = reset || v === el.dataset.default ? "" : v;
          else params[el.name] = v;
        });
        return Object.assign({}, env.data.params || {}, params);
      };
      $("btnRecalc").onclick = () => send("按右侧条件重算", { intent: c.module, params: collect(false) });
      if ($("btnReset")) $("btnReset").onclick = () => send("参数恢复原表值后重算", { intent: c.module, params: collect(true) });
      return;
    }
    const b = env.basis || {};
    const items = [[`${MOD[env.module] || "任务"}`, "当前模块"]];
    if (b.rule_version) items.push([`规则版本 ${b.rule_version} · 可确认线 ${Number(b.confirm_line).toFixed(2)}`, "改动由抽检触发，留版本"]);
    (b.source || []).forEach((s) => items.push([s.split("（")[0], "数据来源"]));
    if (b.read_at) items.push([`读取于 ${b.read_at.slice(5, 16)}`, "每次提问都重新读取"]);
    box.innerHTML = items.map(([t, h]) => `<div class="cond" data-cond="${esc(t)}">${esc(t)}<span class="hint">${esc(h)} · 点一下带进对话追问</span></div>`).join("");
    box.querySelectorAll("[data-cond]").forEach((el) => {
      el.onclick = () => { $("q").value = `关于「${el.dataset.cond}」：`; $("q").focus(); };
    });
  }

  async function paintPins() {
    const pins = await API.get("/api/pins");
    $("pins").innerHTML = pins.length ? pins.slice(0, 8).map((p) => `<div class="pin" data-pt="${esc(p.task_id)}" data-pturn="${p.turn_id}">
      ${esc(p.conclusion.slice(0, 46))}${p.conclusion.length > 46 ? "…" : ""}
      <div class="meta">${esc(MOD[p.module] || "")} · 第 ${p.version} 版 · ${esc(p.created_at.slice(5, 16))}</div></div>`).join("")
      : `<div class="cond">还没有钉住的结果<span class="hint">每轮下方点「钉到看板」</span></div>`;
    $("pins").querySelectorAll("[data-pt]").forEach((el) => {
      el.onclick = () => {
        if (el.dataset.pt === S.task) {
          const i = S.turns.findIndex((t) => String(t.turn_id) === el.dataset.pturn);
          if (i >= 0) jump(i);
        } else location.href = `app.html?task=${encodeURIComponent(el.dataset.pt)}&turn=${el.dataset.pturn}`;
      };
    });
  }

  // —— 引用 ——
  function setQuote(q) {
    S.quote = q;
    const bar = $("qbar");
    if (!q) { bar.classList.remove("on"); bar.innerHTML = ""; return; }
    bar.classList.add("on");
    bar.innerHTML = `<div class="qchip"><b>❝ ${esc(q.label)}</b> ${esc(q.text.slice(0, 60))}<button type="button" class="x" id="qx">×</button></div>`;
    $("qx").onclick = () => setQuote(null);
    $("q").focus();
  }

  // —— 发问 ——
  async function send(text, opts) {
    opts = opts || {};
    text = (text || "").trim();
    if (S.busy || (!text && !opts.intent)) return;
    S.busy = true;
    closeAsk();
    S.pending = text || "…";
    paint();
    try {
      const turn = await API.post("/api/ask", {
        text, task_id: S.task, intent: opts.intent || null, params: opts.params || null,
        quote: S.quote ? `${S.quote.label}：${S.quote.text}` : null,
      });
      if (!S.task) {
        S.task = turn.task_id;
        history.replaceState(null, "", `app.html?task=${encodeURIComponent(S.task)}`);
      }
      S.turns.push(turn);
      setQuote(null);
      $("q").value = "";
      S.pending = null;
      paint();
      if (turn.ask) openAsk(turn.ask, S.turns.length - 1);
      window.POC.paintHistory(S.task);
    } catch (e) {
      S.pending = null;
      paint();
      toast(e.message, "bad");
    } finally {
      S.busy = false;
    }
  }

  async function reload(scrollBottom) {
    const data = await API.get(`/api/sessions/${encodeURIComponent(S.task)}`);
    S.turns = data.turns;
    if (!scrollBottom) S.hold = true;
    paint();
  }

  // —— 原位下钻 ——
  async function doAct(i, act) {
    const t = S.turns[i];
    try {
      const out = await API.post("/api/act", { task_id: S.task, turn_id: t.turn_id, name: act.name, params: act.params || {} });
      if (out.expand) {
        t.expansions = (t.expansions || []).concat([{ act: act.name, params: act.params, blocks: out.expand }]);
        S.hold = true;
        paint();
        const boxes = stream.querySelectorAll(`.turnbox[data-turn="${i}"] .insight.exp`);
        const last = boxes[boxes.length - 1];
        if (last) last.scrollIntoView({ behavior: "smooth", block: "start" });
      }
      if (out.ask) openAsk(out.ask, i);
    } catch (e) {
      toast(e.message, "bad");
    }
  }

  async function pinTurn(i) {
    try {
      const r = await API.post("/api/pins", { task_id: S.task, turn_id: S.turns[i].turn_id });
      toast(`已钉到看板（第 ${r.version} 版）；追问不会改这张卡`);
      paintPins();
    } catch (e) { toast(e.message, "bad"); }
  }

  function onChip(i, c) {
    const t = S.turns[i];
    if (c.pin) return pinTurn(i);
    if (c.act) return doAct(i, c.act);
    if (c.retry) return send(t.question || "重试", {});
    if (c.recalc) {
      const env = t.envelope;
      return send(c.label, { intent: env.module, params: Object.assign({}, env.data.params || {}, c.recalc) });
    }
    if (c.ask) return send(c.ask, { intent: c.intent, params: c.params || null });
  }

  // —— 问答卡（输入框上方）——
  function openAsk(ask, i) {
    if (ask.status && ask.status !== "待确认") return;
    S.ask = { spec: ask, turn: i, pick: null };
    const lvl = ask.level ? ` · ${ask.level}` : "";
    $("hitlTopic").textContent = (ask.kind === "confirm" ? "需要你确认" : ask.kind === "fill" ? "还差一项条件" : "请选择") + lvl;
    $("hitlQ").textContent = ask.question || ask.title || "";
    $("hitlRows").innerHTML = (ask.rows || []).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join("");
    $("hitlOpts").innerHTML = (ask.options || []).map((o, k) => `<button type="button" class="hitl-opt" data-opt="${k}"><i>${String.fromCharCode(65 + k)}</i>
      <div><b>${esc(o.label)}</b>${o.id === "no" ? "<span>不写入，草稿作废</span>" : o.id === "submit" ? "<span>审批通过后才写入</span>" : ""}</div></button>`).join("");
    $("hitlCustom").value = "";
    $("hitlCustomWrap").style.display = ask.allow_text === false ? "none" : "";
    $("hitlPage").textContent = ask.draft_id ? `草稿 ${ask.draft_id}` : "";
    $("hitlNext").disabled = true;
    $("hitlOpts").querySelectorAll("[data-opt]").forEach((b) => {
      b.onclick = () => {
        S.ask.pick = Number(b.dataset.opt);
        $("hitlOpts").querySelectorAll(".hitl-opt").forEach((x) => x.classList.toggle("on", x === b));
        $("hitlNext").disabled = false;
      };
    });
    $("hitl").classList.add("on");
  }

  function closeAsk() {
    S.ask = null;
    $("hitl").classList.remove("on");
  }

  async function submitAsk() {
    const a = S.ask;
    if (!a) return;
    const spec = a.spec;
    const custom = $("hitlCustom").value.trim();
    const opt = a.pick == null ? null : spec.options[a.pick];
    $("hitlNext").disabled = true;
    try {
      if (spec.kind === "confirm") {
        if (!opt) { closeAsk(); return send(custom, {}); }
        const path = opt.id === "submit" ? "submit" : opt.id === "no" ? "cancel" : "confirm";
        const t = await API.post(`/api/drafts/${spec.draft_id}/${path}`, { note: custom, label: spec.label });
        closeAsk();
        await reload(true);
        toast(t.envelope ? t.envelope.conclusion : "已处理");
        window.POC.paintHistory(S.task);
        return;
      }
      if (spec.kind === "clarify") {
        closeAsk();
        return opt ? send(opt.ask, { intent: opt.intent }) : send(custom, {});
      }
      if (spec.kind === "fill") {
        closeAsk();
        if (opt) return send(spec.text, { intent: spec.intent || "calc", params: Object.assign({}, spec.base, opt.fill) });
        return send(`${spec.text}，${custom}`, { intent: spec.intent || "calc", params: spec.base });
      }
      if (spec.kind === "choose") {
        closeAsk();
        if (opt) return doAct(a.turn, opt.act);
        const ta = spec.text_act;
        return doAct(a.turn, { name: ta.name, params: Object.assign({}, ta.params, { [ta.param]: custom }) });
      }
    } catch (e) {
      $("hitlNext").disabled = false;
      toast(e.message, "bad");
    }
  }

  // —— 事件委托 ——
  function turnIndex(el) {
    const box = el.closest(".turnbox");
    return box ? Number(box.dataset.turn) : S.turns.length - 1;
  }

  function prCollect(pid) {
    const card = stream.querySelector(`[data-pr-card="${pid}"]`);
    const edits = {};
    card.querySelectorAll("[data-pr]").forEach((el) => { edits[el.dataset.k] = el.value.trim(); });
    return { card, edits };
  }

  function prSettle(pid) {
    const { card, edits } = prCollect(pid);
    const t = window.R.get(pid).trip;
    const val = (side) => {
      const k = `${side}.net`;
      if (k in edits) return edits[k] === "" ? null : Math.round(parseFloat(edits[k]) * 1000);
      return t[side] ? t[side].net : null;
    };
    const l = val("load"), u = val("unload");
    const out = card.querySelector("[data-pr-settle]");
    if (l == null || u == null || isNaN(l) || isNaN(u)) { out.textContent = "还有格子没填"; return; }
    out.textContent = u < l ? `${(u / 1000).toFixed(2)} 吨（取自卸货单）` : `${(l / 1000).toFixed(2)} 吨（取自装货单）`;
  }

  stream.addEventListener("input", (e) => {
    const el = e.target.closest("[data-pr]");
    if (el) prSettle(el.dataset.pr);
  });

  stream.addEventListener("click", (e) => {
    const more = e.target.closest("[data-more]");
    if (more) { more.closest(".tbl-wrap").classList.add("all"); return; }
    const cp = e.target.closest("[data-copy]");
    if (cp) {
      const t = S.turns[Number(cp.dataset.copy)];
      const text = `${t.question || ""}\n${t.envelope ? t.envelope.conclusion : ""}`.trim();
      if (navigator.clipboard) navigator.clipboard.writeText(text);
      cp.textContent = "已复制";
      setTimeout(() => { cp.textContent = "复制"; }, 900);
      return;
    }
    const pin = e.target.closest("[data-pin]");
    if (pin) return pinTurn(Number(pin.dataset.pin));
    const fs = e.target.closest("[data-form-submit]");
    if (fs) {
      const f = window.R.get(fs.dataset.formSubmit);
      const values = {};
      stream.querySelectorAll(`[data-form="${fs.dataset.formSubmit}"] input[name]`).forEach((el) => { values[el.name] = el.value; });
      return doAct(turnIndex(fs), { name: f.submit.act, params: Object.assign({}, f.params, { values }) });
    }
    const go = e.target.closest("[data-pr-go]");
    if (go) {
      const pid = go.dataset.prGo;
      const { trip: t, batch } = window.R.get(pid);
      const { card, edits } = prCollect(pid);
      const changed = {};
      Object.entries(edits).forEach(([k, v]) => {
        const [side, f] = k.split(".");
        const raw = t[side] ? t[side][f] : null;
        const orig = raw == null ? "" : ["gross", "tare", "net"].includes(f) ? (raw / 1000).toFixed(2) : String(raw);
        if (v !== orig) changed[k] = v;
      });
      const wbSel = card.querySelector("[data-pr-wb]");
      const reason = card.querySelector("[data-pr-reason]").value;
      return doAct(turnIndex(go), { name: "doc.trip_draft", params: { trip_id: t.trip_id, batch, edits: changed, reason, waybill_no: wbSel ? wbSel.value : t.waybill_no } });
    }
    const fx = e.target.closest("[data-fix-go]");
    if (fx) {
      const pid = fx.dataset.fixGo;
      const { trip: t, batch } = window.R.get(pid);
      const card = stream.querySelector(`[data-pr-card="${pid}"]`);
      const values = {};
      card.querySelectorAll("[data-fix]").forEach((el) => { if (el.value.trim()) values[el.dataset.k] = el.value.trim(); });
      if (!Object.keys(values).length) return toast("还没填任何看不清的格子", "bad");
      const reason = card.querySelector("[data-fix-reason]").value;
      return doAct(turnIndex(fx), { name: "doc.fix_draft", params: { trip_id: t.trip_id, batch, values, reason } });
    }
    const el = e.target.closest("[data-a]");
    if (!el) return;
    if (e.target.closest("a[href]")) return;
    e.stopPropagation();
    const o = window.R.get(el.dataset.a);
    const i = turnIndex(el);
    if (o.type === "quote") {
      stream.querySelectorAll(".gs-quoted").forEach((x) => x.classList.remove("gs-quoted"));
      el.closest(".gs-quotable").classList.add("gs-quoted");
      return setQuote({ label: o.label, text: String(o.text) });
    }
    if (o.type === "act") return doAct(i, o.act);
    if (o.type === "chip") return onChip(i, o.chip);
    if (o.type === "open_ask") return openAsk(o.ask, i);
  });

  stream.addEventListener("toggle", (e) => {
    const d = e.target.closest && e.target.closest("[data-think]");
    if (d) S.turns[Number(d.dataset.think)]._open = d.open;
  }, true);

  $("btnUp").onclick = () => $("fileIn").click();
  $("fileIn").onchange = (e) => { const fl = e.target.files; if (fl.length) uploadFiles(fl); e.target.value = ""; };
  const panelB = document.querySelector(".panel-b");
  ["dragenter", "dragover"].forEach((ev) => panelB.addEventListener(ev, (e) => { e.preventDefault(); panelB.classList.add("dragging"); }));
  panelB.addEventListener("dragleave", (e) => { if (!panelB.contains(e.relatedTarget)) panelB.classList.remove("dragging"); });
  panelB.addEventListener("drop", (e) => {
    e.preventDefault();
    panelB.classList.remove("dragging");
    if (e.dataTransfer.files.length) uploadFiles(e.dataTransfer.files);
  });
  stream.addEventListener("mouseover", (e) => {
    const tr = e.target.closest("[data-hl]");
    stream.querySelectorAll(".fb.hot").forEach((x) => x.classList.remove("hot"));
    if (tr) { const b = stream.querySelector(`[data-hb="${tr.dataset.hl}"]`); if (b) b.classList.add("hot"); }
  });
  $("send").onclick = () => send($("q").value, {});
  $("q").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) send($("q").value, {}); });
  $("hitlNext").onclick = submitAsk;
  $("hitlSkip").onclick = closeAsk;
  $("hitlClose").onclick = closeAsk;
  $("hitlCustom").addEventListener("input", () => { $("hitlNext").disabled = !$("hitlCustom").value.trim() && S.ask && S.ask.pick == null; });
  stream.addEventListener("scroll", () => {
    const boxes = [...stream.querySelectorAll(".turnbox[data-turn]")];
    const top = stream.getBoundingClientRect().top;
    const i = boxes.findIndex((b) => b.getBoundingClientRect().bottom > top + 40);
    if (i >= 0 && i !== S.focus) { S.focus = i; paintRail(); }
  });

  function tick() {
    const d = new Date();
    $("clock").textContent = `${d.getMonth() + 1}月${d.getDate()}日 ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  }

  async function boot() {
    tick();
    setInterval(tick, 30000);
    const url = new URLSearchParams(location.search);
    S.task = url.get("task");
    const report = url.get("report");
    if (report && !S.task) {
      try {
        const turn = await API.post(`/api/reports/${encodeURIComponent(report)}/open`, {});
        S.task = turn.task_id;
        history.replaceState(null, "", `app.html?task=${encodeURIComponent(S.task)}`);
      } catch (e) {
        toast(e.message, "bad");
      }
    }
    await window.POC.init({ task: S.task });
    paintPins();
    const askQ = url.get("ask");
    if (!S.task && askQ) {
      history.replaceState(null, "", "app.html");
      const batch = url.get("batch");
      return send(askQ, { intent: url.get("intent"), params: batch ? { batch } : null });
    }
    const draft = url.get("draft");
    if (!S.task && draft) {
      history.replaceState(null, "", "app.html");
      welcome();
      $("q").value = draft;
      $("q").focus();
      return;
    }
    if (!S.task) return welcome();
    try {
      await reload(true);
    } catch (e) {
      toast(e.message, "bad");
      S.task = null;
      return welcome();
    }
    const focus = url.get("turn");
    if (focus) {
      const i = S.turns.findIndex((t) => String(t.turn_id) === focus);
      if (i >= 0) setTimeout(() => jump(i), 200);
    }
    const last = S.turns[S.turns.length - 1];
    if (last && last.ask && !last.ask.draft_id) openAsk(last.ask, S.turns.length - 1);
  }
  boot();
})();
