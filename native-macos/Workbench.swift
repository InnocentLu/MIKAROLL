import AppKit
import SwiftUI

struct Workbench: View {
    @ObservedObject var model: WorkbenchModel
    let art: MikaArt
    let invalidateDrag: () -> Void
    @Environment(\.colorScheme) private var scheme

    private var accent: Color { model.theme.accent(scheme) }

    var body: some View {
        ZStack {
            GeometryReader { metrics in
                let compact = metrics.size.width < 850 || metrics.size.height < 580
                let margin: CGFloat = compact ? 20 : 28
                VStack(spacing: compact ? 16 : 24) {
                    HStack {
                        Text("MikaRoll")
                            .font(.system(size: compact ? 25 : 29, weight: .bold))
                            .accessibilityAddTraits(.isHeader)
                        Spacer()
                        AppearanceButton(model: model)
                    }
                    HStack(spacing: margin) {
                        workspace
                        activity.frame(width: (metrics.size.width - 2 * margin) * 0.40)
                    }
                    footer
                }
                .padding(.horizontal, margin)
                .padding(.top, compact ? 16 : 22)
                .padding(.bottom, compact ? 14 : 20)
            }
            if let reception = model.reception, !model.reduced {
                TimelineView(.animation(minimumInterval: 1 / 30)) { context in
                    let fraction = context.date.timeIntervalSince(reception.at) / 0.43
                    if (0..<1).contains(fraction) {
                        Canvas { drawing, _ in
                            for i in 0..<7 {
                                let angle = Double(i) * .pi * 2 / 7
                                let travel = 7 + Double(18 + i % 3 * 4) * fraction
                                let radius = 4 + Double(6 + i % 3) * fraction
                                let x = reception.point.x + cos(angle) * travel
                                let y = reception.point.y + sin(angle) * travel - 7 * fraction
                                let bounds = CGRect(x: x - radius, y: y - radius,
                                                    width: radius * 2, height: radius * 2)
                                drawing.fill(Path(ellipseIn: bounds), with: .color(
                                    Color(hue: 0.74, saturation: 0.13, brightness: 1)
                                        .opacity(0.78 * pow(1 - fraction, 1.4))))
                            }
                        }
                        .blur(radius: 2)
                    }
                }
                .allowsHitTesting(false)
                .accessibilityHidden(true)
            }
        }
        .background {
            (scheme == .dark ? Color(white: 0.105) : Color.white)
                .overlay(accent.opacity(scheme == .dark ? 0.035 : 0.019))
        }
        .tint(accent)
        .sheet(item: $model.exportDraft) { draft in
            ConversionNamesSheet(draft: draft, model: model).tint(accent)
        }
        .sheet(item: $model.renameAction) { action in
            RenameSheet(action: action, model: model).tint(accent)
        }
        .sheet(item: $model.pdfAction) { action in
            PDFToolSheet(action: action, root: model.root) { output in
                model.notice = "已保存 " + output.lastPathComponent
                model.record(output, owner: action.owner)
                NSWorkspace.shared.activateFileViewerSelecting([output])
            }.tint(accent)
        }
        .sheet(item: $model.photoAction) { action in
            PhotoActionSheet(action: action) { output in
                model.notice = "已生成 " + output.lastPathComponent
                model.record(output, owner: action.owner)
                NSWorkspace.shared.activateFileViewerSelecting([output])
            }.tint(accent)
        }
        .onChange(of: model.busy) { invalidateDrag() }
        .onChange(of: model.reduced) { invalidateDrag() }
        .onChange(of: model.dragPreviewMode) { invalidateDrag() }
    }

    private var workspace: some View {
        GeometryReader { bounds in
            let height = bounds.size.height
            let reserved = model.items.reduce(CGFloat(16)) { height, item in
                let n = item.results.count
                let rows = n > 1 ? 1 + (model.expandedResults.contains(item.id) ? n : 0) : n
                return height + 62 + CGFloat(rows) * 32
            }
            let importHeight = model.items.isEmpty ? height : max(84, height - reserved)
            VStack(spacing: 12) {
                ImportArea(model: model, art: art)
                    .frame(height: importHeight)
                if !model.items.isEmpty {
                    ScrollView {
                        LazyVStack(spacing: 0) {
                            ForEach(model.items) { item in
                                fileRow(item)
                                ResultRows(model: model, item: item).disabled(model.busy)
                                if item.id != model.items.last?.id { Divider().opacity(0.6) }
                            }
                        }
                        .padding(.horizontal, 4)
                    }
                }
            }
        }
    }

    private var activity: some View {
        VStack(spacing: 12) {
            MikaStage(model: model, art: art)
                .background {
                    if !model.running {
                        GeometryReader { area in
                            let radius = min(area.size.width, area.size.height) / 2
                            RadialGradient(colors: [Color.pink.opacity(scheme == .dark ? 0.095 : 0.07), .clear],
                                           center: .center, startRadius: 0, endRadius: radius)
                        }
                    }
                }
                .accessibilityHidden(true)
            if !model.notice.isEmpty {
                Text(model.notice)
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .lineLimit(2)
                    .multilineTextAlignment(.center)
                    .help(model.notice)
            }
            if model.running {
                ProgressView(value: Double(model.progress), total: Double(max(1, model.total)))
                    .accessibilityLabel("转换进度")
            }
        }
    }

    private var footer: some View {
        VStack(spacing: 14) {
            Divider().opacity(0.65)
            HStack(spacing: 12) {
                Image(systemName: "folder").font(.system(size: 16)).foregroundStyle(.secondary)
                Text("输出位置").foregroundStyle(.secondary).fixedSize()
                Menu {
                    Button("源文件同目录") { model.outputFolder = nil }
                    Button("选择文件夹…", action: model.chooseOutput)
                } label: {
                    Text(model.outputFolder?.path ?? "源文件同目录")
                        .lineLimit(1)
                        .truncationMode(.middle)
                }
                .menuStyle(.borderlessButton)
                .tint(.primary)
                .frame(maxWidth: model.outputFolder == nil ? 112 : 370)
                .padding(.horizontal, 12)
                .frame(height: 32)
                .background(.primary.opacity(0.055), in: Capsule())
                .help(model.outputFolder?.path ?? "源文件同目录")
                .disabled(model.busy)
                Spacer(minLength: 12)
                if model.busy {
                    Button(model.stopping ? "正在停止…" : "停止", action: model.stop)
                        .controlSize(.large)
                        .disabled(model.stopping)
                } else {
                    Button(model.startTitle, action: model.start)
                        .keyboardShortcut(.return, modifiers: .command)
                        .buttonStyle(ConvertButtonStyle(fill: model.theme.fill))
                        .disabled(model.items.isEmpty)
                }
            }
            .frame(height: 40)
        }
    }

    private func fileRow(_ item: QueueItem) -> some View {
        HStack(spacing: 8) {
            VStack(alignment: .leading, spacing: 4) {
                Text(item.source.name).lineLimit(1).truncationMode(.middle)
                    .help(item.source.note.isEmpty ? item.source.name : item.source.note)
                if let error = item.error {
                    Text(error).lineLimit(2).font(.caption).foregroundStyle(.red)
                        .help(error)
                } else if item.output != nil {
                    Text(item.detail ?? "已完成").font(.caption).foregroundStyle(.secondary)
                        .lineLimit(2).help(item.detail ?? "已完成")
                } else if item.repairing, let hint = item.source.repairHint {
                    Text(hint).font(.caption).foregroundStyle(.secondary).lineLimit(2).help(hint)
                } else if !item.source.note.isEmpty {
                    Text(item.source.note).lineLimit(1).font(.caption).foregroundStyle(.secondary)
                }
            }
            Spacer(minLength: 0)
            Picker("目标格式", selection: Binding(get: { item.target }, set: { model.edit(item.id, target: $0) })) {
                ForEach(item.source.formats) { choice in Text(choice.label).tag(choice.id) }
            }
            .labelsHidden()
            .accessibilityLabel("目标格式")
            .frame(width: 104)
            RowOptionsButton(model: model, id: item.id)
        }
        .disabled(model.busy)
        .frame(minHeight: 56)
    }
}

private struct ConvertButtonStyle: ButtonStyle {
    let fill: Color
    @Environment(\.isEnabled) private var enabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 15, weight: .semibold))
            .foregroundStyle(.white)
            .frame(width: 122, height: 40)
            .background(fill.opacity(enabled ? 1 : 0.76), in: Capsule())
            .contentShape(Capsule())
            .opacity(configuration.isPressed ? 0.75 : 1)
    }
}
