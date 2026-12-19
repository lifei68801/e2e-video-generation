# NOTICE

本仓库调用或参考了下面这些第三方项目，各自的许可证以其官方页面为准；本仓库不再分发它们的源码或二进制（除特别说明外）。

## 运行时依赖（不随仓库分发，由 npm / pip / 系统包管理器安装）

| 项目 | 用途 | 许可（以官方为准） |
| --- | --- | --- |
| HyperFrames（npm: `hyperframes`） | 把 HTML composition 渲染成视频 | Apache-2.0 |
| GSAP（npm: `gsap`） | 动画时间线；模板在项目目录通过 npm 安装，不从 CDN 取 | GreenSock Standard「no charge」许可，见 https://gsap.com/standard-license ，使用前请自行确认你的场景是否在许可范围内 |
| FFmpeg | 解码、编码、响度测量、拼接 | LGPL / GPL，取决于你安装的构建 |
| edge-tts（pip） | 默认配音引擎（调用微软 Edge 在线朗读服务） | LGPL-3.0；服务本身的使用条款由微软规定，请自行确认你的用途是否被允许 |
| numpy | 图像 / 音频分析 | BSD-3-Clause |
| subset-font（npm，可选） | 中文字体子集化 | BSD-3-Clause |
| ocrmac（pip，可选，仅 macOS） | 「同屏汉字过多」检查的 OCR | MIT |
| MiniMax 语音合成、DeepSeek TTS、火山引擎豆包语音、火山方舟 Seed Audio、sync.so 对口型（可选、自备账号） | 声音克隆、预设语音合成 / 音频生成、数字人口型 | 商业服务，按各自条款和价格 |

## 不随仓库分发的内容

- **字体**：不内置字体文件。默认走系统中文字体；要让渲染在不同机器上一致，请自备你有授权的字体（例如 SIL OFL 许可的 Noto Sans SC），在 `series.json` 填 `font_file`，用 `tools/subset-fonts.mjs` 子集化。
- **配乐、人声、数字人底片**：不内置。请使用你有授权的素材；克隆声音只克隆自己的或有书面授权的声音。

## 思路来源

- `references/06-checklist.md` 的三层（程序检查 / 逐条判定 / 质量分）划分参考了公开论文 VibeVideoBench（arXiv 2610.35864，https://arxiv.org/abs/2610.35864）对评审评分标准的结构，内容按本仓库的四条原则重写；没有收录其数据集（CC BY-NC-SA 4.0）里的任何评分条文、分档描述或测验题。
- `references/04-动效速查.md` 的镜头、转场、入场、强调参数菜单吸收了若干公开动效 / 讲解视频项目的做法思路（如分层转场、对位预算、镜头漂移幅度的量级），全部用自己的话重写，数字作为起点而非规范，没有拷贝它们的文本或代码。
