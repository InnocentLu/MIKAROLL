# MikaRoll 原生版 2.2.0-beta.4

公开测试版。最低部署目标为 macOS 15，支持 Apple Silicon arm64。实际测试机运行 macOS 27.2.1。签名为 ad hoc，没有开发者 ID 签名或 Apple 公证。请保留系统安全设置。

## 运行范围

SwiftUI / AppKit 窗口通过包内的 JSON worker 使用原 Python 引擎。运行时不需要仓库、Conda 或额外设置 PATH。PDF 渲染使用与 Playwright 匹配的 Headless Shell。文件拖入、逐行选项、修复副本和访达定位沿用原生版操作。

- 测试包使用系统 sips 处理静态 HEIC，未包含 pillow-heif。PDF 转 DOCX 保留在源码环境，测试包没有该目标。
- 本机未安装 FFmpeg 时，WAV 转 FLAC 可走 macOS Core Audio。其他转码依赖另装的 FFmpeg。EPUB 及部分文档转换需要 Pandoc。程序也检查 /opt/homebrew/bin 和 /usr/local/bin。
- Office、iWork 根据格式调用用户本机的相应应用，可能需要用户允许自动化。包中不附带这些软件。

## 本地复现构建

在 Apple Silicon Mac 的仓库根目录操作。使用 Xcode 命令行工具、Conda 及包含所需素材的工作树。测试环境为 Swift 6.4.2、Conda Python 3.14.6 和 PyInstaller 6.22.2。以下示例创建新的构建环境，不覆盖源码入口使用的 .conda。保留构建环境对应的 Conda 包缓存，构建脚本会从中提取各运行库的许可。准备依赖需要网络，转换用的浏览器由构建脚本从项目本地目录选取。本流程不使用旧 Tk 的 spec、build_dmg.sh 或 Windows 脚本。

```bash
set -eu
mkdir -p scratch
work="$(mktemp -d "$PWD/scratch/mikaroll-arm64.XXXXXX")"
conda create -y --prefix "$work/env" python=3.14.6 pip
py="$work/env/bin/python"
"$py" -m pip install -r native-macos/release/requirements-arm64.txt
PLAYWRIGHT_BROWSERS_PATH="$PWD/ms-playwright" "$py" -m playwright install --only-shell chromium
"$py" -B native-macos/release/build.py "$work/build"
```

本机候选包使用项目已配置的 Python 和补充依赖。版本清单来自该包及其构建环境。全新环境未另行安装验证。构建过程会检查架构、最低系统版本、本机路径、外部符号链接、动态库和签名。遇到未识别的依赖或许可证缺失时需核查来源。不同 SDK、运行库、签名和映像时间戳可导致哈希不同。本版内核为 Playwright 1.62.0 对应的 revision 1234，浏览器版本 151.0.7922.34。

## 从只读映像验收

接上面的终端会话。测试需要登录桌面，可以看到真实窗口。使用新建的合成文件，不安装到应用程序目录。

```bash
dmg="$work/build/MikaRoll-2.2.0-beta.4-macos-arm64.dmg"
(cd "$work/build" && shasum -a 256 -c "$(basename "$dmg").sha256")
hdiutil verify "$dmg"
mkdir "$work/mount"
hdiutil attach -readonly -nobrowse -mountpoint "$work/mount" "$dmg"
trap 'hdiutil detach "$work/mount"' EXIT
app="$work/mount/MikaRoll.app"
codesign --verify --deep --strict --verbose=2 "$app"
"$py" -B native-macos/release/verify.py "$app" "$work/results"
hdiutil detach "$work/mount"
trap - EXIT
```

[verify.py](verify.py) 在清空开发环境变量后调用包内程序。它触发原生窗口的 --verify 和 --verify-gif，校验 HTML 的蓝色横栏、流程线、三列布局、图片和页码，检查 Markdown 目录的 17 个跳转及页脚，读取 JPEG、JSON，逐样本核对 FLAC 解码后的 PCM，并验证 HEIC 往返。测试通过合成 AppKit 回调检查拖放并记录访达定位请求。真实鼠标从访达拖入、访达选中结果、其他系统版本和首次从网络下载后的启动仍需另验。

## 分发前检查

公开包使用重新绘制的文档图形和转换动画；若另做含原角色美术的本机自用包，核对原画、动图、图标及截图的授权范围，保留署名和许可凭据，并且不要上传。核对包内浏览器具体发行物的分发条款和第三方声明。按 [AGPL 第 6 条](../../LICENSE) 准备与制品对应的源码、构建脚本和依赖源码入口，确认下载页旁的链接可直接访问。本地构建或签名通过不能替代这些核查。
