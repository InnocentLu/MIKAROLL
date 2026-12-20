import Accelerate
import CoreGraphics
import Foundation

enum ScanFormat: String, CaseIterable {
    case pdf, jpg, png
}

enum ScanStyle: String, CaseIterable {
    case enhanced = "增强彩色", clean = "洁净纸面", original = "原色", gray = "灰度", mono = "黑白"

    func render(_ image: CGImage, reduceBleed: Bool = false) throws -> CGImage {
        if self == .original || min(image.width, image.height) < 3 { return image }
        let w = image.width, h = image.height
        let issue = EngineError(detail: "无法处理这张图片，请缩小范围或选择原色。")
        guard let color = CGColorSpace(name: CGColorSpace.sRGB),
              let canvas = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8,
                bytesPerRow: w*4, space: color, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue),
              let ptr = canvas.data?.assumingMemoryBound(to: UInt8.self) else { throw issue }
        let bounds = CGRect(x: 0, y: 0, width: w, height: h)
        canvas.setFillColor(gray: 1, alpha: 1)
        canvas.fill(bounds)
        canvas.draw(image, in: bounds)
        let n = w*h
        var light = [UInt8](repeating: 0, count: n)
        for i in 0..<n {
            let p = ptr + 4*i
            light[i] = UInt8((77*Int(p[0]) + 150*Int(p[1]) + 29*Int(p[2])) >> 8)
        }
        removeEdgeShadows(ptr, light: &light, width: w, height: h)
        // Closing thin dark strokes before smoothing gives a local paper-white
        // estimate without feeding most of the ink back into the shadow map.
        let side = min(w,h)
        let kernel = UInt32(min(31, max(1, side/210*2+1)))
        var expanded = [UInt8](repeating: 0, count: n)
        var white = [UInt8](repeating: 0, count: n)
        func plane(_ bytes: UnsafeMutableRawBufferPointer) -> vImage_Buffer {
            vImage_Buffer(data: bytes.baseAddress!, height: UInt(h), width: UInt(w), rowBytes: w)
        }
        try light.withUnsafeMutableBytes { src in
            try expanded.withUnsafeMutableBytes { heavy in
                try white.withUnsafeMutableBytes { dest in
                    var a = plane(src), b = plane(heavy), c = plane(dest)
                    guard vImageMax_Planar8(&a, &b, nil, 0, 0, UInt(kernel), UInt(kernel), 0) == 0,
                          vImageBoxConvolve_Planar8(&b, &c, nil, 0, 0, kernel, kernel, 0,
                                                   vImage_Flags(kvImageEdgeExtend)) == 0 else { throw issue }
                }
            }
        }

        // Reuse the dilation scratch buffer for the narrower lighting estimate.
        // Keep a guard band around dark strokes, including their light fringes.
        let clean = self == .clean
        let colorEnhancement = self == .enhanced || clean
        var nearbyInk = [UInt8](repeating: 0, count: colorEnhancement ? n : 0)
        if colorEnhancement {
            for i in 0..<n {
                expanded[i] = UInt8(max(0, Int(white[i]) - Int(light[i])))
            }
            try expanded.withUnsafeMutableBytes { src in
                try nearbyInk.withUnsafeMutableBytes { dst in
                    var a = plane(src), b = plane(dst)
                    guard vImageMax_Planar8(&a, &b, nil, 0, 0, UInt(kernel), UInt(kernel), 0) == 0
                    else { throw issue }
                }
            }
            let narrow = max(3, (kernel/2) | 1)
            try light.withUnsafeMutableBytes { src in
                try expanded.withUnsafeMutableBytes { blurred in
                    var a = plane(src), b = plane(blurred)
                    guard vImageBoxConvolve_Planar8(&a, &b, nil, 0, 0, narrow, narrow, 0,
                            vImage_Flags(kvImageEdgeExtend)) == 0 else { throw issue }
                }
            }
        }

        // Estimate the neutral cast of the sheet from bright low-gradient
        // samples near the local white map, excluding ink and coloured regions.
        var cast = [0,0,0], samples = 0
        for i in stride(from: w+1, to: n-w-1, by: 11) {
            let y = Int(light[i])
            guard y >= 130, Int(white[i])-y < 9, abs(Int(light[i-1])-Int(light[i+1])) <= 4,
                  abs(Int(light[i-w])-Int(light[i+w])) <= 4 else { continue }
            let p = ptr + 4*i
            if max(p[0],p[1],p[2])-min(p[0],p[1],p[2]) > 14 { continue }
            for k in 0..<3 { cast[k] += Int(p[k])-y }
            samples += 1
        }
        cast = cast.map { samples > n/400 ? $0/samples : 0 }
        let peak = cast.max() ?? 0

        // A stroke has bright neighbours on opposite sides. A broad lighting
        // gradient usually has only one. Use this to keep even faint thin lines.
        let reach = max(2, Int(kernel)/3)
        for i in 0..<n {
            let p = ptr + 4*i
            let y = Int(light[i]), paper = max(105, Int(white[i]))
            let chroma = Int(max(p[0], p[1], p[2])) - Int(min(p[0], p[1], p[2]))
            var ridge = 0
            if i%w >= reach && i%w < w-reach && i >= reach*w && i < n-reach*w {
                let across = min(light[i-reach], light[i+reach])
                let down = min(light[i-reach*w], light[i+reach*w])
                ridge = max(0, Int(max(across,down))-y)
            }
            var fine = 0
            if colorEnhancement && i%w > 0 && i%w < w-1 && i >= w && i < n-w {
                fine = max(0, Int(max(min(light[i-1],light[i+1]),min(light[i-w],light[i+w])))-y)
            }
            var background = paper
            if colorEnhancement && chroma < 20 && y > 80 {
                // The bright side of a crease biases a wide white map. Blend
                // towards the local mean on smooth slopes, not on thin strokes.
                let local = Int(expanded[i])
                let smooth = min(100, max(0, 120 - max(0, local-y)*10))
                let slope = max(0, min(100, (paper-local-6)*9, 128-ridge*6))
                let confidence = min(smooth, slope, max(0,(y-80)*4), (20-chroma)*12, max(0, (10-fine)*15),
                                     max(0, (90-Int(nearbyInk[i]))*4))
                background -= min(44, max(0,paper-local-3))*confidence/100
                if clean {
                    // Only strengthen the correction on smooth, pale paper.
                    // Opposing gradients, chroma and the nearby ink envelope
                    // keep thin strokes and the edges of stamps out of this pass.
                    let crease = min(100, (paper-local-4)*14, 100 - max(0, local-y)*11)
                    let paperOnly = min(100, (y-122)*4, (15-chroma)*12,
                                        (16-ridge)*9, (7-fine)*16, (78-Int(nearbyInk[i]))*4)
                    let correction = min(40, max(0, background-local-1))
                    background -= correction * max(0, min(crease, paperOnly)) / 100
                }
            }
            let contrast = max(0,(background-y)*255/background)
            let delta = max(0,contrast - max(3,14-ridge))
            var density = delta * (86 + min(119,delta*3)) / 100
            if colorEnhancement && reduceBleed && chroma < 16 && y > 105 && density < 66 {
                // Only attenuate faint, diffuse marks away from foreground ink.
                // Do not try to reconstruct writing obscured by folds or bleed.
                let blank = min(100, (45-Int(nearbyInk[i]))*5, (66-density)*4)
                let soft = min(100, (15-ridge)*10, (16-chroma)*20, (y-105)*4, (10-fine)*15)
                density -= density * max(0,min(soft,blank)) / 140
            }
            // A soft black point keeps pressure variations in handwriting.
            let tone = max(y*30/100, 255-density)
            switch self {
            case .enhanced, .clean:
                // Shift the original RGB triplet along the neutral axis. Both
                // chromatic differences are retained even for pale coloured ink.
                let low = Int(min(p[0], p[1], p[2])), high = low + chroma
                let local = Int(white[i])
                let trust = max(0, min(100, (local-90)*3))
                let strength = trust * 900 / (900 + chroma*chroma/3)
                let shift = (tone-y)*strength/100
                // Limit the common offset by the brightest and darkest channels.
                let offset = max(-low, min(255-high, shift))
                // Neutralize the paper tint only in bright, flat areas.
                let neutral = max(0, min(100, 120-delta*7, (18-chroma)*10))
                for k in 0..<3 {
                    let value = Int(p[k]) + offset + (peak - cast[k])*neutral/100
                    p[k] = UInt8(min(255, value))
                }
            case .gray, .mono:
                // A solid fill can be wider than the illumination kernel. Do
                // not mistake coloured shapes or dark interiors for blank paper.
                let fill = min(100, max((chroma-14)*4, (112-Int(white[i]))*4, 0))
                let gray = (tone*(100-fill) + min(y,tone)*fill)/100
                let value = self == .mono ? (gray < 212 ? 0 : 255) : gray
                p[0] = UInt8(value); p[1] = UInt8(value); p[2] = UInt8(value)
            case .original: break
            }
        }
        guard let output = canvas.makeImage() else { throw issue }
        return output
    }

    // A curved sheet can leave a narrow wedge after the four-point transform.
    // Only neutral dark-to-light transitions that track the outer margin over
    // many adjacent lines qualify. Ignore isolated strokes and coloured seals.
    private func removeEdgeShadows(_ ptr: UnsafeMutablePointer<UInt8>, light: inout [UInt8],
                                   width w: Int, height h: Int) {
        guard min(w,h) >= 300 else { return }
        func edge(start: Int, step: Int, stride: Int, length: Int, depth: Int) {
            var widths = [Int](repeating: 0, count: length)
            for line in 0..<length {
                let base = start + line * stride
                for d in 0..<(depth/32) {
                    let dark = Int(light[base + d * step])
                    let paper = Int(light[base + (d+4) * step])
                    if dark < 115 && paper > 112 && paper - dark > 28 {
                        widths[line] = d+6
                        break
                    }
                    if dark > 135 { break }
                }
            }
            var first = 0
            while first < length {
                guard widths[first] > 0 else { first += 1; continue }
                var end = first + 1
                while end < length && widths[end] > 0 && abs(widths[end] - widths[end-1]) <= 4 { end += 1 }
                if end-first >= max(16,length/55) {
                    for line in first..<end {
                        let ref = start + line*stride + widths[line]*step
                        let background = max(112, light[ref])
                        for d in 0..<widths[line] {
                            let i = start + line*stride + d*step
                            let p = ptr + i*4
                            guard max(p[0],p[1],p[2]) - min(p[0],p[1],p[2]) < 35 else { continue }
                            light[i] = background
                            p[0] = background; p[1] = background; p[2] = background
                        }
                    }
                }
                first = end
            }
        }
        edge(start: 0, step: 1, stride: w, length: h, depth: w)
        edge(start: w-1, step: -1, stride: w, length: h, depth: w)
        edge(start: 0, step: w, stride: 1, length: w, depth: h)
        edge(start: (h-1)*w, step: -w, stride: 1, length: w, depth: h)
    }
}
