---
name: e2e-video-generation
description: 通过 E2E 视频工作台制作或修改知识讲解动效视频。支持从素材、口播稿、风格、分镜、动效与配音、封面或渲染任一步接手，也能处理网页批注。用于 Web 视频流水线和 HyperFrames 讲解片，不接管图文帖、论文交互页或实拍剪辑。
---

# E2E 视频工作台

先定位作品，确认要做的范围。只做封面就从第六步开始，沿用已定的稿子和风格。做完整视频时，在同一会话逐步交审，已有明确决定的步骤直接沿用。交一项后等作者确认，再推进下一项。只读当前步骤所需的参考。

## 开始或接手

下文 `vk` 指**本技能目录里的 `scripts/vk`**。先用绝对路径调用，防止与其他工具同名。不要覆盖已有全局命令。单片命令默认在作品目录执行。

- 多作品工作台用完整仓库的 `vk studio --root <作品父目录>`，已配置作品库时省略 `--root`。有现成服务就复用。点「新建视频」可离线起草，或在工具仓库外运行 `vk new <英文代号> --local --no-outro`。现有项目不重复初始化。
- 新画面项目第一次用前，在该项目目录运行 `npm install`，安装本地 GSAP 和 `subset-font`；模板不再从 CDN 取 GSAP。缺依赖时 `vk preview` / `vk render` 会直接报错。
- 已有单片用 `vk status .` 查哪些产物落后，先看 `BRIEF.md` 和当前环节的文件。稿件与时间轴冲突时先核对改动，避免自动覆盖。只有 E2E 项目用本工具同步和渲染，已有其他系列工具的作品沿用原工具。
- 单片审阅用 `vk pages workbench .` 生成 `workbench.html`，要收网页意见再开 `vk serve .`。工作台报「已入箱」只表示本地已保存。用 `vk inbox . --peek` 看编号与目标，`vk inbox . --id <编号>` 读取对应请求。处理完用 `vk inbox . --id <编号> --reply "实际结果"`。多作品草稿是建议，核对后再改原稿。只有单片结构化改稿经授权才用 `--apply`。
- 支持 **Codex 的 GPT-6.3 Astra** 和 Claude Code。常规创作由当前助手执行。需要额外试映时再用 `vk viewer script materials/timing.json --codex`，可加 `--dry-run` 预览。每次实际试映耗用模型额度，多角色会分别调用。见 [观众模拟](references/10-观众模拟.md)。
- 质量评审分三层：L1 用 `vk qa`；L2 逐期清单写成 `materials/rubric.json`，用 `vk rubric init` / `vk rubric check` 处理；L3 质量分用 `vk judge` 的独立评委面板，不是 `vk viewer`。见 [评审面板](references/11-评审面板.md)。
- 动效从 `templates/series/default/assets/evg-motion.js` 的 `pageIn`/`sceneIn`/`focus`/`pulse`/`count` 起步；页 `.plate` 与幕根 `#s-<幕>-root` 用 `data-transition` 声明转场，常页模板在 `templates/scenes/`（`explain`、`compare`、`flow`）；`vk new` 会自动复制到项目的 `materials/scenes/`。HyperFrames 出片时会把各幕内联进同一文档，**所有 `id` 必须全片唯一**：给每幕的 `id` 加幕前缀（如 `s-busywork-root`、`s-busywork-p1`），并同步 CSS / JS / `data-target`；`vk preview`、`vk timeline`、`vk render` 会拦截重复 id。
- 同一元素跨幕停留或移动时放根层共享层，从 `compositions/overlay.example.html` 起步，不要每幕复制一份；挂载与配置见 [动效速查](references/04-动效速查.md) 的共享元素节。
- 成片前（或改完动效后）运行 `vk timeline .` 生成 `materials/timeline.json`（有 `data-annot` 时另出 `materials/timeline-sheet.png`）；`vk qa` 的 A20 镜头节奏、A21 标注几何读它。A21 只检查带 `data-annot` 的箭头/框/指针，语义仍看联系表人工核对。

## 七步出片

| 步骤 | 做什么、交什么 | 需要时读 |
| --- | --- | --- |
| 1 收集素材 | 明确观众和主问题，整理原始链接、图片、数据。在 `materials/facts.md` 对齐出处，把主线写进 `BRIEF.md`，交 `vk pages overview`。 | [选题与主线](references/01-选题与主线.md) |
| 2 写文案 | 先让观众听懂为什么值得看。逐句写 `materials/timing.json`，把画面想法放 `shot`，备注放 `note`。用 `vk check script materials/timing.json` 查稿，交 `vk pages script`。 | [稿子](references/02-稿子.md) |
| 3 定风格 | 先看作者指定的参考或系列规范。需要比较时，用同一组开场句做候选关键帧，比较构图、节奏和密度。用 `vk pages styles` 并排看，选定方向写入 BRIEF。 | [风格与分镜](references/03-分镜页.md) |
| 4 分镜 | 每镜对齐一句口播、画面动作和要传达的信息。用实际 composition 截帧，交 `vk pages storyboard`。试映意见附在这一页，按需查逻辑断点。 | [分镜页](references/03-分镜页.md) |
| 5 动效 | 先用 `vk sample .` 看一小段（默认 0–3 秒），再看开头 5 秒和完整 `vk preview`。检查首帧、遮挡和切换。动效定后按需用 `vk voices` 试听/选定音色；缺本人声音时用 `vk voice-clone <录音> --set-project`，再 `vk voice` 配整片、按真实时长重排并重建预览，听检通过再往下。 | [动效](references/04-动效速查.md) · [音频](references/05-配音配乐.md) · [可选出镜](references/09-真人出镜.md) |
| 6 封面 | 按选定风格出竖 3:4 和横 4:3，连同发布标题、短文案放在 `cover/`、`上传版.md`。交 `vk pages cover .`，核对两种裁切和事实。 | [封面与文案](references/08-封面标题文案.md) |
| 7 渲染 | 用 `vk status .` 核对版本。带人声的整片预览确认后，`vk render .` 输出母版，`vk deliver renders/master.mp4 -o deliver` 混音并做最终检查，`vk pages workbench .` 更新交付页。交成片、两张封面和发布文案。发布另行授权。 | [验收](references/06-checklist.md) · [评审面板](references/11-评审面板.md) · [排错](references/07-毛病对照表.md) |

**L2 逐期 rubric**：稿子定稿后，把这一期的知识点清单写成 `materials/rubric.json`：`vk rubric init .` 建骨架，按 `templates/rubric.example.json` 填 `requirements`、`items`（每条写清问什么、正确答案、判定和证据），再 `vk rubric check .` 过 strict。`vk deliver` 默认要求它存在且 strict 通过；确实还没写时才在明确知道风险的情况下加 `--skip-rubric`。详见 [评审面板](references/11-评审面板.md)。

**L3 评审面板**：成片后用 `vk judge renders/master.mp4 --models <模型1>,<模型2>` 调独立评委；可加 `--codex` 或 `--runs`，先用 `--dry-run` 看输入。它是质量评分，不是观众模拟；默认只看静态画面，`--with-audio` 才传音轨且只有支持音频的模型给声音分。结果写 `materials/judge.json`，不改变 gate 结论。详见 [评审面板](references/11-评审面板.md)。

**第 5 步里的声音选择**：先用 `vk voices .` 看当前声线和预置候选；`vk voices . --engine <引擎> --voice <ID> --audition` 试听（收费引擎加 `--yes`），确认后 `--set` 写入项目。想用自己的声音：录 10–60 秒干净人声，`vk voice-clone <录音> --yes --set-project` 会检查录音、注册复刻、查询状态并取回 demo；`--status <ID>` 可查进度，`--set-default` 才改本机默认。收费调用和复刻前先报价、等作者确认。选好后再跑 `vk voice` 配全片。

skill 根目录的 `voice-profile.json` 是固定默认配音配置，包含引擎、音色、模型、语速、连续合成、相似度增强和 `instructions` 口播提示词。`vk new` 会把它写进新项目 `series.json`；`vk voice` 直接沿用；项目没有写 `voice` 或写成 `{}` 时也继承它。项目 `voice` 非空时整体覆盖 profile；没有 profile 才回退本机 `.env`（`EVG_DEFAULT_ENGINE` / `EVG_VOLC_VOICE`），再没有才用免费的 edge。除非作者明确要求，不要为了让配音免费而改用 edge 或其他音色。

**只改几秒时先认时间线。** E2E 的 HyperFrames 项目有母版且时长不变，可用 `vk render-seg . --from 起秒 --to 止秒 --out renders/patch.mp4` 另出候选。独立 Canvas 由 `__cut.frame(t)` 驱动时，先查该项目的样片、分段命令。合封旧分段不会带入新改动。详见 [局部渲染与音轨选择](references/04-动效速查.md#局部渲染与音轨选择)。

<!-- PRINCIPLES:BEGIN -->
终极指标只有两个：播放量和涨粉。驱动观众看下去的是好奇心，我们要提供的是有价值的信息。

短视频平台偏快速消费：10 分钟以内，观众要毫无压力地跟上讲解，看完带走知识和结论。

**观众画像**：每期在 BRIEF.md 写一句、在 series.json 的 `viewer_persona` 配一句（试映的子 agent 也读它）。默认是：对这个领域好奇、受过良好教育、听得懂日常叙事，但不熟悉这个细分方向的术语。例如 AI 题材可以写成「了解 AI、关注 AI 落地的人，听得懂技术叙事，但不熟悉这个细分方向的术语」。

1. **开头锋利**：5 秒内把要讲的问题摆明，第一个画面、第一句话就把全片最重要的那条问题讲清楚摆出来。
2. **大白话**：再复杂的东西都有简单朴素的理解。术语能不用就不用；非用不可的，第一次出现就用一句大白话说清它是干什么的。核心是不需要专业背景也能听懂的朴素道理，技术实现只是外衣。
3. **一图胜千言**：抽象概念要多用视觉化表达：用图形、形状、位置排布和示意流程把意思演出来，大幅减少要读的文字，而不是堆名词、数字和文字说明。
4. **故事性**：讲成一个故事，观众不用回看就能跟上——像看电影一样线性看下去，不像读论文那样要拉进度条回去找前面的定义。
<!-- PRINCIPLES:END -->

## 硬规则

1. 事实先核对：数字、机制说法都对上 `facts.md` 的一条（论文节号或源码 `文件:行号`）；facts 里没有的不上屏、不进文案；推断标「推测」。
2. 对话里提到的点不等于观众要看的点：每个点进稿子前先问「观众要跟上主线需要它吗」。只讲对的版本，不写「不是 A，而是 B」去反驳观众本来就没有的误解。
3. 目标语速全片一致：稿子不写单句临时加速，由 `vk voice` 统一校准；某句嫌慢就删字。
4. 成片里不放网址、不写站外导流。
5. 定稿后重渲过的片子，发布前整片比对一遍；只抽几帧不算。E2E 分段重渲的接缝检查只覆盖局部。
6. 收费引擎（minimax、deepseek、volcengine、seed-audio 配音、数字人对口型）开跑前先报价、等确认；对口型这类分段跑的，先跑一段看效果。
7. key 只走环境变量或本地 `.env`，不写进任何文件、日志或产物。
8. **一处改、处处改**：文案在任何一步被改（作者改 `script.md`，或做动效、配音时改了口播），改完立刻 `vk sync`，让 `script.md`、`timing.json`、字幕、速览都变成同一版；再 `vk status`，把落后的下游补上：分镜、速览不花钱直接补；配音只重配改过字的句子（`vk voice` 按 `materials/voice_ledger.json` 逐句记账，没改的走缓存），收费引擎照第 6 条先报价；成片等作者点头再渲染。E2E 项目的 `vk render` 和 `vk deliver` 开跑前会自动检查，文案或配音没跟上、或者输入的成片比上游旧，就拒绝出片。
