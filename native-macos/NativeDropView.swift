import AppKit

@MainActor
final class WindowDragFeedback: NSImageView {
    private var owner: UUID?

    init() {
        super.init(frame: .zero)
        isHidden = true
        imageScaling = .scaleNone
        setAccessibilityElement(false)
    }

    required init?(coder: NSCoder) { nil }

    override func hitTest(_ point: NSPoint) -> NSView? { nil }

    func show(_ badge: NSImage, owner: UUID, location: NSPoint) {
        guard let host = superview else { return }
        let pointer = host.convert(location, from: nil)
        let size = badge.size
        let limits = host.bounds.insetBy(dx: 8, dy: 8)
        let x = pointer.x + 16 + size.width <= limits.maxX ? pointer.x + 16 : pointer.x - 16 - size.width
        let y = pointer.y - size.height + 12
        frame = NSRect(x: max(limits.minX, min(x, limits.maxX - size.width)),
                       y: max(limits.minY, min(y, limits.maxY - size.height)),
                       width: size.width, height: size.height)
        if image !== badge { image = badge }
        self.owner = owner
        isHidden = false
    }

    func hide(owner: UUID) {
        guard self.owner == owner else { return }
        self.owner = nil
        isHidden = true
        image = nil
    }
}

@MainActor
final class FileDropTarget: NSView {
    private weak var model: WorkbenchModel?
    private weak var feedback: WindowDragFeedback?
    private let roll: NSImage
    private var drag: Drag?
    private static let options: [NSPasteboard.ReadingOptionKey: Any] = [.urlReadingFileURLsOnly: true]
    private static let tracing = ProcessInfo.processInfo.environment["MIKAROLL_DRAG_DEBUG"] == "1"

    private final class Drag {
        let owner = UUID()
        let sequence: Int
        let count: Int
        let mode: DragPreviewMode
        let reduced: Bool
        let badge: NSImage
        var loggedProvider = false

        init(sequence: Int, count: Int, mode: DragPreviewMode, reduced: Bool, badge: NSImage) {
            self.sequence = sequence
            self.count = count
            self.mode = mode
            self.reduced = reduced
            self.badge = badge
        }
    }

    init(model: WorkbenchModel, roll: NSImage, feedback: WindowDragFeedback) {
        self.model = model
        self.feedback = feedback
        self.roll = roll
        super.init(frame: .zero)
        registerForDraggedTypes([.fileURL])
    }

    required init?(coder: NSCoder) { nil }

    static func fileURLs(in board: NSPasteboard) -> [URL] {
        let entries = board.readObjects(forClasses: [NSURL.self], options: options) ?? []
        return entries.compactMap {
            guard let entry = $0 as? NSURL, entry.isFileURL,
                  entry.host?.isEmpty != false || entry.host == "localhost",
                  entry.path?.hasPrefix("/") == true else { return nil }
            return entry as URL
        }
    }

    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation {
        clear()
        guard let model, !model.busy, window != nil, window?.attachedSheet == nil else { return [] }
        let count = Self.fileURLs(in: sender.draggingPasteboard).count
        let sequence = sender.draggingSequenceNumber
        Self.trace(sequence, "entered urls=\(count) mode=\(model.dragPreviewMode.rawValue) reduced=\(model.reduced) copy=\(sender.draggingSourceOperationMask.contains(.copy))")
        guard count > 0 else { return [] }
        drag = Drag(sequence: sequence, count: count, mode: model.dragPreviewMode,
                   reduced: model.reduced, badge: makeBadge(count: count))
        return draggingUpdated(sender)
    }

    override func draggingUpdated(_ sender: NSDraggingInfo) -> NSDragOperation {
        guard let drag, drag.sequence == sender.draggingSequenceNumber else { return [] }
        guard let model, accepted(sender) else {
            feedback?.hide(owner: drag.owner)
            model?.clearDragHover(owner: drag.owner)
            return []
        }
        if drag.mode == .system && !drag.reduced {
            if sender.draggingFormation != .none { sender.draggingFormation = .none }
        } else if !drag.reduced {
            feedback?.show(drag.badge, owner: drag.owner, location: sender.draggingLocation)
        }
        model.showDragHover(drag.count, owner: drag.owner)
        return .copy
    }

    override func draggingExited(_ sender: NSDraggingInfo?) { clear(sequence: sender?.draggingSequenceNumber) }
    override func draggingEnded(_ sender: NSDraggingInfo) { clear(sequence: sender.draggingSequenceNumber) }
    override func concludeDragOperation(_ sender: NSDraggingInfo?) { clear(sequence: sender?.draggingSequenceNumber) }

    override func prepareForDragOperation(_ sender: NSDraggingInfo) -> Bool {
        guard accepted(sender) else { return false }
        sender.animatesToDestination = false
        return true
    }

    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        let sequence = sender.draggingSequenceNumber
        guard accepted(sender), let host = window?.contentView, let model else {
            Self.trace(sequence, "release rejected")
            clear(sequence: sequence)
            return false
        }
        let files = Self.fileURLs(in: sender.draggingPasteboard)
        let local = host.convert(sender.draggingLocation, from: nil)
        let point = CGPoint(x: local.x - host.bounds.minX,
                            y: host.isFlipped ? local.y - host.bounds.minY : host.bounds.maxY - local.y)
        clear(sequence: sequence)
        Self.trace(sequence, "released urls=\(files.count)")
        guard !files.isEmpty else { return false }
        Task {
            let added = await model.load(files, point: point)
            Self.trace(sequence, "added=\(added)")
        }
        return true
    }

    override func updateDraggingItemsForDrag(_ sender: NSDraggingInfo?) {
        guard let sender, let drag, drag.mode == .system, !drag.reduced, accepted(sender) else { return }
        let badge = drag.badge
        if sender.draggingFormation != .none { sender.draggingFormation = .none }
        let point = convert(sender.draggingLocation, from: nil)
        var enumerated = 0
        sender.enumerateDraggingItems(options: [], for: self, classes: [NSURL.self],
                                      searchOptions: Self.options) { item, _, _ in
            enumerated += 1
            if enumerated == 1 {
                item.draggingFrame = NSRect(x: point.x - 12, y: point.y - 76,
                                            width: badge.size.width, height: badge.size.height)
                item.imageComponentsProvider = {
                    if !drag.loggedProvider {
                        drag.loggedProvider = true
                        Self.trace(drag.sequence, "system provider requested")
                    }
                    let component = NSDraggingImageComponent(key: .icon)
                    component.contents = badge
                    component.frame = NSRect(origin: .zero, size: badge.size)
                    return [component]
                }
            } else {
                item.imageComponentsProvider = nil
            }
        }
        Self.trace(drag.sequence, "system callback enumerated=\(enumerated)")
    }

    func invalidateIfNeeded() {
        if let drag, !settingsMatch(drag) { clear(deferHover: true) }
    }

    override func viewWillMove(toWindow newWindow: NSWindow?) {
        if newWindow == nil { clear(deferHover: true) }
        super.viewWillMove(toWindow: newWindow)
    }

    private func clear(sequence: Int? = nil, deferHover: Bool = false) {
        guard let drag, sequence == nil || sequence == drag.sequence else { return }
        self.drag = nil
        feedback?.hide(owner: drag.owner)
        if deferHover {
            Task { @MainActor [weak model] in model?.clearDragHover(owner: drag.owner) }
        } else {
            model?.clearDragHover(owner: drag.owner)
        }
        Self.trace(drag.sequence, "cleared")
    }

    private func settingsMatch(_ drag: Drag) -> Bool {
        guard let model, let window, window.attachedSheet == nil else { return false }
        return !model.busy && model.dragPreviewMode == drag.mode && model.reduced == drag.reduced
    }

    private func accepted(_ sender: NSDraggingInfo) -> Bool {
        guard let drag, drag.sequence == sender.draggingSequenceNumber, settingsMatch(drag),
              sender.draggingSourceOperationMask.contains(.copy) else { return false }
        return bounds.contains(convert(sender.draggingLocation, from: nil))
    }

    private static func trace(_ sequence: Int, _ event: @autoclosure () -> String) {
        guard tracing else { return }
        FileHandle.standardError.write(Data("drag[\(sequence)] \(event())\n".utf8))
    }

    private func makeBadge(count: Int) -> NSImage {
        NSImage(size: NSSize(width: 108, height: 88), flipped: false) { [roll] bounds in
            let height = min(61, 96 * roll.size.height / roll.size.width)
            let width = height * roll.size.width / roll.size.height
            roll.draw(in: NSRect(x: (bounds.width - width) / 2, y: 24, width: width, height: height))
            let label = "\(count) 个文件" as NSString
            let style: [NSAttributedString.Key: Any] = [
                .font: NSFont.systemFont(ofSize: 13, weight: .semibold), .foregroundColor: NSColor.labelColor,
            ]
            let widthLabel = label.size(withAttributes: style).width
            let x = (bounds.width - widthLabel) / 2
            NSColor.windowBackgroundColor.setFill()
            NSBezierPath(roundedRect: NSRect(x: x - 8, y: 2, width: widthLabel + 16, height: 21),
                         xRadius: 10, yRadius: 10).fill()
            label.draw(at: NSPoint(x: x, y: 5), withAttributes: style)
            return true
        }
    }
}
