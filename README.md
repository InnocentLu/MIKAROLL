# MikaRoll · macOS

把文件或文件夹拖进窗口，确认每个文件的目标格式，选好输出位置，点击 **开始转换**。文档、图片、音频和视频可以放进同一个队列，文件在本机处理。

![MikaRoll 原生试用版浅色主窗口，左侧导入区，右侧 Mika，底部输出位置和开始转换](docs/mikaroll-macos.png)

[从源码运行](#从源码运行) · [深色窄窗口](docs/mikaroll-dark.png) · [外观设置](docs/mikaroll-appearance.png) · [格式与依赖对照](docs/conversion-matrix.md)

## 选择界面

`macos-release` 分支保留两个入口，共用 Python 转换引擎。上图为 **SwiftUI / AppKit 原生试用版** 的实际窗口。本次更新提供源码，已有安装包的界面和功能可能不同。

| 入口 | 适合的操作 |
| --- | --- |
| [macOS 原生试用版](native-macos/README.md) | 从访达拖到窗口内容区、混合批量转换、逐文件改格式、设置 PDF 目录和页码 |
| [Python / Tk 版](main.py) | 以上常用转换，以及 PDF 合并与提取、重命名、批量统一格式、图像和视频高级参数 |

## 使用原生窗口

1. **导入**。点「导入文件或文件夹」或按 `⌘O`，也可以直接从访达拖入。文件夹会递归展开。拖动时芝士卷旁显示拖入件数，松手后按实际可导入的文件计数，重复项会跳过。
2. **确认格式**。MikaRoll 结合文件签名、容器结构和扩展名推荐格式。每行可以单独修改。例如，将一份 Markdown 转为 PDF，同时将一张 PNG 转为 JPG。适用的 PDF 选项在该行的「⋯」里。
3. **选择输出位置**。默认保存在各自的源文件同目录，也可以统一指定文件夹。遇到同名结果会自动编号。点击「开始转换」或按 `⌘↩` 执行，拖入文件不会自动开始。

点击「外观」或按 `⌘,`，可选择跟随系统、浅色或深色，以及薰衣草、海蓝、青碧、松绿、琥珀、玫瑰、石墨七种主题色。窗口会记住明暗模式与主题色。拖拽反馈和减少动态效果也在这里设置。

## 从源码运行

原生窗口建议使用 macOS 15 或更新版本，需有支持 macOS 15 SDK 的 Xcode 或 Command Line Tools。只运行 Tk 界面可跳过 Swift 编译。以下命令使用 Conda，在仓库根目录创建原生入口约定的 `.conda` 环境。

```bash
git clone --branch macos-release --single-branch https://github.com/InnocentLu/MIKAROLL.git
cd MIKAROLL
conda create --prefix "$PWD/.conda" python=3.12 pip tk
.conda/bin/python -m pip install -r requirements.txt
```

要将 Markdown 或 EPUB 转为 PDF，先下载与当前 Playwright 版本匹配的 Chromium 内核。升级 Playwright 后请重新执行此命令。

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
| EPUB → PDF | Pandoc 和 Chromium，可单独启用底部页码 |
| PNG、JPEG、WebP 等图片互转 | Pillow 及相应的格式插件 |
| PDF → 文本、DOCX、分页图片或长图 | PyMuPDF、pdf2docx。文本提取需要可选中的文字，不含 OCR |
| XLSX → CSV | OpenPyXL。多张工作表分别导出，无需 Numbers |
| Markdown → DOCX、PPTX 等 | Pandoc |
| 音视频转码、提取音频 | FFmpeg，具体编码取决于本机可用的编码器 |
| Office 或 iWork 文档原生导出 | 根据格式使用 Word、Pages、Keynote 或 Numbers，首次调用时 macOS 可能请求自动化权限 |

**Markdown 目录**按真实标题生成，已有 `[TOC]` 时保留其位置。目录可点击，右侧页码根据 PDF 实际跳转目标核对。页脚可独立开关，开启时只显示当前页码。

**表格公式**优先使用工作簿中已缓存的值，包括 0 和 False。没有缓存的普通公式以带前导单引号的文本保留。需要最新计算结果时，请先在电子表格软件中重新计算并保存。

Pandoc 和 FFmpeg 只在相应转换中使用。可将可执行文件放在项目的 `bin/` 目录，或通过系统 PATH 提供。更多组合和平台差异见[转换功能对照](docs/conversion-matrix.md)。

## 验证

```bash
.conda/bin/python -m unittest discover -s tests -v
```

原生窗口的合成样例已验证 Markdown → PDF 和 PNG → JPG。拖放回调测试使用独立的 AppKit 拖动板，真实访达预览仍需在桌面观察。详见[原生窗口验收步骤](native-macos/README.md#访达验收)。
