// 用 vm + 假 DOM/假 GSAP 离线验证 evg-motion.js。由 test_template_tools.py 调用。
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

const source = fs.readFileSync(process.argv[2], "utf8");

function makeEl(id, attrs = {}) {
  return {
    id,
    tagName: "DIV",
    textContent: "",
    getAttribute(name) {
      return Object.prototype.hasOwnProperty.call(attrs, name) ? attrs[name] : null;
    },
  };
}

const page = makeEl("p2", {
  "data-transition": "push-up",
  "data-transition-duration": "0.6",
  "data-transition-distance": "100",
});
const fade = makeEl("p3", { "data-transition": "fade" });
const wipe = makeEl("p4", { "data-transition": "wipe-left", "data-transition-duration": "0.4" });
const bad = makeEl("p5", { "data-transition": "spin" });
const root = makeEl("root", { "data-transition": "fade", "data-transition-duration": "0.5" });
const num = makeEl("n");
const other = makeEl("other");
const nodes = { "#p2": page, "#p3": fade, "#p4": wipe, "#p5": bad, "#root": root, "#n": num };
const doc = {
  querySelector(sel) { return nodes[sel] || null; },
  querySelectorAll(sel) {
    if (sel === ".other") return [other];
    if (sel === "[data-transition]") return [page, fade, wipe, root, bad];
    return [];
  },
};
let immediate = [];
const gsap = {
  set(el, vars) { immediate.push({ el, vars }); },
};
const window = { EVG: { S: { scene_overlap: 0.4 } }, document: doc };
const sandbox = { window, document: doc, console, gsap };
vm.createContext(sandbox);
vm.runInContext(source, sandbox);
const M = sandbox.window.EVGMotion;
assert(M, "EVGMotion not exported");

function recorder() {
  const calls = [];
  const tl = {
    set(el, props, at) { calls.push({ m: "set", el, props, at }); return tl; },
    fromTo(el, from, to, at) { calls.push({ m: "fromTo", el, from, to, at }); return tl; },
    to(el, vars, at) { calls.push({ m: "to", el, vars, at }); return tl; },
  };
  return { tl, calls };
}

const meta = M.transitionOf("#p2");
assert.strictEqual(meta.type, "push-up");
assert.strictEqual(meta.kind, "push");
assert.strictEqual(meta.direction, "up");
assert.strictEqual(meta.duration, 0.6);
assert.strictEqual(meta.distance, 100);
assert.strictEqual(M.transitionOf("#p3").duration, 0.45);
assert.throws(() => M.transitionOf("#p5"), /未知转场/);

let { tl, calls } = recorder();
M.pageIn(tl, "#p2", 2);
assert.strictEqual(immediate.length, 1);
assert.strictEqual(immediate[0].el, page);
assert.strictEqual(immediate[0].vars.opacity, 0);
assert.strictEqual(calls[0].m, "set");
assert.strictEqual(calls[0].props.opacity, 0);
assert.strictEqual(calls[0].at, 0);
assert.strictEqual(calls[1].props.opacity, 1);
assert.strictEqual(calls[1].at, 2);
assert.strictEqual(calls[2].m, "fromTo");
assert.strictEqual(calls[2].from.y, 100);
assert.strictEqual(calls[2].to.y, 0);
assert.strictEqual(calls[2].to.duration, 0.6);

({ tl, calls } = recorder());
M.pageIn(tl, "#p3", 3);
assert.strictEqual(calls[2].to.opacity, 1);
assert.strictEqual(calls[1].at, 3);

({ tl, calls } = recorder());
M.pageIn(tl, "#p4", 4);
assert.strictEqual(calls[2].from.clipPath, "inset(0% 0% 0% 100%)");
assert.strictEqual(calls[2].to.clipPath, "inset(0% 0% 0% 0%)");

({ tl, calls } = recorder());
assert.strictEqual(M.sceneIn(tl, "#root", { t0: 0 }), false);
assert.strictEqual(calls.length, 0);
assert.strictEqual(M.sceneIn(tl, "#root", { t0: 2 }), true);
assert.strictEqual(calls[2].to.duration, 0.4);

({ tl, calls } = recorder());
M.focus(tl, "#p2", 1.2, { others: ".other", dim: 0.25 });
assert.strictEqual(calls.length, 1);
assert.strictEqual(calls[0].el, other);
assert.strictEqual(calls[0].vars.opacity, 0.25);

({ tl, calls } = recorder());
M.count(tl, "#n", 1, { from: 0, to: 10, duration: 0.5, suffix: "%" });
assert.strictEqual(num.textContent, "0%");
assert.strictEqual(calls.length, 2);
assert.strictEqual(calls[0].vars.duration, 1);
assert.strictEqual(calls[1].vars.duration, 0.5);
calls[1].el.v = 10;
calls[1].vars.onUpdate();
assert.strictEqual(num.textContent, "10%");

const scope = { id: "scope", querySelectorAll() { return [page, fade, wipe]; } };
const declared = M.transitions(scope);
assert.strictEqual(declared.length, 3);
assert.strictEqual(declared[0].id, "p2");
assert.strictEqual(declared[2].type, "wipe-left");
