import AppKit
import Combine
import SwiftUI

@MainActor
final class RowOptionsVisibility: ObservableObject {
    enum Region { case button, panel }

    @Published var showingPDF = false
    @Published var presented = false {
        didSet {
            if !presented { showingPDF = false }
            pendingClose?.cancel()
            if !presented && hovered == .panel { hovered = nil }
        }
    }
    @Published private(set) var hovered: Region?
    private var pendingClose: Task<Void, Never>?

    // Allow crossing the popover arrow in either direction. Keyboard activation
    // does not start the timer until the pointer has entered and left.
    func hover(_ region: Region, inside: Bool) {
        // Enter and exit may arrive out of order across two native windows.
        guard inside || hovered == region else { return }
        hovered = inside ? region : nil
        pendingClose?.cancel()
        guard presented, !inside else { return }
        pendingClose = Task { @MainActor [weak self] in
            do { try await Task.sleep(for: .milliseconds(180)) } catch { return }
            self?.presented = false
        }
    }
}

struct RowOptionsButton: View {
    @ObservedObject var model: WorkbenchModel
    let id: String
    @StateObject private var visibility = RowOptionsVisibility()

    var body: some View {
        Button { visibility.presented.toggle() } label: {
            Image(systemName: "ellipsis")
                .font(.system(size: 15, weight: .semibold))
                .foregroundStyle(.tint)
                .frame(width: 36, height: 28)
                .background(.tint.opacity(visibility.presented || visibility.hovered == .button ? 0.10 : 0),
                            in: Capsule())
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("更多")
        .help("更多")
        .onHover { visibility.hover(.button, inside: $0) }
        .popover(isPresented: $visibility.presented) {
            RowOptionsPanel(model: model, id: id, showingPDF: $visibility.showingPDF) { visibility.presented = false }
                .onHover { visibility.hover(.panel, inside: $0) }
                .onExitCommand { visibility.presented = false }
        }
        .onChange(of: model.busy) { if model.busy { visibility.presented = false } }
        .onDisappear { visibility.presented = false }
    }
}

struct RowOptionsPanel: View {
    @ObservedObject var model: WorkbenchModel
    let id: String
    @Binding var showingPDF: Bool
    let close: () -> Void
    @Environment(\.colorScheme) private var scheme
    private var item: QueueItem? { model.items.first { $0.id == id } }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if let item, item.source.source == ".pdf", showingPDF {
                Button { showingPDF = false } label: {
                    Label("PDF 工具", systemImage: "chevron.left").fontWeight(.semibold)
                        .frame(maxWidth: .infinity, minHeight: 26, alignment: .leading)
                }
                Divider()
                ForEach(PDFTool.allCases) { tool in
                    Button {
                        close()
                        model.pdfAction = PDFAction(tool: tool, item: item, model: model)
                    } label: {
                        Text(tool.title).frame(maxWidth: .infinity, minHeight: 26, alignment: .leading)
                            .contentShape(Rectangle())
                    }
                }
            } else if let item {
                if item.source.source == ".pdf" {
                    Button { showingPDF = true } label: {
                        HStack {
                            Label("PDF 工具", systemImage: "doc.on.doc")
                            Spacer()
                            Image(systemName: "chevron.right").foregroundStyle(.secondary)
                        }.frame(minHeight: 26).contentShape(Rectangle())
                    }
                    Divider()
                }
                if PhotoAction.supports(item.source.source) {
                    photoButton(.text, "text.viewfinder", item)
                    photoButton(.crop, "crop", item)
                    Divider()
                }
                if !item.controls.isEmpty {
                    HStack {
                        Text("转换设置").fontWeight(.semibold)
                        Spacer()
                        Button("恢复默认") { model.edit(id, advanced: [:]) }
                            .foregroundStyle(.tint)
                            .disabled(item.advanced.isEmpty)
                    }
                    ForEach(item.controls) { control in
                        VStack(alignment: .leading, spacing: 4) {
                            Text(control.title).font(.callout).foregroundStyle(.secondary)
                            Picker(control.title, selection: selection(control, target: item.target)) {
                                ForEach(control.labels.indices, id: \.self) { index in
                                    Text(control.labels[index]).tag(index)
                                }
                            }
                            .labelsHidden()
                            .pickerStyle(.segmented)
                        }
                        .padding(.vertical, 3)
                    }
                    Divider()
                }
                if item.target == ".pdf" {
                    option("添加可点击目录", item.source.contentsReason, item.contents) {
                        model.edit(id, contents: $0)
                    }
                    option("显示底部页码", item.source.pageNumbersReason, item.pageNumbers) {
                        model.edit(id, pages: $0)
                    }
                    Divider()
                }
                if let hint = item.source.repairHint {
                    if item.repairing {
                        Text(hint).font(.callout).foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    } else {
                        Button {
                            close()
                            model.edit(id, target: "repair")
                        } label: {
                            Label("改为修复副本", systemImage: "wrench.and.screwdriver")
                                .frame(maxWidth: .infinity, minHeight: 26, alignment: .leading)
                                .contentShape(Rectangle())
                        }
                        .help(hint)
                    }
                }
                if let output = item.output {
                    Button {
                        close()
                        NSWorkspace.shared.activateFileViewerSelecting([output])
                    } label: {
                        Label("在访达中显示结果", systemImage: "folder")
                            .frame(maxWidth: .infinity, minHeight: 26, alignment: .leading)
                            .contentShape(Rectangle())
                    }
                }
                Button(role: .destructive) {
                    close()
                    model.remove(id)
                } label: {
                    Label("移除", systemImage: "trash")
                        .foregroundStyle(.red)
                        .frame(maxWidth: .infinity, minHeight: 26, alignment: .leading)
                        .contentShape(Rectangle())
                }
            }
        }
        .buttonStyle(.plain)
        .tint(model.theme.accent(scheme))
        .frame(width: item?.controls.isEmpty == false ? 244 : 184)
        .padding(12)
        .contentShape(Rectangle())
    }

    private func photoButton(_ kind: PhotoAction.Kind, _ icon: String, _ item: QueueItem) -> some View {
        Button {
            close()
            model.photoAction = PhotoAction(kind, item: item, output: model.outputFolder)
        } label: {
            Label(kind.rawValue, systemImage: icon)
                .frame(maxWidth: .infinity, minHeight: 26, alignment: .leading)
                .contentShape(Rectangle())
        }
    }

    private func selection(_ control: ConversionControl, target: String) -> Binding<Int> {
        Binding(get: { item?.advanced[control.id] ?? control.defaultIndex }, set: { value in
            guard let item, item.target == target, control.labels.indices.contains(value) else { return }
            var updated = item.advanced
            updated[control.id] = value == control.defaultIndex ? nil : value
            if updated != item.advanced { model.edit(id, advanced: updated) }
        })
    }

    private func option(_ title: String, _ reason: String, _ checked: Bool,
                        change: @escaping (Bool) -> Void) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Toggle(isOn: Binding(get: { checked }, set: change)) {
                Text(title).frame(maxWidth: .infinity, alignment: .leading)
            }
            .toggleStyle(.checkbox)
            .frame(minHeight: 26)
            .disabled(!reason.isEmpty)
            if !reason.isEmpty {
                Text(reason).font(.caption).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}
