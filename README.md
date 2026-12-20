# MikaRoll · macOS

把文件或文件夹拖进窗口，确认每个文件的目标格式，选好输出位置，点击 **开始转换**。文档、图片、音频和视频可以放进同一个队列，文件在本机处理。

![MikaRoll 公开 Beta 4 浅色主窗口，左侧导入区，右侧是自制文档图形，底部为输出位置和开始转换](docs/mikaroll-macos.png)

界面图来自公开 Beta 4，使用自制样本素材。

[下载](#下载) · [发版说明](#发版说明) · [Releases](https://github.com/InnocentLu/MIKAROLL/releases) · [从源码运行](#从源码运行) · [深色窄窗口](docs/mikaroll-dark.png) · [外观设置](docs/mikaroll-appearance.png) · [格式与依赖对照](docs/conversion-matrix.md)

## 下载

| 平台 | 下载 |
| --- | --- |
| macOS（Apple Silicon） | [MikaRoll 2.2.0 Beta 4 · macOS DMG](https://github.com/InnocentLu/MIKAROLL/releases/download/v2.2.0-beta.4/MikaRoll-2.2.0-beta.4-macos-arm64.dmg) · [SHA-256 校验文件](https://github.com/InnocentLu/MIKAROLL/releases/download/v2.2.0-beta.4/MikaRoll-2.2.0-beta.4-macos-arm64.dmg.sha256) |
| Windows | [MikaRoll v2.0 · Windows 安装包（旧下载，保留）](https://github.com/InnocentLu/MIKAROLL/releases/download/v2.0/MikaRoll_v2.0_Setup.exe) · [v2.0 发布页](https://github.com/InnocentLu/MIKAROLL/releases/tag/v2.0) |

全部版本和校验文件见 [Releases](https://github.com/InnocentLu/MIKAROLL/releases)。macOS Beta 4 需要 macOS 15 或更新版本，仅支持 Apple Silicon（arm64），采用 ad hoc 签名，未公证。下载后先把 DMG 和 `.sha256` 放在同一目录，运行 `shasum -a 256 -c MikaRoll-2.2.0-beta.4-macos-arm64.dmg.sha256` 核对，再打开 DMG，把 MikaRoll 拖入「应用程序」。Windows v2.0 是保留的既有下载，不含本次 macOS 原生版更新。macOS Beta 以预发布提供。

## 发版说明

### 2.2.0 Beta 4 · macOS（2026-12-20，公开测试）

- 「外观 → 自定义角色图片…」可分别设置待机 PNG、转换中 GIF 和完成 PNG。图片只保存在本机 `Application Support/MikaRoll/Characters`，重启后保留；取消转换回到待机，未设置完成图时转换成功后也回到待机，每项均可恢复默认。
- 公开 Beta 4 使用新绘制的文档图形、角色、图标和转换动画。公开包不包含原角色素材、私人照片或本机设置。
- 沿用已验收的「洁净纸面」扫描样式与导出前文件命名确认。
- 平台：Apple Silicon（arm64），最低 macOS 15；ad hoc 签名，未公证。旧版 [Windows v2.0](https://github.com/InnocentLu/MIKAROLL/releases/tag/v2.0) 下载保留。

## 选择界面

`macos-release` 分支保留两个入口，共用 Python 转换引擎。上图为 **SwiftUI / AppKit 原生版** 的实际窗口。2.2.0-beta.4 的[独立构建与验收说明](native-macos/release/README.md)列出了测试包与源码入口的差异。历史安装包不包含本次全部改动。

| 入口 | 适合的操作 |
| --- | --- |
| [macOS 原生试用版](native-macos/README.md) | 从访达拖到窗口内容区，混合批量转换，逐文件设置导出参数，尝试修复 PDF、PNG、WAV 副本 |
| [Python / Tk 版](main.py) | 常用转换、PDF 合并与提取、重命名、批量统一格式、图像和视频高级参数 |

## 使用原生窗口

1. **导入**。点「导入文件或文件夹」或按 `⌘O`，也可以直接从访达拖入。文件夹会递归展开。拖动时芝士卷旁显示拖入件数，松手后按实际可导入的文件计数，重复项会跳过。
2. **确认格式**。MikaRoll 结合文件签名、容器结构和扩展名推荐格式。每行可以单独修改。例如，将一份 Markdown 转为 PDF，同时将一张 PNG 转为 JPG。适用的 PDF 选项在该行的「⋯」里。
3. **选择输出位置**。默认保存在各自的源文件同目录，也可以统一指定文件夹。遇到同名结果会自动编号。点击「开始转换」或按 `⌘↩` 执行，拖入文件不会自动开始。

整批完成后，访达会自动打开输出所在的文件夹，选中本次成功生成的文件或结果文件夹。输出分散在不同目录时，访达会分别显示。需要再次定位时，点行尾「⋯ → 在访达中显示结果」。

转换进行时右侧播放原 GIF。结束后人物回到待机，转换结果和失败原因仍保留在队列中。开启「减少动态效果」时人物保持静止。

点击「外观」或按 `⌘,`，可选择跟随系统、浅色或深色，以及薰衣草、海蓝、青碧、松绿、琥珀、玫瑰、石墨七种主题色。窗口会记住明暗模式与主题色。拖拽反馈和减少动态效果也在这里设置。

「外观 → 自定义角色图片…」里可以分别设置待机 PNG、转换中 GIF 和完成 PNG。图片只保存在本机，重启后保留；取消转换不会显示完成图，恢复默认后继续使用内置素材。

![自定义角色图片面板：待机 PNG、转换中 GIF、完成 PNG 三项均显示已自定义](docs/mikaroll-character-pictures.png)

<img src="docs/mikaroll-appearance.png" width="312" alt="外观设置弹窗，包含明暗模式、七种主题色、拖拽反馈、减少动态效果和自定义角色图片入口">

### 每个文件单独设置

选好目标格式后点行尾「⋯」。例如，PNG 转 WebP 可选无损编码，转 JPG 时可选透明部分的背景色。修改目标格式会重置该行的媒体或表格参数。详见[全部选项与适用范围](native-macos/README.md#逐文件设置)。

<img src="docs/mikaroll-image-options.png" width="294" alt="WebP 输出选项，最大宽度 1280 像素，图像质量为无损">

### 受损文件

在「⋯」选 **改为修复副本**，确认输出位置后点「开始修复」。混合队列的按钮显示「开始处理」。修复会取代该行本次格式转换，成功后另存为 `原文件名_修复.原格式`，重名自动编号。需要转格式时可再导入副本。

目前仅尝试重建 PDF 索引、补齐静态 PNG 结束块、修正标准 PCM WAV 长度。请核对副本内容，尤其是 PDF 页数和录音结尾。已丢失的内容和有损压缩丢弃的细节无法还原。

## 从源码运行

原生窗口建议使用 macOS 15 或更新版本，需有支持 macOS 15 SDK 的 Xcode 或 Command Line Tools。只运行 Tk 界面可跳过 Swift 编译。以下命令使用 Conda，在仓库根目录创建原生入口约定的 `.conda` 环境。

```bash
git clone --branch macos-release --single-branch https://github.com/InnocentLu/MIKAROLL.git
cd MIKAROLL
conda create --prefix "$PWD/.conda" python=3.12 pip tk
.conda/bin/python -m pip install -r requirements.txt
```

要将 Markdown、HTML 或 EPUB 转为 PDF，先下载与当前 Playwright 版本匹配的 Chromium 内核。升级 Playwright 后请重新执行此命令。

```bash
PLAYWRIGHT_BROWSERS_PATH="$PWD/ms-playwright" .conda/bin/python -m playwright install --only-shell chromium
```

**原生试用版**可在访达中双击 `native-macos/启动 MikaRoll 原生试用.command`，也可以从仓库根目录运行以下命令。首次启动会在本地编译 Swift，后续启动复用缓存。

```bash
zsh "native-macos/启动 MikaRoll 原生试用.command"
```

**Tk 界面**从同一个仓库根目录运行。

```bash
PLAYWRIGHT_BROWSERS_PATH="$PWD/ms-playwright" .conda/bin/python main.py
```

## 常用转换与依赖

| 转换 | 依赖和限制 |
| --- | --- |
| Markdown → PDF | Python-Markdown、Playwright 和 Chromium。公式使用 latex2mathml，图片请使用本地路径 |
| HTML、HTM → PDF / TXT | 用 html5lib 解析本地 UTF-8 文件。默认由 Playwright 和离线 Chromium 打印 PDF，tinycss2 处理样式资源。可选底部页码，暂不生成目录 |
| EPUB → PDF | Pandoc 和 Chromium，可单独启用底部页码 |
| PNG、JPEG、WebP 等图片互转 | Pillow 及相应的格式插件 |
| PDF → 文本、DOCX、分页图片或长图 | PyMuPDF、pdf2docx。文本提取需要可选中的文字，不含 OCR |
| XLSX → CSV | OpenPyXL。多张工作表分别导出，无需 Numbers |
| Markdown → DOCX、PPTX 等 | Pandoc |
| 音视频转码、提取音频 | FFmpeg，具体编码取决于本机可用的编码器 |
| Office 或 iWork 文档原生导出 | 根据格式使用 Word、Pages、Keynote 或 Numbers，首次调用时 macOS 可能请求自动化权限 |

**Markdown 目录**按真实标题生成，已有 `[TOC]` 时保留其位置。目录可点击，右侧页码根据 PDF 实际跳转目标核对。页脚可独立开关，开启时只显示当前页码。

**本地网页**建议在浏览器中选择「网页，全部」或「完整网页」，把 HTML 和配套资源文件夹放在一起，导入 HTML 即可。PDF 按屏幕样式打印，保留背景、分栏、静态按钮、内嵌 CSS 及可读取的相对路径样式表。支持 PNG、JPEG、GIF、WebP 的本地图和 Base64 内嵌图。TXT 仍只提取正文。

导出不会访问原网站或执行网页脚本。仅从 HTML 所在目录及子目录加载相对路径资源，忽略绝对路径、符号链接、在线资源、外部字体、SVG、框架和交互控件。原生窗口会在结果行提示缺失或受限资源。若内容依赖登录、脚本或在线资源，请在浏览器中打开完整页面后直接打印为 PDF。

**表格公式**优先使用工作簿中已缓存的值，包括 0 和 False。没有缓存的普通公式以带前导单引号的文本保留。需要最新计算结果时，请先在电子表格软件中重新计算并保存。

Pandoc 和 FFmpeg 只在相应转换中使用。可将可执行文件放在项目的 `bin/` 目录，或通过系统 PATH 提供。更多组合和平台差异见[转换功能对照](docs/conversion-matrix.md)。

## 验证

```bash
.conda/bin/python -m unittest discover -s tests -v
```

原生窗口的合成样例已验证 Markdown → PDF、PNG → JPG、PNG 文件尾修复和 CSV → JSON。音视频实产测试需要 FFmpeg，缺少时会标记跳过。拖放回调测试使用独立的 AppKit 拖动板，真实访达预览仍需在桌面观察。详见[原生窗口验收步骤](native-macos/README.md#访达验收)。

## 许可范围

作者有权授权的 MikaRoll 程序代码采用 [GNU AGPL 第 3 版](LICENSE)（AGPL-3.0-only）。第三方软件沿用各自的许可，详见[组件声明](native-macos/release/NOTICES.md)。角色图、动画、图标及截图中的美术素材不随代码获得 AGPL 授权。再分发前需分别核对原作者和相关权利人的许可范围。
