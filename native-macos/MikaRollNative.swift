import AppKit
import Foundation
import SwiftUI

@MainActor
final class NativeApp: NSObject, NSApplicationDelegate {
    private static let testModes = ["--benchmark", "--verify", "--verify-gif"]
    let model: WorkbenchModel
    let art: MikaArt
    let dragFeedback = WindowDragFeedback()
    var window: NSWindow!
    init(root: URL) throws {
        let isTesting = CommandLine.arguments.dropFirst().contains { Self.testModes.contains($0) }
        let preferences = isTesting ? nil : UserDefaults(suiteName: "com.innocentlu.mikaroll.native.trial")
        model = WorkbenchModel(root: root, preferences: preferences)
        art = try MikaArt(root: root)
    }

    func applicationDidFinishLaunching(_ notice: Notification) {
        NSApp.appearance = model.appearance.nativeAppearance
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1040, height: 650),
                          styleMask: [.titled, .resizable, .miniaturizable, .closable],
                          backing: .buffered, defer: false)
        window.title = "MikaRoll · macOS 原生试用"
        window.minSize = NSSize(width: 720, height: 525)
        let content = FileDropTarget(model: model, roll: art.roll, feedback: dragFeedback)
        let workbench = NSHostingView(rootView: Workbench(model: model, art: art) { [weak content] in
            content?.invalidateIfNeeded()
        })
        workbench.frame = NSRect(origin: .zero, size: window.contentLayoutRect.size)
        workbench.autoresizingMask = [.width, .height]
        content.frame = workbench.frame
        content.addSubview(workbench)
        content.addSubview(dragFeedback, positioned: .above, relativeTo: workbench)
        window.contentView = content
        window.center()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        let args = Array(CommandLine.arguments.dropFirst())
        if args.count == 3 && Self.testModes.contains(args[0]) {
            Task { await exercise(mode: args[0], input: URL(fileURLWithPath: args[1]),
                                  output: URL(fileURLWithPath: args[2], isDirectory: true)) }
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        model.exportDraft?.discardPrepared()
        guard model.busy else { return .terminateNow }
        model.quitPending = true
        model.stop()
        return .terminateLater
    }

    private func exercise(mode: String, input: URL, output: URL) async {
        func pause(_ ms: Int) async { try? await Task.sleep(for: .milliseconds(ms)) }
        func assertStep(_ condition: Bool, _ detail: String) throws {
            if !condition { throw EngineError(detail: detail) }
        }
        func mark(_ stage: String) throws {
            guard let path = ProcessInfo.processInfo.environment["MIKAROLL_BENCH_EVENTS"] else { return }
            let data = try JSONSerialization.data(withJSONObject: ["stage": stage, "at": Date().timeIntervalSince1970])
            let file = try FileHandle(forWritingTo: URL(fileURLWithPath: path))
            defer { try? file.close() }
            try file.seekToEnd()
            try file.write(contentsOf: data + Data([10]))
        }
        func capture(_ view: NSView, _ name: String) throws {
            guard let bitmap = view.bitmapImageRepForCachingDisplay(in: view.bounds) else {
                throw EngineError(detail: "无法截取测试窗口。")
            }
            view.cacheDisplay(in: view.bounds, to: bitmap)
            try bitmap.representation(using: .png, properties: [:])?
                .write(to: output.appendingPathComponent(name))
        }
        func snapshot(_ name: String) throws {
            guard let content = window.contentView else { throw EngineError(detail: "窗口未就绪") }
            try capture(content, name)
        }

        do {
            if mode == "--verify-gif" {
                try await verifyPlayback(input: input, output: output)
            } else if mode == "--benchmark" {
                await pause(1300)
                try mark("idle")
                await pause(2200)
                try mark("scan")
                let count = await model.load([input])
                try assertStep(count == 1, model.notice)
                let item = model.items[0]
                try assertStep(item.target == ".pdf" && item.source.contentsReason.isEmpty &&
                               item.source.pageNumbersReason.isEmpty, "缺少 PDF 设置")
                model.edit(item.id, contents: true, pages: true)
                model.outputFolder = output
                try mark("ready")
                await pause(300)
                try mark("convert")
                await model.runConversion { _ in } // Keep Finder out of benchmarks.
                try assertStep(model.items[0].output != nil, model.items[0].error ?? model.notice)
                try mark("complete")
                await pause(2300)
                try mark("exit")
            } else {
                let suite = "com.innocentlu.mikaroll.verify.\(UUID().uuidString)"
                guard let preferences = UserDefaults(suiteName: suite) else {
                    throw EngineError(detail: "无法创建独立的外观测试配置")
                }
                let trial = WorkbenchModel(root: model.root, preferences: preferences)
                trial.appearance = .dark
                for color in ThemeColor.allCases {
                    trial.theme = color
                    let restored = WorkbenchModel(root: model.root, preferences: preferences)
                    try assertStep(restored.theme == color && restored.appearance == .dark, "外观偏好恢复失败")
                }
                preferences.removePersistentDomain(forName: suite)
                print("PASS appearance preferences: \(ThemeColor.allCases.count) colors with dark mode")
                model.appearance = .light
                await pause(400)
                try snapshot("原生浅色空态.png")
                model.showingAppearance = true
                await pause(400)
                guard let panel = NSApp.windows.first(where: {
                    $0.isVisible && $0 !== window && $0.contentView != nil && $0.frame.width > 250 && $0.frame.width < 400
                })?.contentView else {
                    throw EngineError(detail: "外观面板未显示")
                }
                try capture(panel, "外观面板.png")
                model.theme = .ocean
                await pause(200)
                try assertStep(model.showingAppearance, "选择主题色时面板关闭")
                model.showingAppearance = false
                await pause(300)
                try snapshot("海蓝空态.png")
                model.appearance = .dark
                model.theme = .jade
                window.setContentSize(NSSize(width: 720, height: 520))
                await pause(300)
                try assertStep(window.effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua,
                               "原生窗口未应用深色")
                try snapshot("深色空态窄窗.png")
                model.appearance = .system
                try assertStep(NSApp.appearance == nil, "跟随系统未恢复")
                model.appearance = .light
                model.theme = .lavender
                window.setContentSize(NSSize(width: 1040, height: 650))
                await pause(300)
                try assertStep(window.effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .aqua,
                               "原生窗口未应用浅色")
                print("PASS native appearance: popover, light, dark, system and narrow layout")
                let photo = input.deletingLastPathComponent().appendingPathComponent("示意图.png")
                try await verifyDrag(input: input, photo: photo, scratch: output, snapshot: snapshot)
                let board = NSPasteboard.withUniqueName()
                defer { board.releaseGlobally() }
                let nonFile = URL(string: "https://example.invalid/")!
                try assertStep(board.writeObjects([input as NSURL]), "无法写入测试拖动板")
                try assertStep(FileDropTarget.fileURLs(in: board).count == 1, "单件计数失败")
                board.clearContents()
                try assertStep(board.writeObjects([input, photo, output, nonFile].map { $0 as NSURL }), "无法写入混合板")
                try assertStep(FileDropTarget.fileURLs(in: board).count == 3, "三件过滤失败")
                print("PASS AppKit isolated pasteboard: 1 and 3 file URLs, excluding a web URL")
                model.reduced = false
                let count = await model.load([input, photo], point: CGPoint(x: 180, y: 155))
                try assertStep(count == 2 && model.reception != nil && !model.running, "合成松手反馈或入队失败")
                await pause(155)
                try snapshot("原生释放反馈.png")
                let options = RowOptionsVisibility()
                options.hover(.button, inside: true)
                options.presented = true
                options.hover(.button, inside: false)
                await pause(50)
                options.hover(.panel, inside: true)
                let firstID = model.items[0].id
                model.edit(firstID, contents: true)
                model.edit(firstID, pages: true)
                await pause(250)
                try assertStep(options.presented && model.items[0].contents && model.items[0].pageNumbers
                               && !model.items[1].contents && !model.items[1].pageNumbers, "逐文件选项串行或误关")
                options.hover(.panel, inside: false)
                await pause(50)
                options.hover(.panel, inside: true)
                await pause(250)
                try assertStep(options.presented, "返回文件选项后仍被关闭")
                options.hover(.panel, inside: false)
                await pause(300)
                try assertStep(!options.presented, "移出文件选项后未关闭")
                print("PASS row options state: hover transfer, independent PDF options, re-entry and dismissal")
                let unsupported = output.appendingPathComponent("不支持.xyz")
                try Data("synthetic".utf8).write(to: unsupported)
                let rejected = await model.load([input, unsupported], point: CGPoint(x: 180, y: 155))
                try assertStep(rejected == 0 && model.reception == nil && model.items.count == 2, "拒绝或去重失败")
                model.appearance = .dark
                model.theme = .rose
                window.setContentSize(NSSize(width: 720, height: 520))
                model.reduced = true
                await pause(260)
                try snapshot("原生深色窄窗.png")
                let folder = output.appendingPathComponent("嵌套导入/子目录", isDirectory: true)
                try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
                let nested = folder.appendingPathComponent("嵌套图片.png")
                if !FileManager.default.fileExists(atPath: nested.path) {
                    try FileManager.default.copyItem(at: photo, to: nested)
                }
                let nestedCount = await model.load([folder.deletingLastPathComponent()],
                                                   point: CGPoint(x: 180, y: 150))
                try assertStep(nestedCount == 1 && model.reception == nil, "文件夹或减少动态失败")
                model.items.removeLast()
                model.outputFolder = output
                let imageID = model.items[1].id
                try assertStep(model.items[1].controls.contains { $0.id == "quality" && $0.labels.contains("无损") },
                               "未收到 WebP 无损选项")
                model.edit(imageID, advanced: ["quality": 3])
                model.edit(imageID, target: ".jpg")
                try assertStep(model.items[1].advanced.isEmpty && !model.items[1].controls.contains {
                    $0.labels.contains("无损")
                }, "切换格式后仍使用旧设置")
                model.edit(imageID, advanced: ["quality": 2, "matte": 1])
                try assertStep(model.items[0].advanced.isEmpty, "图片设置影响了文档")
                var reveals: [[URL]] = []
                await model.runConversion { reveals.append($0) }
                try assertStep(model.items.allSatisfy { $0.output != nil }, model.notice)
                try assertStep(reveals == [model.items.compactMap(\.output)], "批量结果未一次选中")
                await pause(240)
                try snapshot("原生实际产物.png")
                for item in model.items { print("OUTPUT \(item.output!.lastPathComponent)") }
                for item in model.items { model.remove(item.id) }
                try assertStep(model.items.isEmpty && model.notice.isEmpty && !model.done,
                               "清空队列后没有恢复导入画面")
                print("PASS source workbench: batch, duplicate rejection, recursive import, reduced motion, PDF and JPG")
                let samples = output.appendingPathComponent("修复测试-" + UUID().uuidString)
                try FileManager.default.createDirectory(at: samples, withIntermediateDirectories: true)
                let invalid = samples.appendingPathComponent("数据缺失.png")
                let partial = samples.appendingPathComponent("缺少结束块.png")
                let csv = samples.appendingPathComponent("表格.csv")
                let original = try Data(contentsOf: photo)
                try original.prefix(18).write(to: invalid)
                try original.dropLast(12).write(to: partial)
                try Data("名称;大小\n图片;42\n".utf8).write(to: csv)
                let added = await model.load([invalid, partial, csv])
                try assertStep(added == 3, "混合修复导入失败")
                for row in model.items.prefix(2) {
                    try assertStep(row.source.repairHint != nil, "修复提示缺失")
                    model.edit(row.id, target: "repair")
                }
                model.edit(model.items[2].id, target: ".json", advanced: ["delimiter": 1])
                try assertStep(model.startTitle == "开始处理", "混合任务提示错误")
                reveals.removeAll()
                await model.runConversion { reveals.append($0) }
                guard let restored = model.items[1].output, let table = model.items[2].output else {
                    throw EngineError(detail: "批处理失败后未继续：\(model.items.compactMap(\.error))")
                }
                try assertStep(reveals == [[restored, table]], "部分失败时应只定位本轮成功结果")
                let data = try Data(contentsOf: restored)
                let sourceData = try Data(contentsOf: partial)
                let records = try JSONDecoder().decode([[String: String]].self, from: Data(contentsOf: table))
                try assertStep(model.items[0].error != nil && model.items[0].output == nil &&
                               data == original && sourceData == original.dropLast(12) &&
                               records == [["名称": "图片", "大小": "42"]], "副本或表格内容校验失败")
                await pause(240)
                try snapshot("混合修复.png")
                print("PASS advanced settings, rejected damaged data, PNG recovery and CSV conversion")
                reveals.removeAll()
                await model.runConversion { reveals.append($0) }
                try assertStep(reveals.isEmpty, "重试全部失败时不应打开访达")
                try original.dropLast(12).write(to: invalid)
                await model.runConversion { reveals.append($0) }
                guard let retried = model.items[0].output else { throw EngineError(detail: model.notice) }
                try assertStep(reveals == [[retried]], "仅定位本轮重试结果")
                print("PASS Finder requests: batch, partial failure, failed retry and successful retry")
            }
            NSApp.terminate(nil)
        } catch {
            FileHandle.standardError.write(Data("FAIL \(error.localizedDescription)\n".utf8))
            exit(1)
        }
    }
}

@main
enum MikaRollNative {
    @MainActor
    static func main() {
        #if MIKAROLL_BUNDLE
        guard let rootURL = Bundle.main.resourceURL else { exit(2) }
        #else
        guard let root = ProcessInfo.processInfo.environment["MIKAROLL_ROOT"] else {
            FileHandle.standardError.write(Data("请运行「启动 MikaRoll 原生试用.command」。\n".utf8))
            exit(2)
        }
        let rootURL = URL(fileURLWithPath: root)
        #endif
        do {
            let app = NSApplication.shared
            let delegate = try NativeApp(root: rootURL)
            app.setActivationPolicy(.regular)
            let menu = NSMenu()
            let main = NSMenuItem()
            let actions = NSMenu()
            actions.addItem(withTitle: "退出 MikaRoll 原生试用", action: #selector(NSApplication.terminate(_:)),
                            keyEquivalent: "q")
            main.submenu = actions
            menu.addItem(main)
            app.mainMenu = menu
            app.delegate = delegate
            withExtendedLifetime(delegate) { app.run() }
        } catch {
            FileHandle.standardError.write(Data("\(error.localizedDescription)\n".utf8))
            exit(1)
        }
    }
}
