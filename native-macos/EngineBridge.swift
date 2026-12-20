import Foundation

struct ConversionControl: Codable, Identifiable, Hashable {
    let id: String
    let title: String
    let labels: [String]
    let defaultIndex: Int
}

struct FormatChoice: Codable, Identifiable, Hashable {
    let id: String
    let label: String
    let controls: [ConversionControl]
}

struct ScanRow: Codable, Identifiable {
    let id: String
    let path: String
    let name: String
    let source: String
    let note: String
    let formats: [FormatChoice]
    let target: String
    let contentsReason: String
    let pageNumbersReason: String
    let repairHint: String?
}

struct ScanWarnings: Codable {
    let unsupported: Int
    let duplicates: Int
    let empty: Int
    let unreadable: Int

    var labels: [String] {
        [(unsupported, "不支持"), (duplicates, "重复"), (empty, "空目录"), (unreadable, "无法读取")]
            .compactMap { count, label in count > 0 ? "\(count) 项\(label)" : nil }
    }
}

struct BridgeRequest: Encodable {
    let operation: String
    var paths: [String]? = nil
    var existing: [String]? = nil
    var path: String? = nil
    var folder: String? = nil
    var target: String? = nil
    var contents: Bool? = nil
    var pageNumbers: Bool? = nil
    var source: String? = nil
    var advanced: [String: Int]? = nil
    var pdfTool: String? = nil
    var selection: String? = nil
    var plan: Bool? = nil
    var acceptSignatureLoss: Bool? = nil
    var every: Int? = nil
    var allPages: Bool? = nil
    var angle: Int? = nil
    var smaller: Bool? = nil
}

struct BridgeReply: Decodable {
    var rows: [ScanRow]?
    var warnings: ScanWarnings?
    var output: String?
    var detail: String?
    var error: String?
    var cancelled: Bool?
    var pageCount: Int?
    var beforeBytes: Int64?
    var afterBytes: Int64?
    var signed: Bool?
    var problem: String?
    var partNames: [String]?
}

struct EngineError: LocalizedError {
    let detail: String
    var errorDescription: String? { detail }
}

final class EngineBridge: @unchecked Sendable {
    private let root: URL
    private let queue = DispatchQueue(label: "MikaRoll.Native.Engine")
    private let lock = NSLock()
    private var running: Process?
    private var cancelled = false

    init(root: URL) { self.root = root }

    func execute(_ request: BridgeRequest) async throws -> BridgeReply {
        try await withCheckedThrowingContinuation { continuation in
            lock.withLock { cancelled = false }
            queue.async { [self] in
                continuation.resume(with: Result { try self.run(request) })
            }
        }
    }

    func cancel() {
        lock.withLock {
            cancelled = true
            if let running, running.isRunning { running.terminate() }
        }
    }

    private func run(_ request: BridgeRequest) throws -> BridgeReply {
        // File-backed streams keep the child from blocking on a large response.
        let work = FileManager.default.temporaryDirectory
            .appendingPathComponent("mikaroll-native-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: work, withIntermediateDirectories: false,
                                                attributes: [.posixPermissions: 0o700])
        defer { try? FileManager.default.removeItem(at: work) }
        let input = work.appendingPathComponent("request.json")
        let output = work.appendingPathComponent("reply.json")
        try JSONEncoder().encode(request).write(to: input)
        try Data().write(to: output)
        let reader = try FileHandle(forReadingFrom: input)
        let writer = try FileHandle(forWritingTo: output)
        defer { try? reader.close(); try? writer.close() }

        let process = Process()
        #if MIKAROLL_BUNDLE
        process.executableURL = root.appendingPathComponent("worker/MikaRollWorker")
        process.currentDirectoryURL = work
        process.environment = [
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "HOME": FileManager.default.homeDirectoryForCurrentUser.path,
            "TMPDIR": FileManager.default.temporaryDirectory.path,
            "LANG": "en_US.UTF-8"
        ]
        #else
        process.executableURL = root.appendingPathComponent(".conda/bin/python")
        process.currentDirectoryURL = root
        process.arguments = [root.appendingPathComponent("native-macos/engine_worker.py").path]
        #endif
        process.standardInput = reader
        process.standardOutput = writer
        process.standardError = FileHandle.nullDevice
        try lock.withLock {
            guard !cancelled else { throw CancellationError() }
            try process.run()
            running = process
        }
        process.waitUntilExit()
        lock.withLock { running = nil }
        let wasCancelled = lock.withLock { cancelled }
        let data = try Data(contentsOf: output)
        guard process.terminationStatus == 0, let reply = try? JSONDecoder().decode(BridgeReply.self, from: data) else {
            if wasCancelled { throw CancellationError() }
            throw EngineError(detail: "转换进程未返回有效结果。请检查应用文件及转换依赖是否完整。")
        }
        // Preserve a result atomically published just before a stop request.
        if reply.cancelled == true || (wasCancelled && reply.output == nil) { throw CancellationError() }
        if let error = reply.error { throw EngineError(detail: error) }
        return reply
    }
}
