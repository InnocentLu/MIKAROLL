import AppKit

// An isolated drag sender for the source launcher's --verify mode.
@MainActor
private final class TestFileDrag: NSObject, NSDraggingInfo {
    let draggingPasteboard = NSPasteboard.withUniqueName()
    let draggingSequenceNumber: Int
    weak var draggingDestinationWindow: NSWindow?
    var draggingSourceOperationMask: NSDragOperation = .copy
    var draggingLocation = NSPoint.zero
    var draggedImageLocation: NSPoint { draggingLocation }
    nonisolated var draggedImage: NSImage? { nil }
    var draggingSource: Any? { nil }
    var draggingFormation: NSDraggingFormation = .default
    var animatesToDestination = true
    var numberOfValidItemsForDrop = 0
    var springLoadingHighlight: NSSpringLoadingHighlight { .none }
    private(set) var enumeratedItems: [NSDraggingItem] = []

    init(_ sequence: Int, window: NSWindow) {
        draggingSequenceNumber = sequence
        draggingDestinationWindow = window
    }

    func write(_ urls: [URL]) {
        draggingPasteboard.clearContents()
        draggingPasteboard.writeObjects(urls.map { $0 as NSURL })
    }

    func enumerateDraggingItems(options: NSDraggingItemEnumerationOptions, for view: NSView?,
                                classes: [AnyClass], searchOptions: [NSPasteboard.ReadingOptionKey: Any],
                                using block: (NSDraggingItem, Int, UnsafeMutablePointer<ObjCBool>) -> Void) {
        enumeratedItems = FileDropTarget.fileURLs(in: draggingPasteboard).map {
            NSDraggingItem(pasteboardWriter: $0 as NSURL)
        }
        var stop = ObjCBool(false)
        for (index, item) in enumeratedItems.enumerated() {
            block(item, index, &stop)
            if stop.boolValue { break }
        }
    }

    func slideDraggedImage(to screenPoint: NSPoint) {}
    nonisolated override func namesOfPromisedFilesDropped(atDestination dropDestination: URL) -> [String]? { nil }
    func resetSpringLoading() {}
}

extension NativeApp {
    @MainActor
    func verifyDrag(input: URL, photo: URL, scratch: URL, snapshot: (String) throws -> Void) async throws {
        func check(_ passed: Bool, _ detail: String) throws {
            if !passed { throw EngineError(detail: "拖放自测：\(detail)") }
        }
        guard let target = window.contentView as? FileDropTarget else {
            throw EngineError(detail: "拖放自测：窗口内容未注册接收")
        }
        let first = TestFileDrag(101, window: window)
        let second = TestFileDrag(102, window: window)
        let badge = dragFeedback
        defer {
            first.draggingPasteboard.releaseGlobally()
            second.draggingPasteboard.releaseGlobally()
        }

        func locate(_ sender: TestFileDrag, x: CGFloat, y: CGFloat) {
            sender.draggingLocation = target.convert(NSPoint(x: target.bounds.width * x,
                                                             y: target.bounds.height * y), to: nil)
        }
        func release(_ sender: TestFileDrag, notice: String) async throws {
            // Consecutive drops may have identical counts. Wait for this scan's result.
            model.notice = ""
            try check(target.prepareForDragOperation(sender) && !sender.animatesToDestination, "松手准备")
            try check(target.performDragOperation(sender) && badge.isHidden && model.hoverCount == 0, "松手即清理")
            for _ in 0..<300 {
                if !model.busy && model.notice.hasPrefix(notice) { return }
                try await Task.sleep(for: .milliseconds(20))
            }
            throw EngineError(detail: "拖放自测：入队逾时，\(model.notice)")
        }

        model.reduced = false
        first.write([photo])
        locate(first, x: 0.25, y: 0.98)
        try check(target.draggingEntered(first) == .copy && model.hoverCount == 1, "顶部进入一件")
        let initial = badge.frame
        try check(!badge.isHidden && badge.hitTest(NSPoint(x: initial.midX, y: initial.midY)) == nil,
                  "前景显示且鼠标可穿透")
        for (name, x, y) in [("左侧", 0.01, 0.50), ("右侧", 0.99, 0.48), ("底部", 0.60, 0.01),
                             ("角色", 0.80, 0.61), ("队列", 0.34, 0.36)] {
            let previous = badge.frame
            locate(first, x: x, y: y)
            try check(target.draggingUpdated(first) == .copy && model.hoverCount == 1 && !badge.isHidden,
                      "\(name)持续接收")
            try check(badge.frame != previous && target.bounds.contains(badge.frame), "\(name)跟随并限界")
            if name == "角色" { try snapshot("合成拖放-角色区.png") }
        }
        target.updateDraggingItemsForDrag(first)
        try check(first.enumeratedItems.isEmpty && first.draggingFormation == .default, "默认模式不改系统图片")
        locate(first, x: 0.75, y: 1.01)
        try check(target.draggingUpdated(first).isEmpty && badge.isHidden &&
                  !target.prepareForDragOperation(first), "内容区外拒收")
        target.draggingExited(first)
        locate(first, x: 0.94, y: 0.52)
        try check(target.draggingEntered(first) == .copy && !badge.isHidden, "移出后从右侧重入")
        target.draggingEnded(first)
        try check(badge.isHidden && model.hoverCount == 0 && model.items.isEmpty && model.reception == nil,
                  "取消结束清理")
        locate(first, x: 0.01, y: 0.52)
        try check(target.draggingEntered(first) == .copy && !badge.isHidden, "从左侧直接进入")
        target.draggingExited(first)
        locate(first, x: 0.94, y: 0.52)
        try check(target.draggingEntered(first) == .copy, "取消后可再次接收")
        try await release(first, notice: "拖入 1 件 · 新增 1 项")
        try check(model.items.count == 1 && model.reception != nil && !model.running, "右侧释放触发接收")

        let third = scratch.appendingPathComponent("拖放第三项.png")
        try Data(contentsOf: photo).write(to: third)
        second.write([photo, input, third, URL(string: "https://example.invalid/")!])
        locate(second, x: 0.38, y: 0.03)
        try check(target.draggingEntered(second) == .copy && model.hoverCount == 3, "底部进入三件并过滤链接")
        target.draggingEnded(first)
        try check(!badge.isHidden && model.hoverCount == 3, "旧回调不清除新拖动")
        try snapshot("合成拖放-底部三件.png")
        try await release(second, notice: "拖入 3 件 · 新增 2 项")
        try check(model.items.count == 3 && model.reception != nil && !model.running, "排除重复并保留待转换")
        try check(target.draggingEntered(second) == .copy, "重复文件仍按拖入件数显示")
        try await release(second, notice: "拖入 3 件 · 新增 0 项")
        try check(model.reception == nil && model.items.count == 3, "全部重复无烟雾")

        let previousItems = model.items
        let previousOutput = model.outputFolder
        let fragment = scratch.appendingPathComponent("网页片段.HTM")
        let page = scratch.appendingPathComponent("本地网页.html")
        let badHTML = scratch.appendingPathComponent("无效网页.html")
        let resources = scratch.appendingPathComponent("网页资源", isDirectory: true)
        try FileManager.default.createDirectory(at: resources, withIntermediateDirectories: true)
        let css = """
            * { box-sizing: border-box }
            body { margin:0; font:22px sans-serif; color:#263550 }
            .top { display:flex; align-items:center; gap:22px; background:#1769ca; color:white;
                   height:112px; padding:0 36px; font-size:32px; font-weight:bold }
            .top img { width:44px; height:44px; border-radius:10px }
            .steps { display:flex; justify-content:space-between; margin:70px 12%; position:relative }
            .steps::before { content:""; position:absolute; top:13px; left:0; right:0;
                             height:8px; background:#24b899 }
            .steps b { position:relative; padding:0 14px; background:white; color:#16735d }
            .info { display:grid; grid-template-columns:repeat(3,1fr); text-align:center;
                    background:#f2f6fc; margin:0 32px; padding:36px 0; border-radius:14px }
            button { margin:36px 32px; padding:12px 32px; font:inherit; color:white;
                     background:#7052ba; border:0; border-radius:22px }
            @media print { .top { display:none } }
            """
        let imageData = try Data(contentsOf: photo)
        try imageData.write(to: resources.appendingPathComponent("标记.png"))
        try Data(css.utf8).write(to: resources.appendingPathComponent("样式.css"))
        func example(_ embedded: Bool) -> Data {
            let style = embedded ? "<style>\(css)</style>" : "<link rel='stylesheet' href='网页资源/样式.css'>"
            let logo = embedded ? "data:image/png;base64,\(imageData.base64EncodedString())" : "网页资源/标记.png"
            return Data("""
                \u{FEFF}<!doctype html><html><head>\(style)</head><body>
                <header class="top"><img src="\(logo)">示例工作台</header>
                <div class="steps"><b>录入</b><b>校验</b><b>完成</b></div>
                <form class="info"><label>甲列</label><label>乙列</label><label>丙列</label></form>
                <button type="button" onclick="alert(0)">查看详情</button>
                <p hidden>隐藏信息</p><script>document.body.innerText='脚本改写'</script>
                </body></html>
                """.utf8)
        }
        let fragmentData = example(true)
        let pageData = example(false)
        try fragmentData.write(to: fragment)
        try pageData.write(to: page)
        try Data([0, 255, 0]).write(to: badHTML)
        first.write([fragment, badHTML])
        locate(first, x: 0.99, y: 0.52)
        try check(target.draggingEntered(first) == .copy && model.hoverCount == 2, "HTM 与坏输入从右侧进入")
        try await release(first, notice: "拖入 2 件 · 新增 1 项")
        try check(model.notice.contains("不支持"), "拒绝无效 HTML")
        first.write([page, fragment])
        locate(first, x: 0.01, y: 0.48)
        try check(target.draggingEntered(first) == .copy && model.hoverCount == 2, "HTML 从左侧进入")
        try await release(first, notice: "拖入 2 件 · 新增 1 项")
        try check(model.notice.contains("重复") && !model.running, "识别重复 HTM，保持待转换")
        let dropped = Array(model.items.dropFirst(previousItems.count))
        try check(dropped.map { $0.source.source } == [".htm", ".html"] && dropped.allSatisfy {
            $0.target == ".pdf" && $0.source.formats.map(\.id) == [".pdf", ".txt"] &&
            !$0.source.contentsReason.isEmpty && $0.source.pageNumbersReason.isEmpty && $0.output == nil
        }, "HTML 目标与 PDF 能力")
        // Exercise the same load(urls) callback used after NSOpenPanel returns.
        let duplicates = await model.load([fragment, page])
        try check(duplicates == 0 && model.notice.contains("重复"), "两种入口共享去重")
        model.items.removeAll()
        let imported = await model.load([fragment, page])
        try check(imported == 2 && model.items.map(\.id) == dropped.map(\.id) && model.reception == nil,
                  "手选文件与拖放识别一致")
        model.outputFolder = scratch
        model.edit(dropped[0].id, pages: true)
        await model.runConversion { _ in }
        try check(model.items.allSatisfy { $0.output?.pathExtension == "pdf" }, model.notice)
        try await Task.sleep(for: .milliseconds(120))
        try snapshot("HTML-原生转换.png")
        for item in dropped { model.edit(item.id, target: ".txt") }
        await model.runConversion { _ in }
        let texts = try model.items.compactMap(\.output).map { try String(contentsOf: $0, encoding: .utf8) }
        try check(texts == Array(repeating: "示例工作台\n\n录入校验完成\n", count: 2), "HTML 纯文本正文")
        let unchanged = try Data(contentsOf: fragment) == fragmentData && Data(contentsOf: page) == pageData
        let resourcesUnchanged = try Data(contentsOf: resources.appendingPathComponent("标记.png")) == imageData &&
            Data(contentsOf: resources.appendingPathComponent("样式.css")) == Data(css.utf8)
        try check(unchanged && resourcesUnchanged, "HTML 原文件与配套 CSS 和图片")
        model.outputFolder = previousOutput
        model.items = previousItems
        print("PASS synthetic HTML: right .HTM, left .html, invalid, duplicate, picker load callback, PDF + TXT, originals")

        let folder = scratch.appendingPathComponent("拖放目录/子目录", isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try Data(contentsOf: photo).write(to: folder.appendingPathComponent("目录中的图片.png"))
        first.write([folder.deletingLastPathComponent()])
        locate(first, x: 0.33, y: 0.22)
        try check(target.draggingEntered(first) == .copy && model.hoverCount == 1, "文件夹按一件计数")
        try await release(first, notice: "拖入 1 件 · 新增 1 项")
        try check(model.items.last?.source.name == "目录中的图片.png" && !model.running, "窗口拖入目录后递归识别")

        first.write([URL(string: "https://example.invalid/")!])
        try check(target.draggingEntered(first).isEmpty && badge.isHidden, "纯网页链接拒收")
        first.draggingPasteboard.clearContents()
        first.draggingPasteboard.setString("synthetic text", forType: .string)
        try check(target.draggingEntered(first).isEmpty && badge.isHidden, "纯文本拒收")
        first.write([photo])
        first.draggingSourceOperationMask = .move
        try check(target.draggingEntered(first).isEmpty && model.hoverCount == 0, "不接收移动操作")
        first.draggingSourceOperationMask = .copy
        try check(target.draggingEntered(first) == .copy, "忙碌切换前悬停")
        model.scanning = true
        try await Task.sleep(for: .milliseconds(100))
        try check(badge.isHidden && model.hoverCount == 0 && target.draggingEntered(first).isEmpty, "忙碌失效与拒绝")
        model.scanning = false

        model.dragPreviewMode = .system
        try check(target.draggingEntered(second) == .copy && second.draggingFormation == .none &&
                  badge.isHidden, "系统模式入区即设置形成模式且无窗口卷")
        target.updateDraggingItemsForDrag(second)
        let systemItems = second.enumeratedItems
        try check(systemItems.count == 3 && systemItems.first?.imageComponentsProvider?().count == 1 &&
                  systemItems.dropFirst().allSatisfy { $0.imageComponentsProvider == nil },
                  "系统回调只为首项提供卷")
        target.draggingExited(second)

        model.reduced = true
        window.setContentSize(NSSize(width: 720, height: 525))
        try await Task.sleep(for: .milliseconds(120))
        locate(first, x: 0.98, y: 0.12)
        first.draggingFormation = .default
        try check(target.draggingEntered(first) == .copy && model.hoverCount == 1 &&
                  badge.isHidden && first.draggingFormation == .default, "窄窗减少动态只用固定提示")
        try await Task.sleep(for: .milliseconds(100))
        try snapshot("合成拖放-窄窗减少动态.png")
        target.draggingExited(first)
        model.dragPreviewMode = .window
        window.setContentSize(NSSize(width: 1040, height: 650))
        model.items.removeAll()
        model.notice = ""
        print("PASS synthetic drag callbacks: whole window, mode exclusivity, filter, cancel, reentry, busy, reduced motion, valid release and duplicates")
    }
}
