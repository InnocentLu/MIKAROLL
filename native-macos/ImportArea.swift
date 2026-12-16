import SwiftUI

struct ImportArea: View {
    @ObservedObject var model: WorkbenchModel
    let art: MikaArt
    @Environment(\.colorScheme) private var scheme
    @Environment(\.colorSchemeContrast) private var contrast

    var body: some View {
        GeometryReader { area in
            let empty = model.items.isEmpty
            let dragging = model.hoverCount > 0
            let compact = area.size.height < 175
            let accent = model.theme.accent(scheme)
            let shape = RoundedRectangle(cornerRadius: compact ? 18 : 32, style: .continuous)
            let iconSize = compact ? 36 : min(158, area.size.height * 0.31, area.size.width * 0.3)
            let layout = compact ? AnyLayout(HStackLayout(spacing: 12)) : AnyLayout(VStackLayout(spacing: 18))
            Button(action: model.chooseInput) {
                layout {
                    if dragging && model.reduced {
                        Image(nsImage: art.roll).resizable().scaledToFit()
                            .frame(width: iconSize, height: iconSize)
                    } else {
                        FolderMark(color: accent)
                            .frame(width: iconSize, height: iconSize * 0.94)
                            .scaleEffect(dragging && !model.reduced ? 1.05 : 1)
                    }
                    VStack(spacing: 7) {
                        Text(dragging ? "松开以导入 \(model.hoverCount) 件" :
                                empty ? "导入文件或文件夹" : "导入更多文件")
                            .font(.system(size: compact ? 15 : empty ? 23 : 18, weight: .semibold))
                        if empty {
                            Text("也可以从访达拖到窗口内")
                                .font(.system(size: 15))
                                .foregroundStyle(.secondary)
                        }
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(accent.opacity(dragging ? 0.15 : scheme == .dark ? 0.08 : 0.05), in: shape)
                .overlay {
                    let border = dragging || contrast == .increased ? 0.9 : 0.40
                    shape.strokeBorder(accent.opacity(border), style: StrokeStyle(
                        lineWidth: dragging ? 2 : 1, lineCap: .round, dash: dragging ? [] : [5, 5]))
                }
                .contentShape(shape)
                .animation(model.reduced ? nil : .easeOut(duration: 0.16), value: dragging)
            }
            .buttonStyle(.plain)
            .disabled(model.busy)
            .focusable(!model.busy)
            .keyboardShortcut("o", modifiers: .command)
        }
    }
}

// The folder and sheets share a 100-point coordinate space at both sizes.
private struct FolderMark: View {
    let color: Color
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        GeometryReader { area in
            let unit = area.size.width / 100
            let pale = color.mix(with: .white, by: scheme == .dark ? 0.16 : 0.54)
            let deep = color.mix(with: .white, by: scheme == .dark ? 0.02 : 0.35)
            ZStack(alignment: .topLeading) {
                Path { path in
                    path.move(to: CGPoint(x: 1, y: 39))
                    path.addQuadCurve(to: CGPoint(x: 12, y: 28), control: CGPoint(x: 1, y: 28))
                    path.addLine(to: CGPoint(x: 30, y: 28))
                    path.addCurve(to: CGPoint(x: 47, y: 36),
                                  control1: CGPoint(x: 39, y: 28), control2: CGPoint(x: 38, y: 36))
                    path.addLine(to: CGPoint(x: 88, y: 36))
                    path.addQuadCurve(to: CGPoint(x: 98, y: 46), control: CGPoint(x: 98, y: 36))
                    path.addLine(to: CGPoint(x: 92, y: 79))
                    path.addLine(to: CGPoint(x: 8, y: 79))
                    path.closeSubpath()
                }
                .fill(LinearGradient(colors: [pale, color], startPoint: .top, endPoint: .bottom))
                sheet.rotationEffect(.degrees(-10)).offset(x: 21, y: 4)
                sheet.rotationEffect(.degrees(11)).offset(x: 42, y: 14)
                Path { path in
                    path.move(to: CGPoint(x: 3, y: 52))
                    path.addQuadCurve(to: CGPoint(x: 14, y: 41), control: CGPoint(x: 2, y: 41))
                    path.addLine(to: CGPoint(x: 88, y: 41))
                    path.addQuadCurve(to: CGPoint(x: 99, y: 53), control: CGPoint(x: 101, y: 41))
                    path.addLine(to: CGPoint(x: 94, y: 82))
                    path.addQuadCurve(to: CGPoint(x: 82, y: 93), control: CGPoint(x: 92, y: 93))
                    path.addLine(to: CGPoint(x: 21, y: 93))
                    path.addQuadCurve(to: CGPoint(x: 9, y: 82), control: CGPoint(x: 11, y: 93))
                    path.closeSubpath()
                }
                .fill(LinearGradient(colors: [pale, deep], startPoint: .top, endPoint: .bottom))
                .shadow(color: color.opacity(0.18), radius: 4, y: 3)
                Image(systemName: "plus")
                    .font(.system(size: 30, weight: .bold, design: .rounded))
                    .foregroundStyle(.white)
                    .position(x: 51, y: 67)
            }
            .frame(width: 100, height: 94)
            .scaleEffect(unit, anchor: .topLeading)
        }
        .accessibilityHidden(true)
    }

    private var sheet: some View {
        RoundedRectangle(cornerRadius: 7, style: .continuous)
            .fill(.white)
            .frame(width: 52, height: 60)
            .overlay(alignment: .topLeading) {
                VStack(alignment: .leading, spacing: 5) {
                    Capsule().frame(width: 26, height: 3.5)
                    Capsule().frame(width: 32, height: 3.5)
                }
                .foregroundStyle(color.opacity(0.18))
                .padding(10)
            }
            .shadow(color: color.opacity(0.15), radius: 4, y: 1)
    }
}
