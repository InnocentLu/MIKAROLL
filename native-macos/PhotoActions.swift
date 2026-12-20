import AVFoundation
import SwiftUI
import AppKit

struct PhotoAction: Identifiable {
    enum Kind: String { case text = "提取文字", crop = "扫描文档…" }
    let id = UUID()
    let kind: Kind
    let owner: String
    let source: URL
    let folder: URL

    init(_ kind: Kind, item: QueueItem, output: URL?) {
        self.kind = kind
        owner = item.id
        source = URL(fileURLWithPath: item.source.path)
        folder = output ?? source.deletingLastPathComponent()
    }

    static func supports(_ ext: String) -> Bool {
        [".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".tiff", ".tif",
         ".bmp", ".gif", ".avif", ".ico"].contains(ext)
    }
}

private struct ScanTreatment: Equatable, Sendable {
    let style: ScanStyle
    let reduceBleed: Bool

    func render(_ image: CGImage, quad: PaperQuad) throws -> CGImage {
        try style.render(PhotoProcessing.corrected(image, quad: quad), reduceBleed: reduceBleed)
    }
}

@MainActor
private final class PhotoSession: ObservableObject {
    @Published var image: CGImage?
    @Published var quad = PaperQuad.full
    @Published var suggestion: PaperQuad?
    @Published var result = ""
    @Published var error = ""
    @Published var copied = false
    @Published var saving = false

    @Published var style = ScanStyle.enhanced
    @Published var format = ScanFormat.pdf
    @Published var confirming = false
    @Published var processed: CGImage?
    @Published var reduceBleed = false
    @Published var names: ExportPlan?
    var suggestedStem: String?
    var allowsBleed: Bool { style == .enhanced || style == .clean }

    func suggestName(_ action: PhotoAction) {
        let base = action.source.deletingPathExtension().lastPathComponent + "-裁边"
        var next = ExportPlan(folder: action.folder, file: base + "." + format.rawValue)
        var pool = ExportNames()
        try? next.suggest(using: &pool)
        let suggested = next.entries[0].stem
        if let old = names?.entries.first?.stem, old != suggestedStem { next.entries[0].stem = old }
        suggestedStem = suggested
        names = next
    }
    var treatment: ScanTreatment {
        ScanTreatment(style: style, reduceBleed: allowsBleed && reduceBleed)
    }
    var rendered: ScanTreatment?
    var initial: CGPoint?
}

struct PhotoActionSheet: View {
    let action: PhotoAction
    let saved: (URL) -> Void
    @Environment(\.dismiss) private var dismiss
    @StateObject private var session = PhotoSession()

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text(action.kind.rawValue).font(.title2.bold())
                Spacer()
                Text(action.source.lastPathComponent).foregroundStyle(.secondary)
                    .lineLimit(1).truncationMode(.middle)
            }
            if let image = session.image {
                VStack(spacing: 10) {
                    HStack {
                        Text(session.confirming ? "请检查笔迹和纸张边缘。" :
                              (session.suggestion == nil ? "请拖动四角框住纸张。" : "已找到纸张，拖动四角微调。"))
                        Spacer()
                        Button(session.confirming ? "调整四角" : "查看扫描效果") {
                            session.error = ""
                            session.processed = nil
                            session.confirming.toggle()
                        }
                    }
                    ZStack {
                        if !session.confirming {
                            PaperEditor(image: image, session: session)
                        } else if let result = session.processed {
                            Image(decorative: result, scale: 1).resizable().scaledToFit()
                        } else if session.error.isEmpty {
                            ProgressView("正在处理…")
                        } else { Color.clear }
                    }
                    .frame(height: min(420, max(210, (NSScreen.main?.visibleFrame.height ?? 750) - 426)))
                    .task(id: session.confirming ? session.treatment : nil) {
                        guard session.confirming else { return }
                        session.processed = nil
                        session.error = ""
                        let quad = session.quad, treatment = session.treatment
                        do {
                            try await Task.sleep(for: .milliseconds(80))
                            let result = try await Task.detached(priority: .userInitiated) {
                                try treatment.render(image, quad: quad)
                            }.value
                            if !Task.isCancelled && session.treatment == treatment && session.confirming {
                                session.rendered = treatment
                                session.processed = result
                            }
                        } catch { if !Task.isCancelled { session.error = error.localizedDescription } }
                    }
                    Picker("效果", selection: $session.style) {
                        ForEach(ScanStyle.allCases, id: \.self) { Text($0.rawValue).tag($0) }
                    }.pickerStyle(.segmented)
                    HStack(spacing: 20) {
                        Picker("格式", selection: $session.format) {
                            ForEach(ScanFormat.allCases, id: \.self) { Text($0.rawValue.uppercased()).tag($0) }
                        }.pickerStyle(.segmented)
                        if session.allowsBleed {
                            Toggle("轻度减淡透印", isOn: $session.reduceBleed)
                                .toggleStyle(.checkbox)
                                .help("仅减淡空白处的浅灰纹路。若淡笔迹受影响，请关闭。")
                        }
                    }
                    if let names = Binding($session.names) {
                        ExportFields(plan: names)
                    }
                }.disabled(session.saving)
                .onChange(of: session.format) { session.suggestName(action) }
                Text("保存到 " + action.folder.path).lineLimit(1).truncationMode(.middle)
                    .font(.callout).foregroundStyle(.secondary).help(action.folder.path)
            } else if !session.result.isEmpty {
                ScrollView {
                    Text(session.result).textSelection(.enabled).font(.body)
                        .frame(maxWidth: .infinity, alignment: .leading).padding(12)
                }
                .frame(height: 236)
                .background(.background, in: RoundedRectangle(cornerRadius: 12))
            } else if session.error.isEmpty {
                ProgressView(action.kind == .text ? "正在本机识别中英文…" : "正在查找纸张边缘…")
                    .frame(maxWidth: .infinity, minHeight: 120)
            }
            if !session.error.isEmpty {
                Text(session.error).foregroundStyle(.red).fixedSize(horizontal: false, vertical: true)
            }
            HStack {
                if session.image != nil && !session.confirming {
                    Button("重置") { session.quad = session.suggestion ?? .full; session.error = "" }
                    if session.suggestion != nil { Button("选整张") { session.quad = .full; session.error = "" } }
                }
                if session.copied { Label("已复制", systemImage: "checkmark").foregroundStyle(.secondary) }
                Spacer()
                Button(action.kind == .text ? "关闭" : "取消") { dismiss() }.keyboardShortcut(.cancelAction)
                if !session.result.isEmpty {
                    Button("复制全部") {
                        session.copied = PhotoProcessing.copyText(session.result, to: .general)
                        session.error = session.copied ? "" : "无法写入剪贴板，请选中文字后复制。"
                    }.keyboardShortcut(.defaultAction)
                } else if let image = session.image {
                    Button(session.saving ? "正在保存…" : "保存为 " + session.format.rawValue.uppercased()) { export(image) }
                        .keyboardShortcut(.defaultAction).disabled(!session.quad.valid ||
                            (session.confirming && (session.processed == nil || session.rendered != session.treatment)))
                }
            }
            .disabled(session.saving)
        }
        .padding(20).frame(width: action.kind == .text ? 490 : 640)
        .interactiveDismissDisabled(session.saving)
        .task { await prepare() }
    }

    private func prepare() async {
        let source = action.source
        do {
            if action.kind == .text {
                session.result = try await Task.detached(priority: .userInitiated) {
                    try PhotoProcessing.text(source)
                }.value
            } else {
                let (photo, detected) = try await Task.detached(priority: .userInitiated) {
                    let photo = try PhotoProcessing.load(source, forText: false)
                    return (photo, PhotoProcessing.suggest(photo))
                }.value
                session.suggestion = detected
                session.quad = detected ?? .full
                session.suggestName(action)
                session.image = photo
            }
        } catch { session.error = error.localizedDescription }
    }

    private func export(_ photo: CGImage) {
        guard !session.saving, let plan = session.names else { return }
        do { _ = try plan.destination() }
        catch { session.error = error.localizedDescription; return }
        session.saving = true
        session.error = ""
        let treatment = session.treatment, format = session.format
        let confirmed = session.confirming && session.rendered == treatment ? session.processed : nil
        let chosen = session.quad, file = action.source, folder = action.folder
        Task {
            do {
                let output = try await Task.detached(priority: .userInitiated) {
                    let page = try confirmed ?? treatment.render(photo, quad: chosen)
                    let stage = try ExportStage(for: folder)
                    let out = try PhotoProcessing.write(page, source: file, folder: stage.directory, format: format)
                    return try stage.publish(out, as: plan)
                }.value
                session.saving = false
                dismiss()
                saved(output)
            } catch {
                session.saving = false
                session.error = "未保存。" + error.localizedDescription
            }
        }
    }
}

private struct PaperEditor: View {
    let image: CGImage
    @ObservedObject var session: PhotoSession

    var body: some View {
        GeometryReader { space in
            let rect = AVMakeRect(aspectRatio: CGSize(width: image.width, height: image.height),
                                  insideRect: CGRect(origin: .zero, size: space.size).insetBy(dx: 16, dy: 16))
            let points = session.quad.corners.map { CGPoint(x: rect.minX + $0.x*rect.width, y: rect.minY + $0.y*rect.height) }
            let outline = Path { path in path.addLines(points); path.closeSubpath() }
            ZStack(alignment: .topLeading) {
                Image(decorative: image, scale: 1).resizable()
                    .frame(width: rect.width, height: rect.height)
                    .position(x: rect.midX, y: rect.midY)
                Path { path in path.addRect(rect); path.addPath(outline) }
                    .fill(.black.opacity(0.55), style: FillStyle(eoFill: true))
                outline.stroke(.white, lineWidth: 4)
                outline.stroke(.tint, lineWidth: 2)
                ForEach(0..<4, id: \.self) { i in
                    Circle().fill(.tint).overlay(Circle().stroke(.white, lineWidth: 2))
                        .frame(width: 16, height: 16).shadow(radius: 2)
                        .frame(width: 32, height: 32).contentShape(Rectangle())
                        .accessibilityLabel(["左上角","右上角","右下角","左下角"][i])
                        .gesture(DragGesture(minimumDistance: 0, coordinateSpace: .named("paper"))
                            .onChanged { drag in
                                let start = session.initial ?? session.quad.corners[i]
                                session.initial = start
                                session.quad.move(i, from: start, by: drag.translation, in: rect.size)
                            }.onEnded { _ in session.initial = nil })
                        .position(points[i])
                }
            }
            .frame(width: space.size.width, height: space.size.height, alignment: .topLeading)
            .coordinateSpace(name: "paper")
            .background(.black.opacity(0.08), in: RoundedRectangle(cornerRadius: 12))
        }
    }
}
