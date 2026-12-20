// Compile alongside the native model and sheets. Receives an empty scratch folder.
import AppKit
import Foundation

@main enum ResultCheck {
    @MainActor static func main() async throws {
        let root = URL(fileURLWithPath: FileManager.default.currentDirectoryPath)
        let base = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
        let fm = FileManager.default
        let initial = try fm.contentsOfDirectory(atPath: base.path)
        precondition(initial.isEmpty)
        func path(_ name: String) -> URL { base.appendingPathComponent(name) }
        let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 80, pixelsHigh: 90,
            bitsPerSample: 8, samplesPerPixel: 3, hasAlpha: false, isPlanar: false,
            colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        let png = bitmap.representation(using: .png, properties: [:])!
        try png.write(to: path("图.png"))
        try png.dropLast(12).write(to: path("缺尾.png"))
        try Data("key,value\na,1\n".utf8).write(to: path("表.csv"))
        let sourcePDF = path("测试.pdf")
        var box = CGRect(x: 0,y: 0,width: 120,height: 180)
        let doc = CGContext(sourcePDF as CFURL, mediaBox: &box, nil)!
        for _ in 0..<3 {
            doc.beginPDFPage(nil)
            doc.fill(CGRect(x: 5, y: 5, width: 18, height: 20))
            doc.endPDFPage()
        }
        doc.closePDF()
        let files = [path("图.png"), path("表.csv"), path("缺尾.png"),sourcePDF]
        let initialBytes = try files.map { try Data(contentsOf: $0) }
        let model = WorkbenchModel(root: root)
        let added = await model.load(files)
        precondition(added == 4)
        for (item,target) in zip(model.items, [".jpg", ".json", "repair", ".png"]) {
            model.edit(item.id, target: target)
        }
        var reveal: [URL] = []
        await model.runConversion { reveal = $0 }
        for item in model.items { if let error=item.error { print(error) } }
        precondition(model.done && reveal.count == 4)
        precondition(model.items.map { $0.results.count } == [1,1,1,3])
        func change(_ i: Int, _ j: Int, _ stem: String) throws {
            let item = model.items[i]
            let file = item.results[j]
            let before = try Data(contentsOf: file.url)
            try model.rename(.init(owner: item.id, file: file), to: stem)
            let new = model.items[i].results[j].url
            let after = try Data(contentsOf: new)
            precondition(before == after && new.pathExtension == file.url.pathExtension)
            precondition(new.deletingLastPathComponent() == file.url.deletingLastPathComponent())
            precondition(new.deletingPathExtension().lastPathComponent == stem)
            if item.output == file.url { precondition(model.items[i].output == new) }
            try model.items[i].results[j].validate()
        }
        try change(0,0,"Photo")
        try change(0,0,"photo")
        try change(1,0,"数据表")
        try change(2,0,"修好")
        for i in 0..<3 { try change(3,i,"第\(i+1)页") }
        print("PASS batch PNG/JPG, CSV/JSON, repair, all 3 page images, case-only, Chinese, paths")
        let split = try await model.engine.execute(.init(operation: "pdf", paths:[sourcePDF.path],
            folder:base.path, pdfTool:"split", every:2))
        let folder = URL(fileURLWithPath:split.output!)
        model.record(folder, owner:model.items[3].id)
        precondition(model.items[3].results.count == 5)
        try change(3,0,"分段一")
        try change(3,1,"分段二")
        let unchanged = model.items[3].results[0].url
        let occupied = model.items[3].results[1].url
        let snapshot = try Data(contentsOf: occupied)
        for bad in ["", "  ", "..", ".DS_Store", "A/B", "x\\y", "a:b","CON","lpt1","分段二"] {
            do { try change(3,0,bad); fatalError("accepted " + bad) }
            catch { precondition(model.items[3].results[0].url == unchanged) }
        }
        let otherData = try Data(contentsOf: occupied)
        precondition(snapshot == otherData)
        let afterBytes = try files.map { try Data(contentsOf: $0) }
        precondition(afterBytes == initialBytes)
        print("PASS split outputs individually renamed, conflicts, invalid names, source bytes")
        let file = model.items[1].results[0]
        try fm.moveItem(at: file.url, to: path("移走.json"))
        try png.write(to: file.url)
        do { try change(1,0,"错误覆盖"); fatalError("replaced file accepted") }
        catch { precondition(fm.fileExists(atPath: file.url.path)) }
        print("PASS external replacement rejected")
        let resultDirectory = path("结果目录")
        let movedDirectory = path("移走的结果目录")
        try fm.createDirectory(at: resultDirectory, withIntermediateDirectories: false)
        let retainedPath = resultDirectory.appendingPathComponent("保留结果.png")
        try png.write(to: retainedPath)
        var collected = OutputFile.collect(resultDirectory)
        precondition(collected.count == 1)
        let retainedBefore = try Data(contentsOf: retainedPath)
        try fm.moveItem(at: resultDirectory, to: movedDirectory)
        try fm.createDirectory(at: resultDirectory, withIntermediateDirectories: false)
        try fm.moveItem(at: movedDirectory.appendingPathComponent(retainedPath.lastPathComponent),
                        to: retainedPath)
        let rejectedPath = resultDirectory.appendingPathComponent("不应改名.png")
        do { try collected[0].rename("不应改名", sources: []); fatalError("replaced directory accepted") }
        catch { precondition(!fm.fileExists(atPath: rejectedPath.path)) }
        let retainedAfter = try Data(contentsOf: retainedPath)
        precondition(retainedBefore == retainedAfter)
        print("PASS replaced result directory rejected; retained file unchanged")

        let target = path("命名测试")
        try fm.createDirectory(at: target, withIntermediateDirectories: false)
        model.outputFolder = target
        await model.prepareExports()
        guard let cancelled = model.exportDraft else { fatalError("missing preflight") }
        let tmp = cancelled.exports.compactMap { $0.prepared?.stage.directory.path }
        precondition(!tmp.isEmpty)
        let preflight = try fm.contentsOfDirectory(atPath: target.path)
        precondition(preflight.isEmpty)
        cancelled.discardPrepared()
        model.exportDraft = nil
        precondition(tmp.allSatisfy { !fm.fileExists(atPath: $0) })
        print("PASS cancel before save releases staged pages without final files")

        await model.prepareExports()
        guard let draft = model.exportDraft else { fatalError("missing plan") }
        precondition(draft.exports.map { $0.plan.entries.count } == [1,1,1,3])
        draft.exports[0].plan.entries[0].stem = "最终照片"
        draft.exports[1].plan.entries[0].stem = "最终表格"
        draft.exports[2].plan.entries[0].stem = "修复件"
        draft.exports[3].plan.entries[0].stem = "Test"
        draft.exports[3].plan.entries[1].stem = "test"
        do { try draft.validate(); fatalError("accepted case collision") } catch {}
        for i in 0...2 { draft.exports[3].plan.entries[i].stem = "试卷-\(i+1)" }
        try draft.validate()
        model.exportDraft = nil
        await model.runConversion(draft: draft) { reveal = $0 }
        precondition(model.done && reveal.count == 4)
        for (i, name) in ["最终照片.jpg","最终表格.json","修复件.png"].enumerated() {
            precondition(reveal[i].lastPathComponent == name)
            precondition(model.items[i].results.first?.url == reveal[i])
        }
        let pageNames = try fm.contentsOfDirectory(atPath: reveal[3].path).sorted()
        precondition(pageNames == ["试卷-1.png","试卷-2.png","试卷-3.png"])
        try change(0,0,"再次改名")
        print("PASS custom batch, repair, individual pages, post-export rename and reveal")

        var a = ExportPlan(folder: target, file: "ab.jpg")
        let b = ExportPlan(folder: target, file: "AB.JPG")
        var pool = ExportNames()
        _ = try a.validate(using: &pool)
        do { _ = try b.validate(using: &pool); fatalError("duplicate") } catch {}
        let occupiedName = target.appendingPathComponent("AB.JPG")
        try png.write(to: occupiedName)
        do { _ = try a.destination(); fatalError("existing") } catch {}
        for bad in ["a/b", "  ", "con", "LPT2", "a:b", ".."] {
            a.entries[0].stem = bad
            do { _ = try a.destination(); fatalError("invalid") } catch {}
        }
        let retained = try Data(contentsOf: occupiedName)
        let endBytes = try files.map { try Data(contentsOf: $0) }
        precondition(retained == png && endBytes == initialBytes)
        print("PASS pre-export collisions, reserved names and source preservation")
    }
}
