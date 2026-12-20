import Foundation
import SwiftUI

// One filename rule for both pre-export naming and renaming a finished file.
enum ExportName {
    private static let reserved = Set(["CON","PRN","AUX","NUL","CONIN$","CONOUT$"] +
        (1...9).flatMap { ["COM\($0)", "LPT\($0)"] })

    static func checked(_ input: String, suffix: String) throws -> String {
        let stem = input.trimmingCharacters(in: .whitespacesAndNewlines)
        let first = stem.components(separatedBy: ".")[0].trimmingCharacters(in: .whitespaces).uppercased()
        guard !stem.isEmpty, !stem.hasPrefix("."), !stem.hasSuffix("."), !reserved.contains(first),
              input.rangeOfCharacter(from: CharacterSet(charactersIn: "/\\:").union(.controlCharacters)) == nil else {
            throw EngineError(detail: "请填写有效的文件名，避开保留名称、路径分隔符和首尾的点。")
        }
        let name = stem + suffix
        guard name.utf8.count <= 255 else { throw EngineError(detail: "文件名太长，请缩短后重试。") }
        return name
    }

    static func key(_ name: String) -> String {
        name.precomposedStringWithCanonicalMapping.folding(options: .caseInsensitive, locale: nil)
    }
}

// Cache the directory listing only for a single pass over a batch. Recheck on save.
struct ExportNames {
    private var used: [URL: Set<String>] = [:]

    mutating func reserve(_ name: String, in folder: URL, suggest: Bool) throws -> String {
        let dir = folder.standardizedFileURL.resolvingSymlinksInPath()
        if used[dir] == nil {
            let entries = try FileManager.default.contentsOfDirectory(atPath: dir.path)
            used[dir] = Set(entries.map(ExportName.key))
        }
        var candidate = name
        var counter = 0
        while !used[dir, default: []].insert(ExportName.key(candidate)).inserted {
            guard suggest else {
                throw EngineError(detail: "「\(name)」与已有文件或本次其他结果同名。请换一个名字，大小写也要不同。")
            }
            counter += 1
            let ns = name as NSString
            candidate = ns.deletingPathExtension + "_\(counter)" + (ns.pathExtension.isEmpty ? "" : "." + ns.pathExtension)
        }
        return candidate
    }
}

struct ExportEntry: Identifiable {
    let original: String
    var stem: String
    let suffix: String
    var id: String { original }

    init(_ relative: String, suggestion: String? = nil) {
        original = relative
        let name = (suggestion ?? relative) as NSString
        stem = (name.lastPathComponent as NSString).deletingPathExtension
        suffix = name.pathExtension.isEmpty ? "" : "." + name.pathExtension
    }

    func filename() throws -> String { try ExportName.checked(stem, suffix: suffix) }
}

struct ExportPlan {
    let folder: URL
    var container: String?
    var entries: [ExportEntry]

    init(folder: URL, file: String) {
        self.folder = folder
        entries = [ExportEntry(file)]
    }

    init(folder: URL, container: String, files: [String]) {
        self.folder = folder
        self.container = container
        entries = files.map { ExportEntry($0) }
    }

    mutating func suggest(using names: inout ExportNames) throws {
        if let container {
            self.container = try names.reserve(container, in: folder, suggest: true)
        } else {
            let original = entries[0].original
            entries[0] = ExportEntry(original, suggestion: try names.reserve(original, in: folder, suggest: true))
        }
    }

    func validate(using names: inout ExportNames) throws -> URL {
        guard !entries.isEmpty else { throw EngineError(detail: "没有可保存的结果。") }
        if let container {
            var used = Set<String>()
            for entry in entries {
                let file = try entry.filename()
                let relative = (entry.original as NSString).deletingLastPathComponent + "/" + file
                guard used.insert(ExportName.key(relative)).inserted else {
                    throw EngineError(detail: "「\(file)」与另一份结果同名，请换一个名字。")
                }
            }
            return folder.appendingPathComponent(try names.reserve(container, in: folder, suggest: false), isDirectory: true)
        }
        let file = try entries[0].filename()
        return folder.appendingPathComponent(try names.reserve(file, in: folder, suggest: false), isDirectory: false)
    }

    func destination() throws -> URL {
        var names = ExportNames()
        return try validate(using: &names)
    }
}

// A private replacement directory on the destination volume keeps final publication
// atomic. Only this directory is owned by us. Never clean up the output folder.
final class ExportStage: Sendable {
    let directory: URL

    init(for folder: URL) throws {
        directory = try FileManager.default.url(for: .itemReplacementDirectory, in: .userDomainMask,
                                                appropriateFor: folder, create: true)
    }

    deinit { try? FileManager.default.removeItem(at: directory) }

    func plan(for output: URL, folder: URL) throws -> ExportPlan {
        try checkRoot(output)
        if !output.hasDirectoryPath || ["pages", "numbers", "key"].contains(output.pathExtension.lowercased()) {
            return ExportPlan(folder: folder, file: output.lastPathComponent)
        }
        // Use the enumerator's relative names directly. macOS can spell the
        // same temporary folder as /var or /private/var in different URL APIs.
        guard let walk = FileManager.default.enumerator(atPath: output.path) else {
            throw EngineError(detail: "无法读取生成的文件夹。")
        }
        var files: [String] = []
        for case let name as String in walk {
            let kind = walk.fileAttributes?[.type] as? FileAttributeType
            guard kind == .typeDirectory || kind == .typeRegular else {
                throw EngineError(detail: "结果中含有无法安全保存的文件。")
            }
            if kind == .typeRegular { files.append(name) }
        }
        files.sort { $0.localizedStandardCompare($1) == .orderedAscending }
        guard !files.isEmpty else { throw EngineError(detail: "没有可保存的文件。") }
        return ExportPlan(folder: folder, container: output.lastPathComponent, files: files)
    }

    private func checkRoot(_ output: URL) throws {
        var info = stat()
        guard output.deletingLastPathComponent().resolvingSymlinksInPath().standardizedFileURL.path ==
                directory.resolvingSymlinksInPath().standardizedFileURL.path,
              lstat(output.path, &info) == 0,
              [S_IFREG, S_IFDIR].contains(info.st_mode & S_IFMT) else {
            throw EngineError(detail: "未找到本次转换生成的文件。")
        }
    }

    func publish(_ output: URL, as plan: ExportPlan) throws -> URL {
        try checkRoot(output)
        let target = try plan.destination()
        if plan.container != nil {
            guard output.hasDirectoryPath else { throw EngineError(detail: "没有生成预期的文件夹。") }
            // Two passes allow A ↔ B and case-only changes without overwriting a sibling.
            var moves: [(URL, URL)] = []
            var media: [String: String] = [:]
            for entry in plan.entries {
                guard !entry.original.hasPrefix("/"), !entry.original.split(separator: "/").contains("..") else {
                    throw EngineError(detail: "文件名不能包含上级目录。")
                }
                let current = output.appendingPathComponent(entry.original)
                let file = try entry.filename()
                guard FileManager.default.fileExists(atPath: current.path) else {
                    throw EngineError(detail: "输出清单已变化，请重新确认。")
                }
                if file == current.lastPathComponent { continue }
                let intermediate = directory.appendingPathComponent(UUID().uuidString)
                try FileManager.default.moveItem(at: current, to: intermediate)
                let final = current.deletingLastPathComponent().appendingPathComponent(file)
                moves.append((intermediate, final))
                if entry.original.hasPrefix("media/") {
                    media[entry.original] = "media/" + file
                }
            }
            for (src, dst) in moves { try FileManager.default.moveItem(at: src, to: dst) }
            if !media.isEmpty { try updateMediaLinks(in: output, entries: plan.entries, media: media) }
        } else if output.pathExtension.lowercased() != target.pathExtension.lowercased() {
            throw EngineError(detail: "结果格式已变化，请重新确认。")
        }
        guard renamex_np(output.path, target.path, UInt32(RENAME_EXCL)) == 0 else {
            let code = errno
            if code == EEXIST { throw EngineError(detail: "已有同名文件，请换个名字。原文件未改。") }
            throw POSIXError(POSIXErrorCode(rawValue: code) ?? .EIO)
        }
        return target
    }

    private func updateMediaLinks(in folder: URL, entries: [ExportEntry], media: [String:String]) throws {
        // Pandoc emits GFM images or HTML img tags for sized images. Match only
        // destinations, and replace backwards so swaps are safe.
        guard let entry = entries.first(where: { $0.suffix.lowercased() == ".md" }) else { return }
        let file = folder.appendingPathComponent(try entry.filename())
        var text = try String(contentsOf: file, encoding: .utf8)
        let links = try NSRegularExpression(pattern: #"(?:\]\(|src=")(media/[^")\s]+)"#)
        let safe = CharacterSet.alphanumerics.union(CharacterSet(charactersIn: "/-._~"))
        for match in links.matches(in: text, range: NSRange(text.startIndex..., in: text)).reversed() {
            guard let range = Range(match.range(at: 1), in: text),
                  let old = String(text[range]).removingPercentEncoding, let new = media[old],
                  let escaped = new.addingPercentEncoding(withAllowedCharacters: safe) else { continue }
            text.replaceSubrange(range, with: escaped)
        }
        try text.write(to: file, atomically: true, encoding: .utf8)
    }
}

struct ExportFields: View {
    @Binding var plan: ExportPlan
    var body: some View {
        LazyVStack(alignment: .leading, spacing: 6) {
            if let container = plan.container {
                Text("保存到 \(container) · \(plan.entries.count) 份文件").font(.callout)
            }
            ForEach($plan.entries) { $entry in
                HStack(spacing: 8) {
                    Text(plan.container == nil ? "文件名" : entry.original)
                        .lineLimit(1).truncationMode(.middle).frame(maxWidth: 124, alignment: .leading)
                    TextField("文件名", text: $entry.stem).textFieldStyle(.roundedBorder)
                        .accessibilityLabel("文件名 " + entry.original)
                    Text(entry.suffix).foregroundStyle(.secondary)
                }
            }
        }
    }
}

struct ConversionExport: Identifiable {
    let id: String
    let input: String
    var plan: ExportPlan
    var prepared: (stage: ExportStage, reply: BridgeReply)?
}

@MainActor
final class ConversionDraft: ObservableObject, Identifiable {
    @Published var issue = ""
    @Published var exports: [ConversionExport] = []
    var failures: [String: String] = [:]
    func discardPrepared() {
        for i in exports.indices { exports[i].prepared = nil }
    }
    func validate() throws {
        var names = ExportNames()
        for item in exports { _ = try item.plan.validate(using: &names) }
    }
}

struct ConversionNamesSheet: View {
    @ObservedObject var draft: ConversionDraft
    @ObservedObject var model: WorkbenchModel


    private var fields: some View {
        LazyVStack(alignment: .leading, spacing: 10) {
            ForEach($draft.exports) { $item in
                VStack(alignment: .leading, spacing: 6) {
                    Text(item.input).fontWeight(.medium).lineLimit(1).truncationMode(.middle)
                    ExportFields(plan: $item.plan)
                    Text(item.plan.folder.path).font(.caption).foregroundStyle(.secondary)
                        .lineLimit(1).truncationMode(.middle).help(item.plan.folder.path)
                }
            }
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("确认文件名").font(.title2.bold())
            if draft.exports.count > 3 || draft.exports.reduce(0, { $0 + $1.plan.entries.count }) > 6 {
                ScrollView { fields.padding(3) }.frame(height: 284)
            } else {
                fields
            }
            if !draft.failures.isEmpty {
                Text("有 \(draft.failures.count) 项无法处理，详情见文件行。").foregroundStyle(.secondary)
            }
            if !draft.issue.isEmpty { Text(draft.issue).foregroundStyle(.red) }
            HStack {
                Spacer()
                Button("取消") {
                    draft.discardPrepared()
                    model.exportDraft = nil
                    model.notice = "已取消，未保存文件"
                }.keyboardShortcut(.cancelAction)
                Button("确认并保存") {
                    do {
                        try draft.validate()
                        model.exportDraft = nil
                        Task { await model.runConversion(draft: draft) }
                    } catch { draft.issue = error.localizedDescription }
                }.keyboardShortcut(.defaultAction)
            }
        }.padding(22).frame(width: 492)
    }
}
