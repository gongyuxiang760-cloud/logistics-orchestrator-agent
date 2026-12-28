/* 真实底图地图组件：本地缓存 Web Mercator 瓦片 + 真实经纬度路线 / 车辆叠加，无外网依赖 */
(function () {
  const TILE = 256, MIN_Z = 8, MAX_Z = 11;
  const ATT = "© Esri, HERE, Garmin, © OpenStreetMap contributors";
  const KIND_COLOR = { "自有空闲车": "#00a896", "社会运力": "#e69a1a", "车队运力": "#3b7ddd" };

  function project(lng, lat, z) {
    const s = Math.sin((lat * Math.PI) / 180);
    const W = TILE * Math.pow(2, z);
    return { x: ((lng + 180) / 360) * W, y: (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * W, W };
  }
  function unproject(x, y, z) {
    const W = TILE * Math.pow(2, z);
    const lng = (x / W) * 360 - 180;
    const n = Math.PI - (2 * Math.PI * y) / W;
    const lat = (180 / Math.PI) * Math.atan(0.5 * (Math.exp(n) - Math.exp(-n)));
    return [lng, lat];
  }
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  function bboxOf(opts) {
    let minLng = 999, maxLng = -999, minLat = 999, maxLat = -999;
    const add = (c) => {
      if (!c || !isFinite(c[0]) || !isFinite(c[1])) return;
      minLng = Math.min(minLng, c[0]); maxLng = Math.max(maxLng, c[0]);
      minLat = Math.min(minLat, c[1]); maxLat = Math.max(maxLat, c[1]);
    };
    ((opts.route && opts.route.coords) || []).forEach(add);
    (opts.vehicles || []).forEach((v) => add([v.lng, v.lat]));
    if (!isFinite(minLng)) return null;
    return { minLng, maxLng, minLat, maxLat };
  }

  function niceMeters(target) {
    const p = Math.pow(10, Math.floor(Math.log10(Math.max(target, 1))));
    const n = target / p;
    const k = n >= 5 ? 5 : n >= 2 ? 2 : 1;
    return k * p;
  }
  const fmtMeters = (m) => (m >= 1000 ? `${(m / 1000).toFixed(m % 1000 ? 1 : 0)} 公里` : `${Math.round(m)} 米`);

  function create(el, opts) {
    if (!el) return null;
    if (el._zymap) { el._zymap.setData(opts); return el._zymap; }
    el.innerHTML = `<div class="zymap-tiles"></div>
      <svg class="zymap-svg" xmlns="http://www.w3.org/2000/svg"></svg>
      <div class="zymap-ctrl">
        <button type="button" data-map-act="in" title="放大">＋</button>
        <button type="button" data-map-act="out" title="缩小">－</button>
        <button type="button" data-map-act="fit" title="显示整条线路">全览线路</button>
        <button type="button" data-map-act="near" title="定位附近运力">附近运力</button>
      </div>
      <div class="zymap-legend">
        <span><i class="lg-route"></i>规划线路</span>
        <span><i class="lg-own"></i>自有空闲车</span>
        <span><i class="lg-soc"></i>社会运力</span>
        <span><i class="lg-flt"></i>车队运力</span>
      </div>
      <div class="zymap-scale"><b></b><span></span></div>
      <div class="zymap-attr">${ATT}</div>
      <div class="zymap-pop" hidden></div>`;
    el.classList.add("zymap");
    const tilesPane = el.querySelector(".zymap-tiles");
    const svg = el.querySelector(".zymap-svg");
    const pop = el.querySelector(".zymap-pop");
    const scaleEl = el.querySelector(".zymap-scale");
    let data = opts || { route: { coords: [] }, vehicles: [] };
    let z = 10;
    let center = [108.36, 21.71];
    let drag = null;

    function fitRoute() {
      const bb = bboxOf(data);
      if (!bb) return;
      const w = el.clientWidth || 520, h = el.clientHeight || 360;
      const pad = 46;
      let zz = MAX_Z;
      for (; zz >= MIN_Z; zz--) {
        const a = project(bb.minLng, bb.maxLat, zz), b = project(bb.maxLng, bb.minLat, zz);
        if (Math.abs(b.x - a.x) <= w - pad && Math.abs(b.y - a.y) <= h - pad) break;
      }
      z = Math.max(MIN_Z, Math.min(MAX_Z, zz));
      const lx = (project(bb.minLng, 0, z).x + project(bb.maxLng, 0, z).x) / 2;
      const ly = (project(0, bb.maxLat, z).y + project(0, bb.minLat, z).y) / 2;
      center = unproject(lx, ly, z);
    }

    function focusNearby() {
      const vs = data.vehicles || [];
      const coords = vs.map((v) => [v.lng, v.lat]);
      const r = data.route || {};
      if (r.coords && r.coords.length) coords.push(r.coords[0]);
      if (!coords.length) { fitRoute(); return; }
      center = [
        coords.reduce((s, c) => s + c[0], 0) / coords.length,
        coords.reduce((s, c) => s + c[1], 0) / coords.length,
      ];
      z = 11;
    }

    function render() {
      const w = el.clientWidth, h = el.clientHeight;
      if (!w || !h) return;
      const cp = project(center[0], center[1], z);
      const left = cp.x - w / 2, top = cp.y - h / 2;
      const x0 = Math.floor(left / TILE), x1 = Math.floor((left + w) / TILE);
      const y0 = Math.floor(top / TILE), y1 = Math.floor((top + h) / TILE);
      let html = "";
      for (let x = x0; x <= x1; x++) for (let y = y0; y <= y1; y++) {
        html += `<img src="assets/map/tiles/${z}/${x}/${y}.jpg" alt="" draggable="false" style="left:${(x * TILE - left).toFixed(1)}px;top:${(y * TILE - top).toFixed(1)}px" onerror="this.style.display='none'">`;
      }
      tilesPane.innerHTML = html;

      const px = (lng, lat) => { const p = project(lng, lat, z); return [p.x - left, p.y - top]; };
      const r = data.route || {};
      const pts = (r.coords || []).map((c) => px(c[0], c[1]));
      let g = "";
      if (pts.length > 1) {
        const d = pts.map((p) => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
        g += `<polyline points="${d}" fill="none" stroke="#ffffff" stroke-width="6" stroke-linejoin="round" stroke-linecap="round" opacity=".92"/>`;
        g += `<polyline points="${d}" fill="none" stroke="#00a896" stroke-width="3.2" stroke-linejoin="round" stroke-linecap="round" stroke-dasharray="9 5"/>`;
      }
      if (pts.length) {
        const o = pts[0], t = pts[pts.length - 1];
        g += `<g class="zymap-pin"><circle cx="${o[0].toFixed(1)}" cy="${o[1].toFixed(1)}" r="6" fill="#0d5c52" stroke="#fff" stroke-width="2"/>` +
          `<text x="${(o[0] + 9).toFixed(1)}" y="${(o[1] + 4).toFixed(1)}" class="pin-t">起 · ${esc(r.origin || "")}</text></g>`;
        if (t[0] > -300 && t[0] < w + 300 && t[1] > -200 && t[1] < h + 200) {
          g += `<g class="zymap-pin"><circle cx="${t[0].toFixed(1)}" cy="${t[1].toFixed(1)}" r="6" fill="#b23a2b" stroke="#fff" stroke-width="2"/>` +
            `<text x="${(t[0] + 9).toFixed(1)}" y="${(t[1] + 4).toFixed(1)}" class="pin-t">终 · ${esc(r.dest || "")}</text></g>`;
        }
      }
      (data.vehicles || []).forEach((v, i) => {
        const p = px(v.lng, v.lat);
        if (p[0] < -80 || p[0] > w + 80 || p[1] < -80 || p[1] > h + 80) return;
        const color = KIND_COLOR[v.kind] || "#00a896";
        const right = i % 2 === 0;
        const dy = (i % 3 - 1) * 16;
        g += `<g class="zymap-veh" data-veh="${i}" transform="translate(${p[0].toFixed(1)},${p[1].toFixed(1)})">` +
          `<line x1="0" y1="0" x2="${right ? 12 : -12}" y2="${dy}" stroke="#0b2534" stroke-width="1" opacity=".65"/>` +
          `<circle r="9" fill="${color}" stroke="#fff" stroke-width="2"/>` +
          `<text y="3.4" text-anchor="middle" class="veh-no">${i + 1}</text>` +
          `<rect x="${right ? 12 : -86}" y="${dy - 9}" width="74" height="18" rx="5" fill="#0b2534" opacity=".9"/>` +
          `<text x="${right ? 17 : -81}" y="${dy + 3.6}" text-anchor="${right ? "start" : "end"}" class="veh-tag">${esc(v.plate || "")} · ${Number(v.km || 0).toFixed(1)}km</text></g>`;
      });
      svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
      svg.setAttribute("width", w); svg.setAttribute("height", h);
      svg.innerHTML = g;
      svg.querySelectorAll("[data-veh]").forEach((node) => {
        node.addEventListener("click", (ev) => {
          ev.stopPropagation();
          const v = data.vehicles[Number(node.dataset.veh)];
          if (!v) return;
          const p = px(v.lng, v.lat);
          pop.innerHTML = `<b>${esc(v.plate)} · ${esc(v.driver)}</b>
            <div>${esc(v.carrier)} · ${esc(v.kind)}</div>
            <div>距起点约 ${Number(v.km).toFixed(1)} km · ${esc(v.road || "主干道")}</div>`;
          pop.hidden = false;
          const pw = 200;
          pop.style.left = Math.max(6, Math.min(w - pw - 6, p[0] - pw / 2)) + "px";
          pop.style.top = Math.max(6, Math.min(h - 74, p[1] - 78)) + "px";
        });
      });

      const lat0 = center[1];
      const mpp = (156543.03392 * Math.cos((lat0 * Math.PI) / 180)) / Math.pow(2, z);
      const nice = niceMeters(mpp * 90);
      scaleEl.querySelector("b").textContent = fmtMeters(nice);
      scaleEl.querySelector("span").style.width = Math.max(36, Math.min(130, nice / mpp)) + "px";
    }

    el.addEventListener("click", () => { pop.hidden = true; });
    el.querySelectorAll("[data-map-act]").forEach((btn) => {
      btn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        const act = btn.dataset.mapAct;
        if (act === "in") z = Math.min(MAX_Z, z + 1);
        else if (act === "out") z = Math.max(MIN_Z, z - 1);
        else if (act === "fit") fitRoute();
        else if (act === "near") focusNearby();
        pop.hidden = true;
        render();
      });
    });
    el.addEventListener("pointerdown", (ev) => {
      if (ev.target.closest(".zymap-ctrl") || ev.target.closest(".zymap-pop") || ev.target.closest("[data-veh]")) return;
      drag = { x: ev.clientX, y: ev.clientY };
      if (el.setPointerCapture) { try { el.setPointerCapture(ev.pointerId); } catch (e) { /* ignore */ } }
    });
    el.addEventListener("pointermove", (ev) => {
      if (!drag) return;
      const dx = ev.clientX - drag.x, dy = ev.clientY - drag.y;
      const cp = project(center[0], center[1], z);
      center = unproject(cp.x - dx, cp.y - dy, z);
      drag.x = ev.clientX; drag.y = ev.clientY;
      pop.hidden = true;
      render();
    });
    el.addEventListener("pointerup", () => { drag = null; });
    el.addEventListener("pointercancel", () => { drag = null; });
    window.addEventListener("resize", () => { if (el.isConnected) render(); });

    const api = {
      setData(next) {
        const prev = data.route ? `${data.route.origin}>${data.route.dest}` : "";
        data = next || data;
        const now = data.route ? `${data.route.origin}>${data.route.dest}` : "";
        if (!el._inited || prev !== now) focusNearby();
        el._inited = true;
        render();
      },
      render,
      fitRoute,
      focusNearby,
    };
    el._zymap = api;
    api.setData(data);
    return api;
  }

  window.XinggangMap = { create, project, unproject, ATTRIBUTION: ATT };
})();
