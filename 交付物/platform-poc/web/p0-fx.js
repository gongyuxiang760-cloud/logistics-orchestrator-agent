/**
 * GenUI 招牌动效运行时 · M1 胶囊 / M2 聚光 / M3 流光挂载
 * 物理量对齐 Magic UI Animated Tabs + Spotlight + Border Beam
 */
(function () {
  const lite =
    matchMedia("(prefers-reduced-motion: reduce)").matches ||
    /(?:^|[?&])motion=lite(?:&|$)/.test(location.search) ||
    localStorage.getItem("gjt.motion") === "lite";
  if (lite) document.body.classList.add("motion-lite");

  function moveCapsule(steps) {
    const on = steps.querySelector(".step.on");
    let cap = steps.querySelector(".capsule");
    if (!cap) {
      cap = document.createElement("span");
      cap.className = "capsule";
      steps.prepend(cap);
    }
    if (!on) {
      cap.style.opacity = "0";
      return;
    }
    cap.style.opacity = "1";
    const sr = steps.getBoundingClientRect();
    const br = on.getBoundingClientRect();
    cap.classList.add("stretch");
    cap.style.left = br.left - sr.left - 4 + "px";
    cap.style.width = br.width + "px";
    clearTimeout(cap._t);
    cap._t = setTimeout(() => cap.classList.remove("stretch"), 280);
  }

  function bindSteps(root) {
    const steps = (root || document).querySelector(".steps");
    if (!steps) return;
    moveCapsule(steps);
    steps.querySelectorAll(".step").forEach((btn) => {
      btn.addEventListener("click", () => {
        requestAnimationFrame(() => moveCapsule(steps));
      });
    });
  }

  // 只有小卡（不高于视口一半）才轻微倾斜；长卡、长表只留聚光。按帧节流，同一卡只绑一次。
  const TILT_MAX = 1.2;
  function bindSpotlight(card) {
    if (!card || lite || card._fx) return;
    card._fx = true;
    card.classList.add("fx-spot");
    let frame = 0, ev = null;
    const paint = () => {
      frame = 0;
      if (!ev) return;
      const r = card._rect || (card._rect = card.getBoundingClientRect());
      const x = ((ev.clientX - r.left) / r.width) * 100;
      const y = ((ev.clientY - r.top) / r.height) * 100;
      card.style.setProperty("--spot-x", x + "%");
      card.style.setProperty("--spot-y", y + "%");
      if (r.height <= window.innerHeight / 2) {
        card.classList.add("fx-tilt");
        const rx = ((y - 50) / 50) * -TILT_MAX;
        const ry = ((x - 50) / 50) * TILT_MAX;
        card.style.transform = `perspective(1200px) rotateX(${rx.toFixed(2)}deg) rotateY(${ry.toFixed(2)}deg)`;
      } else if (card.style.transform) {
        card.style.transform = "";
        card.classList.remove("fx-tilt");
      }
    };
    card.addEventListener("pointerenter", () => { card._rect = null; hovered = card; });
    card.addEventListener("pointermove", (e) => {
      ev = e;
      if (!frame) frame = requestAnimationFrame(paint);
    }, { passive: true });
    card.addEventListener("pointerleave", () => {
      ev = null;
      card._rect = null;
      if (hovered === card) hovered = null;
      card.style.transform = "";
      card.classList.remove("fx-tilt");
    });
    card.addEventListener("toggle", () => { card._rect = null; }, true);
  }
  let hovered = null;
  window.addEventListener("scroll", () => { if (hovered) hovered._rect = null; }, { passive: true, capture: true });

  function enhanceStream() {
    const stream = document.getElementById("stream");
    if (!stream) return;
    const cards = stream.querySelectorAll(".insight");
    cards.forEach((c, i) => {
      bindSpotlight(c);
      if (i === 0) c.classList.add("fx-beam");
    });
    bindSteps(document);
  }

  const obs = new MutationObserver(() => {
    enhanceStream();
  });

  function init() {
    bindSteps(document);
    enhanceStream();
    const stream = document.getElementById("stream");
    if (stream) obs.observe(stream, { childList: true, subtree: false });
    // 看板卡聚光
    document.querySelectorAll(".card").forEach(bindSpotlight);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();

  window.P0Fx = { enhanceStream, bindSteps, moveCapsule };
})();
