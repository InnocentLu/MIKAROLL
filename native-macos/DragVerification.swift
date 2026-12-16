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
