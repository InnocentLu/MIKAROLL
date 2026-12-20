import SwiftUI
import AppKit

enum PDFTool: String, CaseIterable, Identifiable {
    case merge, extract, split, rotate, compress
    var id: String { rawValue }
    var title: String {
        switch self {
        case .merge: "合并 PDF"
        case .extract: "提取页面"
        case .split: "拆分"
        case .rotate: "旋转"
        case .compress: "压缩"
        }
    }
    var button: String {
        switch self {
        case .merge: "合并并保存"
        case .extract: "提取并保存"
        case .split: "拆分并保存"
        case .rotate: "旋转并保存"
        case .compress: "压缩并保存"
        }
    }
}

struct PDFAction: Identifiable {
    let id = UUID()
    let tool: PDFTool
    let owner: String
    let source: URL
    let folder: URL
    let files: [URL]

    @MainActor init(tool: PDFTool, item: QueueItem, model: WorkbenchModel) {
        self.tool = tool
        owner = item.id
        source = URL(fileURLWithPath: item.source.path)
        folder = model.outputFolder ?? source.deletingLastPathComponent()
        files = model.items.filter { $0.source.source == ".pdf" }.map { URL(fileURLWithPath: $0.source.path) }
    }
}

struct PDFOrder {
    var files: [URL]
    var selected: Set<URL>
    var included: [URL] { files.filter(selected.contains) }

    static let pitch: CGFloat = 46

    mutating func drag(_ file: URL, translation: CGFloat) {
        guard let old = files.firstIndex(of: file), translation.isFinite else { return }
        let displacement = Int((translation / Self.pitch).rounded())
        move(file, to: min(files.count - 1, max(0, old + displacement)))
    }

    mutating func move(_ file: URL, to index: Int) {
        guard let old = files.firstIndex(of: file), files.indices.contains(index), index != old else { return }
        files.remove(at: old)
        files.insert(file, at: index)
    }
}

private struct PDFInput: Equatable {
    let paths: [String]
    let selection: String
    let every: Int?
    let allPages: Bool
    let angle: Int
    let smaller: Bool
}

@MainActor
private final class PDFSession: ObservableObject {
    @Published var order: PDFOrder
    @Published var selection = ""
    @Published var byInterval = true
    @Published var interval = "1"
    @Published var allPages = true
    @Published var angle = 90
    @Published var smaller = false
    @Published var compression: BridgeReply?
    @Published var accepted = false
    @Published var plan: BridgeReply?
    @Published var checked: PDFInput?
    @Published var names: ExportPlan?
    private var previousParts: [String]?

    private func updateNames(_ response: BridgeReply) throws {
        guard response.problem == nil else { return }
        if names != nil && response.partNames == previousParts { return }
        let base = action.source.deletingPathExtension().lastPathComponent
        var plan: ExportPlan
        if let parts = response.partNames {
            plan = ExportPlan(folder: action.folder, container: base + "_拆分", files: parts)
        } else {
            let label: String
            switch action.tool {
            case .merge: label = "合并"
            case .extract: label = "提取"
            case .rotate: label = "旋转"
            case .compress: label = "压缩"
            case .split: throw EngineError(detail: "没有读取到拆分的页段。")
            }
            plan = ExportPlan(folder: action.folder, file: base + "_" + label + ".pdf")
        }
        var pool = ExportNames()
        try plan.suggest(using: &pool)
        previousParts = response.partNames
        names = plan
    }
    @Published var error = ""
    @Published var saving = false
    let action: PDFAction
    let engine: EngineBridge

    init(_ action: PDFAction, root: URL) {
        self.action = action
        order = PDFOrder(files: action.files, selected: [action.source])
        engine = EngineBridge(root: root)
    }

    var input: PDFInput {
        PDFInput(paths: action.tool == .merge ? order.included.map(\.path) : [action.source.path],
                 selection: selection,
                 every: action.tool == .split && byInterval ? (Int(interval) ?? 0) : nil,
                 allPages: allPages, angle: angle, smaller: smaller)
    }
    var ready: Bool {
        checked == input && plan != nil && plan?.problem == nil &&
        (plan?.signed != true || accepted) && !saving
    }
    func request(_ fields: PDFInput, plan: Bool) -> BridgeRequest {
        BridgeRequest(operation: "pdf", paths: fields.paths, folder: action.folder.path,
                      pdfTool: action.tool.rawValue, selection: fields.selection, plan: plan,
                      acceptSignatureLoss: accepted, every: fields.every,
                      allPages: fields.allPages, angle: fields.angle, smaller: fields.smaller)
    }

    func inspect(_ fields: PDFInput) async {
        checked = nil
        compression = nil
        accepted = false
        error = ""
        if fields.paths.isEmpty {
            error = "请至少选择两份 PDF。"
            return
        }
        do {
            try await Task.sleep(for: .milliseconds(140))
            let response = try await engine.execute(request(fields, plan: true))
            guard !Task.isCancelled, fields == input else { return }
            try updateNames(response)
            plan = response
            checked = fields
        } catch {
            if !Task.isCancelled, fields == input { self.error = error.localizedDescription }
        }
    }
}

struct PDFToolSheet: View {
    @StateObject private var session: PDFSession
    @GestureState private var drag: (file: URL, dy: CGFloat)?
    @Environment(\.dismiss) private var dismiss
    let saved: (URL) -> Void

    init(action: PDFAction, root: URL, saved: @escaping (URL) -> Void) {
        _session = StateObject(wrappedValue: PDFSession(action, root: root))
        self.saved = saved
    }

    var body: some View {
        let action = session.action
        let fields = session.input
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                Text(action.tool.title).font(.title2.bold())
                Spacer()
                if action.tool != .merge {
                    Text(action.source.lastPathComponent).lineLimit(1).truncationMode(.middle)
                    if let total = session.plan?.pageCount { Text("共 \(total) 页").foregroundStyle(.secondary) }
                }
            }
            Group {
                switch action.tool {
                case .merge: mergeList
                case .extract: pages("页码", hint: "例如 2-5, 9")
                case .split:
                    Picker("拆分方式", selection: $session.byInterval) {
                        Text("每隔几页").tag(true)
                        Text("按页段").tag(false)
                    }.pickerStyle(.segmented)
                    if session.byInterval {
                        HStack {
                            Text("每")
                            TextField("页数", text: $session.interval).frame(width: 72)
                                .textFieldStyle(.roundedBorder).accessibilityLabel("每份页数")
                            Text("页一份，剩余页单独保存")
                        }
                    } else {
                        pages("页段", hint: "例如 1-3, 4-8, 9")
                        Text("每段单独保存，只导出填写的页段。").foregroundStyle(.secondary)
                    }
                case .rotate:
                    Picker("范围", selection: $session.allPages) {
                        Text("全部页面").tag(true)
                        Text("指定页面").tag(false)
                    }.pickerStyle(.segmented)
                    if !session.allPages { pages("页码", hint: "例如 2-5, 9") }
                    Picker("方向", selection: $session.angle) {
                        Text("左转 90°").tag(-90)
                        Text("右转 90°").tag(90)
                    }.pickerStyle(.segmented)
                case .compress:
                    Picker("压缩方式", selection: $session.smaller) {
                        Text("保留清晰度").tag(false)
                        Text("更小体积").tag(true)
                    }.pickerStyle(.segmented)
                    if let before = session.plan?.beforeBytes {
                        Text("原文件 " + bytes(before)).monospacedDigit()
                    }
                }
            }.disabled(session.saving)
            if session.checked == fields, let report = session.compression, let after = report.afterBytes {
                Text("处理后 " + bytes(after)).monospacedDigit()
                Text(report.detail ?? "").fontWeight(.medium)
            } else if session.checked == fields, let plan = session.plan {
                if let problem = plan.problem {
                    Text(problem).foregroundStyle(.secondary)
                } else if let detail = plan.detail {
                    ViewThatFits(in: .vertical) {
                        Text(detail).fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                        ScrollView { Text(detail).textSelection(.enabled) }.frame(height: 78)
                    }.frame(maxHeight: 80, alignment: .topLeading).fixedSize(horizontal: false, vertical: true)
                }
                if plan.signed == true {
                    Toggle("我知道新文件不能沿用原件的数字签名状态", isOn: $session.accepted)
                        .toggleStyle(.checkbox).disabled(session.saving)
                }
            } else if session.error.isEmpty {
                Text("正在检查文件…").foregroundStyle(.secondary)
            }
            if session.checked == fields, session.plan?.problem == nil, session.compression == nil,
               let names = Binding($session.names) {
                if names.wrappedValue.entries.count > 3 {
                    ScrollView { ExportFields(plan: names).padding(3) }.frame(height: 148).disabled(session.saving)
                } else {
                    ExportFields(plan: names).disabled(session.saving)
                }
            }
            if !session.error.isEmpty {
                Text(session.error).foregroundStyle(.red).fixedSize(horizontal: false, vertical: true)
            }
            Text("保存到 " + action.folder.path).lineLimit(1).truncationMode(.middle)
                .font(.callout).foregroundStyle(.secondary).help(action.folder.path)
            HStack {
                Spacer()
                if session.compression != nil {
                    Button("完成") { dismiss() }.keyboardShortcut(.defaultAction)
                } else {
                    Button("取消") { dismiss() }.keyboardShortcut(.cancelAction).disabled(session.saving)
                    Button(session.saving ? "正在处理…" : action.tool.button, action: save)
                        .keyboardShortcut(.defaultAction).disabled(!session.ready)
                }
            }
        }
        .padding(22).frame(width: 500)
        .interactiveDismissDisabled(session.saving)
        .task(id: fields) { await session.inspect(fields) }
    }

    private func bytes(_ size: Int64) -> String {
        let formatted = ByteCountFormatter.string(fromByteCount: size, countStyle: .file)
        return formatted + "（" + String(size) + " 字节）"
    }

    private func pages(_ title: String, hint: String) -> some View {
        HStack {
            Text(title)
            TextField(hint, text: $session.selection).textFieldStyle(.roundedBorder)
                .accessibilityLabel(title)
        }
    }

    private var mergeList: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("勾选要合并的文件，拖动文件名或点箭头调整顺序。").foregroundStyle(.secondary)
            ScrollView {
                VStack(spacing: 2) {
                    ForEach(Array(session.order.files.enumerated()), id: \.element) { index, file in
                        mergeRow(file, index: index)
                            .offset(y: drag?.file == file ? drag?.dy ?? 0 : 0)
                            .zIndex(drag?.file == file ? 1 : 0)
                    }
                }
            }
            .coordinateSpace(name: "pdfOrder")
            .frame(height: CGFloat(min(session.order.files.count, 5)) * PDFOrder.pitch)
        }
    }

    private func mergeRow(_ file: URL, index: Int) -> some View {
        let selected = session.order.selected.contains(file)
        let name = file.lastPathComponent
        return HStack(spacing: 10) {
            Toggle(name, isOn: Binding(get: { session.order.selected.contains(file) }, set: { include in
                if include { session.order.selected.insert(file) }
                else { session.order.selected.remove(file) }
            })).labelsHidden().toggleStyle(.checkbox).accessibilityLabel(name)
            Text(String(format: "%02d", index+1)).monospacedDigit().foregroundStyle(.secondary)
            HStack {
                Image(systemName: "line.3.horizontal").foregroundStyle(.secondary)
                Text(name).lineLimit(1).truncationMode(.middle)
                Spacer(minLength: 0)
            }
            .help(file.path)
            .frame(height: PDFOrder.pitch - 2)
            .contentShape(Rectangle())
            .highPriorityGesture(DragGesture(minimumDistance: 4, coordinateSpace: .named("pdfOrder"))
                .updating($drag) { value, state, _ in state = (file, value.translation.height) }
                .onEnded { value in
                    session.order.drag(file, translation: value.translation.height)
                })
            Button { session.order.move(file, to: index-1) } label: { Image(systemName: "chevron.up") }
                .disabled(index == 0).accessibilityLabel("上移 " + name)
            Button { session.order.move(file, to: index+1) } label: { Image(systemName: "chevron.down") }
                .disabled(index+1 == session.order.files.count).accessibilityLabel("下移 " + name)
        }
        .buttonStyle(.borderless).padding(.horizontal, 10).frame(height: 44)
        .background(.tint.opacity(selected ? 0.10 : 0.025), in: RoundedRectangle(cornerRadius: 10))
        .contentShape(Rectangle())
        .background(.background.opacity(drag?.file == file ? 1 : 0), in: RoundedRectangle(cornerRadius: 10))
    }

    private func save() {
        guard session.ready, let plan = session.names else { return }
        do { _ = try plan.destination() }
        catch { session.error = error.localizedDescription; return }
        session.error = ""
        session.saving = true
        var request = session.request(session.input, plan: false)
        Task {
            defer { session.saving = false }
            do {
                let stage = try ExportStage(for: plan.folder)
                request.folder = stage.directory.path
                let result = try await session.engine.execute(request)
                let output = try result.output.map { path in
                    let file = URL(fileURLWithPath: path)
                    if plan.container != nil {
                        let actual = try stage.plan(for: file, folder: plan.folder)
                        guard actual.entries.map(\.original) == plan.entries.map(\.original) else {
                            throw EngineError(detail: "页段发生变化，请重新确认。")
                        }
                    }
                    return try stage.publish(file, as: plan)
                }
                if session.action.tool == .compress {
                    session.compression = result
                    if let output { saved(output) }
                    return
                }
                guard let output else { throw EngineError(detail: "没有生成文件。") }
                dismiss()
                saved(output)
            } catch { session.error = error.localizedDescription }
        }
    }
}
