import AppKit

extension NativeApp {
    /// --verify-gif runs real conversions, but suppresses Finder and uses no saved preferences.
    func verifyPlayback(input: URL, output: URL) async throws {
        func check(_ valid: Bool, _ message: String) throws {
            if !valid { throw EngineError(detail: "动画验收：\(message)") }
        }
        // Encode full-window screenshots only after the conversion has finished.
        var snapshots: [(String, CGImage)] = []
        func saveWindows() throws {
            for (name, image) in snapshots {
                guard let png = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:])
                else { throw EngineError(detail: "无法保存窗口截图") }
                try png.write(to: output.appendingPathComponent("\(name).png"))
            }
            snapshots.removeAll()
        }
        func capture(_ name: String, words: Bool = false) throws -> Data {
            guard let view = window.contentView,
                  let bitmap = view.bitmapImageRepForCachingDisplay(in: view.bounds) else {
                throw EngineError(detail: "无法读取原生窗口")
            }
            view.cacheDisplay(in: view.bounds, to: bitmap)
            let scale = CGFloat(bitmap.pixelsWide) / view.bounds.width
            // Separate the face and the breathing lettering at 1040 x 650.
            // Neither crop includes the status, buttons or progress bar.
            let bounds = words ? CGRect(x: 905, y: 287, width: 104, height: 190)
                               : CGRect(x: 675, y: 231, width: 215, height: 124)
            let region = bounds.applying(CGAffineTransform(scaleX: scale, y: scale))
            guard let full = bitmap.cgImage, let frame = full.cropping(to: region),
                  let crop = NSBitmapImageRep(cgImage: frame).representation(using: .png, properties: [:]),
                  let sample = CGContext(data: nil, width: 70, height: 31, bitsPerComponent: 8,
                      bytesPerRow: 70, space: CGColorSpaceCreateDeviceGray(), bitmapInfo: 0) else {
                throw EngineError(detail: "无法截取动画区域")
            }
            snapshots.append((name, full))
            try crop.write(to: output.appendingPathComponent("\(name)-舞台.png"))
            sample.draw(frame, in: CGRect(x: 0, y: 0, width: 70, height: 31))
            guard let data = sample.data else { throw EngineError(detail: "无法读取舞台像素") }
            let pixels = Data(bytes: data, count: 70 * 31)
            try check(Int(pixels.max() ?? 0) - Int(pixels.min() ?? 0) > 60, "\(name) 舞台空白")
            return pixels
        }

        window.setContentSize(NSSize(width: 1040, height: 650))
        model.appearance = .light
        model.outputFolder = output
        let added = await model.load([input])
        try check(added == 1 && model.items.first?.target == ".pdf", "需要带标题的 Markdown 样本")
        model.edit(model.items[0].id, contents: true, pages: true)
        model.reduced = true
        try await Task.sleep(for: .milliseconds(300))
        let idle = try capture("待机")
        let idleWords = try capture("待机文字", words: true)
        try saveWindows()

        func checkCompletion(_ name: String, reduced: Bool) async throws {
            let face = try capture(name)
            try check(face == idle, "完成后没有恢复待机人物")
            var words: [Data] = []
            // Only the test waits for the two phases of the existing 0.9 s cycle.
            for (index, phase) in [0.0, 0.45].enumerated() {
                let now = Date().timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 0.9)
                let delay = (phase + 0.9 - now).truncatingRemainder(dividingBy: 0.9)
                try await Task.sleep(for: .seconds(delay))
                words.append(try capture("\(name)-文字\(index + 1)", words: true))
            }
            try saveWindows()
            try check(model.done && !model.running && model.items.first?.output != nil &&
                      model.notice == "已完成 1 项 · 失败 0 项", "完成状态或结果丢失")
            try check(reduced ? words.allSatisfy { $0 == idleWords } : words[0] != words[1],
                      "完成后待机文字动效异常")
            print("PASS \(name) idle face, lettering frames=\(Set(words).count), done=\(model.done), \(model.notice)")
        }

        func run(_ name: String, reduced: Bool, cancel: Bool = false) async throws -> [Data] {
            model.reduced = reduced
            let start = ContinuousClock.now
            var reveals: [[URL]] = []
            let conversion = Task { @MainActor in await model.runConversion { reveals.append($0) } }
            var frames: [Data] = []
            for i in 1...3 {
                try await Task.sleep(for: .milliseconds(i == 1 ? 70 : 130))
                guard model.running else { break }
                let elapsed = start.duration(to: .now)
                frames.append(try capture("\(name)-\(i)"))
                print("\(name) running=\(model.running) reduced=\(model.reduced) t=\(elapsed)")
                if cancel { model.stop(); break }
            }
            await conversion.value
            let expected = model.done ? [model.items.compactMap(\.output)] : []
            try check(reveals == expected, "访达定位请求与转换结果不符")
            print("\(name) total=\(start.duration(to: .now)) \(model.notice)")
            try check(!model.running, "任务结束后仍在播放")
            try saveWindows()
            try await Task.sleep(for: .milliseconds(180))
            return frames
        }

        let motion = try await run("正常", reduced: false)
        try check(model.done && model.items[0].output != nil, model.items[0].error ?? model.notice)
        try await checkCompletion("完成", reduced: false)
        let still = try await run("减弱", reduced: true)
        try check(model.done && model.items[0].output != nil, "减弱动态时转换失败")
        try await checkCompletion("减弱完成", reduced: true)
        let stopped = try await run("取消", reduced: false, cancel: true)
        try check(!stopped.isEmpty && model.stopping == false && !model.done, "未进入取消状态")
        model.reduced = true
        try await Task.sleep(for: .milliseconds(150))
        let cancelled = try capture("取消后")
        model.items.removeAll()
        let broken = output.appendingPathComponent("缺图-\(UUID().uuidString).md")
        try Data("# 测试\n\n![缺失](missing-\(UUID().uuidString).png)".utf8).write(to: broken)
        let imported = await model.load([broken])
        try check(imported == 1, "失败样本导入")
        _ = try await run("失败", reduced: false)
        try check(!model.done && model.items[0].error != nil, "缺图应当失败")
        model.reduced = true
        try await Task.sleep(for: .milliseconds(150))
        let failed = try capture("失败后")
        try saveWindows()
        print("stage unique frames: motion=\(Set(motion).count) reduced=\(Set(still).count)")
        try check(motion.count >= 2 && Set(motion).count > 1, "正常转换中动画区域没有换帧")
        try check(still.count >= 2 && Set(still).count == 1, "减少动态时画面未固定")
        try check(still.first != idle && cancelled == idle && failed == idle,
                  "转换、取消或失败后舞台状态异常")
        print("PASS GIF playback, reduced motion, completion, cancellation and failure")
    }
}
