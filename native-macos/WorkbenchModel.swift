import AppKit
import Combine
import Foundation

struct QueueItem: Identifiable {
    let source: ScanRow
    var target: String
    var contents = false
    var pageNumbers = false
    var advanced: [String: Int] = [:]
    var controls: [ConversionControl] {
        source.formats.first(where: { $0.id == target })?.controls ?? []
    }
    var detail: String?
    var repairing: Bool { target == "repair" }
    var output: URL?
    var results: [OutputFile] = []
    var error: String?
    var id: String { source.id }

    init(source: ScanRow) {
        self.source = source
        target = source.target
    }
}

struct Reception {
    let at = Date()
    let point: CGPoint
}

enum DragPreviewMode: String, CaseIterable {
    case window = "窗口内跟随"
    case system = "系统预览"
}

@MainActor
final class WorkbenchModel: ObservableObject {
    @Published var items: [QueueItem] = []
    @Published var outputFolder: URL?
    @Published var expandedResults = Set<String>()
    @Published var renameAction: RenameAction?
    @Published var exportDraft: ConversionDraft?
    @Published var pdfAction: PDFAction?
    @Published var photoAction: PhotoAction?
    @Published var scanning = false
    @Published var running = false
    @Published var stopping = false
    @Published var progress = 0
    @Published var total = 0
    @Published var notice = ""
    @Published private(set) var hoverCount = 0
    @Published var dragPreviewMode: DragPreviewMode = .window
    @Published var waitingForDrop = false
    @Published var reception: Reception?
    @Published var done = false
    @Published var showingAppearance = false
    @Published var appearance: WindowMode {
        didSet {
            preferences?.set(appearance.rawValue, forKey: "windowMode")
            NSApp.appearance = appearance.nativeAppearance
        }
    }
    @Published var theme: ThemeColor {
        didSet { preferences?.set(theme.rawValue, forKey: "themeColor") }
    }
    @Published var reduced = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion

    let root: URL
    let engine: EngineBridge
    var quitPending = false
    private var generation = 0
    private var hoverOwner: UUID?
    private let preferences: UserDefaults?

    var busy: Bool { running || scanning }
    var startTitle: String {
        let pending = items.filter { $0.output == nil }
        let batch = pending.isEmpty ? items : pending
        guard batch.contains(where: \.repairing) else { return "开始转换" }
        return batch.allSatisfy(\.repairing) ? "开始修复" : "开始处理"
    }

    init(root: URL, preferences: UserDefaults? = nil) {
        self.root = root
        self.preferences = preferences
        appearance = WindowMode(rawValue: preferences?.string(forKey: "windowMode") ?? "") ?? .system
        theme = ThemeColor(rawValue: preferences?.string(forKey: "themeColor") ?? "") ?? .lavender
        engine = EngineBridge(root: root)
    }

    func remove(_ id: String) {
        guard !busy else { return }
        expandedResults.remove(id)
        items.removeAll { $0.id == id }
        notice = ""
        if items.isEmpty {
            done = false
            reception = nil
        }
    }

    func showDragHover(_ count: Int, owner: UUID) {
        hoverOwner = owner
        if hoverCount != count { hoverCount = count }
    }

    func clearDragHover(owner: UUID? = nil) {
        if let owner, hoverOwner != owner { return }
        hoverOwner = nil
        if hoverCount != 0 { hoverCount = 0 }
    }

    func chooseInput() {
        guard !busy else { return }
        let panel = NSOpenPanel()
        panel.prompt = "导入"
        panel.canChooseFiles = true
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = true
        if let window = NSApp.keyWindow {
            panel.beginSheetModal(for: window) { [weak self] result in
                guard result == .OK else { return }
                Task { await self?.load(panel.urls) }
            }
        }
    }

    func chooseOutput() {
        guard !busy, let window = NSApp.keyWindow else { return }
        let panel = NSOpenPanel()
        panel.prompt = "选择输出位置"
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.canCreateDirectories = true
        panel.directoryURL = outputFolder
        panel.beginSheetModal(for: window) { [weak self] result in
            if result == .OK { self?.outputFolder = panel.url }
        }
    }

    @discardableResult
    func load(_ urls: [URL], point: CGPoint? = nil) async -> Int {
        guard !busy, !urls.isEmpty else { return 0 }
        scanning = true
        clearDragHover()
        waitingForDrop = point != nil
        reception = nil
        generation += 1
        defer {
            scanning = false
            stopping = false
            waitingForDrop = false
            finishQuit()
        }
        notice = "正在识别文件…"
        do {
            let reply = try await engine.execute(.init(operation: "scan", paths: urls.map(\.path),
                                                       existing: items.map(\.id)))
            let rows = reply.rows ?? []
            items.append(contentsOf: rows.map(QueueItem.init))
            let added = rows.count
            let warnings = reply.warnings?.labels ?? []
            let prefix = point == nil ? "新增 \(added) 项" : "拖入 \(urls.count) 件 · 新增 \(added) 项"
            notice = ([prefix] + warnings).joined(separator: " · ")
            if added > 0 {
                done = false
                if let point, !reduced {
                    reception = Reception(point: point)
                    let round = generation
                    Task { @MainActor [weak self] in
                        try? await Task.sleep(for: .milliseconds(900))
                        if self?.generation == round { self?.reception = nil }
                    }
                }
            }
            return added
        } catch is CancellationError {
            notice = "导入已停止"
            return 0
        } catch {
            notice = error.localizedDescription
            return 0
        }
    }

    private var batchIndices: [Int] {
        let pending = items.indices.filter { items[$0].output == nil }
        return pending.isEmpty ? Array(items.indices) : pending
    }

    private func convert(_ item: QueueItem, into folder: URL) async throws -> BridgeReply {
        try await engine.execute(.init(operation: "convert", path: item.source.path,
            folder: folder.path, target: item.target,
            contents: item.target == ".pdf" && item.contents,
            pageNumbers: item.target == ".pdf" && item.pageNumbers,
            source: item.source.source, advanced: item.advanced))
    }

    func start() {
        guard !busy, exportDraft == nil else { return }
        Task { await prepareExports() }
    }

    // For variable-length exports ask the actual engine once, keeping its output
    // private until confirmation. Fixed-format tasks wait for user confirmation.
    func prepareExports() async {
        guard !busy, exportDraft == nil, !items.isEmpty else { return }
        let draft = ConversionDraft()
        var names = ExportNames()
        let batch = batchIndices
        running = true
        stopping = false
        clearDragHover()
        reception = nil
        total = batch.count
        progress = 0
        defer {
            running = false
            stopping = false
            finishQuit()
        }
        for index in batch {
            let item = items[index]
            let source = URL(fileURLWithPath: item.source.path)
            let folder = outputFolder ?? source.deletingLastPathComponent()
            do {
                let multiple = ([".png", ".jpg"].contains(item.target) &&
                    [".pdf", ".ppt", ".pptx", ".key"].contains(item.source.source)) ||
                    (item.target == ".csv" && item.source.source != ".json") || item.target == ".md"
                var plan: ExportPlan
                var prepared: (ExportStage, BridgeReply)?
                if multiple {
                    notice = "正在准备输出清单 · " + item.source.name
                    let stage = try ExportStage(for: folder)
                    let reply = try await convert(item, into: stage.directory)
                    guard let result = reply.output else { throw EngineError(detail: "未生成可保存的文件。") }
                    plan = try stage.plan(for: URL(fileURLWithPath: result), folder: folder)
                    prepared = (stage, reply)
                } else {
                    let suffix = item.repairing ? "_修复" + item.source.source :
                        (item.target == ".long.png" ? "_长图.png" : item.target)
                    plan = ExportPlan(folder: folder, file: source.deletingPathExtension().lastPathComponent + suffix)
                }
                try plan.suggest(using: &names)
                draft.exports.append(.init(id: item.id, input: item.source.name, plan: plan, prepared: prepared))
            } catch is CancellationError {
                stopping = true
            } catch {
                items[index].error = error.localizedDescription
                draft.failures[item.id] = error.localizedDescription
            }
            if stopping { notice = "已停止，未保存文件"; return }
        }
        if draft.exports.isEmpty {
            done = false
            notice = "没有可保存的文件，请检查文件行中的提示。"
        } else {
            notice = "请确认文件名"
            exportDraft = draft
        }
    }

    func stop() {
        guard busy else { return }
        stopping = true
        engine.cancel()
    }

    func runConversion(draft: ConversionDraft? = nil, reveal: ([URL]) -> Void = { NSWorkspace.shared.activateFileViewerSelecting($0) }) async {
        guard !busy, !items.isEmpty else { return }
        let batch = batchIndices
        defer { draft?.discardPrepared() }
        let plans = Dictionary(uniqueKeysWithValues: (draft?.exports ?? []).map { ($0.id, $0) })
        running = true
        stopping = false
        clearDragHover()
        reception = nil
        generation += 1
        done = false
        progress = 0
        total = batch.count
        var outputs: [URL] = []
        var failed = 0
        for index in batch {
            if stopping { break }
            let item = items[index]
            let folder = outputFolder ?? URL(fileURLWithPath: item.source.path).deletingLastPathComponent()
            notice = (item.repairing ? "正在修复 " : "正在转换 ") + item.source.name
            items[index].error = nil
            items[index].detail = nil
            do {
                let reply: BridgeReply
                let result: URL
                if let draft {
                    guard let choice = plans[item.id] else {
                        throw EngineError(detail: draft.failures[item.id] ?? "文件清单已变化，请重新确认。")
                    }
                    let stage: ExportStage
                    if let prepared = choice.prepared {
                        (stage, reply) = prepared
                    } else {
                        stage = try ExportStage(for: choice.plan.folder)
                        reply = try await convert(item, into: stage.directory)
                    }
                    guard !stopping else { throw CancellationError() }
                    guard let output = reply.output else { throw EngineError(detail: "缺少输出文件位置。") }
                    result = try stage.publish(URL(fileURLWithPath: output), as: choice.plan)
                } else {
                    reply = try await convert(item, into: folder)
                    guard let output = reply.output else { throw EngineError(detail: "缺少输出文件位置。") }
                    result = URL(fileURLWithPath: output)
                }
                items[index].output = result
                record(result, owner: item.id)
                items[index].detail = reply.detail
                outputs.append(result)
            } catch is CancellationError {
                stopping = true
                break
            } catch {
                items[index].output = nil
                items[index].error = error.localizedDescription
                failed += 1
            }
            progress += 1
        }
        notice = stopping ? "已停止 · 已完成 \(outputs.count) 项" : "已完成 \(outputs.count) 项 · 失败 \(failed) 项"
        done = !outputs.isEmpty && failed == 0 && !stopping
        let shouldReveal = !stopping && !quitPending && !outputs.isEmpty
        running = false
        stopping = false
        // A single Finder request preserves multi-selection, including numbered
        // files and folders returned by the engine for this batch only.
        if shouldReveal { reveal(outputs) }
        finishQuit()
    }

    func edit(_ id: String, target: String? = nil, contents: Bool? = nil, pages: Bool? = nil,
              advanced: [String: Int]? = nil) {
        guard !busy, let i = items.firstIndex(where: { $0.id == id }) else { return }
        if let target, target != items[i].target {
            items[i].target = target
            items[i].advanced = [:]
        }
        if let advanced { items[i].advanced = advanced }
        if let contents { items[i].contents = contents }
        if let pages { items[i].pageNumbers = pages }
        items[i].output = nil
        items[i].detail = nil
        items[i].error = nil
        done = false
    }

    func finishQuit() {
        if quitPending && !busy {
            quitPending = false
            NSApp.reply(toApplicationShouldTerminate: true)
        }
    }
}
