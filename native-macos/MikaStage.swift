import AppKit
import ImageIO
import SwiftUI

final class MikaArt {
    let character: NSImage
    let halo: NSImage
    let stars: NSImage
    let words: NSImage
    let roll: NSImage
    let completed: NSImage
    let gif: URL

    init(root: URL) throws {
        func read(_ resource: String) throws -> NSImage {
            guard let image = NSImage(contentsOf: root.appendingPathComponent(resource)) else {
                throw EngineError(detail: "缺少本地素材 \(resource)")
            }
            return image
        }
        character = try read("image/mascot-v3/character.png")
        halo = try read("native-macos/assets/halo-repaired.png")
        stars = try read("image/mascot-v3/stars.png")
        let sheet = try read("image/mascot-v3/words.png")
        var rectangle = CGRect(origin: .zero, size: sheet.size)
        guard let full = sheet.cgImage(forProposedRect: &rectangle, context: nil, hints: nil),
              let cropped = full.cropping(to: CGRect(x: 816, y: 612, width: 281, height: 479)) else {
            throw EngineError(detail: "无法加载「餵我」图层。")
        }
        words = NSImage(cgImage: cropped, size: NSSize(width: 281, height: 479))
        roll = try read("native-macos/assets/roll.png")
        completed = try read("image/down.jpg")
        gif = root.appendingPathComponent("image/doing.gif")
    }
}

struct MikaStage: View {
    @ObservedObject var model: WorkbenchModel
    let art: MikaArt

    var body: some View {
        GeometryReader { area in
            let size = min(area.size.width, area.size.height, 374)
            Group {
                if model.running {
                    GIFView(url: art.gif, reduced: model.reduced)
                } else if model.done {
                    Image(nsImage: art.completed).resizable().scaledToFit().clipShape(RoundedRectangle(cornerRadius: 20))
                } else {
                    TimelineView(.animation(minimumInterval: 1 / 30, paused: model.reduced)) { tick in
                        idle(size: size, date: tick.date)
                    }
                }
            }
            .frame(width: size, height: size)
            .position(x: area.size.width / 2, y: area.size.height / 2)
        }
    }

    private func idle(size: CGFloat, date: Date) -> some View {
        let elapsed = model.reduced ? nil : model.reception.map { date.timeIntervalSince($0.at) }
        let reaction = elapsed.map { pulse($0, 0.09, 0.73) } ?? 0
        let landing = elapsed.map { pulse($0, 0.63, 0.89) } ?? 0
        let phase = date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 0.9)
        let scale = model.reduced || model.waitingForDrop || elapsed != nil ? 1 : 1 + 0.13 * pow(sin(.pi * phase / 0.9), 2)
        let unit = size / 1173
        return ZStack(alignment: .topLeading) {
            ZStack {
                Image(nsImage: art.halo).resizable()
                Image(nsImage: art.character).resizable()
            }
            .frame(width: size, height: size)
            .scaleEffect(x: 1 + 0.011 * reaction + 0.013 * landing,
                         y: 1 + 0.021 * reaction - 0.013 * landing, anchor: .bottom)
            .offset(y: -38 * unit * reaction)
            Image(nsImage: art.stars).resizable().frame(width: size, height: size)
                .offset(y: -16 * unit * reaction)
            Image(nsImage: art.words).resizable()
                .frame(width: 281 * unit * scale, height: 479 * unit * scale)
                .position(x: (956.5 + 64.6) * unit, y: 851.5 * unit)
        }
        .frame(width: size, height: size)
    }

    private func pulse(_ elapsed: Double, _ start: Double, _ end: Double) -> Double {
        guard start < elapsed && elapsed < end else { return 0 }
        return pow(sin(.pi * (elapsed - start) / (end - start)), 2)
    }
}

private final class GIFFrame: ObservableObject {
    @Published var image: CGImage?
}

private struct GIFView: View {
    let url: URL
    let reduced: Bool
    @StateObject private var frame = GIFFrame()

    var body: some View {
        Group {
            if let image = frame.image {
                Image(decorative: image, scale: 1).resizable().scaledToFit()
            }
        }
        .task(id: reduced) {
            guard let source = CGImageSourceCreateWithURL(url as CFURL, nil) else { return }
            let count = CGImageSourceGetCount(source)
            guard count > 0 else { return }
            var index = 0
            while !Task.isCancelled {
                frame.image = CGImageSourceCreateImageAtIndex(source, index, [kCGImageSourceShouldCache: false] as CFDictionary)
                if reduced { return }
                let properties = CGImageSourceCopyPropertiesAtIndex(source, index, nil) as? [CFString: Any]
                let gif = properties?[kCGImagePropertyGIFDictionary] as? [CFString: Double]
                let delay = gif?[kCGImagePropertyGIFUnclampedDelayTime] ?? gif?[kCGImagePropertyGIFDelayTime] ?? 0.06
                try? await Task.sleep(for: .seconds(max(0.02, delay)))
                index = (index + 1) % count
            }
        }
    }
}
