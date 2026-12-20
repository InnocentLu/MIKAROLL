import AppKit
import CoreImage
import ImageIO
import Vision

// Normalized, top-left origin, clockwise. Keep all editing in displayed-image coordinates.
struct PaperQuad: Equatable, Sendable {
    var corners: [CGPoint]
    static let full = PaperQuad(corners: [.zero, .init(x: 1, y: 0), .init(x: 1, y: 1), .init(x: 0, y: 1)])

    mutating func move(_ index: Int, from start: CGPoint, by delta: CGSize, in size: CGSize) {
        guard size.width > 0, size.height > 0, corners.indices.contains(index) else { return }
        var next = self
        next.corners[index] = CGPoint(
            x: min(1, max(0, start.x + delta.width / size.width)),
            y: min(1, max(0, start.y + delta.height / size.height)))
        if next.valid { self = next }
    }

    var valid: Bool {
        guard corners.count == 4 else { return false }
        for i in 0..<4 {
            let a = corners[i], b = corners[(i+1)%4], c = corners[(i+2)%4]
            guard (0...1).contains(a.x), (0...1).contains(a.y),
                  (b.x-a.x)*(c.y-b.y) - (b.y-a.y)*(c.x-b.x) > 0.001 else { return false }
        }
        return true
    }
}

enum PhotoProcessing {
    @MainActor
    static func copyText(_ result: String, to board: NSPasteboard) -> Bool {
        guard !result.isEmpty else { return false }
        let revision = board.clearContents()
        return board.setString(result, forType: .string) && board.changeCount == revision
            && board.string(forType: .string) == result
    }

    static func load(_ url: URL, forText: Bool) throws -> CGImage {
        guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
              let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
              let w = properties[kCGImagePropertyPixelWidth] as? Int,
              let h = properties[kCGImagePropertyPixelHeight] as? Int, w > 0, h > 0 else {
            throw EngineError(detail: "无法读取图片，请检查原文件是否完整。")
        }
        guard CGImageSourceGetCount(source) == 1 else {
            throw EngineError(detail: "这张图片有多帧或多页，请先将需要的一页保存为单张图片。")
        }
        guard forText || w <= 64_000_000 / h else {
            throw EngineError(detail: "照片超过 6400 万像素，请先缩小图片再裁边。")
        }
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceThumbnailMaxPixelSize: forText ? min(4608, max(w,h)) : max(w,h),
            kCGImageSourceShouldCacheImmediately: true
        ]
        guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else {
            throw EngineError(detail: "无法解码图片，请尝试使用 PNG 或 JPEG。")
        }
        return image
    }

    static func text(_ url: URL) throws -> String {
        let image = try load(url, forText: true)
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.recognitionLanguages = ["zh-Hans", "en-US", "zh-Hant"]
        request.usesLanguageCorrection = true
        do {
            try VNImageRequestHandler(cgImage: image).perform([request])
        } catch {
            throw EngineError(detail: "本机文字识别失败，请换一张清晰的图片重试。\n" + error.localizedDescription)
        }
        let result = (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }
            .joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
        guard !result.isEmpty else {
            throw EngineError(detail: "没有识别到文字，请检查清晰度、光线和文字方向。")
        }
        return result
    }

    static func suggest(_ image: CGImage) -> PaperQuad? {
        let handler = VNImageRequestHandler(cgImage: image)
        let document = VNDetectDocumentSegmentationRequest()
        try? handler.perform([document])
        let request = VNDetectRectanglesRequest()
        request.minimumSize = 0.3
        request.minimumAspectRatio = 0.25
        request.quadratureTolerance = 35
        request.maximumObservations = 6
        let detected = (document.results ?? []).filter { $0.confidence >= 0.6 }
        if detected.isEmpty { try? handler.perform([request]) }
        let candidates = (detected + (request.results ?? [])).sorted {
            $0.boundingBox.width * $0.boundingBox.height > $1.boundingBox.width * $1.boundingBox.height
        }
        for r in candidates {
            let quad = PaperQuad(corners: [r.topLeft, r.topRight, r.bottomRight, r.bottomLeft].map {
                CGPoint(x: $0.x, y: 1 - $0.y)
            })
            if quad.valid {
                // Vision may include a narrow strip of the desk. Inset only the
                // initial suggestion, never the user's confirmed coordinates.
                let center = CGPoint(x: quad.corners.map(\.x).reduce(0,+)/4,
                                     y: quad.corners.map(\.y).reduce(0,+)/4)
                let inset = PaperQuad(corners: quad.corners.map {
                    // Do not trim writing when the page already fills the photograph.
                    func adjust(_ edge: CGFloat, toward mid: CGFloat) -> CGFloat {
                        if edge < 0.005 { return 0 }
                        if edge > 0.995 { return 1 }
                        return edge + 0.013 * (mid - edge)
                    }
                    let corner = $0
                    if corner.y > 0.99 && corner.x < 0.01 { return CGPoint(x: 0, y: 1) }
                    if corner.y > 0.99 && corner.x > 0.99 { return CGPoint(x: 1, y: 1) }
                    return CGPoint(x: adjust(corner.x, toward: center.x), y: adjust(corner.y, toward: center.y))
                })
                return inset.valid ? inset : quad
            }
        }
        return nil
    }

    static func corrected(_ image: CGImage, quad: PaperQuad) throws -> CGImage {
        guard quad.valid else { throw EngineError(detail: "四角不能交叉或重叠，请重新调整。") }
        let w = image.width, h = image.height
        let points = quad.corners.map { CGPoint(x: $0.x * CGFloat(w), y: (1-$0.y) * CGFloat(h)) }
        // Mask before interpolation. No off-paper pixels or original photo are embedded in the PDF.
        guard let rgb = CGColorSpace(name: CGColorSpace.sRGB),
              let canvas = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0,
                                     space: rgb, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else {
            throw EngineError(detail: "没有足够的内存处理此照片。")
        }
        let frame = CGRect(x: 0, y: 0, width: w, height: h)
        canvas.setFillColor(gray: 1, alpha: 1)
        canvas.fill(frame)
        canvas.setShouldAntialias(false)
        canvas.addLines(between: points)
        canvas.closePath()
        canvas.clip()
        canvas.draw(image, in: frame)
        guard let masked = canvas.makeImage() else { throw EngineError(detail: "无法裁剪图片。") }
        let corrected = CIImage(cgImage: masked).applyingFilter("CIPerspectiveCorrection", parameters: [
            "inputTopLeft": CIVector(cgPoint: points[0]), "inputTopRight": CIVector(cgPoint: points[1]),
            "inputBottomRight": CIVector(cgPoint: points[2]), "inputBottomLeft": CIVector(cgPoint: points[3])
        ])
        let bounds = corrected.extent.insetBy(dx: 1, dy: 1).integral
        guard bounds.width >= 2, bounds.height >= 2, bounds.width*bounds.height <= 80_000_000,
              let result = CIContext().createCGImage(corrected, from: bounds, format: .RGBA8, colorSpace: rgb)
        else { throw EngineError(detail: "无法校正这个范围，请重新调整四角。") }
        return result
    }

    static func save(_ image: CGImage, quad: PaperQuad, source: URL, folder: URL,
                     style: ScanStyle = .enhanced, format: ScanFormat = .pdf) throws -> URL {
        try write(style.render(corrected(image, quad: quad)), source: source, folder: folder, format: format)
    }

    static func write(_ processed: CGImage, source: URL, folder: URL, format: ScanFormat) throws -> URL {
        let data = NSMutableData()
        let png = format == .png
        guard let destination = CGImageDestinationCreateWithData(data, (png ? "public.png" : "public.jpeg") as CFString, 1, nil)
        else { throw EngineError(detail: "无法创建扫描文件。") }
        CGImageDestinationAddImage(destination, processed, [kCGImageDestinationLossyCompressionQuality: 0.94] as CFDictionary)
        guard CGImageDestinationFinalize(destination),
              let encoded = CGImageSourceCreateWithData(data, nil),
              let page = CGImageSourceCreateImageAtIndex(encoded, 0, nil),
              page.width == processed.width, page.height == processed.height else {
            throw EngineError(detail: "扫描图像校验失败，未保存结果。")
        }
        let fileData = format == .pdf ? try pdfData(page) : data as Data
        let ext = "." + format.rawValue
        let staged = folder.appendingPathComponent(".mikaroll-\(UUID().uuidString)" + ext)
        try fileData.write(to: staged, options: .withoutOverwriting)
        defer { try? FileManager.default.removeItem(at: staged) }
        if format == .pdf {
            guard let doc = CGPDFDocument(staged as CFURL), doc.numberOfPages == 1, doc.page(at: 1) != nil else {
                throw EngineError(detail: "PDF 校验失败，未保存结果。")
            }
        }
        let name = source.deletingPathExtension().lastPathComponent + "-裁边"
        for index in 0..<10000 {
            let file = folder.appendingPathComponent(name + (index == 0 ? "" : "_\(index)") + ext)
            // Atomically publish only if the destination does not exist.
            let result = staged.withUnsafeFileSystemRepresentation { src in
                file.withUnsafeFileSystemRepresentation { dst in renamex_np(src!, dst!, UInt32(RENAME_EXCL)) }
            }
            if result == 0 { return file }
            if errno != EEXIST { throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO) }
        }
        throw EngineError(detail: "同名文件过多，请更换输出位置。")
    }

    private static func pdfData(_ page: CGImage) throws -> Data {
        let scale = 842 / CGFloat(max(page.width, page.height))
        var box = CGRect(x: 0, y: 0, width: CGFloat(page.width)*scale, height: CGFloat(page.height)*scale)
        let data = NSMutableData()
        guard let sink = CGDataConsumer(data: data),
              let pdf = CGContext(consumer: sink, mediaBox: &box, nil) else {
            throw EngineError(detail: "无法创建 PDF。")
        }
        pdf.beginPDFPage(nil)
        pdf.draw(page, in: box)
        pdf.endPDFPage()
        pdf.closePDF()
        return data as Data
    }
}
