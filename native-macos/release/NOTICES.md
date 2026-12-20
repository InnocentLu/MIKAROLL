# MikaRoll 2.2.0-beta.1 · Apple Silicon

本版供测试，最低目标为 macOS 15。应用采用 ad hoc 签名，未公证。请保留系统安全设置。Office、iWork、Pandoc、FFmpeg 命令行工具不随包分发。

MikaRoll 作者有权授权的程序代码采用 GNU AGPL 第 3 版（AGPL-3.0-only），不提供担保。许可全文见 LICENSE.txt 或应用 Contents/Resources/Licenses/AGPL-3.0.txt。角色图、动画和图标随 MikaRoll 分发，权利归各自权利人，程序许可证不授予这些素材单独使用或再许可的权利。第三方组件各自保留原许可。

## 对应源码和构建说明

- [MikaRoll 本版源码](https://github.com/InnocentLu/MIKAROLL/tree/v2.2.0-beta.1) 和 [构建说明](https://github.com/InnocentLu/MIKAROLL/tree/v2.2.0-beta.1/native-macos/release)
- [PyMuPDF 1.28.2 对应提交](https://github.com/pymupdf/PyMuPDF/tree/12786d12b2962a1d77fd13b103162eddf749644c) 和 [MuPDF 1.28.2 源码](https://mupdf.com/downloads/archive/mupdf-1.28.2-source.tar.gz)，使用 AGPL 许可
- [Chromium 151.0.7922.34 源码及依赖版本](https://chromium.googlesource.com/chromium/src/+/refs/tags/151.0.7922.34/) 与 [构建说明](https://chromium.googlesource.com/chromium/src/+/main/docs/mac_build_instructions.md)

应用 Contents/Resources/Licenses 下有版本表、Python 运行库及各组件的许可证。Contents/Resources/worker/_internal 下的 playwright/driver 及其 package 子目录保留 Node、Playwright 的 LICENSE、NOTICE 和 ThirdPartyNotices.txt。ms-playwright 下仅使用与驱动版本匹配的 Headless Shell，随附 ABOUT 和 LICENSE.headless_shell（含各第三方组件声明）。
