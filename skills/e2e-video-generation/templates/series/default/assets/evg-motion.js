// 页面切换与强调 helper。所有动画都由 GSAP 时间线驱动，不用真实时钟和随机数，可任意 seek。
// 转场类型写在元素的 data-transition 上（push-up / wipe-right / fade / cut …），
// 时长用 data-transition-duration；细节和页面骨架见 references/04-动效速查.md。
(function () {
  const DEFAULT_DURATION = 0.45;
  const DEFAULT_DISTANCE = 140;
  const DIRECTIONS = ["up", "down", "left", "right"];

  function num(value, fallback) {
    const n = typeof value === "number" ? value : parseFloat(value);
    return Number.isFinite(n) ? n : fallback;
  }

  function element(target, why) {
    const el = typeof target === "string" ? document.querySelector(target) : target;
    if (!el) throw new Error(`EVGMotion：找不到元素 ${String(target)}（${why || ""}）`);
    return el;
  }

  function parse(type, id) {
    if (type === "fade" || type === "cut") return { kind: type, direction: "" };
    const m = /^(push|wipe)-(up|down|left|right)$/.exec(type);
    if (m) return { kind: m[1], direction: m[2] };
    throw new Error(`EVGMotion：未知转场 "${type}"${id ? `（${id}）` : ""}`);
  }

  function transitionOf(target) {
    const el = element(target, "读取转场");
    const type = String(el.getAttribute("data-transition") || "fade").trim();
    const parts = parse(type, el.id);
    return {
      type,
      kind: parts.kind,
      direction: parts.direction,
      duration: Math.max(0, num(el.getAttribute("data-transition-duration"), DEFAULT_DURATION)),
      distance: Math.max(0, num(el.getAttribute("data-transition-distance"), DEFAULT_DISTANCE)),
      ease: el.getAttribute("data-transition-ease") || "",
    };
  }

  function easeFor(kind) {
    if (kind === "fade") return "power1.out";
    if (kind === "wipe") return "power2.inOut";
    if (kind === "push") return "power3.out";
    return "none";
  }

  // 新页以不透明底色盖住旧页；旧页不淡出，所以不会闪空。方向和时长由 data-transition 声明。
  function pageIn(tl, target, at, options) {
    const el = element(target, "pageIn");
    const meta = transitionOf(el);
    const opts = options || {};
    const type = String(opts.type || meta.type);
    const parts = parse(type, el.id);
    const duration = Math.max(0, num(opts.duration, meta.duration));
    const distance = Math.max(0, num(opts.distance, meta.distance));
    const ease = opts.ease || meta.ease || easeFor(parts.kind);
    const when = Math.max(0, num(at, 0));

    // 时间线刚建好、仍停在 0 时，0 秒的 set 不一定已经渲染；先直接隐藏，避免首帧露出后页。
    if (typeof gsap !== "undefined" && typeof gsap.set === "function") gsap.set(el, { opacity: 0 });
    tl.set(el, { opacity: 0 }, 0);
    if (parts.kind === "fade") {
      tl.set(el, { opacity: 0 }, when);
      tl.fromTo(el, { opacity: 0 }, { opacity: 1, duration, ease }, when);
    } else if (parts.kind === "cut") {
      tl.set(el, { opacity: 1 }, when);
    } else {
      tl.set(el, { opacity: 1 }, when);
      if (parts.kind === "push") {
        const axis = parts.direction === "up" || parts.direction === "down" ? "y" : "x";
        const sign = parts.direction === "up" || parts.direction === "left" ? 1 : -1;
        const from = {};
        const to = {};
        from[axis] = sign * distance;
        to[axis] = 0;
        tl.fromTo(el, from, Object.assign(to, { duration, ease }), when);
      } else {
        const clips = {
          left: "inset(0% 0% 0% 100%)",
          right: "inset(0% 100% 0% 0%)",
          up: "inset(100% 0% 0% 0%)",
          down: "inset(0% 0% 100% 0%)",
        };
        tl.fromTo(el, { clipPath: clips[parts.direction] }, {
          clipPath: "inset(0% 0% 0% 0%)",
          duration,
          ease,
        }, when);
      }
    }
    return { type, kind: parts.kind, direction: parts.direction, duration, distance, ease };
  }

  // 跨幕只用 series.json 的 scene_overlap 时，默认是 fade；也支持在场景根上写 data-transition。
  function sceneIn(tl, root, scene, options) {
    const evg = window.EVG || {};
    const overlap = Math.max(0, num((evg.S || {}).scene_overlap, 0));
    if (!overlap || !scene || !(Number(scene.t0) > 0)) return false;
    const el = element(root || "#root", "sceneIn");
    const meta = transitionOf(el);
    const opts = options || {};
    const duration = Math.min(Math.max(0, num(opts.duration, meta.duration)), overlap);
    pageIn(tl, el, 0, Object.assign({}, opts, { duration }));
    return true;
  }

  function listOf(targets) {
    if (targets == null) return [];
    if (typeof targets === "string") return Array.from(document.querySelectorAll(targets));
    if (typeof targets.length === "number" && typeof targets !== "string") return Array.from(targets);
    return [targets];
  }

  // 强调一个目标，压暗其余。others 是选择器或元素集合；可反复用不同的 others 把画面拉回全亮。
  function focus(tl, target, at, options) {
    const el = element(target, "focus");
    const opts = options || {};
    if (!opts.others) throw new Error("EVGMotion：focus 需要 others（选择器、元素集合或单个元素）");
    const when = Math.max(0, num(at, 0));
    const dim = Math.max(0, Math.min(1, num(opts.dim, 0.3)));
    const duration = Math.max(0, num(opts.duration, 0.25));
    const ease = opts.ease || "power2.out";
    listOf(opts.others).forEach((other) => {
      if (other && other !== el) tl.to(other, { opacity: dim, duration, ease }, when);
    });
  }

  function pulse(tl, target, at, options) {
    const el = element(target, "pulse");
    const opts = options || {};
    const when = Math.max(0, num(at, 0));
    const times = Math.max(1, Math.floor(num(opts.times, 1)));
    const amount = Math.max(0, num(opts.scale, 1.08) - 1);
    const duration = Math.max(0.02, num(opts.duration, 0.36));
    const half = duration / 2;
    for (let i = 0; i < times; i++) {
      const t0 = when + i * duration;
      tl.fromTo(el, { scale: 1 }, { scale: 1 + amount, duration: half, ease: "sine.out" }, t0);
      tl.to(el, { scale: 1, duration: half, ease: "sine.inOut" }, t0 + half);
    }
  }

  // 数字滚动；在念到这个数的时刻把 at 传进来，duration 后落定。format 可覆盖 prefix/decimals/suffix。
  function count(tl, target, at, options) {
    const el = element(target, "count");
    const opts = options || {};
    const from = num(opts.from, 0);
    const to = num(opts.to, NaN);
    if (!Number.isFinite(to)) throw new Error("EVGMotion：count 需要 to");
    const when = Math.max(0, num(at, 0));
    const duration = Math.max(0, num(opts.duration, 0.8));
    const ease = opts.ease || "power2.out";
    const decimals = Math.max(0, Math.min(6, Math.floor(num(opts.decimals, 0))));
    const prefix = opts.prefix || "";
    const suffix = opts.suffix || "";
    const format = typeof opts.format === "function"
      ? opts.format
      : (v) => `${prefix}${Number(v).toFixed(decimals)}${suffix}`;
    const state = { v: from };
    const paint = () => { el.textContent = format(state.v); };
    paint();
    // 0 到 when 的保持段，让任意 seek 到计数开始前也显示起始值
    if (when > 0) tl.to(state, { v: from, duration: when, ease: "none", onUpdate: paint }, 0);
    tl.to(state, { v: to, duration, ease, onUpdate: paint }, when);
  }

  // 给预览/检查用：返回当前 DOM 中所有带转场声明的元素。
  function transitions(root) {
    const scope = root ? element(root, "transitions") : document;
    const nodes = [];
    if (scope.getAttribute && scope.getAttribute("data-transition")) nodes.push(scope);
    if (scope.querySelectorAll) nodes.push(...Array.from(scope.querySelectorAll("[data-transition]")));
    return nodes.map((el) => Object.assign({ id: el.id || "" }, transitionOf(el)));
  }

  window.EVGMotion = { transitionOf, transitions, pageIn, sceneIn, focus, pulse, count };
})();
