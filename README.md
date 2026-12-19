<div align="center">

# e2e-video-generation

### 说一句选题，AI 做出一条讲得清的知识视频

跟 Claude Code 或 Codex 说「做一条讲 ××× 的视频」，它按 **7 道工序**做到出片。<br>
在工作台里改口播、选风格、标注画面和试听配音。**支持 [GPT-6.3 Astra](#web-工作台与-gpt-63-astra)**。

[![stars](https://img.shields.io/github/stars/lifei68801/e2e-video-generation?style=social)](https://github.com/lifei68801/e2e-video-generation) [![Claude Code](https://img.shields.io/badge/Claude_Code-skill-d97757)](#两分钟装好) [![Codex](https://img.shields.io/badge/Codex-skill-111)](#两分钟装好)

<img src="docs/media/readme/reel.gif" width="100%" alt="用它做出、已经发布的样片">

<sub>都是用它做出来、已经发布的片子，画面全是 agent 写的 HTML 动效。<a href="#样片">看有声完整版 ↓</a></sub>

<br>

| 🎬 **想自己做视频** | 🔧 **在做 AI 视频工具 / 看这条赛道** |
| :--- | :--- |
| [样片](#样片) · [一条要花多少](#做一条要什么) · [七步出片](#七步出片) · [打开工作台](#web-工作台与-gpt-63-astra) · [**两分钟装好**](#两分钟装好) | [做下来，我们对 agent 做视频的 5 个判断](#给做工具的人5-个判断) |

</div>

---

## 样片

已发布的 AI 讲解样片（点开在抖音听有声完整版）：

1. [生成式模型是如何生图的？](https://www.douyin.com/video/7699898193374416169)
2. [15 分钟看懂多模态大模型怎么看图](https://www.douyin.com/video/7702450086890048768)
3. [文生图 / 图生图架构有何区别？](https://www.douyin.com/video/7702076331831446827)
4. VAR 如何拿下 NeurIPS 最佳论文（带真人对口型小窗，暂无公开链接）
5. [RL 怎么用到生图模型上？](https://www.douyin.com/video/7702075256118316298)
6. [蒸馏怎么让生图只走 4 步？](https://www.douyin.com/video/7703591194940509481)

**不只讲 AI。** 下面三条各 20 秒，都从一句选题开始由 agent 做完；角落的圆形头像是「头像主持人」，不想露脸时用它代替真人。

| 历史 | 财经 | 心理 |
| :---: | :---: | :---: |
| <a href="docs/media/demos/history.mp4"><img src="docs/media/demos/history.gif" width="240"></a> | <a href="docs/media/demos/finance.mp4"><img src="docs/media/demos/finance.gif" width="240"></a> | <a href="docs/media/demos/psych.mp4"><img src="docs/media/demos/psych.gif" width="240"></a> |
| [赤壁之战：八十万大军怎么输给几万人](docs/media/demos/history.mp4) | [英伟达：营收翻倍，股价为何还跌](docs/media/demos/finance.mp4) | [乌合之众：聪明人一进人群为什么变笨](docs/media/demos/psych.mp4) |

<sub>点标题看有声版。片中论文插图、模型演示片段版权归原作者。</sub>

## 做一条要什么

| ⏱ 约 1 小时 | ✅ 7 次点头 | 💰 订阅之外默认 0 元 | 💻 Mac / Linux |
| :--- | :--- | :--- | :--- |
| 大部分时间 agent 自己跑，你只在交付处看 | 在同一个工作台逐步确认，也可以只改其中一步 | 配音默认用免费机器声；声音克隆、对口型可选，按用量付费 | Windows 用 WSL；要一个能用 Claude Code 或 Codex 的订阅 |

## 七步出片

用同一段开场白比较画风，选定后再做整片。已有稿子或成片时，可以直接从需要修改的步骤开始。

| | 工序 | 工作台展示的内容 | 你来确认 |
| :---: | --- | --- | --- |
| ① | 收集素材 | 原始资料、图片、事实和出处 | 讲什么，讲给谁听 |
| ② | 写文案 | 逐句口播和画面说明 | 主线是否清晰，数字有没有出处 |
| ③ | 定风格 | 同一段开场的不同构图和动效示例 | 选定画风 |
| ④ | 分镜 | 对照口播看真实关键帧，可选观众试映 | 在具体镜头上标出没讲清的地方 |
| ⑤ | 动效 | 3 秒样片、开头 5 秒、整片预览、配音与停顿 | 画面节奏、发音和声画同步 |
| ⑥ | 封面 | 横竖两版封面、标题、正文和话题 | 两种裁切下是否清晰，文案是否准确 |
| ⑦ | 渲染 | 母版、混音后的成片和验收结果 | 核对成片，决定是否发布 |

<table>
<tr>
<td width="50%"><img src="docs/media/readme/overview.jpg" alt="选题概览页"></td>
<td width="50%"><img src="docs/media/readme/storyboard.jpg" alt="分镜页"></td>
</tr>
<tr>
<td><b>选题概览页（①②）</b><br>一屏看完主线、观众、事实和出处、每幕多长</td>
<td><b>分镜页（④）</b><br>每句口播配一张真实画面，哪里不对直接说「第几句」</td>
</tr>
</table>

## 两分钟装好

<details>
<summary>先认几个词（没接触过的点开）</summary>

- **Claude Code / Codex**：能在你电脑上写代码、跑命令的 AI 助手，在终端里对话，按月订阅（价位以官网为准）。
- **agent**：这种会自己动手干活的 AI。
- **skill**：教 agent 做某件事的一套说明书和工具，本仓库就是一个。
- **HTML 动效**：用网页技术写出来的动画，逐帧渲染成视频。
- **vk doctor**：本项目自带的体检命令，告诉你电脑还缺什么。
- **WSL**：Windows 自带的小 Linux 环境，[微软安装说明](https://learn.microsoft.com/zh-cn/windows/wsl/install)。

</details>

**推荐：让 AI 帮你装。** 把下面这句话复制给 Claude Code 或 Codex：

```text
克隆完整仓库 https://github.com/lifei68801/e2e-video-generation ，保留 studio 目录，安装 e2e-video-generation 这个 skill。运行仓库里的 vk doctor 告诉我还缺什么，并帮我补齐。
```

装好后跟它说：**「做一条讲 ××× 的知识视频」**。完全没用过命令行？照着 [上手指南](docs/上手指南.md) 一步步来，Mac 和 Windows 各一套。

<details>
<summary>会用命令行的话，自己装</summary>

```bash
git clone https://github.com/lifei68801/e2e-video-generation.git
cd e2e-video-generation
mkdir -p .agents/skills .claude/skills
ln -s ../../skills/e2e-video-generation .agents/skills/e2e-video-generation  # Codex
ln -s ../../skills/e2e-video-generation .claude/skills/e2e-video-generation  # Claude Code
./skills/e2e-video-generation/scripts/vk doctor   # 看还缺什么
```

需要 Node 22+、Python 3.10+、ffmpeg，缺了 `vk doctor` 会告诉你。

每个画面项目第一次用前先在项目目录运行 `npm install`（安装本地 GSAP 和字体子集化依赖）；模板不再从 CDN 取 GSAP。

要用 `vk timeline` 的时间线推理与标注检查，运行 `pip install -e ".[browser]"`（Playwright + Pillow），并装好本机 Chrome 或 Edge；也可用 `EVG_BROWSER` 指定浏览器路径。不装时其余检查照常，`vk timeline` 会提示缺依赖。

</details>

<details>
<summary>不想装整套？先用单点工具（复制给任何一个 AI 都能用）</summary>

- **开头 5 秒自检**：把稿子前三句贴给 AI，按 [checklist](skills/e2e-video-generation/references/06-checklist.md) 的「开头」一节逐条检查。
- **查稿子的口播腔和术语**：按 checklist 的「稿子」一节。
- **看片挑毛病**：[毛病对照表](skills/e2e-video-generation/references/07-毛病对照表.md)：「看到什么 → 多半因为 → 怎么改」，附可直接复制给 agent 的返工指令。

</details>

<details>
<summary>进阶：换预设音色、用自己的声音、加真人出镜</summary>

| 想要 | 推荐 | 说明 |
| --- | --- | --- |
| 换个更自然的预设音色 | **DeepSeek TTS / 火山豆包语音 3.0** | 收费、按字符计费；`vk voice --engine deepseek` 或 `--engine volcengine`，火山可选更多 3.0 音色与表达指令 |
| 手里只有方舟 API Key（`ark-`） | **Seed Audio 1.5** | 走方舟内容生成接口，用 `speaker://` 引云舟等音色；按生成分钟计费，不是逐句 TTS；`vk voice --engine seed-audio` |
| 用自己的声音 | **火山 3.0 声音复刻 / MiniMax** | 火山 3.0 直接 `vk voice-clone <录音> --set-project` 检查录音、注册并取 demo；MiniMax 经官方接口或 fal 克隆。两条路都收费，密钥放环境变量 |
| 画面一角有个会说话的「自己」 | **sync-3**（sync.so）对口型 | 只录一次几十秒的出镜底片，之后每期按新稿子只改嘴型 |

露脸放在开场设问、章节标题、转折和收尾这几句，约占全片两成，其余时间画面让给动效。接入方法见 [`05-配音配乐`](skills/e2e-video-generation/references/05-配音配乐.md)、[`09-真人出镜`](skills/e2e-video-generation/references/09-真人出镜.md)。

</details>

## Web 工作台与 GPT-6.3 Astra

在完整仓库根目录运行以下命令。作品放在独立目录，已有项目也可以直接指定其父目录。

```bash
mkdir -p "$HOME/VideoProjects"
python3 skills/e2e-video-generation/scripts/vk studio --root "$HOME/VideoProjects"
```

打开 [本机工作台](http://127.0.0.1:8760/)，选择视频或新建草稿。意见按作品存入本机收件箱。点「复制交接指令」发给当前助手，或由在等消息的助手读取。状态会区分已入箱、已读和已回复。网页点击不触发后台推理、付费生成或发布。

- 用 Codex 创作时选择 **GPT-6.3 Astra**，CLI 模型标识为 `gpt-6.3-astra`。需要账号有该模型访问权限。切换网页收件助手不会切换已运行的模型。Claude Code 与原有兼容接口仍可用。
- 在已安装并登录的 Codex CLI 上，可对口播和截图做试映。先用 `--dry-run` 看输入，去掉后才会消耗账户额度。详见[试映说明](skills/e2e-video-generation/references/10-观众模拟.md)。
- 只看一期时用 `vk pages workbench <项目>`，可离线打开生成的 `workbench.html`。需要收件箱时用 `vk serve <项目>`，打开 [单片工作台](http://127.0.0.1:8765/workbench.html)。

```bash
VK="$PWD/skills/e2e-video-generation/scripts/vk"
"$VK" viewer script "$HOME/VideoProjects/片名/materials/timing.json" --codex --dry-run
```

下文的 `vk` 均指本仓库的 `skills/e2e-video-generation/scripts/vk`。如电脑上已有同名工具，请用完整路径。

## 交给你之前，它先自己挑毛病

<p align="center"><img src="docs/media/anim/gate.gif" width="640" alt="自动检查：第 0 秒没开口、空屏一帧，都会被拦下"></p>

| 层 | 谁查 | 查什么 |
| --- | --- | --- |
| 程序检查 | 纯代码（`vk check`、`vk qa`） | 定义了 40 项，28 项已能跑、6 项部分能跑：第 0 秒开口、首帧黑屏、空屏、画面卡住、字太多、安全区、多音字读音、断句、语速、规格与解码、确定性、响度、旁白覆盖、交接闪候选、重渲染逐帧比对、页面文字占位/说明词/导流、转场类型与占比、页面数字核对、镜头节奏与末元素停留、标注几何；其余写好了阈值，脚本陆续补 |
| 逐条核对 | 模型判、人抽查；`vk rubric` 校验文件 | 按这期稿子列知识点清单，逐条看讲到没有、讲对没有、演出来没有；另一个模型只看成片做 8–15 道选择题 |
| 审看 | 人 / 模型；`vk judge` 独立面板 | 开头抓力、大白话、画面、故事性、声音，用来找问题，不定生死 |

完整清单：[06-checklist.md](skills/e2e-video-generation/references/06-checklist.md)。L2 清单落在 `materials/rubric.json`（`vk rubric init` / `vk rubric check`），`vk deliver` 默认要求 strict 通过；L3 用 `vk judge` 调独立评委，默认不评声音（`--with-audio` 需模型支持）。见 [评审面板](skills/e2e-video-generation/references/11-评审面板.md)。三层结构参考了论文 [VibeVideoBench](https://arxiv.org/abs/2610.35864)，条文按我们的生产经验重写。

改完动效或出片前先运行 `vk timeline <项目>`，生成 `materials/timeline.json`（有 `data-annot` 时另出 `materials/timeline-sheet.png` 对照联系表）；`vk qa` 的 A20 镜头节奏和 A21 标注几何读这份时间线 IR。只想先看几秒动效，用 `vk sample <项目> --from 12 --to 15` 出 `renders/sample.mp4`；它不跑全片闸门。E2E 的 HyperFrames 项目已有母版、改动范围明确且时长不变时，可以只重渲附近的关键帧区间。用 `--out` 保留原片，默认复用原音轨。独立 Canvas 请先核对本片导出器。见[局部渲染与音轨选择](skills/e2e-video-generation/references/04-动效速查.md#局部渲染与音轨选择)。

---

## 给做工具的人：5 个判断

> 写给做 AI 视频工具、做模型、或在看这条赛道的人。这条流水线为什么拆成 7 道、哪几步非要人拍板，本身就是一份「模型现在哪里还不行」的清单。都是一个人做内容时的实测和观察，归类是作者自己做的，没有做统计检验，当线索用，不当结论；每条附仓库里的出处，可以自己核。

**1. 难的是「讲什么」，不是「画出来」。**
回看人给的修改意见，大头落在定主线和讲什么，其次是视觉；格式、事实、做坏、配音读错这几类只占一成多，本该由工具在给人看之前清掉。
→ 所以人只在选题、主线、画风上拍板，查错尽量写成脚本。**缺口：** 帮人想清楚「这期讲什么、给谁看」的工具，比更好看的画面更稀缺。
<sub>出处：[docs/自媒体运营经验.md](docs/自媒体运营经验.md) 第 31 条</sub>

**2. 规则塞进生成提示，片子反而变差。**
把一长串规则放进写稿、做画面的提示里，agent 会把新要求理解成「在旧版上换皮」，连续几轮做出同一个样子。
→ 所以生成时只给主线、每幕要让观众看懂什么、规格；规则只在验收时用。**缺口：** 能守住一长串约束、又不把产出收敛成一个样子的生成。
<sub>出处：[06-checklist.md](skills/e2e-video-generation/references/06-checklist.md) 开头「它只用于验收」</sub>

**3. 模型打分预测不了流量。**
让模型扮观众，给出的质量分、完播和点赞概率，实测和线上数据基本无关，分数都挤在中间。它真正有用的是指出「第几句想划走、哪个词没听懂」。
→ 所以 AI 观众试映只当镜子，不当评委；只信多个角色反复点名的句子。**缺口：** 和真实观众行为对得上的观众模拟。
<sub>出处：[10-观众模拟.md](skills/e2e-video-generation/references/10-观众模拟.md) 第 6 节</sub>

**4. 视觉模型还看不懂「动」。**
看静帧会把左右方位看反，数不对是第几句，看不到动效就脑补「它会怎么动」。动效好不好，目前只能人看预览。
→ 所以每张图前标好句号和字幕再给模型；动效验收留给人。**缺口：** 能看懂动效时序、判断「这一下动得对不对」的视频理解。
<sub>出处：[10-观众模拟.md](skills/e2e-video-generation/references/10-观众模拟.md) 第 5 节「已知会误判的地方」</sub>

**5. 能写成代码的，就别交给模型判。**
64 条验收里，40 条是纯代码就能判的硬项，其中 28 条已经能跑、6 条部分能跑，6 条写好了阈值、脚本待补。画面是 HTML 动效，每一帧都能重算，所以改一句只重渲那一段。
→ 所以先跑程序检查清零，再花模型和人的注意力。我们选 HTML 动效而不是视频生成，一个原因就是可重算、可局部改。**缺口：** 可复现、能局部修改的视频生成；以及把剩下 6 条检查做成通用工具。
<sub>出处：[06-checklist.md](skills/e2e-video-generation/references/06-checklist.md) 第一部分（A01–A40，每条标了已有 / 待实现）、[07-毛病对照表.md](skills/e2e-video-generation/references/07-毛病对照表.md)</sub>

| 交给模型 | 交给代码 | 留给人 |
| --- | --- | --- |
| 写稿、改稿<br>写 HTML 动效<br>配音、配乐、封面、文案<br>扮观众挑毛病 | 开口时间、首帧黑屏<br>空屏、卡住、字太多<br>读音、断句、语速<br>局部重渲、拼接比对 | 选题和主线<br>画风三选一<br>动效看着顺不顺<br>最后点「发布」 |

在做相关产品、模型或投资？每一步的输入输出都是公开的文件格式，欢迎[开 Issue](https://github.com/lifei68801/e2e-video-generation/issues) 交流。

---

## 常见问题

<details>
<summary><b>不会写代码能用吗？</b></summary>

能。代码是 agent 写的，你只在 7 道工序的交付处看和拍板。需要会装 Claude Code 或 Codex，[上手指南](docs/上手指南.md)里有逐步说明。
</details>

<details>
<summary><b>只能做 AI 题材吗？</b></summary>

不是。上面就有历史、财经、心理的样片；流程和检查对任何知识讲解都适用。不太适合的是纯实拍、Vlog、街采，以及要逐帧手工精修特效的商业片。
</details>

<details>
<summary><b>和一句话出片的 AI 视频工具有什么区别？</b></summary>

一句话出片一次生成整条，不对只能整条重来。这里每道工序单独交付、单独把关，问题在最便宜的一步就被拦下；画面是按这期内容现写的 HTML 动效，不是套固定模板。配色、字体、字幕、片头片尾都是配置项。
</details>

<details>
<summary><b>片子能直接发吗？</b></summary>

能。成片、封面、标题、文案都会给你；发布这一步留给你自己。更多做知识类短视频的通用经验（平台怎么分流量、怎么选题、看什么数据）：[docs/自媒体运营经验.md](docs/自媒体运营经验.md)。
</details>

---

<div align="center">

觉得有用就点右上角 ⭐ **Star**，能让更多做知识内容的人看到它。

[官网](https://lifei68801.github.io/e2e-video-generation/) · [English](https://lifei68801.github.io/e2e-video-generation/en/)

<sub>样片中的论文插图、模型演示片段版权归原作者，仅作展示。</sub>

</div>
