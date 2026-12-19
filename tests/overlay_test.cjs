// 用 vm + 假 DOM/假 GSAP 检查 overlay.example.html 的脚本能否挂时间线。由 test_template_tools.py 调用。
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

const html = fs.readFileSync(process.argv[2], "utf8");
const match = html.match(/<script>([\s\S]*?)<\/script>/);
assert(match, "overlay 示例缺少 script");

const calls = [];
function el(id) {
  return { id, style: {}, textContent: "" };
}
const carry = el("carry"), txt = el("carry-text");
const document = {
  getElementById(id) { return ({ carry, "carry-text": txt })[id] || null; },
};
const tl = {
  set(target, props, at) { calls.push({ m: "set", target, props, at }); return tl; },
  to(target, vars, at) { calls.push({ m: "to", target, vars, at }); return tl; },
};
const gsap = {
  set(target, vars) { calls.push({ m: "gsap.set", target, vars }); },
  timeline() { return tl; },
};
const window = {
  EVG: {
    S: {
      overlay: {
        text: "7×",
        keys: [
          { at: "a", pos: [100, 200], size: 180 },
          { at: "b", pos: "br", size: 180 },
          { at: "end-2", pos: "br", hide: true },
        ],
      },
    },
    T: {
      total: 10,
      scenes: [{ id: "a", t0: 0, dur: 2 }, { id: "b", t0: 2, dur: 3 }],
      lines: [],
    },
    W: 1080,
    H: 1440,
    scene(id) { return this.T.scenes.find((s) => s.id === id); },
  },
  __timelines: {},
};
const sandbox = { window, EVG: window.EVG, gsap, document, console };
vm.createContext(sandbox);
vm.runInContext(match[1], sandbox);

assert.strictEqual(window.__timelines.overlay, tl);
assert.strictEqual(txt.textContent, "7×");
assert.strictEqual(calls[0].m, "gsap.set");
assert.strictEqual(calls[0].target, carry);
assert.strictEqual(calls[0].vars.x, 100);
assert.strictEqual(calls[0].vars.y, 200);
assert(calls.some((c) => c.m === "to" && c.target === carry && c.vars.opacity === 1 && c.at === 0));
assert(calls.some((c) => c.m === "to" && c.target === carry && c.vars.x === 890 && c.vars.y === 1250 && c.at === 2));
assert(calls.some((c) => c.m === "to" && c.target === carry && c.vars.opacity === 0 && c.at === 8));
