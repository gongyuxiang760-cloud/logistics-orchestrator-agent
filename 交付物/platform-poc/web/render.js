/**
 * 展示块渲染器：只认白名单里的块类型（与服务端校验同一份白名单），不认识的块不渲染。
 * 交互对象登记到 R.reg，元素用 data-a 指向，事件由 app.js 统一委托。
 */
(function () {
  const esc = (s) => window.POC.esc(s);
  const BLOCKS = ["conclusion", "kpis", "table", "kv", "bars", "pair_review", "chips", "note", "fold", "form", "links"];
  const reg = [];
  const R = {
    reset() { reg.length = 0; },
    reg(o) { reg.push(o); return reg.length - 1; },
    get(i) { return reg[Number(i)]; },
  };
  const a = (o) => `data-a="${R.reg(o)}"`;
  const t2 = (kg) => (kg == null ? "" : (kg / 1000).toFixed(2));

  function quoteBtn(label, text) {
    return `<button type="button" class="gs-q" ${a({ type: "quote", label, text })}>❝ 引用</button>`;
  }

  function kpis(b) {
    return `<div class="kpi-row">${b.items.map((k) => {
      const tone = k.tone ? ` ${k.tone}` : "";
      const click = k.act ? a({ type: "act", act: k.act }) : "";
      return `<div class="kpi gs-quotable${k.act ? " clickable" : ""}" ${click} title="${k.act ? "点开看明细" : ""}">
        <b class="${tone}">${esc(k.value)}<small style="font-size:12px;font-weight:500;margin-left:3px">${esc(k.unit)}</small></b>
        <span>${esc(k.label)}${k.act ? " · 查看分项 ›" : ""}</span>${k.quote ? quoteBtn(k.label, `${k.value}${k.unit || ""}`) : ""}</div>`;
    }).join("")}</div>`;
  }

  // 列宽权重：同列名的表在不同块里宽度一致（POC-39）
  const WIDE = /说明|原因|问题|识别说明|建议|关联理由|标题|文件|公式|本轮代入|影响|下一步|结论/;
  const MID = /运单|发货编号|单号|来源图|磅房|商机|政策|机关|文号|类型|规格|货物|步骤|结果|处理|状态|车型|缺件|到期|运输系统里核对/;
  const colW = (c) => (WIDE.test(c) ? 3 : MID.test(c) ? 1.6 : 1);
  function table(b) {
    const max = b.max_rows || 0;
    if (!b.rows.length) return `<div class="tbl-wrap">${b.title ? `<div class="blk-title">${esc(b.title)}</div>` : ""}<p class="note-line">没有</p></div>`;
    const hasActs = b.rows.some((r) => r._acts);
    const ws = b.columns.map(colW).concat(hasActs ? [b.rows.reduce((m, r) => Math.max(m, (r._acts || []).length), 0) > 1 ? 2.6 : 1.2] : []);
    const sum = ws.reduce((s, w) => s + w, 0);
    const cols = `<colgroup>${ws.map((w) => `<col style="width:${((w / sum) * 100).toFixed(2)}%">`).join("")}</colgroup>`;
    const head = b.columns.map((c) => `<th>${esc(c)}</th>`).join("") + (hasActs ? "<th>操作</th>" : "");
    const body = b.rows.map((r, i) => {
      const cls = [r._act ? "clickable" : "", r._tone ? "tone-" + r._tone : "", max && i >= max ? "more-row" : ""].join(" ");
      const tds = b.columns.map((c) => `<td>${esc(r[c])}</td>`).join("");
      const acts = hasActs ? `<td>${(r._acts || []).map((x) => `<button type="button" class="mini" ${a({ type: "act", act: x.act })}>${esc(x.label)}</button>`).join(" ")}</td>` : "";
      return `<tr class="${cls}" ${r._act ? a({ type: "act", act: r._act }) : ""}>${tds}${acts}</tr>`;
    }).join("");
    const more = max && b.rows.length > max ? `<button type="button" class="mini more-btn" data-more="1">展开全部 ${b.rows.length} 行</button>` : "";
    return `<div class="tbl-wrap${max ? " limited" : ""}">${b.title ? `<div class="blk-title">${esc(b.title)}</div>` : ""}
      <table class="grid fixed-cols" style="min-width:${Math.round(sum * 78)}px">${cols}<thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>${more}</div>`;
  }

  function kv(b) {
    return `<div class="kv-wrap">${b.title ? `<div class="blk-title">${esc(b.title)}</div>` : ""}<table class="fields">${b.items.map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join("")}</table></div>`;
  }

  function bars(b) {
    const vals = b.items.map((x) => x.value).concat(b.ref ? [b.ref.value] : []);
    const max = Math.max(...vals.map((v) => Math.abs(v)), 1) * 1.08;
    const ref = b.ref ? `<em style="left:${(b.ref.value / max) * 100}%" title="${esc(b.ref.label)} ${b.ref.value}"></em>` : "";
    return `<div class="sbars"><div class="sbars-head">${esc(b.title || "")}${b.ref ? ` · 黄线 = ${esc(b.ref.label)} ${b.ref.value}` : ""}</div>
      ${b.items.map((x) => `<div class="sbar"><span class="sbar-l">${esc(x.label)}</span>
        <span class="sbar-t"><i class="${x.value < 0 ? "loss" : ""}" style="width:${(Math.abs(x.value) / max) * 100}%"></i>${ref}</span>
        <b>${x.value.toFixed(2)}</b></div>`).join("")}</div>`;
  }

  function chips(b) {
    return `<div class="chips">${b.items.map((c, i) => `<button type="button" class="chip${i === 0 && !c.pin ? " primary" : ""}" ${a({ type: "chip", chip: c })}>${esc(c.label)}</button>`).join("")}</div>`;
  }

  function note(b) {
    return `<p class="note-line ${b.tone || ""}">${esc(b.text)}</p>`;
  }

  function fold(b, ctx) {
    return `<details class="fold"><summary>${esc(b.title)}</summary>${blocks(b.blocks, ctx)}</details>`;
  }

  function form(b) {
    const id = R.reg({ type: "form", submit: b.submit, params: b.params || {} });
    return `<div class="form-blk" data-form="${id}">${b.title ? `<div class="blk-title">${esc(b.title)}</div>` : ""}
      <div class="form-grid">${b.fields.map((f) => `<label><span>${esc(f.label)}</span><input name="${esc(f.key)}" value="${esc(f.value)}" placeholder="${esc(f.placeholder || "")}" /></label>`).join("")}</div>
      <button type="button" class="chip primary" data-form-submit="${id}">${esc(b.submit.label)}</button></div>`;
  }

  function links(b) {
    return `<div>${b.title ? `<div class="blk-title">${esc(b.title)}</div>` : ""}<ul class="src-list">${b.items.map((l) =>
      `<li><a href="${esc(l.url)}" target="_blank" rel="noopener">${esc(l.label)}</a>${l.note ? ` <span class="lv${/须找回/.test(l.note) ? " warn" : ""}">${esc(l.note)}</span>` : ""}</li>`).join("")}</ul></div>`;
  }

  // —— 装卸单并排复核 ——
  const NAMES = { no: "单号", at: "时间", plate: "车牌", gross: "毛重", tare: "皮重", net: "净重" };
  function lv(v) { return v >= 0.95 ? "g" : v >= 0.8 ? "y" : "r"; }
  const HOLDER = { no: "照原图填单号", at: "如 10-31 18:29", plate: "如 临A16500D", gross: "吨，如 50.98", tare: "吨，如 17.04", net: "吨，如 33.94" };
  function side(t, key, editable, pid, fixable) {
    const d = t[key];
    const title = key === "load" ? "装货单" : "卸货单";
    if (!d) return `<div class="pr-side"><h5>${title}</h5><p class="bad">还没收到</p></div>`;
    const fixed = d.fixed || [];
    const cell = (f) => {
      const sc = d.sc[f] == null ? 1 : d.sc[f];
      let l = lv(sc);
      const hit = t.highlight.includes(`${key}.${f}`);
      if (l === "g" && hit) l = "y";
      const why = l === "r" ? "看不清，不自动填，请对照原图手填" : (d.why[f] || "识别原始分") + (hit ? "；命中复核" : "");
      const dot = `<span class="sc ${l}" title="${NAMES[f]} ${sc.toFixed(2)} · ${esc(why)}"></span>`;
      const num = ["gross", "tare", "net"].includes(f);
      const val = num ? t2(d[f]) : (d[f] || "");
      const tag = fixed.includes(f) ? ` <span class="lv fixed" title="${esc(d.why[f] || "")}">人工补录</span>` : "";
      if (editable && (num || l === "r")) {
        const cls = l === "y" ? "warn-border" : l === "r" ? "red-border" : "plain";
        return `${dot}<input class="edit fx ${cls}" data-pr="${pid}" data-k="${key}.${f}" value="${esc(l === "r" ? "" : val)}" placeholder="${l === "r" ? `看不清，手填（${HOLDER[f]}）` : ""}" />${tag}`;
      }
      if (fixable && l === "r") {
        return `${dot}<input class="edit fx red-border" data-fix="${pid}" data-k="${key}.${f}" value="" placeholder="看不清，手填（${HOLDER[f]}）" />`;
      }
      if (l === "r") return `${dot}<span class="sc-blank">看不清</span>`;
      return `${dot}${f === "net" ? `<b>${esc(val)}</b>` : esc(val)}${tag}`;
    };
    const m = d.meta;
    const src = m ? `<div class="pr-src">${esc(m.site || "")}${m.template ? ` · ${esc(m.template)}版式` : ""}${m.copies > 1 ? ` · ${m.copies} 联互证` : ""} · 文件 ${esc(m.file)}</div>` : "";
    return `<div class="pr-side"><h5>${title}${d.print_count ? ` <span class="lv warn">重打 ${d.print_count} 次</span>` : ""}</h5>
      ${photo(d, key, pid)}${src}
      <table class="fields">${["no", "at", "plate", "gross", "tare", "net"].map((f) => `<tr data-hl="${pid}-${key}-${f}"><td>${NAMES[f]}${["gross", "tare", "net"].includes(f) ? "（吨）" : ""}</td><td>${cell(f)}${how(m, f)}</td></tr>`).join("")}</table></div>`;
  }

  function how(m, f) {
    const x = m && m.fields && m.fields[f];
    return x && x.text && x.text !== String(x.v) ? `<span class="pr-raw" title="原图上认到的字">原文「${esc(x.text)}」</span>` : "";
  }

  // 原图 + 本单所在区域 + 各字段在图上的位置（坐标来自本机识别，0–1、左上角原点）
  function photo(d, key, pid) {
    const m = d.meta;
    if (!m || !m.image) return "";
    const pct = (b) => `left:${b[0] * 100}%;top:${b[1] * 100}%;width:${b[2] * 100}%;height:${b[3] * 100}%`;
    const seg = m.box && m.box[2] * m.box[3] < 0.98 ? `<i class="seg" style="${pct(m.box)}"></i>` : "";
    const boxes = Object.entries(m.fields || {}).filter(([, x]) => x && x.box).map(([f, x]) =>
      `<i class="fb ${lv(x.s)}" data-hb="${pid}-${key}-${f}" style="${pct(x.box)}" title="${esc(NAMES[f] || f)}：${esc(x.text)}"></i>`).join("");
    return `<a class="pr-img" href="${esc(m.image)}" target="_blank" rel="noopener" title="点开看原图大图"><img src="${esc(m.image)}" alt="${esc(m.file)}" loading="lazy" />${seg}${boxes}</a>`;
  }

  function pair(b) {
    const t = b.trip;
    const pid = R.reg({ type: "pair", trip: t, batch: b.batch });
    const wb = b.editable && t.candidates.length > 1
      ? `<select class="factor" data-pr-wb="${pid}">${t.candidates.map((c) => `<option value="${esc(c.waybill_no)}"${c.waybill_no === t.waybill_no ? " selected" : ""}>${esc(c.waybill_no)}（${esc(c.start)} 开始）</option>`).join("")}</select>`
      : esc(t.waybill_no || "无匹配运单");
    const settle = t.settle ? `${t2(t.settle.kg)} 吨（取自${t.settle.from}）` : "—";
    const red = ["load", "unload"].some((k) => t[k] && ["no", "at", "plate", "gross", "tare", "net"].some((f) => (t[k].sc[f] == null ? 1 : t[k].sc[f]) < 0.8));
    const fixable = b.fixable && red;
    const opts = b.reasons.map((r) => `<option>${esc(r)}</option>`).join("");
    const reasons = b.editable ? `<label class="pr-reason">改值原因 <select data-pr-reason="${pid}"><option value="">不改值可不选</option>${opts}</select></label>`
      : fixable ? `<label class="pr-reason">补录原因 <select data-fix-reason="${pid}"><option value="">请选</option>${opts}</select></label>` : "";
    const btns = [];
    if (b.editable) btns.push(`<button type="button" class="chip primary" data-pr-go="${pid}">写回本趟</button>`);
    if (fixable) btns.push(`<button type="button" class="chip primary" data-fix-go="${pid}">保存补录</button>`);
    if (b.can_rephoto) btns.push(`<button type="button" class="chip primary" ${a({ type: "act", act: { name: "doc.rephoto_draft", params: { trip_id: t.trip_id, batch: b.batch } } })}>@司机重拍</button>`);
    return `<div class="pair-card" data-pr-card="${pid}">
      <div class="pr-head"><b>${esc(t.plate)}</b> · 运单 ${wb} · <span class="tier tier-${esc(t.tier)}">${esc(t.tier)}</span>
        · 记录分 <b>${t.record_score.toFixed(2)}</b> <span class="faint">（字段最低 ${t.field_min.toFixed(2)} × 配对系数 ${t.match_coef}${t.match_why ? "：" + esc(t.match_why) : ""}）</span>
        <span class="pr-status">${esc(t.status)}</span></div>
      <div class="pr-grid">${side(t, "load", b.editable, pid, fixable)}${side(t, "unload", b.editable, pid, fixable)}</div>
      ${fixable ? `<p class="note-line warn">红格看不清：对照左边原图手填，选原因后点「保存补录」，确认后按你填的值重新机审（不写运输系统）。</p>` : ""}
      <div class="pr-foot">回填净重：<b data-pr-settle="${pid}">${settle}</b>
        ${t.rules.length ? `<ul class="pr-rules">${t.rules.map((r) => `<li class="${r.cls}">${esc(r.text)}</li>`).join("")}</ul>` : ""}
        <div class="pr-act">${reasons}${btns.join("")}</div></div></div>`;
  }

  function block(b, ctx) {
    if (!b || !BLOCKS.includes(b.type)) return "";
    switch (b.type) {
      case "conclusion": return "";
      case "kpis": return kpis(b);
      case "table": return table(b);
      case "kv": return kv(b);
      case "bars": return bars(b);
      case "pair_review": return pair(b);
      case "chips": return chips(b);
      case "note": return note(b);
      case "fold": return fold(b, ctx);
      case "form": return form(b);
      case "links": return links(b);
    }
    return "";
  }
  function blocks(list, ctx) { return (list || []).map((b) => block(b, ctx)).join(""); }

  function actionRow(act) {
    const st = act.status || "待确认";
    if (st !== "待确认") {
      const ap = act.approval ? `（${esc(act.approval.ap_id)} ${esc(act.approval.status)}${act.approval.opinion ? "：" + esc(act.approval.opinion) : ""}）` : "";
      return `<div class="act-row done"><span>${esc(act.label)}</span><span class="lv">${esc(act.status_text || st)}${ap}</span></div>`;
    }
    return `<div class="act-row"><span>待你确认：${esc(act.label)}</span>
      <button type="button" class="chip primary" ${a({ type: "open_ask", ask: Object.assign({ kind: "confirm" }, act) })}>打开确认卡</button></div>`;
  }

  function envelope(env, ctx) {
    if (!env) return "";
    const head = env.blocks[0] && env.blocks[0].type === "conclusion" ? env.blocks[0] : { text: env.conclusion };
    const tone = head.tone ? ` ${head.tone}` : "";
    return `<div class="insight gs-quotable">
      <h3 class="${tone}">${esc(head.text)}</h3>${quoteBtn("结论", head.text)}
      ${blocks(env.blocks.slice(1), ctx)}
      ${(env.actions || []).map(actionRow).join("")}
      ${basis(env)}
    </div>`;
  }

  function basis(env) {
    const b = env.basis || {};
    const parts = [];
    if (b.rule_version) parts.push(`规则版本 ${b.rule_version}（可确认线 ${Number(b.confirm_line).toFixed(2)}）`);
    if (b.snapshot) parts.push(`测算快照 ${b.snapshot}`);
    if (b.source && b.source.length) parts.push(`数据来自：${b.source.join("；")}`);
    if (b.read_at) parts.push(`读取于 ${b.read_at.slice(5, 16)}`);
    return parts.length ? `<div class="basis-line">${esc(parts.join(" · "))}</div>` : "";
  }

  function expansion(e, ctx) {
    return `<div class="insight exp">${blocks(e.blocks, ctx)}</div>`;
  }

  window.R = Object.assign(R, { envelope, expansion, blocks, t2 });
})();
