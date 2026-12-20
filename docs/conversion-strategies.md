# MikaRoll 转换策略与运行演示

原生界面与 Tk 界面都通过 `convert_file` 完成实际转换。这个入口统一识别输入、校验格式和逐文件选项，然后按识别出的源格式和目标格式匹配策略。策略只负责读取源文件和生成临时结果。外观层检查产物、处理取消，并以可用的文件名发布结果。

## 实际调用

```mermaid
flowchart TD
    UI["原生界面 Workbench"] -->|调用| M["WorkbenchModel"]
    M --> B["EngineBridge"]
    B -->|JSON 请求| W["engine_worker.convert"]
    T["Tk · process_jobs"] --> F["外观 · convert_file"]
    W --> F
    F --> V["识别源格式，校验目标与选项"]
    V --> S["匹配并执行 ConversionStrategy"]
    S --> I["ImageStrategy → convert_image"]
    S --> A["MediaStrategy → convert_audio_video"]
    S --> C["TableStrategy → convert_table"]
    S --> D["DocumentStrategy → convert_document"]
    I --> P["检查并发布临时产物"]
    A --> P
    C --> P
    D --> P
    P -->|返回输出路径| W
    P -->|返回输出路径| T
    W -->|JSON 响应| B
    B -->|解码结果| M
    M -.->|"@Published / @ObservedObject"| UI
```

| 设计模式 | 当前源码中的职责 |
| --- | --- |
| 外观 | [convert_file](../engines/converter.py) 为两套界面提供统一入口，集中校验、管理临时目录与发布结果 |
| 策略 | [ConversionStrategy](../engines/strategies.py) 定义匹配条件和执行接口。四种实现分别调用图像、音视频、表格和文档引擎 |
| 适配器 | [EngineBridge](../native-macos/EngineBridge.swift) 将 Swift 的类型化请求适配成子进程使用的 JSON，负责启动进程并将 JSON 响应转换回 Swift 类型 |
| 观察者 | [WorkbenchModel](../native-macos/WorkbenchModel.swift) 发布任务进度、状态和结果，[Workbench](../native-macos/Workbench.swift) 通过 `@ObservedObject` 订阅变化 |

策略对象按固定顺序保存在元组中。可信的 Python 调用方可以通过内部参数 `_strategies=(strategy,)` 为某一次转换提供优先尝试的策略。格式校验先于匹配，后续请求继续按各自参数选择策略。原生界面只传递格式和导出选项。

GIF 转视频和视频转 GIF 使用音视频策略，GIF 转 PNG 使用图像策略。CSV 和 JSON 使用表格策略。XLSX 转 CSV 仍由文档策略调用原有导出流程，识别到扩展名写错的 Office 文件时先在临时目录复制一份正确扩展名的输入。

## 演示如何替换策略

[GrayscalePNGToJPEG](../tests/test_strategies.py) 实现了同一个策略接口，负责将 PNG 转为灰度 JPEG。对应测试通过真实的 `convert_file` 依次生成彩色、灰度、彩色 JPEG，逐个重新打开核对像素模式和尺寸。采用原入口的自动编号，三份结果分别保存。在项目根目录用配置好的 Python 环境运行以下测试。见 [README 从源码运行](../README.md#从源码运行)。

```bash
.conda/bin/python -m unittest discover -s tests -p test_strategies.py -v
```

也可以通过下面的原生源码命令验证默认策略。输入需要一份有两级标题、引用同目录 `示意图.png` 的 Markdown，以及一个空输出目录。

```bash
"./native-macos/启动 MikaRoll 原生试用.command" --verify "样本/双层设计说明.md" "空输出目录"
```

原生自测使用合成 AppKit 拖放事件和独立粘贴板。转出的 PDF、JPEG、JSON 和修复副本可在指定目录读回。
