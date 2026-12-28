/* 业务模块页共享脚本：
 * data-page=match   → 车货匹配（应急调度）
 * data-page=recon   → 对账报账（司机对账确认）
 * data-page=vehicle → 车辆运行与维保（出车巡检）
 * 每页只渲染本模块内容；写操作先出确认卡，确认后落库。 */
(function () {
  const { API, esc, toast } = window.POC;
  const $ = (id) => document.getElementById(id);
  const PAGE = document.body.dataset.page || "match";
  let S = null;
  const D = { spot: null, confirm: null, patrol: null };
  const RES = { spot: "", confirm: "", patrol: "" };
  const SEL = { driver: null, rowKey: null };
  const PATROL = { timer: null, lastSync: "", running: false };

  const ST_CLS = {
    "抢单中": "blue", "已接单": "green", "已取消": "gray", "已超时": "gray",
    "已提交": "warn", "已中标": "green", "未中标": "gray", "已失效": "gray",
    "未发送": "gray", "已发送": "blue", "已确认": "green",
    "已完成": "green", "进行中": "blue", "待装货": "warn",
    "已初标": "teal", "已发预警": "red", "已人工确认正常": "green", "已人工确认异常": "red",
    "正常": "green", "疑似异常": "red", "待人工确认": "warn",
  };
  const badge = (s) => `<span class="badge ${ST_CLS[s] || "gray"}">${esc(s)}</span>`;
  const money = (v) => Number(v || 0).toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  function initSel() {
    if (!S) return;
    const drvPlates = S.spot.drivers.map((d) => d.plate);
    if (!SEL.driver || drvPlates.indexOf(SEL.driver) < 0) SEL.driver = drvPlates[0];
    const rows = S.confirm.rows;
    if (!SEL.rowKey || !rows.some((r) => r.row_key === SEL.rowKey)) {
      const pick = rows.find((r) => r.status === "已发送") || rows.find((r) => r.status === "未发送") || rows[0];
      SEL.rowKey = pick ? pick.row_key : null;
    }
  }

  /* ---------- 通用：确认卡与单据 ---------- */
  function draftCard(d, key) {
    const lines = (d.lines || []).map(([k, v]) => `<div class="dl"><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join("");
    return `<div class="draft-card">
      <div class="draft-h"><b>确认卡</b><span class="badge warn">待确认 · 还没写入</span></div>
      <div class="draft-title">${esc(d.title || "")}</div>
      <div class="draft-lines">${lines}</div>
      <div class="muted">草稿号 ${esc(d.draft_id)} · ${esc(d.kind_text || "")} · ${esc(d.level || "本岗确认")}（须由发起人本人确认）</div>
      <div class="acts">
        <button type="button" class="btn primary" data-draft-ok="${key}">确认写入</button>
        <button type="button" class="btn ghost" data-draft-no="${key}">取消</button>
      </div>
    </div>`;
  }

  function paintDraft(key, hostId) {
    const host = $(hostId);
    if (!host) return;
    host.innerHTML = (RES[key] ? `<div class="result-note">${esc(RES[key])}</div>` : "") + (D[key] ? draftCard(D[key], key) : "");
    const ok = host.querySelector("[data-draft-ok]");
    const no = host.querySelector("[data-draft-no]");
    if (ok) ok.onclick = () => confirmDraft(key);
    if (no) no.onclick = () => cancelDraft(key);
  }

  async function confirmDraft(key) {
    const d = D[key];
    if (!d) return;
    try {
      const r = await API.post("/api/scenes/confirm", { draft_id: d.draft_id });
      D[key] = null;
      RES[key] = r.summary || "已写入";
      toast(r.summary || "已写入", "ok");
      await load();
      paintTabDraft(key);
    } catch (e) {
      toast(e.message || "确认失败", "bad");
    }
  }

  async function cancelDraft(key) {
    const d = D[key];
    if (!d) return;
    try { await API.post("/api/scenes/cancel", { draft_id: d.draft_id }); } catch (e) { /* 草稿可能已失效 */ }
    D[key] = null;
    paintTabDraft(key);
    toast("已取消，没有写入任何系统");
  }

  function paintTabDraft(key) {
    paintDraft(key, key === "spot" ? "spotDraftHost" : key === "confirm" ? "confirmDraftHost" : "patrolDraftHost");
  }

  async function makeDraft(key, body) {
    try {
      const res = await API.post("/api/scenes/draft", body);
      D[key] = res;
      RES[key] = "";
      if (key === "confirm" && body.row_key) SEL.rowKey = body.row_key;
      renderAll();
      toast("已生成确认卡，确认后才会写入");
    } catch (e) {
      toast(e.message || "没能生成确认卡", "bad");
    }
  }

  async function load() {
    S = await API.get("/api/scenes/overview");
    initSel();
    renderAll();
  }

  /* ---------- 车货匹配：应急调度 ---------- */
  function renderSpot() {
    const can = S.can.spot;
    $("btnPublish").disabled = !can;
    $("spotPermNote").textContent = can ? "" : "当前岗位无「车货匹配」权限，请切换调度岗后发单。";
    const active = S.spot.orders.find((o) => o.status === "抢单中") || S.spot.orders[0] || null;
    if (window.XinggangMap) {
      window.XinggangMap.create($("spotMap"), { route: S.spot.map || { coords: [] }, vehicles: S.spot.nearby, activeOrder: active });
    }
    const route = S.spot.map || {};
    if ($("spotRouteLine")) {
      const info = [];
      if (route.km) info.push(`${Number(route.km).toFixed(1)} km`);
      if (route.duration_min) info.push(`约 ${route.duration_min} 分钟`);
      if (route.source) info.push(route.source);
      $("spotRouteLine").textContent = route.origin ? `${route.origin} → ${route.dest} · ${info.join(" · ")}` : "";
    }
    const kindCls = (k) => (k === "社会运力" ? "soc" : k === "车队运力" ? "flt" : "");
    $("spotNearby").innerHTML = `<div class="nearby-list">${S.spot.nearby.map((n, i) =>
      `<div class="nearby-row"><span class="nearby-no">${i + 1}</span><span class="dot ${kindCls(n.kind)}"></span>
        <b>${esc(n.plate)}</b> ${esc(n.driver)} · ${esc(n.carrier)} · ${esc(n.kind)} · 约 ${Number(n.km).toFixed(1)} km<span class="nearby-road">${esc(n.road || "")}</span></div>`).join("")}</div>
      <div class="nearby-foot">共 ${S.spot.nearby.length} 台，按距起点货场由近到远；点地图上的编号可看车辆详情。</div>`;

    const host = $("spotOrders");
    if (!S.spot.orders.length) {
      host.innerHTML = `<div class="empty">还没有应急发单。</div>`;
    } else {
      host.innerHTML = S.spot.orders.map((o) => {
        const offers = o.offers.length ? o.offers.map((f) => {
          const act = (f.status === "已提交" && o.status === "抢单中" && can)
            ? `<button type="button" class="btn primary sm" data-pick="${esc(o.spot_id)}" data-offer="${esc(f.offer_id)}">${f.kind === "报价" ? `选他中标 ${Number(f.price)} 元/吨` : "确认成交"}</button>
               <button type="button" class="btn sm" data-reject="${esc(o.spot_id)}" data-offer="${esc(f.offer_id)}">不选他，继续等</button>`
            : "";
          return `<div class="offer-line"><b>${esc(f.driver)}</b> ${esc(f.plate)} · ${esc(f.kind)}${f.kind === "报价" ? ` ${Number(f.price)} 元/吨` : ""} ${badge(f.status)} ${act}</div>`;
        }).join("") : `<div class="offer-line muted">还没有司机报名</div>`;
        const deal = o.status === "已接单"
          ? `<div class="order-meta">成交：${esc(o.driver_name || "")} · ${esc(o.driver_plate || "")} · ${Number(o.deal_price || 0)} 元/吨 · ${esc((o.deal_at || "").slice(5, 16))}（成交后进入派车流程）</div>` : "";
        const cancel = (o.status === "抢单中" && can)
          ? `<div class="order-actions"><button type="button" class="btn danger sm" data-cancel-spot="${esc(o.spot_id)}">取消发单</button></div>` : "";
        return `<div class="order">
          <div class="order-top"><b>${esc(o.spot_id)}</b> ${badge(o.status)} <span class="badge ${o.mode === "竞价" ? "teal" : "blue"}">${esc(o.mode)}模式</span> ${o.mode === "竞价" && o.status === "抢单中" ? `<span class="badge warn">等待选标</span>` : ""}</div>
          <div class="order-route">${esc(o.origin)} → ${esc(o.dest)}</div>
          <div class="order-meta">${esc(o.cargo)} ${Number(o.tons)} 吨 · 最晚装车 ${esc(o.load_at)} · 限价 ${Number(o.price_cap)} 元/吨 · 应急原因：${esc(o.reason || "—")}</div>
          ${deal}
          <div style="margin-top:6px">${offers}</div>
          ${cancel}
        </div>`;
      }).join("");
      host.querySelectorAll("[data-pick]").forEach((b) => { b.onclick = () => makeDraft("spot", { kind: "scene.grab", op: "pick", spot_id: b.dataset.pick, offer_id: b.dataset.offer }); });
      host.querySelectorAll("[data-reject]").forEach((b) => { b.onclick = () => makeDraft("spot", { kind: "scene.grab", op: "reject", spot_id: b.dataset.reject, offer_id: b.dataset.offer }); });
      host.querySelectorAll("[data-cancel-spot]").forEach((b) => { b.onclick = () => makeDraft("spot", { kind: "scene.spot", op: "cancel", spot_id: b.dataset.cancelSpot }); });
    }
    paintDraft("spot", "spotDraftHost");

    const sel = $("driverPick");
    const prev = sel.value || SEL.driver;
    sel.innerHTML = S.spot.drivers.map((d) => `<option value="${esc(d.plate)}"${d.plate === prev ? " selected" : ""}>${esc(d.plate)} · ${esc(d.driver)}（${esc(d.carrier)}）</option>`).join("");
    sel.onchange = () => { SEL.driver = sel.value; renderSpot(); };
    const me = S.spot.drivers.find((d) => d.plate === sel.value) || S.spot.drivers[0];
    renderDriverPhone(me);
  }

  function renderDriverPhone(me) {
    const phone = $("spotPhone");
    if (!phone || !me) return;
    const drv = (S.spot.driverApp && S.spot.driverApp[me.plate]) || {
      plate: me.plate, name: me.driver, carrier: me.carrier, kind: me.kind,
      model: "重型半挂牵引车", trailer: "—", cap_t: 32, rating: 4.8, completed: 0,
      online: true, location: me.road || "海港市港区", updated: "刚刚",
      week_trips: 0, week_income: 0, week_bars: [0, 0, 0, 0, 0, 0, 0],
      today: { trips: 0, km: 0, income: 0 }, tasks: [],
    };
    const name = drv.name || me.driver || "";
    const today = drv.today || {};
    const bars = (drv.week_bars && drv.week_bars.length) ? drv.week_bars : [0, 0, 0, 0, 0, 0, 0];
    const maxBar = Math.max(1, ...bars.map((v) => Number(v) || 0));
    const dayNames = ["周二", "周三", "周四", "周五", "周六", "周日", "今天"];
    const weekHtml = bars.map((v, i) => {
      const h = Math.max(3, Math.round((Number(v) || 0) / maxBar * 36));
      return `<div class="wb${i === bars.length - 1 ? " today" : ""}"><i style="height:${h}px"></i><span>${dayNames[i] || ""}</span></div>`;
    }).join("");

    const profile = `<div class="drv-card">
      <div class="drv-top">
        <div class="drv-avatar">${esc((name || "司").slice(0, 1))}</div>
        <div class="drv-info">
          <b>${esc(name)} · ${esc(drv.plate || me.plate)}</b>
          <small>${esc(drv.carrier || me.carrier || "")} · ${esc(drv.kind || me.kind || "")} · 信用分 100</small>
        </div>
        <span class="drv-pill">${drv.online ? "● 在线接单" : "离线"}</span>
      </div>
      <div class="drv-meta">
        <span>${esc(drv.model || "")}</span>
        <span>${esc(drv.trailer || "")}</span>
        <span>核载 ${Number(drv.cap_t || 0)} 吨</span>
        <span>★ ${Number(drv.rating || 0).toFixed(1)}</span>
        <span>累计 ${Number(drv.completed || 0)} 趟</span>
      </div>
      <div class="drv-meta">
        <span>当前位置：${esc(drv.location || me.road || "")}</span>
        <span>${esc(drv.updated || "")} 更新</span>
      </div>
      <div class="drv-stats">
        <div class="drv-stat"><b>${Number(today.trips || 0)} 趟</b><span>今日完成</span></div>
        <div class="drv-stat"><b>${Number(today.km || 0).toFixed(1)} km</b><span>今日里程</span></div>
        <div class="drv-stat"><b>¥${money(today.income || 0)}</b><span>今日运费</span></div>
      </div>
    </div>`;

    const weekCard = `<div class="drv-sec">
      <h5>本周收入 <small>${Number(drv.week_trips || 0)} 趟 · ¥${money(drv.week_income || 0)}</small></h5>
      <div class="drv-week">${weekHtml}</div>
    </div>`;

    const open = S.spot.orders.filter((o) => o.status === "抢单中");
    let pushHtml = "";
    if (!open.length) {
      pushHtml = `<div class="drv-sec"><h5>应急货源推送 <small>实时</small></h5>
        <div class="drv-empty-mini">当前没有新的应急发单，调度发布后会第一时间推送到这里。</div></div>`;
    } else {
      pushHtml = open.map((o) => {
        const mine = o.pending.find((f) => f.plate === me.plate);
        const other = o.pending[0];
        let body = "";
        if (other) {
          body = `<div class="hint">${mine ? "你已抢到 / 报名成功，等发布方确认成交" : `手慢了：${esc(other.driver)}（${esc(other.plate)}）已抢先报名，等发布方确认`}</div>
            <button type="button" class="btn primary go" disabled>${mine ? "已抢到，等确认" : "已被抢"}</button>`;
        } else if (o.mode === "竞价") {
          body = `<input type="number" id="bid-${esc(o.spot_id)}" value="${Number(o.price_cap) - 1}" step="0.5" min="1" placeholder="你的报价（元/吨）" />
            <div class="line">发布方限价 ${Number(o.price_cap)} 元/吨；超过限价会被拒绝。</div>
            <button type="button" class="btn primary go" data-grab="${esc(o.spot_id)}" data-bid="1">提交报价</button>`;
        } else {
          body = `<div class="line">先到先得：抢单后由调度确认成交。</div>
            <button type="button" class="btn primary go" data-grab="${esc(o.spot_id)}">立即抢单</button>`;
        }
        const est = Number(o.tons) * Number(o.price_cap);
        const lane = S.spot.map || {};
        const sameLane = lane.origin === o.origin && lane.dest === o.dest && lane.km;
        return `<div class="push-card">
          <h5>应急货源推送 <span class="badge ${o.mode === "竞价" ? "teal" : "blue"}">${esc(o.mode)}模式</span></h5>
          <div class="route">${esc(o.origin)} → ${esc(o.dest)}</div>
          <div class="line">${esc(o.cargo)} ${Number(o.tons)} 吨 · 限价 ${Number(o.price_cap)} 元/吨 · 预计运费 ¥${money(est)}<br/>最晚装车 ${esc(o.load_at.slice(5))}${sameLane ? ` · 全程约 ${Number(lane.km).toFixed(1)} km` : ""}<br/>发布方：星港物流调度 · 应急原因：${esc(o.reason || "—")}</div>
          ${body}
        </div>`;
      }).join("");
    }

    const tasks = drv.tasks || [];
    const taskHtml = tasks.length ? tasks.map((t) => `<div class="task-card">
        <div class="task-top"><b>${esc(t.waybill_no || "")}</b>${badge(t.status || "")}</div>
        <div class="task-route">${esc(t.route || "")}</div>
        <div class="task-meta">${esc(t.cargo || "")} ${Number(t.tons || 0)} 吨 · ${esc(t.time || "")}</div>
        <div class="task-income">运费 ¥${money(t.income || 0)}</div>
      </div>`).join("") : `<div class="drv-empty-mini">今天还没有排班任务。</div>`;
    const tasksCard = `<div class="drv-sec"><h5>今日任务 <small>${tasks.length} 单</small></h5>${taskHtml}</div>`;

    const myOffers = [];
    S.spot.orders.forEach((o) => (o.offers || []).forEach((f) => {
      if (f.plate === me.plate) myOffers.push({ f, o });
    }));
    const offerHtml = myOffers.length ? myOffers.slice(0, 3).map(({ f, o }) => `<div class="task-card">
        <div class="task-top"><b>${esc(o.origin)} → ${esc(o.dest)}</b>${badge(f.status)}</div>
        <div class="task-meta">${esc(f.kind)}${f.kind === "报价" ? ` · 报价 ¥${Number(f.price)} 元/吨` : ` · 限价 ¥${Number(o.price_cap)} 元/吨`} · ${esc((f.at || "").slice(5, 16))}</div>
      </div>`).join("") : `<div class="drv-empty-mini">暂时没有报名记录。</div>`;
    const offersCard = `<div class="drv-sec"><h5>我的报名 <small>${myOffers.length} 条</small></h5>${offerHtml}</div>`;

    phone.innerHTML = `<div class="drv-home">${profile}${weekCard}${pushHtml}${tasksCard}${offersCard}
      <div class="drv-note">星港物流司机端 · 货源、运单与结算一站式办理</div></div>`;

    phone.querySelectorAll("[data-grab]").forEach((b) => {
      b.onclick = async () => {
        const sid = b.dataset.grab;
        const payload = { spot_id: sid, plate: me.plate };
        if (b.dataset.bid) {
          const inp = $(`bid-${sid}`);
          payload.price = inp ? inp.value : "";
        }
        try {
          const r = await API.post("/api/scenes/driver/grab", payload);
          toast(r.summary, "ok");
          RES.spot = "";
          await load();
        } catch (e) { toast(e.message || "抢单没有成功", "bad"); }
      };
    });
  }

  /* ---------- 对账报账：司机对账确认 ---------- */
  function renderConfirm() {
    const C = S.confirm, can = S.can.wechat;
    const st = C.stats;
    const kpi = [["对账行", st.total, ""], ["未发送", st["未发送"], ""], ["已发送", st["已发送"], "warn"], ["已确认", st["已确认"], "green"]];
    if (st["有异议"]) kpi.push(["司机有异议", st["有异议"], "red"]);
    $("confirmStats").innerHTML = kpi.map(([label, n, cls]) =>
      `<div class="kpi ${cls}">${label}<b>${n}</b></div>`).join("");
    if ($("confirmSource")) $("confirmSource").textContent = `数据源：${C.source} · 期间 ${C.period} · 承运商 ${C.carrier}`;
    if ($("confirmPermNote")) $("confirmPermNote").textContent = can ? "" : "当前岗位无「对账复核」权限，请切换对账岗后发微信确认。";
    const rowPick = $("wxRowPick");
    if (rowPick) {
      rowPick.innerHTML = C.rows.map((r) => `<option value="${esc(r.row_key)}"${r.row_key === SEL.rowKey ? " selected" : ""}>${esc(r.plate)} · ${esc(r.driver)} · ${esc(r.status)}${r.disputed ? "（有异议）" : ""}</option>`).join("");
      rowPick.onchange = () => { SEL.rowKey = rowPick.value; renderConfirm(); };
    }
    const host = $("confirmRows");
    host.innerHTML = `<table class="scene-tbl"><thead><tr><th>发货编号</th><th>车牌</th><th>司机</th><th>吨数</th><th>金额（元）</th><th>状态</th><th>操作</th></tr></thead><tbody>${
      C.rows.map((r) => {
        let btn = "";
        if (r.status === "未发送") {
          btn = `<button type="button" class="btn primary sm" data-wechat="${esc(r.row_key)}"${can ? "" : " disabled"}>发微信给司机确认</button>`;
        } else if (r.status === "已发送") {
          btn = `<span class="row-acts"><button type="button" class="btn sm" data-bill="${esc(r.row_key)}">查看对账单</button>`;
          if (r.disputed) {
            btn += `<button type="button" class="btn sm" data-voucher="${esc(r.row_key)}">看异议记录</button>
              <button type="button" class="btn sm" data-wechat="${esc(r.row_key)}"${can ? "" : " disabled"}>重新发微信</button>`;
          }
          btn += `</span>`;
        } else if (r.status === "已确认") {
          btn = `<button type="button" class="btn sm" data-voucher="${esc(r.row_key)}">查看凭证</button>`;
        }
        return `<tr data-row="${esc(r.row_key)}" class="${r.row_key === SEL.rowKey ? "sel" : ""}">
          <td>${esc(r.ship_no)}</td><td>${esc(r.plate)}</td><td>${esc(r.driver)}</td><td>${Number(r.tons).toFixed(2)}</td>
          <td>${money(r.amount)}</td><td>${badge(r.status)}${r.disputed ? `<span class="badge red dispute-tag">司机有异议</span>` : ""}</td><td>${btn}</td></tr>`;
      }).join("")}</tbody></table>`;
    host.querySelectorAll("tr[data-row]").forEach((tr) => { tr.onclick = (e) => {
      if (e.target.closest("button")) return;
      SEL.rowKey = tr.dataset.row; renderConfirm();
    }; });
    host.querySelectorAll("[data-wechat]").forEach((b) => { b.onclick = (e) => { e.stopPropagation(); makeDraft("confirm", { kind: "scene.wechat", row_key: b.dataset.wechat }); }; });
    host.querySelectorAll("[data-bill]").forEach((b) => {
      b.onclick = (e) => {
        e.stopPropagation();
        SEL.rowKey = b.dataset.bill;
        renderConfirm();
        openPhone();
      };
    });
    host.querySelectorAll("[data-voucher]").forEach((b) => { b.onclick = (e) => { e.stopPropagation(); SEL.rowKey = b.dataset.voucher; renderConfirm(); openVoucher(); }; });
    paintDraft("confirm", "confirmDraftHost");

    const row = C.rows.find((r) => r.row_key === SEL.rowKey) || C.rows[0];
    renderReconChat(row, C);
    paintReconInput(row);
  }

  const RECON_CONFIRM_RE = /确认|无误|没问题|对的|好的|收到|可以|ok/i;
  const RECON_DISPUTE_RE = /不对|不符|错了|错误|少算|少了|多了|差|异议|有出入|不认|不对头|有问题/;
  const hhmm = (v) => (v ? String(v).slice(11, 16) : "");
  function reconShortCarrier(C) {
    return String((C && C.carrier) || "宏润物流").replace(/有限公司$/, "").replace(/^新宁市市/, "") || "宏润物流";
  }

  function buildReconChat(row, C) {
    const shortName = reconShortCarrier(C);
    const out = [];
    out.push({ t: "time", text: "今天 08:15" });
    out.push({ t: "them", avatar: "周", role: "对账员", name: "星港物流对账员 · 周敏", at: "08:15",
      text: "各位师傅早上好，12 月运费对账单已发群里，请核对各自车次的吨数和金额。核对无误在群里回复「确认无误」，有出入直接写清哪里不对，我核对磅单后重新发。" });
    out.push({ t: "them", avatar: "李", name: "李师傅", at: "08:17", text: "收到，我先看看" });
    out.push({ t: "them", avatar: "陈", name: "陈师傅", at: "08:19", text: "我那车昨天卸货吨数我再对一下" });
    if (row.status === "未发送") {
      out.push({ t: "sys", text: `对账员还没有向 ${row.driver}（${row.plate}）发送对账单` });
      return out;
    }
    const sentAt = hhmm(row.sent_at) || "08:32";
    out.push({ t: "time", text: `今天 ${sentAt}` });
    out.push({ t: "card", at: sentAt, title: "对账确认单", sub: `${shortName} · 12 月运费结算`,
      kv: [["发货编号", row.ship_no], ["运单号", row.waybill_no || "—"], ["车牌 · 司机", `${row.plate} · ${row.driver}`], ["货类", row.goods || "—"], ["结算吨数", `${Number(row.tons).toFixed(2)} 吨`]],
      amt: ["含税金额", `¥${money(row.amount)}`],
      acts: row.disputed ? [{ act: "bill", label: "查看对账单详情" }, { act: "voucher", label: "看异议记录" }] : [{ act: "bill", label: "查看对账单详情" }] });
    if (row.status === "已确认") {
      const rt = hhmm(row.replied_at || row.confirmed_at) || sentAt;
      const ct = hhmm(row.confirmed_at || row.replied_at) || rt;
      out.push({ t: "me", at: rt, text: "确认无误" });
      out.push({ t: "them", avatar: "周", role: "对账员", name: "星港物流对账员 · 周敏", at: ct, text: `收到，已为 ${row.driver} 生成电子确认凭证，留档在系统里。` });
      out.push({ t: "voucher", at: ct, title: "电子确认凭证", sub: `发货编号 ${row.ship_no} · ${row.plate}`,
        kv: [["凭证号", row.voucher || "—"], ["确认时间", row.confirmed_at || row.replied_at || "—"], ["确认人", `${row.driver}（${row.plate}）`]],
        acts: [{ act: "voucher", label: "查看凭证" }] });
      return out;
    }
    if (row.disputed) {
      const rt = hhmm(row.replied_at) || sentAt;
      out.push({ t: "me", at: rt, text: row.reason || "有异议" });
      out.push({ t: "them", avatar: "周", role: "对账员", name: "星港物流对账员 · 周敏", at: rt, text: "收到，这条我先记下来，核对磅单后重新发你对账单。" });
      out.push({ t: "sys", text: "等待对账员核对 · 核对后会重新发对账单到群里" });
      return out;
    }
    out.push({ t: "sys", text: `对账员已发送你的对账单，等待 ${row.driver} 在群里回复` });
    return out;
  }

  function renderReconChat(row, C) {
    const wx = $("wxPhone");
    if (!wx) return;
    if ($("wxGroupTitle")) $("wxGroupTitle").textContent = `${reconShortCarrier(C)} · 12月对账群(8)`;
    if ($("wxGroupSub")) $("wxGroupSub").textContent = `星港物流对账员 + 7 位司机 · 本期 ${C.rows.length} 车对账`;
    if (!row) { wx.innerHTML = `<div class="chat-sys">还没有对账行</div>`; return; }
    const items = buildReconChat(row, C);
    wx.innerHTML = items.map((m) => {
      if (m.t === "time" || m.t === "sys") return `<div class="chat-sys">${esc(m.text)}</div>`;
      if (m.t === "me") return `<div class="chat-msg me">
        <div class="chat-avatar me">${esc((row.driver || "司").slice(0, 1))}</div>
        <div class="chat-main"><div class="chat-name">${esc(m.at || "")}</div><div class="chat-bubble me">${esc(m.text)}</div></div>
      </div>`;
      if (m.t === "card" || m.t === "voucher") {
        const kv = (m.kv || []).map(([k, v]) => `<div><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join("");
        const acts = (m.acts || []).map((a) => a.act === "bill"
          ? `<button type="button" class="chat-card-btn" data-bill-view="${esc(row.row_key)}">${esc(a.label)} ›</button>`
          : `<button type="button" class="chat-card-btn" data-voucher-view="${esc(row.row_key)}">${esc(a.label)} ›</button>`).join("");
        return `<div class="chat-msg">
          <div class="chat-avatar role-acct">周</div>
          <div class="chat-main">
            <div class="chat-name">星港物流对账员 · 周敏 <span class="chat-role">对账员</span> · ${esc(m.at || "")}</div>
            <div class="chat-card">
              <div class="chat-card-h"><b>${esc(m.title)}</b><span>${esc(m.sub || "")}</span></div>
              <div class="chat-card-bill">${kv}</div>
              ${m.amt ? `<div class="chat-card-amt"><span>${esc(m.amt[0])}</span><b>${esc(m.amt[1])}</b></div>` : ""}
              ${acts}
            </div>
          </div>
        </div>`;
      }
      const roleCls = m.role === "对账员" ? " role-acct" : "";
      const role = m.role ? ` <span class="chat-role">${esc(m.role)}</span>` : "";
      return `<div class="chat-msg">
        <div class="chat-avatar${roleCls}">${esc(m.avatar || "群")}</div>
        <div class="chat-main">
          <div class="chat-name">${esc(m.name || "")}${role} · ${esc(m.at || "")}</div>
          <div class="chat-bubble">${esc(m.text || "")}</div>
        </div>
      </div>`;
    }).join("");
    wx.querySelectorAll("[data-bill-view]").forEach((b) => {
      b.onclick = () => {
        const r = (S.confirm.rows || []).find((x) => x.row_key === b.dataset.billView);
        if (r) openBill(r);
      };
    });
    wx.querySelectorAll("[data-voucher-view]").forEach((b) => {
      b.onclick = () => { SEL.rowKey = b.dataset.voucherView; openVoucher(); };
    });
    wx.scrollTop = wx.scrollHeight;
  }

  function paintReconInput(row) {
    const inp = $("wxInput"), send = $("wxSend"), quick = $("wxQuick");
    if (!inp || !send) return;
    const canType = !!row && row.status === "已发送" && !row.disputed;
    inp.disabled = !canType;
    send.disabled = !canType;
    inp.value = "";
    if (quick) quick.innerHTML = "";
    if (!canType) {
      inp.onkeydown = null;
      send.onclick = null;
      inp.placeholder = !row ? "还没有对账行"
        : row.status === "未发送" ? "对账员还没发你的对账单"
          : row.status === "已确认" ? "你已确认无误，记录已留档"
            : "已提交异议，等对账员核对后重新发群里";
      return;
    }
    inp.placeholder = `以 ${row.driver} 身份在群里回复…`;
    if (quick) {
      const qs = ["确认无误", "金额不对，少算了 1.2 吨", "吨数与磅单不符"];
      quick.innerHTML = `<span>常用回复</span>` + qs.map((q) => `<button type="button" data-quick="${esc(q)}">${esc(q)}</button>`).join("");
      quick.querySelectorAll("[data-quick]").forEach((b) => { b.onclick = () => { inp.value = b.dataset.quick; inp.focus(); }; });
    }
    inp.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); sendWxMessage(); } };
    send.onclick = () => sendWxMessage();
  }

  async function sendWxMessage() {
    if (PAGE !== "recon" || !S) return;
    const row = (S.confirm.rows || []).find((r) => r.row_key === SEL.rowKey);
    const inp = $("wxInput");
    if (!row || !inp || row.status !== "已发送" || row.disputed) return;
    const text = inp.value.trim();
    if (!text) { toast("先在输入框里写点什么再发送", "bad"); return; }
    let action = "confirm";
    if (RECON_DISPUTE_RE.test(text)) action = "dispute";
    else if (RECON_CONFIRM_RE.test(text)) action = "confirm";
    else if (text.length >= 2) action = "dispute";
    else { toast("有异议请写清哪里不对（如：吨数不对、金额不对）", "bad"); return; }
    try {
      const r = await API.post("/api/scenes/driver/reply", { row_key: row.row_key, plate: row.plate, action, reason: action === "dispute" ? text : "" });
      RES.confirm = "";
      inp.value = "";
      toast(r.summary, "ok");
      await load();
    } catch (e) { toast(e.message || "群消息发送没有成功", "bad"); }
  }

  function openBill(row) {
    if (!row || !$("modal")) return;
    const C = S.confirm || {};
    const body = `<h4>对账单详情 · ${esc(row.ship_no)}</h4><div class="bill-kv">
          <span>结算期间</span><b>${esc(C.period || "—")}</b>
          <span>承运商</span><b>${esc(C.carrier || "—")}</b>
          <span>发货编号</span><b>${esc(row.ship_no)}</b>
          <span>运单号</span><b>${esc(row.waybill_no || "—")}</b>
          <span>车牌 / 司机</span><b>${esc(row.plate)} · ${esc(row.driver)}</b>
          <span>货类</span><b>${esc(row.goods || "—")}</b>
          <span>结算吨数</span><b>${Number(row.tons).toFixed(2)} 吨</b>
          <span>单价</span><b>${money(row.price)} 元/吨</b>
          <span>含税金额</span><b>${money(row.amount)} 元</b>
          <span>发送时间</span><b>${esc(row.sent_at || "—")}</b>
        </div>${row.disputed ? `<div class="wx-dispute" style="margin-top:10px"><b>司机已提异议</b><br/>理由：${esc(row.reason || "—")}<br/>回复时间：${esc(row.replied_at || "—")}</div>` : ""}`;
    $("modalBody").innerHTML = body;
    $("modal").hidden = false;
  }


  function openVoucher() {
    const row = (S.confirm.rows || []).find((r) => r.row_key === SEL.rowKey);
    if (!row || !$("modal")) return;
    const body = row.disputed
      ? `<h4>司机异议记录 · ${esc(row.ship_no)}</h4><div class="bill-kv">
          <span>车牌 / 司机</span><b>${esc(row.plate)} · ${esc(row.driver)}</b>
          <span>吨数 / 金额</span><b>${Number(row.tons).toFixed(2)} 吨 · ${money(row.amount)} 元</b>
          <span>状态</span><b>${esc(row.status)} · 司机有异议</b>
          <span>异议理由</span><b>${esc(row.reason || "—")}</b>
          <span>回复时间</span><b>${esc(row.replied_at || "—")}</b>
        </div>`
      : `<h4>司机确认电子凭证 · ${esc(row.voucher || "—")}</h4><div class="bill-kv">
          <span>凭证号</span><b>${esc(row.voucher || "—")}</b>
          <span>确认时间</span><b>${esc(row.confirmed_at || row.replied_at || "—")}</b>
          <span>确认主体</span><b>${esc(row.driver)}（${esc(row.plate)}）</b>
          <span>渠道</span><b>${esc(row.channel)}</b>
          <span>发货编号</span><b>${esc(row.ship_no)}</b>
          <span>吨数 / 金额</span><b>${Number(row.tons).toFixed(2)} 吨 · ${money(row.amount)} 元</b>
        </div>
        <div style="margin-top:10px" class="muted">确认原文快照：</div>
        <div class="ev-box">${esc(row.evidence_text || "—")}</div>
        <div class="muted" style="margin-top:8px">确认记录已留档。</div>`;
    $("modalBody").innerHTML = body;
    $("modal").hidden = false;
  }

  /* ---------- 车辆运行与维保：出车巡检 ---------- */
  function boxStyle(p) {
    if (!p.box) return "";
    const b = p.box;
    return `left:${b.x}%;top:${b.y}%;width:${b.w}%;height:${b.h}%;`;
  }

  function setPatrolMonitor(r) {
    const el = $("patrolMonitor");
    const dot = $("patrolLiveDot");
    if (!el) return;
    if (!S || !S.can.extract) {
      el.textContent = "当前岗位无车辆档案查看权限，不自动同步群消息";
      if (dot) dot.classList.add("off");
      return;
    }
    if (dot) dot.classList.remove("off");
    const total = S.patrol.batches.reduce((n, b) => n + Number(b.have || 0), 0);
    const cars = S.patrol.batches.length;
    const last = PATROL.lastSync || (S.patrol.extracted_at || "").slice(11, 19) || "—";
    const added = r && r.new > 0 ? ` · 本次自动归集 +${r.new} 张` : "";
    el.textContent = `每 5 秒自动同步 · 最近同步 ${last} · 已归集 ${total} 张 / ${cars} 车${added}`;
  }

  async function syncPatrol(silent) {
    if (PAGE !== "vehicle" || !S || !S.can.extract || PATROL.running) return;
    PATROL.running = true;
    try {
      const r = await API.post("/api/scenes/patrol/extract", {});
      PATROL.lastSync = new Date().toTimeString().slice(0, 8);
      if (r.new > 0 || !S.patrol.extracted) {
        if (r.new > 0) RES.patrol = r.summary || "";
        await load();
      } else {
        setPatrolMonitor(r);
      }
    } catch (e) {
      setPatrolMonitor(null);
    } finally {
      PATROL.running = false;
    }
  }

  function startPatrolWatch() {
    if (PAGE !== "vehicle" || !$("patrolMsgs")) return;
    if (!S || !S.can.extract) { setPatrolMonitor(null); return; }
    syncPatrol(true);
    if (!PATROL.timer) PATROL.timer = setInterval(() => syncPatrol(true), 5000);
  }

  function renderPatrol() {
    const P = S.patrol, canEx = S.can.extract, canEdit = S.can.patrolEdit;
    if ($("patrolGroup")) $("patrolGroup").textContent = P.group || "星港物流车队安全巡检群";
    if ($("patrolGroupPhone")) $("patrolGroupPhone").textContent = P.group || "星港物流车队安全巡检群";
    const totalPhotos = P.batches.reduce((n, b) => n + Number(b.have || 0), 0);
    if ($("patrolMeta")) $("patrolMeta").textContent = `${P.date || ""} · 微信群 ${P.messages.length} 条消息 · 已自动归集 ${P.batches.length} 车 / ${totalPhotos} 张`;
    if ($("patrolPermNote")) {
      $("patrolPermNote").textContent = canEx
        ? (canEdit ? "" : "当前岗位只能查看巡检结果；发预警与人工确认需要车管岗（vehicle.edit）。")
        : "当前岗位没有「车辆档案查看」权限，无法自动同步群消息；请切换车管岗 / 车队负责人 / 单证岗。";
    }
    setPatrolMonitor(null);
    $("patrolMsgs").innerHTML = P.messages.map((m) => {
      const photos = m.photos || [];
      const single = photos.length === 1;
      const thumbs = photos.map((ph) => `<img src="assets/patrol/${esc(ph.file)}" alt="${esc(ph.slot)} 巡检照片 ${esc(ph.plate)}" title="${esc(ph.plate)} · ${esc(ph.slot)}" />`).join("");
      const pack = photos.length > 1 ? `<div class="chat-pack">打包发送 ${photos.length} 张 · 自动拆分为逐张归集</div>` : "";
      const text = m.text ? `<div>${esc(m.text)}</div>` : "";
      return `<div class="chat-msg">
        <div class="avatar">${esc((m.sender || "群").slice(0, 1))}</div>
        <div class="chat-main">
          <div class="chat-name">${esc(m.sender)} · ${esc((m.at || "").slice(11, 16))}</div>
          <div class="chat-bubble">${text}${photos.length ? `<div class="chat-thumbs ${single ? "single" : "bundle"}">${thumbs}</div>` : ""}${pack}</div>
        </div>
      </div>`;
    }).join("") + (P.messages.length ? `<div class="chat-time-tail">—— 今日群消息 ${P.messages.length} 条，逐张 / 打包自动同步 ——</div>` : `<div class="empty">没有群消息</div>`);
    paintDraft("patrol", "patrolDraftHost");

    const host = $("patrolBatches");
    if (!P.batches.length) {
      host.innerHTML = `<div class="empty" style="margin-top:12px">正在等待群消息自动归集…</div>`;
      return;
    }
    host.innerHTML = P.batches.map((b) => {
      const photos = b.photos.slice().sort((x, y) => P.slots.indexOf(x.slot) - P.slots.indexOf(y.slot));
      const cells = photos.map((p) => {
        const note = (p.issues || []).join("；");
        const src = `${p.sender || ""} ${(p.msg_at || "").slice(11, 16)}`.trim();
        return `<div class="photo-item">
          <div class="photo-img"><img src="assets/patrol/${esc(p.file)}" alt="${esc(b.plate)} ${esc(p.slot)} 巡检照片" />
            ${p.box ? `<div class="photo-box ${p.label === "待人工确认" ? "blur" : ""}" style="${boxStyle(p)}"></div>` : ""}</div>
          <div class="photo-cap"><b>${esc(p.slot)}</b> ${badge(p.label)}<br/>${esc(p.clarity)}${p.status !== "已初标" ? ` · ${esc(p.status)}` : ""}${note ? `<br/>${esc(note)}` : ""}<span class="photo-src">来源：${esc(src || "群消息")}</span></div>
        </div>`;
      }).join("");
      const miss = b.missing.map((s) => `<div class="photo-missing">缺图<br/><b>${esc(s)}</b><br/>请司机补拍</div>`).join("");
      const alerts = [];
      if (b.missing.length) alerts.push(`缺 ${b.missing.length} 张：${b.missing.join("、")}（请司机补拍）`);
      if (b.mismatch.length) alerts.push(`车牌不一致待确认：消息里写 ${b.mismatch.join("、")}，照片车牌是 ${b.plate}`);
      const senderOdd = b.senders.filter((s) => s && b.driver && s.indexOf(b.driver) < 0 && s.indexOf("代发") >= 0);
      if (senderOdd.length) alerts.push(`发送人与司机不一致：${senderOdd.join("、")} 发的，照片登记司机是 ${b.driver}`);
      const abnormalInfo = b.abnormal ? `疑似异常 ${b.abnormal} 张` : "";
      const blurInfo = b.blur ? `模糊待人工确认 ${b.blur} 张` : "";
      let acts = "";
      if (b.confirmed) {
        acts = `<div class="batch-info">人工确认：<b>${esc(b.status)}</b>（${esc(b.confirmed_at || "")}，操作人 ${esc(b.confirmed_by || "")}）</div>`;
      } else {
        const warnBtn = `<button type="button" class="btn danger sm" data-warn="${esc(b.plate)}"${(canEdit && b.can_warn) ? "" : " disabled"} title="${canEdit ? (b.can_warn ? "把疑似异常发到微信群提醒核实" : (b.abnormal ? "已经发过预警" : "没有疑似异常，不需要发预警")) : "需要车管岗权限"}">发预警到微信群${b.can_warn ? `（${b.warn_todo}）` : ""}</button>`;
        const identityOdd = (b.mismatch || []).length > 0 || (b.sender_odd || []).length > 0 || alerts.some((t) => t.indexOf("车牌不一致") >= 0 || t.indexOf("发送人与司机不一致") >= 0);
        const canOk = !b.abnormal && !b.blur && !identityOdd;
        const okTitle = canOk ? "这一车没有疑似异常且图片清晰" : (b.abnormal ? "有疑似异常，不能直接确认正常" : (b.blur ? "有模糊照片看不清，不能确认正常；请让司机补拍或标为异常" : "车牌或发送人与登记司机不一致，请先核实，不能直接确认正常"));
        acts = `<div class="batch-acts">
          <input id="patrolNote-${esc(b.plate)}" placeholder="人工确认备注（异常时写清哪里不对）" />
          <button type="button" class="btn sm" data-confirm="${esc(b.plate)}" data-op="正常"${(canEdit && canOk) ? "" : " disabled"} title="${esc(okTitle)}">人工确认：正常</button>
          <button type="button" class="btn sm" data-confirm="${esc(b.plate)}" data-op="异常"${canEdit ? "" : " disabled"}>人工确认：异常</button>
          ${warnBtn}
        </div>`;
      }
      const matchNote = b.sender_match
        ? `司机匹配：发送人 ${esc(b.senders.join("、") || "—")} 与登记司机 ${esc(b.driver)} 一致`
        : `司机匹配待核实：发送人 ${esc(b.senders.join("、") || "—")}，登记司机 ${esc(b.driver)}`;
      return `<div class="batch">
        <div class="batch-top"><span class="plate">${esc(b.plate)}</span><span class="muted">${esc(b.driver)} · ${esc(b.date)}</span>
          ${badge(b.status)}
          <span class="badge ${b.have === b.expected ? "green" : "red"}">齐套 ${b.have}/${b.expected}</span>
          ${b.abnormal ? `<span class="badge red">疑似异常 ${b.abnormal}</span>` : ""}
          ${b.blur ? `<span class="badge warn">模糊待确认 ${b.blur}</span>` : ""}
        </div>
        <div class="batch-info">${matchNote} · 来自 ${Number(b.msg_count || 0)} 条群消息 · ${abnormalInfo || "无异常"}${abnormalInfo && blurInfo ? " · " : ""}${blurInfo}</div>
        ${alerts.length ? `<div class="batch-warn">${alerts.map((t) => `⚠ ${esc(t)}`).join("<br/>")}</div>` : ""}
        ${b.warning ? `<div class="batch-warn">${esc(b.warning)}</div>` : ""}
        <div class="photo-grid">${cells}${miss}</div>
        ${acts}
      </div>`;
    }).join("");
    host.querySelectorAll("[data-warn]").forEach((btn) => { btn.onclick = () => makeDraft("patrol", { kind: "scene.patrol_warn", plate: btn.dataset.warn }); });
    host.querySelectorAll("[data-confirm]").forEach((btn) => {
      btn.onclick = () => {
        const plate = btn.dataset.confirm;
        const noteEl = $(`patrolNote-${plate}`);
        const extra = noteEl && noteEl.value.trim() ? `：${noteEl.value.trim()}` : "";
        makeDraft("patrol", { kind: "scene.patrol_confirm", plate, op: btn.dataset.op, note: (btn.dataset.op === "异常" ? "人工确认异常" : "人工确认正常") + extra });
      };
    });
  }

  /* ---------- 初始化（按所属模块页） ---------- */
  function renderAll() {
    if (!S) return;
    if (PAGE === "match" && $("spotForm")) renderSpot();
    if (PAGE === "recon" && $("confirmRows")) renderConfirm();
    if (PAGE === "vehicle" && $("patrolMsgs")) renderPatrol();
  }

  /* ---------- 手机界面（司机端小程序 / 司机微信 / 巡检群微信） ---------- */
  function phoneClock() {
    const d = new Date();
    const t = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
    document.querySelectorAll("#phoneClock").forEach((el) => { el.textContent = t; });
  }
  function openPhone() {
    const pv = $("phoneView");
    if (!pv) return;
    phoneClock();
    pv.hidden = false;
    document.body.classList.add("phone-open");
    requestAnimationFrame(() => {
      const wx = $("wxPhone");
      if (wx) wx.scrollTop = wx.scrollHeight;
    });
  }
  function closePhone() {
    const pv = $("phoneView");
    if (!pv) return;
    pv.hidden = true;
    document.body.classList.remove("phone-open");
  }
  function bindPhone() {
    const entries = { btnPhoneSpot: "司机端小程序", btnPhoneRecon: "对账微信群", btnPhonePatrol: "巡检群微信" };
    Object.keys(entries).forEach((id) => {
      const b = $(id);
      if (b) b.onclick = openPhone;
    });
    document.querySelectorAll("[data-phone-close]").forEach((el) => { el.onclick = closePhone; });
    document.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      if ($("modal") && !$("modal").hidden) { $("modal").hidden = true; return; }
      closePhone();
    });
  }

  function bindStatic() {
    bindPhone();
    if ($("modalX")) $("modalX").onclick = () => { $("modal").hidden = true; };
    if ($("modal")) $("modal").onclick = (e) => { if (e.target === $("modal")) $("modal").hidden = true; };
    if ($("spotForm")) $("spotForm").onsubmit = (e) => {
      e.preventDefault();
      const mode = (document.querySelector('input[name="sfMode"]:checked') || {}).value || "抢单";
      makeDraft("spot", {
        kind: "scene.spot", op: "publish",
        origin: $("sfOrigin").value.trim(), dest: $("sfDest").value.trim(), cargo: $("sfCargo").value.trim(),
        tons: $("sfTons").value, load_at: $("sfLoad").value.trim(), price_cap: $("sfCap").value, mode, reason: $("sfReason").value.trim(),
      });
    };
  }

  (async function init() {
    bindStatic();
    try { await window.POC.init({ active: PAGE }); } catch (e) { /* 侧栏失败不挡业务 */ }
    try {
      S = await API.get("/api/scenes/overview");
      initSel();
      renderAll();
      if (PAGE === "vehicle") startPatrolWatch();
    } catch (e) {
      toast(e.message || "加载模块数据失败", "bad");
    }
  })();
})();
