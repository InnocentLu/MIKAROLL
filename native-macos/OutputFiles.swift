import AppKit
import SwiftUI

// Keep a snapshot of files this action produced. Never pick up files the user
// adds to a result directory later, or follow links to external files.
struct OutputFile: Identifiable {
    let id = UUID()
    private(set) var url: URL
    private let device: dev_t
    private let inode: ino_t
    private let created: timespec
    private let parentDevice: dev_t
    private let parentInode: ino_t
    private let parentCreated: timespec

    private static func directoryFD(_ path: String) -> Int32 {
        open(path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC)
    }

    private static func sameBirth(_ a: timespec, _ b: timespec) -> Bool {
        a.tv_sec == b.tv_sec && a.tv_nsec == b.tv_nsec
    }

    private init?(_ file: URL) {
        let dir = Self.directoryFD(file.deletingLastPathComponent().path)
        guard dir >= 0 else { return nil }
        defer { close(dir) }
        var info = stat(), parent = stat()
        guard fstat(dir, &parent) == 0,
              fstatat(dir, file.lastPathComponent, &info, AT_SYMLINK_NOFOLLOW) == 0,
              info.st_mode & S_IFMT == S_IFREG else { return nil }
        url = file
        device = info.st_dev
        inode = info.st_ino
        created = info.st_birthtimespec
        parentDevice = parent.st_dev
        parentInode = parent.st_ino
        parentCreated = parent.st_birthtimespec
    }

    static func collect(_ root: URL) -> [OutputFile] {
        if let file = OutputFile(root) { return [file] }
        var info = stat()
        guard lstat(root.path, &info) == 0, info.st_mode & S_IFMT == S_IFDIR,
              let files = FileManager.default.enumerator(at: root, includingPropertiesForKeys: nil,
                                                         options: [.skipsHiddenFiles]) else { return [] }
        return files.compactMap { ($0 as? URL).flatMap(OutputFile.init) }
            .sorted { $0.url.path.localizedStandardCompare($1.url.path) == .orderedAscending }
    }

    // Keep the checked directory open through the move. A path change
    // after validation must not redirect the rename to a different directory.
    private func openValidatedDirectory() throws -> Int32 {
        let dir = Self.directoryFD(url.deletingLastPathComponent().path)
        let error = EngineError(detail: "结果文件或所在文件夹已移走、替换或无法访问，请在访达中检查。")
        guard dir >= 0 else { throw error }
        var parent = stat(), current = stat()
        guard fstat(dir, &parent) == 0,
              parent.st_dev == parentDevice, parent.st_ino == parentInode,
              Self.sameBirth(parent.st_birthtimespec, parentCreated),
              fstatat(dir, url.lastPathComponent, &current, AT_SYMLINK_NOFOLLOW) == 0,
              current.st_mode & S_IFMT == S_IFREG,
              current.st_dev == device, current.st_ino == inode,
              Self.sameBirth(current.st_birthtimespec, created) else {
            close(dir)
            throw error
        }
        return dir
    }

    func validate() throws {
        let dir = try openValidatedDirectory()
        close(dir)
    }

    mutating func rename(_ input: String, sources: [URL]) throws {
        let name = try ExportName.checked(input, suffix: url.pathExtension.isEmpty ? "" : "." + url.pathExtension)
        let dir = try openValidatedDirectory()
        defer { close(dir) }
        if name == url.lastPathComponent { return }
        let next = url.deletingLastPathComponent().appendingPathComponent(name, isDirectory: false)
        guard !sources.contains(where: { source in
            var info = stat()
            return (stat(source.path, &info) == 0 && info.st_dev == device && info.st_ino == inode)
                || source.standardizedFileURL == next.standardizedFileURL
        }) else { throw EngineError(detail: "该文件已作为输入，不能移动或覆盖原件。") }
        // APFS supports case-only moves with RENAME_EXCL. Never remove a destination.
        guard renameatx_np(dir, url.lastPathComponent, dir, name, UInt32(RENAME_EXCL)) == 0 else {
            let reason = errno
            if reason == EEXIST { throw EngineError(detail: "这里已有同名文件，请换个名字。原文件未改。") }
            throw EngineError(detail: "未能重命名，已保留原名。" + String(cString: strerror(reason)))
        }
        url = next
    }
}

struct RenameAction: Identifiable {
    let owner: String
    let file: OutputFile
    var id: UUID { file.id }
}

extension WorkbenchModel {
    func record(_ url: URL, owner: String) {
        guard let index = items.firstIndex(where: { $0.id == owner }) else { return }
        let new = OutputFile.collect(url)
        items[index].results.insert(contentsOf: new, at: 0)
        if new.isEmpty { notice = "请在访达里检查结果文件夹。" }
    }

    func rename(_ action: RenameAction, to stem: String) throws {
        guard !busy, let i = items.firstIndex(where: { $0.id == action.owner }),
              let j = items[i].results.firstIndex(where: { $0.id == action.id }) else {
            throw EngineError(detail: "当前无法更改这份结果，请稍后重试。")
        }
        var file = items[i].results[j]
        let old = file.url
        try file.rename(stem, sources: items.map { URL(fileURLWithPath: $0.source.path) })
        items[i].results[j] = file
        if items[i].output == old { items[i].output = file.url }
        notice = old == file.url ? "已保留原名" : "已重命名为 " + file.url.lastPathComponent
    }
}

struct ResultRows: View {
    @ObservedObject var model: WorkbenchModel
    let item: QueueItem

    var body: some View {
        let many = item.results.count > 1
        let expanded = model.expandedResults.contains(item.id)
        if many {
            Button {
                if expanded { model.expandedResults.remove(item.id) }
                else { model.expandedResults.insert(item.id) }
            } label: {
                Label((expanded ? "收起" : "展开") + " \(item.results.count) 份结果",
                      systemImage: expanded ? "chevron.down" : "chevron.right")
            }.buttonStyle(.borderless).frame(maxWidth: .infinity, alignment: .leading).frame(height: 30)
        }
        if !many || expanded {
            ForEach(item.results) { file in
                HStack(spacing: 10) {
                    Button {
                        do {
                            try file.validate()
                            if !NSWorkspace.shared.open(file.url) { model.notice = "无法打开这份结果。" }
                        } catch { model.notice = error.localizedDescription }
                    } label: {
                        Text(file.url.lastPathComponent).lineLimit(1).truncationMode(.middle)
                    }.help(file.url.path)
                    Spacer(minLength: 0)
                    Button("重命名…") { model.renameAction = RenameAction(owner: item.id, file: file) }
                    Button {
                        do {
                            try file.validate()
                            NSWorkspace.shared.activateFileViewerSelecting([file.url])
                        } catch { model.notice = error.localizedDescription }
                    } label: { Image(systemName: "folder") }
                        .accessibilityLabel("在访达中显示 " + file.url.lastPathComponent)
                        .help("在访达中显示")
                }.buttonStyle(.borderless).font(.callout).frame(minHeight: 32)
            }
        }
    }
}

private final class FilenameDraft: ObservableObject {
    @Published var stem = ""
    @Published var error = ""
}

struct RenameSheet: View {
    let action: RenameAction
    @ObservedObject var model: WorkbenchModel
    @StateObject private var draft = FilenameDraft()
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("重命名").font(.title2.bold())
            HStack {
                TextField("新文件名", text: $draft.stem).textFieldStyle(.roundedBorder)
                    .accessibilityLabel("新文件名")
                if !action.file.url.pathExtension.isEmpty { Text("." + action.file.url.pathExtension) }
            }
            if !draft.error.isEmpty { Text(draft.error).foregroundStyle(.red) }
            HStack {
                Spacer()
                Button("取消") { model.notice = "已取消，保留原名"; dismiss() }.keyboardShortcut(.cancelAction)
                Button("保存") {
                    do { try model.rename(action, to: draft.stem); dismiss() }
                    catch { draft.error = error.localizedDescription }
                }.keyboardShortcut(.defaultAction)
            }
        }.padding(22).frame(width: 410)
        .onAppear { draft.stem = action.file.url.deletingPathExtension().lastPathComponent }
    }
}
