// 用 vm 离线验证 evg-time.js 的词级时间接口。由 test_template_tools.py 调用。
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

const source = fs.readFileSync(process.argv[2], "utf8");
const timing = {
  total: 12,
  scenes: [{ id: "s", name: "示例", t0: 0, dur: 12 }],
  lines: [
    {
      scene: "s", t: 1, end: 5, text: "同一段动画",
      words: [
        { text: "同一段", t: 1.05, end: 1.9 },
        { text: "动画", t0: 2.0, t1: 2.8 },
      ],
    },
    { scene: "s", t: 6, end: 9, text: "没有词时间" },
  ],
};
const window = { EVG_TIMING: timing, EVG_SERIES: {} };
const sandbox = { window, console };
vm.createContext(sandbox);
vm.runInContext(source, sandbox);
const V = sandbox.window.EVG;
assert(V, "EVG not exported");

const words = V.wordsOf(timing.lines[0]);
assert.deepStrictEqual(words.map((w) => [w.text, w.t0, w.t1]), [
  ["同一段", 1.05, 1.9],
  ["动画", 2.0, 2.8],
]);
assert.strictEqual(V.wordOf(timing.lines[0], "同一段").t0, 1.05);
assert.strictEqual(V.anchor(timing.lines[0], "动画"), 2.0);
assert.strictEqual(V.wordsOf(timing.lines[1]), null);
assert.strictEqual(V.wordOf(timing.lines[1], "没有"), null);
assert.strictEqual(V.anchor(timing.lines[1], "没有"), null);
assert(V.at(timing.lines[1], "没有") >= 6, "at() 仍保留近似回退");
