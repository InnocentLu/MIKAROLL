import AppKit
import SwiftUI

enum WindowMode: String {
    case system, light, dark

    var nativeAppearance: NSAppearance? {
        switch self {
        case .system: nil
        case .light: NSAppearance(named: .aqua)
        case .dark: NSAppearance(named: .darkAqua)
        }
    }
}

enum ThemeColor: String, CaseIterable {
    case lavender, ocean, jade, leaf, amber, rose, graphite

    var name: String {
        switch self {
        case .lavender: "薰衣草"
        case .ocean: "海蓝"
        case .jade: "青碧"
        case .leaf: "松绿"
        case .amber: "琥珀"
        case .rose: "玫瑰"
        case .graphite: "石墨"
        }
    }

    // Use a deeper fill behind white labels and a lighter accent on dark surfaces.
    var fill: Color {
        switch self {
        case .lavender: Color(red: 0.41, green: 0.34, blue: 0.86)
        case .ocean: Color(red: 0.07, green: 0.40, blue: 0.82)
        case .jade: Color(red: 0.01, green: 0.46, blue: 0.46)
        case .leaf: Color(red: 0.19, green: 0.46, blue: 0.28)
        case .amber: Color(red: 0.72, green: 0.32, blue: 0.04)
        case .rose: Color(red: 0.76, green: 0.23, blue: 0.43)
        case .graphite: Color(red: 0.34, green: 0.37, blue: 0.43)
        }
    }

    func accent(_ scheme: ColorScheme) -> Color {
        let base = fill
        return scheme == .dark ? base.mix(with: .white, by: 0.38) : base
    }
}

struct AppearanceButton: View {
    @ObservedObject var model: WorkbenchModel

    var body: some View {
        Button { model.showingAppearance.toggle() } label: {
            HStack(spacing: 7) {
                Image(systemName: "slider.horizontal.3")
                Text("外观")
                Image(systemName: "chevron.down").font(.caption.weight(.semibold))
            }
            .padding(.horizontal, 13)
            .frame(height: 32)
            .background(.primary.opacity(0.055), in: Capsule())
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .keyboardShortcut(",", modifiers: .command)
        .popover(isPresented: $model.showingAppearance, arrowEdge: .bottom) {
            AppearancePanel(model: model)
        }
    }
}

struct AppearancePanel: View {
    @ObservedObject var model: WorkbenchModel
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Picker("外观", selection: $model.appearance) {
                Text("跟随系统").tag(WindowMode.system)
                Text("浅色").tag(WindowMode.light)
                Text("深色").tag(WindowMode.dark)
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .frame(maxWidth: .infinity)

            VStack(spacing: 10) {
                HStack {
                    Text("主题色")
                    Spacer()
                    Text(model.theme.name).foregroundStyle(.secondary)
                }
                HStack(spacing: 0) {
                    ForEach(ThemeColor.allCases, id: \.self) { color in
                        let selected = model.theme == color
                        Button { model.theme = color } label: {
                            Circle()
                                .fill(color.fill)
                                .frame(width: 24, height: 24)
                                .overlay {
                                    if selected {
                                        Image(systemName: "checkmark")
                                            .font(.system(size: 12, weight: .bold))
                                            .foregroundStyle(.white)
                                        Circle().stroke(color.accent(scheme), lineWidth: 1.5)
                                            .frame(width: 30, height: 30)
                                    }
                                }
                                .frame(maxWidth: .infinity, minHeight: 34)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .help(color.name)
                        .accessibilityLabel(color.name)
                        .accessibilityAddTraits(selected ? .isSelected : [])
                    }
                }
            }

            Divider()
            LabeledContent("拖拽反馈") {
                Picker("拖拽反馈", selection: $model.dragPreviewMode) {
                    ForEach(DragPreviewMode.allCases, id: \.self) { mode in
                        Text(mode.rawValue).tag(mode)
                    }
                }
                .labelsHidden()
                .fixedSize()
                .tint(.primary)
            }
            LabeledContent("减少动态效果") {
                Toggle("减少动态效果", isOn: $model.reduced)
                    .labelsHidden()
                    .toggleStyle(.switch)
                    .controlSize(.small)
            }
        }
        .frame(width: 250)
        .padding(18)
        .background(Color(nsColor: .windowBackgroundColor))
        .tint(model.theme.accent(scheme))
    }
}
