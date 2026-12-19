// 可选：把 series.json 的 font_file（一个 .otf / .ttf 中文字体，请用你有授权的，如 Noto Sans SC，OFL）按本项目用到的字子集化成 woff2，
// 写 assets/fonts/EvgSans.woff2 和 assets/fonts.css。这样渲染不依赖机器上装了什么字体。
// 用法：npm i subset-font（一次）；node tools/subset-fonts.mjs。改了屏幕上的字就再跑一次。
import { readFileSync, writeFileSync, readdirSync, mkdirSync } from "node:fs";
import { join, dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const series = JSON.parse(readFileSync(join(root, "series.json"), "utf8"));
if (!series.font_file) { console.log("series.json 没填 font_file，跳过（渲染会用系统字体）"); process.exit(0); }
let subsetFont;
try { subsetFont = (await import("subset-font")).default; }
catch { console.error("缺 subset-font：先 npm i subset-font"); process.exit(1); }

let text = "";
for (let c = 32; c < 127; c++) text += String.fromCharCode(c);
text += "，。？！、；：“”‘’（）—·…≠●→＋✓ ";
const srcs = ["materials/timing.json", "materials/facts.md", "series.json", "index.html",
  ...readdirSync(join(root, "compositions")).filter((f) => f.endsWith(".html")).map((f) => "compositions/" + f)];
for (const f of srcs) { try { text += readFileSync(join(root, f), "utf8"); } catch {} }
const chars = [...new Set([...text])].join("");
const buf = readFileSync(resolve(root, series.font_file));
const out = await subsetFont(buf, chars, { targetFormat: "woff2" });
mkdirSync(join(root, "assets/fonts"), { recursive: true });
writeFileSync(join(root, "assets/fonts/EvgSans.woff2"), out);
writeFileSync(join(root, "assets/fonts.css"),
  `@font-face { font-family: "EVG Sans"; font-weight: 100 900; src: url("fonts/EvgSans.woff2") format("woff2"); }\n`);
console.log("EvgSans.woff2", (out.length / 1024).toFixed(0) + " KB，字数", [...chars].length);
