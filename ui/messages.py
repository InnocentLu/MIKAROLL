def failure_message(detail):
    message = detail.casefold()
    if "无法加载公式渲染依赖 latex2mathml" in message or "no module named 'latex2mathml" in message:
        return "缺少公式渲染依赖。请用源码启动脚本重试。"
    if "chromium" in message or "browsertype.launch" in message:
        return "PDF 渲染引擎无法启动，请确认使用最新测试版。"
    if "无法加载文档图片" in message or "无法加载 markdown 图片" in message:
        return "文档里的图片无法读取，请检查本地图片路径。"
    if "utf-8" in message and ("decode" in message or "codec" in message):
        return "无法读取文本，请另存为 UTF-8 后重试。"
    if "源文件不存在" in message or "no such file or directory" in message:
        return "找不到文件，请检查原位置。"
    if "cannot identify image" in message or "image file is truncated" in message:
        return "图片无法读取，请检查格式或文件完整性。"
    if "(-1743)" in message or "未授权" in message:
        return "macOS 未授权控制转换所需的应用。"
    if "permission denied" in message or "operation not permitted" in message:
        return "文件或输出目录没有访问权限。"
    first_line = next((line.strip() for line in detail.splitlines() if line.strip()), "")
    if first_line and not any(mark in first_line for mark in ("/", "\\", "<", "Traceback")):
        return first_line
    return "转换失败，详情可在行尾菜单查看。"
