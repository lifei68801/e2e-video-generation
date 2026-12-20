<div align="center">

# e2e-video-generation

### 说一句选题，AI 做出一条讲得清的知识视频

跟 Claude Code 或 Codex 说「做一条讲 ××× 的视频」，它按 **7 道工序**做到成片。每一步都交可检查的文件和页面；L1 程序检查、L2 逐期 rubric、L3 独立评委面板，把能自动查的、要逐条核对的、需要主观判断的分开。

[![stars](https://img.shields.io/github/stars/lifei68801/e2e-video-generation?style=social)](https://github.com/lifei68801/e2e-video-generation) [![Claude Code](https://img.shields.io/badge/Claude_Code-skill-d97757)](#两分钟装好) [![Codex](https://img.shields.io/badge/Codex-skill-111)](#两分钟装好)

<img src="docs/media/readme/demo.gif" width="100%" alt="当前 skill 生成的示例：井盖为什么大多是圆的？">

<sub>当前 skill 新示例：<a href="docs/media/readme/demo.mp4">井盖为什么大多是圆的？</a>（12.6 秒 · 3 幕 · 4 句 · 默认免费 edge-tts 配音）</sub>

<br>

| 🎬 **想自己做视频** | 🔧 **在做 AI 视频工具 / 看这条赛道** |
| :--- | :--- |
| [示例](#示例) · [七步出片](#七步出片) · [质量三层](#质量三层) · [**两分钟装好**](#两分钟装好) | [设计原则](#设计原则) · [工作台](#web-工作台) |

</div>

---

## 示例

这段示例由本仓库的当前 skill 从零生成，没有复用旧项目的素材。选题是「井盖为什么大多是圆的？」：先用一句话提出问题，再用「圆盖的宽度处处相等 / 方盖斜着翻会掉下去」做对照，最后收束到「圆会在任何角度守住洞口」。

- 有声版：[demo.mp4](docs/media/readme/demo.mp4)
- 时间线：3 幕 4 句，12.6 秒，1080×1440 @ 30fps。
- 示例的 L1 检查：22 项通过、5 项提醒、0 项不通过。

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

## 做什么、怎么走

- **选题 → 文案 → 风格 → 分镜 → 动效 → 封面 → 渲染**，七道工序各有输入、输出和确认点。
- 画面是 HTML 动效，不是套模板，也不是视频生成模型；每一帧可重算，改一句可以只重渲附近片段。
- 默认配音按 skill 的 `voice-profile.json`；没有 profile 时用免费的 edge-tts。想换音色或用自己的声音，可以走 `vk voices` / `vk voice-clone`。
- 人只拍板选题、主线、画风、动效和最终成片；事实核对、格式、声音、字幕、时长、空屏、冻结等交给脚本和模型先查。

### 七步出片

| | 工序 | 工作台展示的内容 | 你来确认 |
| :---: | --- | --- | --- |
| ① | 收集素材 | 原始资料、图片、事实和出处 | 讲什么，讲给谁听 |
| ② | 写文案 | 逐句口播和画面说明 | 主线是否清晰，数字有没有出处 |
| ③ | 定风格 | 同一段开场的不同构图和动效示例 | 选定画风 |
| ④ | 分镜 | 对照口播看真实关键帧，可选观众试映 | 在具体镜头上标出没讲清的地方 |
| ⑤ | 动效 | 3 秒样片、开头 5 秒、整片预览、配音与停顿 | 画面节奏、发音和声画同步 |
| ⑥ | 封面 | 横竖两版封面、标题、正文和话题 | 两种裁切下是否清晰，文案是否准确 |
| ⑦ | 渲染 | 母版、混音后的成片和验收结果 | 核对成片，决定是否发布 |

只用一段开场比较画风时，用 `vk pages styles`；只想看几秒动效，用 `vk sample`；要局部返工，用 `vk render-seg`。本地工作台可以把这些页面放在同一个页面里切换。

## 质量三层

| 层 | 谁查 | 查什么 |
| --- | --- | --- |
| **L1 程序检查** | 纯代码（`vk check`、`vk qa`） | 开口时间、首帧黑屏、空屏、冻结、文字密度、安全区、读音、断句、语速、响度、转场、镜头节奏、标注几何、页面占位/导流/数字等 |
| **L2 逐期 rubric** | 模型判、人抽查；`vk rubric` 校验文件 | 把这一期的知识点清单写进 `materials/rubric.json`，逐条看讲到没有、演出来没有、有没有出处 |
| **L3 独立评委面板** | `vk judge` 调多个模型分开评 | 开头抓力、大白话、画面、故事性、声音；默认不看声音，加 `--with-audio` 且模型支持才评分 |

L1 程序检查目前定义了 40 项，28 项已能跑、6 项部分能跑：其中 28 条已经能跑、6 条部分能跑，6 条写好了阈值，脚本陆续补。

L2 在稿子定稿后开始：`vk rubric init .` 生成骨架，按 [templates/rubric.example.json](skills/e2e-video-generation/templates/rubric.example.json) 填 `requirements` 和 `items`，再 `vk rubric check .` 过 strict。`vk deliver` 默认要求 rubric 存在且 strict 通过；确实还没写时，才在明确知道风险的情况下加 `--skip-rubric`。

L3 在成片后运行，结果写进 `materials/judge.json`，不改变 gate 结论。`vk viewer` 是观众模拟，负责找「第几句想划走、哪个词没听懂」，不是评委。详见 [评审面板](skills/e2e-video-generation/references/11-评审面板.md) 与 [观众模拟](skills/e2e-video-generation/references/10-观众模拟.md)。

改完动效或出片前先运行 `vk timeline .` 生成 `materials/timeline.json`；`vk qa` 的 A20/A21 会读这份时间线。完整检查清单见 [06-checklist.md](skills/e2e-video-generation/references/06-checklist.md)，查错和返工指令见 [07-毛病对照表.md](skills/e2e-video-generation/references/07-毛病对照表.md)。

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

需要 Node 22+、Python 3.10+、ffmpeg，缺了 `vk doctor` 会告诉你。每个画面项目第一次用前先在项目目录运行 `npm install`（安装本地 GSAP 和字体子集化依赖）；模板不再从 CDN 取 GSAP。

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

先用 `vk voices .` 看当前声线和预置候选；`vk voices . --audition` 试听，确认后 `--set` 写入项目。录音要求与完整流程见 [`05-配音配乐`](skills/e2e-video-generation/references/05-配音配乐.md)；露脸放在开场设问、章节标题、转折和收尾这几句，约占全片两成，接入方法见 [`09-真人出镜`](skills/e2e-video-generation/references/09-真人出镜.md)。

</details>

## Web 工作台

在完整仓库根目录运行以下命令。作品放在独立目录，已有项目也可以直接指定其父目录。

```bash
mkdir -p "$HOME/VideoProjects"
python3 skills/e2e-video-generation/scripts/vk studio --root "$HOME/VideoProjects"
```

打开 [本机工作台](http://127.0.0.1:8760/)，选择视频或新建草稿。意见按作品存入本机收件箱。点「复制交接指令」发给当前助手，或由在等消息的助手读取。状态会区分已入箱、已读和已回复。网页点击不触发后台推理、付费生成或发布。

- 用 Codex 创作时可以选择 **GPT-6.3 Astra**，CLI 模型标识为 `gpt-6.3-astra`；需要账号有该模型访问权限。切换到网页收件助手不会切换已运行的模型。Claude Code 与原有兼容接口仍可用。
- 在已安装并登录的 Codex CLI 上，可对口播和截图做试映。先用 `--dry-run` 看输入，去掉后才会消耗账户额度。详见[试映说明](skills/e2e-video-generation/references/10-观众模拟.md)。
- 只看一期时用 `vk pages workbench <项目>`，可离线打开生成的 `workbench.html`。需要收件箱时用 `vk serve <项目>`，打开 [单片工作台](http://127.0.0.1:8765/workbench.html)。

```bash
VK="$PWD/skills/e2e-video-generation/scripts/vk"
"$VK" viewer script "$HOME/VideoProjects/片名/materials/timing.json" --codex --dry-run
```

下文的 `vk` 均指本仓库的 `skills/e2e-video-generation/scripts/vk`。如电脑上已有同名工具，请用完整路径。

## 设计原则

- **先定主线，再画画面**：难的是「讲什么」，不是「画出来」。选题、主线和画风由人拍板，可计算的错误交给脚本。
- **规则用于验收，不塞进生成提示**：生成时只给主线、每幕要让观众看懂什么和规格；长规则留给检查环节。
- **HTML 动效可重算、可局部改**：改一句只重渲附近片段；每一帧都能校验，画面、时间轴和字幕可以逐帧对齐。
- **多种评审各司其职**：程序检查清零，L2 核对这一期讲了什么、讲对没有，L3 独立评委找主观问题；AI 观众模拟只当镜子，不当评委。

## 常见问题

<details>
<summary><b>不会写代码能用吗？</b></summary>

能。代码是 agent 写的，你只在 7 道工序的交付处看和拍板。需要会装 Claude Code 或 Codex，[上手指南](docs/上手指南.md)里有逐步说明。
</details>

<details>
<summary><b>只能做 AI 题材吗？</b></summary>

不是。上面的示例就是一道几何题；流程和检查对任何知识讲解都适用。不太适合的是纯实拍、Vlog、街采，以及要逐帧手工精修特效的商业片。
</details>

<details>
<summary><b>和一句话出片的 AI 视频工具有什么区别？</b></summary>

一句话出片一次生成整条，不对只能整条重来。这里每道工序单独交付、单独把关，问题在最便宜的一步就被拦下；画面是按这期内容现写的 HTML 动效，不是套固定模板。配色、字体、字幕、片头片尾都是配置项。
</details>

<details>
<summary><b>要花多少钱？</b></summary>

仓库本身免费；你需要一个能用 Claude Code 或 Codex 的订阅。没有 `voice-profile.json` 时默认配音是免费的 edge-tts。收费引擎（DeepSeek TTS、火山 3.0、Seed Audio、声音克隆、对口型）都是可选的，按各自用量计费。
</details>

<details>
<summary><b>片子能直接发吗？</b></summary>

能。成片、封面、标题、文案都会给你；发布这一步留给你自己。更多做知识类短视频的通用经验（平台怎么分流量、怎么选题、看什么数据）：[docs/自媒体运营经验.md](docs/自媒体运营经验.md)。
</details>

---

<div align="center">

觉得有用就点右上角 ⭐ **Star**，能让更多做知识内容的人看到它。

[官网](https://lifei68801.github.io/e2e-video-generation/) · [English](https://lifei68801.github.io/e2e-video-generation/en/)

</div>
