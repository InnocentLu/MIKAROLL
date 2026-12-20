# MikaRoll 转换功能对照

本页保留 2.1.0、2.1.1 和后续 Tk 源码的分阶段核查记录。表中「当前」指各次核查时的版本。历史测试包与本地运行日志不随源码分发。Windows 栏仅供跨平台对照。

[macOS 原生试用版](../native-macos/README.md)复用同一套格式识别和转换引擎。原生窗口已用合成文件实测 Markdown → PDF 和 PNG → JPG。15 页 PDF 的 85 条目录链接均与标注页码一致，页脚只显示当前页码。高级参数和独立 PDF 工具仍从 Tk 界面使用。

## 2.1.0 核查范围

核对了开发文档、仓库说明、`origin/main`（`863f0ea`）、`origin/windows-release`（`b600332`）、macOS 基线 `536ab4d`、改版前工作树及其测试 App。三个 Git 引用的旧目标菜单一致。两个 Windows 引用在主界面和转换引擎上没有差异，不能仅凭两个分支名计算两套功能。历史菜单、历史执行分支和实际输出分别核查。当前转换目标表示界面与引擎有对应入口，实测范围单列。Windows 行是源码与构建配置核对，待 Windows 机器验收。

- **旧版确实生成了文件**。从 macOS 基线提取引擎，实测 PNG → PNG/JPG/WebP/BMP/ICO，WAV → MP3/WAV/FLAC/AAC/OGG，PDF → DOCX/分页 PNG/分页 JPG/TXT，以及 Markdown → HTML/TXT。
- **曾展示但旧入口跑不到**。KEY、Pages、XLS/XLSX/Numbers 出现在旧目标菜单，但旧的分发白名单没有这些源。Windows 的 PPT → KEY 和 DOC/DOCX → Pages 也没有对应的 Windows 输出分支。
- **改版前被隐藏的入口**。混合文件全选时，格式下拉只列交集。此版每行独立显示推荐目标，点击带下箭头的目标可查看该源的全部选项。共同格式只在多选且有交集时出现。
- **打包故障**。用户之前拿到的 App 有 Playwright 驱动和 MathML 数据，包内没有 Chromium。用该包自己的驱动和空缓存复现了 `Executable doesn't exist`。新版内置与驱动 revision 匹配的 headless shell。旧 Windows 分支用原始 HTML 图片标签做内嵌，当前也覆盖相对路径、绝对路径和本地 `file:` 图片。远程图片离线渲染会报告具体资源。无法仅凭截图确认用户那一份文件的错误。
- **识别规则**。常见图像、媒体、PDF 和容器优先看签名，Office ZIP 检查内部条目，旧 Office OLE 检查流名。冲突显示实际格式及提示。Markdown/CSV/JSON 依据文本和扩展名，QQ 加密格式以及没有明确签名的格式将提示并交给解码器验证。
- **原生 Office**。macOS 旧版 DOC 优先使用 Word，缺少 Word 时尝试 Pages。PowerPoint、Word、Excel/iWork 的其他原生输出依赖对应应用及其自动化权限。Windows 使用 LibreOffice 或现有 Office COM 分支，Windows 的本轮安装包尚未运行。

## PRD 批量与高级功能

| 需求 | 本轮状态 |
|---|---|
| 嵌套文件夹、去重、混合格式、部分失败继续及重试 | 桌面队列已覆盖，源码与打包验证范围见测试记录 |
| PDF 合并、按页提取 | 更多选项的 PDF 工具。合并按队列顺序，提取支持单页及范围。使用独立输出，无效页码不会写入半完成的结果 |
| 图片等比缩放、EXIF 移除、画质 | 多个图像任务可共用最大宽度、画质和 EXIF 选项。画质作用于 JPG/WebP/AVIF/HEIC |
| 视频提取音频、GIF 片段、视频压缩和字幕 | 音频为常规目标。更多选项提供最大宽度、CRF、GIF 起点/时长及 SRT/ASS/SSA 字幕；CRF 用于 H.264 与 WebM |
| SVG 栅格化 | 自包含 SVG 可转换为栅格格式，外部图片引用需先内嵌 |
| EPUB → TXT/PDF | 用 Pandoc 读取 EPUB，PDF 通过离线 Chromium 排版 |
| EPUB → MOBI，专业 RAW | PRD 项，三个旧引用没有可运行入口。本轮仍缺 MOBI 与 RAW 专用解码 |
| GPU 编码选择、并发任务上限、独立高/中/快预设、Windows MSI | PRD 项。当前批量顺序跑任务，支持停止和失败重试；仍缺 GPU 切换、可配置并发、三档预设和本轮 MSI |
| 性能指标 | 未进行 PRD 所要求的跨机器内存、GPU 加速和启动耗时基准测试 |

Windows 表中空白的 Apple 专属目标属于平台差异。需要 FFmpeg、Pandoc 或 Chromium 的路径，在此 macOS 测试版提供内置二进制；若自行构建 Windows，请按构建说明提供本机二进制并实测。界面每项均有输出验证和同名避让，失败详情可复制。

## macOS 逐源格式对照

### 文档和演示

| 源格式 | 三个旧引用的菜单 | 旧版实际入口 | 本轮目标 | 运行依赖 |
|---|---|---|---|---|
| DOC | PDF、PAGES、MD、TXT | 旧 MD 实际是纯文本。Pages 依赖原生应用 | PDF、PAGES、DOCX、MD、TXT | Word 或 iWork 及自动化权限。结构化 MD 用 Pandoc |
| DOCX | PDF、PAGES、MD、TXT | 旧 MD 实际是纯文本。Pages 依赖原生应用 | PDF、PAGES、MD、TXT | Word 或 iWork 及自动化权限。结构化 MD 用 Pandoc |
| HTML、HTM | — | 此前未识别为输入 | PDF、TXT | html5lib 解析 UTF-8 网页。PDF 用 tinycss2 和离线 Chromium 保留屏幕样式、背景、分栏和允许的本地位图，可加页码。TXT 只提取正文 |
| KEY | PDF、PPTX、PNG 分页、JPG 分页 | 旧界面曾展示，未进入文档分发 | PDF、PPTX、PNG 分页、JPG 分页、PNG 长图 | Word 或 iWork 及自动化权限。结构化 MD 用 Pandoc |
| MARKDOWN | PDF、DOCX、HTML、TXT | 有执行分支。旧 PDF 依赖浏览器，公式引用 CDN | PDF、DOCX、HTML、PPTX、TXT | PDF 用 Chromium。DOCX/PPTX 用 Pandoc |
| MD | PDF、DOCX、HTML、TXT | 有执行分支。旧 PDF 依赖浏览器，公式引用 CDN | PDF、DOCX、HTML、PPTX、TXT | PDF 用 Chromium。DOCX/PPTX 用 Pandoc |
| PAGES | PDF、DOCX、TXT | 旧界面曾展示，未进入文档分发 | PDF、DOCX、TXT | Word 或 iWork 及自动化权限。结构化 MD 用 Pandoc |
| PDF | DOCX、PNG 分页、JPG 分页、TXT | 有执行分支 | DOCX、PNG 分页、JPG 分页、PNG 长图、TXT | 本地引擎 |
| PPT | PDF、KEY、DOCX、PNG 分页、JPG 分页 | 旧 JPG/PNG 为分页。Keynote 依赖原生应用 | PDF、KEY、PPTX、DOCX、PNG 分页、JPG 分页、PNG 长图 | Word 或 iWork 及自动化权限。结构化 MD 用 Pandoc |
| PPTX | PDF、KEY、DOCX、PNG 分页、JPG 分页 | 旧 JPG/PNG 为分页。Keynote 依赖原生应用 | PDF、KEY、DOCX、PNG 分页、JPG 分页、PNG 长图 | Word 或 iWork 及自动化权限。结构化 MD 用 Pandoc |

### 图像

| 源格式 | 三个旧引用的菜单 | 旧版实际入口 | 本轮目标 | 运行依赖 |
|---|---|---|---|---|
| AVIF | PNG、JPG、WEBP、BMP、ICO | 有执行分支 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 本地引擎 |
| BMP | PNG、JPG、WEBP、BMP、ICO | 有执行分支 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 本地引擎 |
| GIF | — | 旧界面未提供 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF、MP4、MKV、MOV、WEBM、AVI、FLV、TS | 图片用 Pillow，视频用 FFmpeg |
| HEIC | — | 旧界面未提供 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 本地引擎 |
| HEIF | — | 旧界面未提供 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 本地引擎 |
| ICO | PNG、JPG、WEBP、BMP、ICO | 有执行分支 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 本地引擎 |
| JPEG | PNG、JPG、WEBP、BMP、ICO | 有执行分支 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 本地引擎 |
| JPG | PNG、JPG、WEBP、BMP、ICO | 有执行分支 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 本地引擎 |
| PNG | PNG、JPG、WEBP、BMP、ICO | 有执行分支 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 本地引擎 |
| SVG | — | 旧界面未提供 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 内置 PyMuPDF 栅格化 |
| TIF | — | 旧界面未提供 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 本地引擎 |
| TIFF | PNG、JPG、WEBP、BMP、ICO | 有执行分支 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 本地引擎 |
| WEBP | PNG、JPG、WEBP、BMP、ICO | 有执行分支 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 本地引擎 |

### 音频

| 源格式 | 三个旧引用的菜单 | 旧版实际入口 | 本轮目标 | 运行依赖 |
|---|---|---|---|---|
| AAC | MP3、WAV、FLAC、AAC、OGG | 有执行分支 | MP3、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| FLAC | MP3、WAV、FLAC、AAC、OGG | 有执行分支 | MP3、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| M4A | MP3、WAV、FLAC、AAC、OGG | 有执行分支 | MP3、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| MFLAC | FLAC、MP3、WAV、AAC、OGG | 有执行分支 | FLAC、MP3、WAV、AAC、OGG、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| MFLAC0 | FLAC、MP3、WAV、AAC、OGG | 有执行分支 | FLAC、MP3、WAV、AAC、OGG、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| MGG | OGG、MP3、WAV、FLAC、AAC | 有执行分支 | OGG、MP3、WAV、FLAC、AAC、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| MGG0 | OGG、MP3、WAV、FLAC、AAC | 有执行分支 | OGG、MP3、WAV、FLAC、AAC、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| MGG1 | OGG、MP3、WAV、FLAC、AAC | 有执行分支 | OGG、MP3、WAV、FLAC、AAC、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| MGGL | OGG、MP3、WAV、FLAC、AAC | 有执行分支 | OGG、MP3、WAV、FLAC、AAC、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| MP3 | MP3、WAV、FLAC、AAC、OGG | 有执行分支 | MP3、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| OGA | — | 旧界面未提供 | MP3、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| OGG | MP3、WAV、FLAC、AAC、OGG | 有执行分支 | MP3、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| OPUS | — | 旧界面未提供 | MP3、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| QMC0 | MP3、WAV、FLAC、AAC、OGG | 有执行分支 | MP3、WAV、FLAC、AAC、OGG、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| QMC2 | OGG、MP3、WAV、FLAC、AAC | 有执行分支 | OGG、MP3、WAV、FLAC、AAC、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| QMC3 | MP3、WAV、FLAC、AAC、OGG | 有执行分支 | MP3、WAV、FLAC、AAC、OGG、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| QMC4 | OGG、MP3、WAV、FLAC、AAC | 有执行分支 | OGG、MP3、WAV、FLAC、AAC、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| QMC6 | OGG、MP3、WAV、FLAC、AAC | 有执行分支 | OGG、MP3、WAV、FLAC、AAC、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| QMC8 | OGG、MP3、WAV、FLAC、AAC | 有执行分支 | OGG、MP3、WAV、FLAC、AAC、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| QMCFLAC | FLAC、MP3、WAV、AAC、OGG | 有执行分支 | FLAC、MP3、WAV、AAC、OGG、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| QMCOGG | OGG、MP3、WAV、FLAC、AAC | 有执行分支 | OGG、MP3、WAV、FLAC、AAC、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| WAV | MP3、WAV、FLAC、AAC、OGG | 有执行分支 | MP3、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |

### 视频

| 源格式 | 三个旧引用的菜单 | 旧版实际入口 | 本轮目标 | 运行依赖 |
|---|---|---|---|---|
| AVI | MP3、WAV、GIF、MP4 | 有执行分支 | MP3、MP4、MKV、MOV、WEBM、AVI、FLV、TS、GIF、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| FLV | — | 旧界面未提供 | MP3、MP4、MKV、MOV、WEBM、AVI、FLV、TS、GIF、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| M4V | — | 旧界面未提供 | MP3、MP4、MKV、MOV、WEBM、AVI、FLV、TS、GIF、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| MKV | MP3、WAV、GIF、MP4 | 有执行分支 | MP3、MP4、MKV、MOV、WEBM、AVI、FLV、TS、GIF、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| MOV | MP3、WAV、GIF、MP4 | 有执行分支 | MP3、MP4、MKV、MOV、WEBM、AVI、FLV、TS、GIF、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| MP4 | MP3、WAV、GIF、MP4 | 有执行分支 | MP3、MP4、MKV、MOV、WEBM、AVI、FLV、TS、GIF、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| TS | — | 旧界面未提供 | MP3、MP4、MKV、MOV、WEBM、AVI、FLV、TS、GIF、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| WEBM | — | 旧界面未提供 | MP3、MP4、MKV、MOV、WEBM、AVI、FLV、TS、GIF、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |

### 表格和电子书

| 源格式 | 三个旧引用的菜单 | 旧版实际入口 | 本轮目标 | 运行依赖 |
|---|---|---|---|---|
| CSV | — | 旧界面未提供 | XLSX、JSON | 本地引擎 |
| EPUB | — | 旧界面未提供 | PDF、TXT | Pandoc。PDF 还需 Chromium |
| JSON | — | 旧界面未提供 | CSV | 本地引擎 |
| NUMBERS | PDF、XLSX、CSV | 旧界面曾展示，未进入文档分发 | PDF、XLSX、CSV | Word 或 iWork 及自动化权限。结构化 MD 用 Pandoc |
| XLS | PDF、NUMBERS、CSV | 旧界面曾展示，未进入文档分发 | PDF、NUMBERS、XLSX、CSV | Word 或 iWork 及自动化权限。结构化 MD 用 Pandoc |
| XLSX | PDF、NUMBERS、CSV | 旧界面曾展示，未进入文档分发 | PDF、NUMBERS、CSV | CSV 由 OpenPyXL 本地导出。PDF 和 NUMBERS 仍走原生导出 |


## Windows 逐源格式对照

### 文档和演示

| 源格式 | 三个旧引用的菜单 | 旧版实际入口 | 本轮目标 | 运行依赖 |
|---|---|---|---|---|
| DOC | PDF、PAGES、MD、TXT | 旧 MD 实际是纯文本。Pages 无 Windows 执行分支 | PDF、DOCX、MD、TXT | Office 或 LibreOffice。XLSX → CSV 可本地读表 |
| DOCX | PDF、PAGES、MD、TXT | 旧 MD 实际是纯文本。Pages 无 Windows 执行分支 | PDF、MD、TXT | Office 或 LibreOffice。XLSX → CSV 可本地读表 |
| KEY | PDF、PPTX、PNG 分页、JPG 分页 | 旧界面曾展示，未进入文档分发 | — | 平台不支持 |
| MARKDOWN | PDF、DOCX、HTML、TXT | 有执行分支。旧 PDF 依赖浏览器，公式引用 CDN | PDF、DOCX、HTML、PPTX、TXT | PDF 用 Chromium。DOCX/PPTX 用 Pandoc |
| MD | PDF、DOCX、HTML、TXT | 有执行分支。旧 PDF 依赖浏览器，公式引用 CDN | PDF、DOCX、HTML、PPTX、TXT | PDF 用 Chromium。DOCX/PPTX 用 Pandoc |
| PAGES | PDF、DOCX、TXT | 旧界面曾展示，未进入文档分发 | — | 平台不支持 |
| PDF | DOCX、PNG 分页、JPG 分页、TXT | 有执行分支 | DOCX、PNG 分页、JPG 分页、PNG 长图、TXT | 本地引擎 |
| PPT | PDF、KEY、DOCX、PNG 分页、JPG 分页 | 旧 JPG/PNG 为分页。KEY 无 Windows 执行分支 | PDF、PPTX、DOCX、PNG 分页、JPG 分页、PNG 长图 | Office 或 LibreOffice。XLSX → CSV 可本地读表 |
| PPTX | PDF、KEY、DOCX、PNG 分页、JPG 分页 | 旧 JPG/PNG 为分页。KEY 无 Windows 执行分支 | PDF、DOCX、PNG 分页、JPG 分页、PNG 长图 | Office 或 LibreOffice。XLSX → CSV 可本地读表 |

### 图像

| 源格式 | 三个旧引用的菜单 | 旧版实际入口 | 本轮目标 | 运行依赖 |
|---|---|---|---|---|
| AVIF | PNG、JPG、WEBP、BMP、ICO | 有执行分支 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 本地引擎 |
| BMP | PNG、JPG、WEBP、BMP、ICO | 有执行分支 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 本地引擎 |
| GIF | — | 旧界面未提供 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF、MP4、MKV、MOV、WEBM、AVI、FLV、TS | 图片用 Pillow，视频用 FFmpeg |
| HEIC | — | 旧界面未提供 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 本地引擎 |
| HEIF | — | 旧界面未提供 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 本地引擎 |
| ICO | PNG、JPG、WEBP、BMP、ICO | 有执行分支 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 本地引擎 |
| JPEG | PNG、JPG、WEBP、BMP、ICO | 有执行分支 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 本地引擎 |
| JPG | PNG、JPG、WEBP、BMP、ICO | 有执行分支 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 本地引擎 |
| PNG | PNG、JPG、WEBP、BMP、ICO | 有执行分支 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 本地引擎 |
| SVG | — | 旧界面未提供 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 内置 PyMuPDF 栅格化 |
| TIF | — | 旧界面未提供 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 本地引擎 |
| TIFF | PNG、JPG、WEBP、BMP、ICO | 有执行分支 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 本地引擎 |
| WEBP | PNG、JPG、WEBP、BMP、ICO | 有执行分支 | PNG、JPG、WEBP、AVIF、HEIC、TIFF、BMP、ICO、GIF | 本地引擎 |

### 音频

| 源格式 | 三个旧引用的菜单 | 旧版实际入口 | 本轮目标 | 运行依赖 |
|---|---|---|---|---|
| AAC | MP3、WAV、FLAC、AAC、OGG | 有执行分支 | MP3、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| FLAC | MP3、WAV、FLAC、AAC、OGG | 有执行分支 | MP3、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| M4A | MP3、WAV、FLAC、AAC、OGG | 有执行分支 | MP3、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| MFLAC | FLAC、MP3、WAV、AAC、OGG | 有执行分支 | FLAC、MP3、WAV、AAC、OGG、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| MFLAC0 | FLAC、MP3、WAV、AAC、OGG | 有执行分支 | FLAC、MP3、WAV、AAC、OGG、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| MGG | OGG、MP3、WAV、FLAC、AAC | 有执行分支 | OGG、MP3、WAV、FLAC、AAC、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| MGG0 | OGG、MP3、WAV、FLAC、AAC | 有执行分支 | OGG、MP3、WAV、FLAC、AAC、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| MGG1 | OGG、MP3、WAV、FLAC、AAC | 有执行分支 | OGG、MP3、WAV、FLAC、AAC、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| MGGL | OGG、MP3、WAV、FLAC、AAC | 有执行分支 | OGG、MP3、WAV、FLAC、AAC、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| MP3 | MP3、WAV、FLAC、AAC、OGG | 有执行分支 | MP3、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| OGA | — | 旧界面未提供 | MP3、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| OGG | MP3、WAV、FLAC、AAC、OGG | 有执行分支 | MP3、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| OPUS | — | 旧界面未提供 | MP3、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| QMC0 | MP3、WAV、FLAC、AAC、OGG | 有执行分支 | MP3、WAV、FLAC、AAC、OGG、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| QMC2 | OGG、MP3、WAV、FLAC、AAC | 有执行分支 | OGG、MP3、WAV、FLAC、AAC、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| QMC3 | MP3、WAV、FLAC、AAC、OGG | 有执行分支 | MP3、WAV、FLAC、AAC、OGG、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| QMC4 | OGG、MP3、WAV、FLAC、AAC | 有执行分支 | OGG、MP3、WAV、FLAC、AAC、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| QMC6 | OGG、MP3、WAV、FLAC、AAC | 有执行分支 | OGG、MP3、WAV、FLAC、AAC、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| QMC8 | OGG、MP3、WAV、FLAC、AAC | 有执行分支 | OGG、MP3、WAV、FLAC、AAC、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| QMCFLAC | FLAC、MP3、WAV、AAC、OGG | 有执行分支 | FLAC、MP3、WAV、AAC、OGG、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| QMCOGG | OGG、MP3、WAV、FLAC、AAC | 有执行分支 | OGG、MP3、WAV、FLAC、AAC、M4A、OPUS | 内置解密器，转码用 FFmpeg |
| WAV | MP3、WAV、FLAC、AAC、OGG | 有执行分支 | MP3、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |

### 视频

| 源格式 | 三个旧引用的菜单 | 旧版实际入口 | 本轮目标 | 运行依赖 |
|---|---|---|---|---|
| AVI | MP3、WAV、GIF、MP4 | 有执行分支 | MP3、MP4、MKV、MOV、WEBM、AVI、FLV、TS、GIF、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| FLV | — | 旧界面未提供 | MP3、MP4、MKV、MOV、WEBM、AVI、FLV、TS、GIF、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| M4V | — | 旧界面未提供 | MP3、MP4、MKV、MOV、WEBM、AVI、FLV、TS、GIF、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| MKV | MP3、WAV、GIF、MP4 | 有执行分支 | MP3、MP4、MKV、MOV、WEBM、AVI、FLV、TS、GIF、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| MOV | MP3、WAV、GIF、MP4 | 有执行分支 | MP3、MP4、MKV、MOV、WEBM、AVI、FLV、TS、GIF、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| MP4 | MP3、WAV、GIF、MP4 | 有执行分支 | MP3、MP4、MKV、MOV、WEBM、AVI、FLV、TS、GIF、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| TS | — | 旧界面未提供 | MP3、MP4、MKV、MOV、WEBM、AVI、FLV、TS、GIF、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |
| WEBM | — | 旧界面未提供 | MP3、MP4、MKV、MOV、WEBM、AVI、FLV、TS、GIF、WAV、FLAC、AAC、OGG、M4A、OPUS | FFmpeg |

### 表格和电子书

| 源格式 | 三个旧引用的菜单 | 旧版实际入口 | 本轮目标 | 运行依赖 |
|---|---|---|---|---|
| CSV | — | 旧界面未提供 | XLSX、JSON | 本地引擎 |
| EPUB | — | 旧界面未提供 | PDF、TXT | Pandoc。PDF 还需 Chromium |
| JSON | — | 旧界面未提供 | CSV | 本地引擎 |
| NUMBERS | PDF、XLSX、CSV | 旧界面曾展示，未进入文档分发 | — | 平台不支持 |
| XLS | PDF、NUMBERS、CSV | 旧界面曾展示，未进入文档分发 | PDF、XLSX、CSV | Office 或 LibreOffice。XLSX → CSV 可本地读表 |
| XLSX | PDF、NUMBERS、CSV | 旧界面曾展示，未进入文档分发 | PDF、CSV | Office 或 LibreOffice。XLSX → CSV 可本地读表 |


## 验收与复查

本轮 macOS 测试版为 `MikaRoll 2.1.0 Test.app`。独立 bundle ID 和测试偏好目录用于区分日常安装。转换依赖按驱动 revision 打包，测试时移除 Python/Conda 环境变量，PATH 只保留系统目录，并把外部 Chromium 缓存指向空目录。

| 验证 | 结果 |
|---|---|
| 上一版 App 自带的 Playwright 驱动，空缓存 | 复现缺失 headless Chromium |
| 冻结桌面入口，合成 Markdown | 短中文、带相对图片与原始 HTML 图片的含公式长文、嵌套和同名标题、已有 `[TOC]`、单独目录/页码均完成，输出 PDF 经打开和内容校验 |
| 冻结桌面入口，混合文件夹 | 添加嵌套图像、音频、Markdown、EPUB 和 SVG，跳过重复和不支持文件，自动辨认 PNG 内容，验证独立目标菜单、同名输出与 Finder 定位请求 |
| 基线实测 | 通过 PNG、WAV、PDF、Markdown 的样例转换 |
| 当前引擎实测 | 通过四组 Markdown/PDF 和 Office 文档读回、图片、表格、15 种媒体输出、合并提取、带图 EPUB、SVG 透明度、缩放、EXIF、SRT 压制和带起止的 GIF |
| 自动化回归 | `python -m unittest discover -s tests -v`，10 项通过。QMC 内置向量自检通过 |
| Finder 源端实际拖放与 Windows | 暂未完成。当前 macOS 会话的辅助功能自动化不可用。冻结程序验证了 TkDND 接收路径后的处理，Windows 矩阵来自源码核对 |

如果单个 Markdown 文件仍然出错，在 2.1.1 中可以点击该文件行尾的「⋯ → 复制错误」。复查时提供首条异常和错误码即可，可遮盖个人路径与文件名。

最终独立 App 已做严格签名校验、启动检查和包内 Chromium 中文 PDF 探针。FFmpeg 和 Pandoc 可以在仅系统 PATH 的环境中从包内启动。桌面部分失败、复制错误、仅重试失败项与 PDF 工具菜单也已实测。应用本体约 898 MB，包含三个转换运行时和依赖。当前未把体积或冷启动视为 PRD 性能达标。

旧版 Word `.doc` 的合成样本已通过 macOS 桌面入口完成原生 PDF 导出。缺少应用或缺少自动化授权的提示也有回归覆盖。见 [test_conversion.py](../tests/test_conversion.py)。

## 2.1.1 工作台复测

同一份 Apple 芯片测试 App 通过签名校验和正常启动。桌面回归仅使用合成文件，外部 Chromium 缓存为空，PATH 仅含系统路径。

| 检查 | 结果 |
|---|---|
| 空态、主题与动效 | 导入区边框缓慢变化，尺寸稳定。拖入高亮，导入后停止呼吸。主题可切换，「减少动态效果」可关闭呼吸并暂停 GIF |
| 导入与输出 | 调用应用内的文件、文件夹和输出位置菜单。通过 TkDND 回调传入混合路径，核对递归导入、去重、按签名识别和逐项编辑目标 |
| 转换及恢复 | 中文 Markdown PDF 可读，包含本地图片和可点击目录。故意缺图会显示行内提示，菜单可复制错误。补齐后仅重试失败的文件，其余输出保留 |
| 桌面布局 | 1040 × 650 与 720 × 510 均可操作关键控件。核对键盘焦点、右侧原素材的待机、转换和完成状态 |
| 验证边界 | 原生文件选择器的返回路径由脚本提供。Finder 的物理拖放因辅助功能自动化不可用而未实测。Windows 和截图中的原文件未复测 |

11 项源码回归测试通过。

## Tk 逐文件 PDF 选项验收

用 `.conda/bin/python` 从源码桌面入口验收，25 项回归通过。表中「实测」均有合成输入和真实输出，桌面验收通过原生文件选择器的返回路径及 TkDND 回调导入。Finder 实际鼠标拖放和用户原文件未复测。

| 组合 | 实际引擎 | 本机依赖与结果 |
|---|---|---|
| Markdown → PDF | Python-Markdown 解析目录和锚点，latex2mathml 渲染公式，Playwright Chromium 打印 | **实测**。启动脚本指向现有依赖和本地 Chromium。回读正文链接、重复标题的独立目的地、中文、公式和逐页页脚。裸 Conda 缺公式依赖时有恢复提示且不会发布文件 |
| EPUB → PDF | Pandoc 导出内嵌资源 HTML，Chromium 打印 | **实测**。现有 Pandoc 和 Chromium 可运行，多页 PDF 每页页码回读通过。目录开关显示未接入原因 |
| PNG → JPG / WebP | Pillow 解码、编码 | **实测**。重新打开产物校验格式及尺寸 |
| XLSX → CSV | OpenPyXL 读取工作表和缓存结果，Python CSV 负责引号和换行 | **实测**。现有 OpenPyXL 可用，核对单表、多表、缓存值和未缓存公式文本 |
| WAV → FLAC | FFmpeg 的 FLAC 编码器 | **实测**。复用已有 FFmpeg，对输出重新解码并核对采样率和编码 |
| PDF → TXT、分页图片、合并及提取 | PyMuPDF | **实测**。桌面核对 TXT、提取和定位请求，回归核对分页、合并、页序以及无效范围的行为 |
| 旧版 DOC → PDF | macOS 原生导出，优先 Word，必要时使用 Pages | **实测**。本机合成 DOC 生成可读 PDF，源文件哈希一致 |
| DOCX / PPTX / XLS / Numbers → PDF | macOS 走对应原生应用导出 | **未补回归**。本机可见 Pages、Keynote、Numbers。该路径依赖自动化授权，本轮未重新验证这些组合。行内开关显示未接入原因 |
| Windows Office → PDF | LibreOffice，部分文档或演示在缺 LibreOffice 时走现有 Office COM 回退 | **本机条件不足**。此轮在 macOS 运行 |

目录是 PDF 正文中的可点击导航。标题扫描和渲染使用同一套 Python-Markdown 解析配置。已有 `[TOC]` 会在正文原位置生成一次。Markdown 目录的右侧页码通过 Chromium 生成的命名目的地核对，底部页码可独立开关，仅显示当前页码。当前 Chromium 也能生成阅读器书签。实现参考 [Python-Markdown TOC](https://github.com/Python-Markdown/markdown/blob/master/markdown/extensions/toc.py)、[Playwright PDF](https://playwright.dev/python/docs/api/class-page#page-pdf) 和 [PyMuPDF 教程](https://github.com/pymupdf/PyMuPDF/blob/main/docs/tutorial.rst)。

其余转换与依赖核查参考 [Pandoc](https://github.com/jgm/pandoc)、[FFmpeg](https://github.com/FFmpeg/FFmpeg)、[Pillow 格式说明](https://github.com/python-pillow/Pillow/blob/main/docs/handbook/image-file-formats.rst) 和 [LibreOffice PDF 导出参数](https://help.libreoffice.org/latest/en-US/text/shared/guide/pdf_params.html)。
