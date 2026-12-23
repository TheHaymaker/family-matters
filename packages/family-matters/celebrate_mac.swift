import Cocoa
import Darwin
import ImageIO
import QuartzCore

// Single-window GPU-composited transparent Cinco Identity Generator 2.5 overlay for macOS.
// Faithful to the Tim & Eric "Celery Man" sketch (Windows 3.1 / Cinco 2.5 retro chrome,
// scattered multi-window collage mixing all cached GIF clips, subtle CRT scanlines,
// "Paul's COMPUTER" terminal box, interactive "Kick up the 4d3d3d3" button, and
// single-action dismissal via click or Escape/Return/Space).
//
// Usage:
//   celebrate_mac --daemon <sock_path> [gifs_us_sep title box_w box_h count close_after [message]]
//   celebrate_mac <gifs_us_sep> <title> <box_w> <box_h> <count> <close_after> [message]

struct GifData {
    let frames: [CGImage]
    let delays: [Double]
    let width: CGFloat
    let height: CGFloat
}

struct ShowRequest {
    let gifPaths: [String]
    let title: String
    let boxW: CGFloat
    let boxH: CGFloat
    let count: Int
    let closeAfter: Double
    let message: String
}

struct CincoTileHandle {
    let outer: CALayer
    let titleBar: CALayer
    let titleLayer: CATextLayer
    let btnLeft: CALayer
    let btnDown: CALayer
    let btnUp: CALayer
}

final class GifCache {
    private var entries: [String: (GifData, CAKeyframeAnimation?)] = [:]
    private var order: [String] = []
    private let maxEntries = 16

    func load(path: String, maxW: CGFloat, maxH: CGFloat) -> (GifData, CAKeyframeAnimation?)? {
        guard !path.isEmpty else { return nil }
        let key = "\(path)|\(Int(maxW))x\(Int(maxH))"
        if let hit = entries[key] { return hit }
        guard let gif = decodeGif(path: path, maxW: maxW, maxH: maxH) else { return nil }
        let anim = makeKeyframeAnimation(gif: gif)
        let val = (gif, anim)
        entries[key] = val
        order.append(key)
        if order.count > maxEntries, let oldest = order.first {
            order.removeFirst()
            entries.removeValue(forKey: oldest)
        }
        return val
    }

    private func decodeGif(path: String, maxW: CGFloat, maxH: CGFloat) -> GifData? {
        let url = URL(fileURLWithPath: path)
        guard let src = CGImageSourceCreateWithURL(url as CFURL, nil) else { return nil }
        let n = CGImageSourceGetCount(src)
        guard n > 0, let first = CGImageSourceCreateImageAtIndex(src, 0, nil) else { return nil }

        let origW = CGFloat(first.width)
        let origH = CGFloat(first.height)
        let scale = min(1.0, min(maxW / max(1, origW), maxH / max(1, origH)))
        let dispW = max(1, round(origW * scale))
        let dispH = max(1, round(origH * scale))
        let maxPixel = Int(max(dispW, dispH) * 2)

        let opts: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceThumbnailMaxPixelSize: maxPixel,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceShouldCacheImmediately: true,
        ]

        let limit = min(n, 600)
        var frames: [CGImage] = []
        var delays: [Double] = []
        frames.reserveCapacity(limit)
        delays.reserveCapacity(limit)

        for i in 0..<limit {
            if let img = CGImageSourceCreateThumbnailAtIndex(src, i, opts as CFDictionary)
                ?? CGImageSourceCreateImageAtIndex(src, i, nil) {
                frames.append(img)
                var d = 0.1
                if let props = CGImageSourceCopyPropertiesAtIndex(src, i, nil) as? [CFString: Any],
                   let gifProps = props[kCGImagePropertyGIFDictionary] as? [CFString: Any] {
                    if let unclamped = gifProps[kCGImagePropertyGIFUnclampedDelayTime] as? Double, unclamped >= 0.02 {
                        d = unclamped
                    } else if let clamped = gifProps[kCGImagePropertyGIFDelayTime] as? Double, clamped >= 0.02 {
                        d = clamped
                    }
                }
                delays.append(d)
            }
        }
        guard !frames.isEmpty else { return nil }
        return GifData(frames: frames, delays: delays, width: dispW, height: dispH)
    }

    private func makeKeyframeAnimation(gif: GifData) -> CAKeyframeAnimation? {
        guard gif.frames.count > 1 else { return nil }
        let total = gif.delays.reduce(0, +)
        guard total > 0 else { return nil }
        var keyTimes: [NSNumber] = []
        var t = 0.0
        for d in gif.delays {
            keyTimes.append(NSNumber(value: t / total))
            t += d
        }
        let anim = CAKeyframeAnimation(keyPath: "contents")
        anim.values = gif.frames
        anim.keyTimes = keyTimes
        anim.duration = total
        anim.calculationMode = .discrete
        anim.repeatCount = .infinity
        anim.isRemovedOnCompletion = false
        return anim
    }
}

func makeScanlinePatternColor() -> CGColor? {
    let w = 4, h = 3
    let bytesPerRow = w * 4
    var pixels = [UInt8](repeating: 0, count: bytesPerRow * h)
    for x in 0..<w {
        let off = 2 * bytesPerRow + x * 4
        pixels[off + 3] = 38 // ~15% black CRT scanline
    }
    let cs = CGColorSpaceCreateDeviceRGB()
    guard let ctx = CGContext(
        data: &pixels, width: w, height: h, bitsPerComponent: 8,
        bytesPerRow: bytesPerRow, space: cs,
        bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
    ), let img = ctx.makeImage() else { return nil }
    let nsImg = NSImage(cgImage: img, size: NSSize(width: w, height: h))
    return NSColor(patternImage: nsImg).cgColor
}

final class CascadeView: NSView {
    var tiles: [CincoTileHandle] = []
    var terminalLayer: CALayer?
    var fourDBtnRect: CGRect = .zero
    var dismissBtnRect: CGRect = .zero
    var onDismiss: (() -> Void)?
    var onKick4d: (() -> Void)?

    override var isFlipped: Bool { true }
    override var acceptsFirstResponder: Bool { true }

    override func mouseDown(with event: NSEvent) {
        let pt = convert(event.locationInWindow, from: nil)
        if !fourDBtnRect.isEmpty && fourDBtnRect.contains(pt) {
            onKick4d?()
            return
        }
        if !dismissBtnRect.isEmpty && dismissBtnRect.contains(pt) {
            onDismiss?()
            return
        }
        if let term = terminalLayer, term.frame.contains(pt) {
            onDismiss?()
            return
        }
        for tile in tiles.reversed() {
            if tile.outer.frame.contains(pt) {
                onDismiss?()
                return
            }
        }
    }

    override func keyDown(with event: NSEvent) {
        if event.keyCode == 53 || event.keyCode == 36 || event.keyCode == 49 {
            onDismiss?()
        }
    }
}

final class OverlayController {
    private let cache = GifCache()
    private let daemonMode: Bool
    private let idleExitSec: Double = 600.0
    private let scanlineColor: CGColor? = makeScanlinePatternColor()
    private var window: NSWindow?
    private var rootView: CascadeView?
    private var pendingWork: [DispatchWorkItem] = []
    private var autoCloseWork: DispatchWorkItem?
    private var idleWork: DispatchWorkItem?
    private var isVisible = false

    private var activeReq: ShowRequest?
    private var loadedClips: [(GifData, CAKeyframeAnimation?)] = []
    private var activeScreenFrame: CGRect = .zero
    private var activeScale: CGFloat = 2.0
    private var terminalTextLayer: CATextLayer?
    private var fourDBtnLayer: CALayer?
    private var dismissBtnLayer: CALayer?
    private var fourDLevel: Int = 0
    private var spawnedCount: Int = 0

    init(daemonMode: Bool) {
        self.daemonMode = daemonMode
    }

    private func activeScreen() -> NSScreen {
        let mouse = NSEvent.mouseLocation
        return NSScreen.screens.first(where: { NSMouseInRect(mouse, $0.frame, false) })
            ?? NSScreen.main
            ?? NSScreen.screens[0]
    }

    private func ensureWindow(for screen: NSScreen) -> (NSWindow, CascadeView) {
        let frame = screen.visibleFrame
        if let win = window, let view = rootView {
            win.setFrame(frame, display: false)
            view.frame = CGRect(origin: .zero, size: frame.size)
            return (win, view)
        }
        let win = NSWindow(
            contentRect: frame,
            styleMask: [.borderless],
            backing: .buffered,
            defer: false
        )
        win.isOpaque = false
        win.backgroundColor = .clear
        win.hasShadow = false
        win.level = .floating
        win.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .transient]
        win.isReleasedWhenClosed = false

        let view = CascadeView(frame: CGRect(origin: .zero, size: frame.size))
        view.wantsLayer = true
        view.layer?.backgroundColor = NSColor.clear.cgColor
        view.onDismiss = { [weak self] in self?.dismiss() }
        view.onKick4d = { [weak self] in self?.kick4d3d3d3() }
        win.contentView = view
        window = win
        rootView = view
        return (win, view)
    }

    private func cancelPending() {
        for item in pendingWork { item.cancel() }
        pendingWork.removeAll()
        autoCloseWork?.cancel()
        autoCloseWork = nil
    }

    private func addBevel(to layer: CALayer, size: CGSize, inset: CGFloat, scale: CGFloat) {
        let hi = NSColor.white.cgColor
        let sh = NSColor(white: 0.533, alpha: 1.0).cgColor // #888888
        let top = CALayer(); top.frame = CGRect(x: inset, y: inset, width: size.width - inset * 2, height: 1); top.backgroundColor = hi; top.contentsScale = scale
        let left = CALayer(); left.frame = CGRect(x: inset, y: inset, width: 1, height: size.height - inset * 2); left.backgroundColor = hi; left.contentsScale = scale
        let bot = CALayer(); bot.frame = CGRect(x: inset, y: size.height - inset - 1, width: size.width - inset * 2, height: 1); bot.backgroundColor = sh; bot.contentsScale = scale
        let right = CALayer(); right.frame = CGRect(x: size.width - inset - 1, y: inset, width: 1, height: size.height - inset * 2); right.backgroundColor = sh; right.contentsScale = scale
        layer.addSublayer(top); layer.addSublayer(left); layer.addSublayer(bot); layer.addSublayer(right)
    }

    private func setCincoActive(_ tile: CincoTileHandle, active: Bool) {
        let barCol = active ? NSColor.white.cgColor : NSColor(white: 0.80, alpha: 1.0).cgColor
        let txtCol = active ? NSColor.black.cgColor : NSColor(white: 0.40, alpha: 1.0).cgColor
        tile.titleBar.backgroundColor = barCol
        tile.btnLeft.backgroundColor = barCol
        tile.btnDown.backgroundColor = barCol
        tile.btnUp.backgroundColor = barCol
        tile.titleLayer.foregroundColor = txtCol
        tile.outer.shadowOpacity = active ? 0.42 : 0.25
        tile.outer.shadowRadius = active ? 12 : 6
    }

    private func makeCincoFrame(
        frame: CGRect,
        title: String,
        active: Bool,
        scale: CGFloat,
        contentBuilder: (CALayer, CGRect) -> Void
    ) -> CincoTileHandle {
        let titleH: CGFloat = 22
        let bezel: CGFloat = 3

        let outer = CALayer()
        outer.frame = frame
        outer.backgroundColor = NSColor(white: 0.80, alpha: 1.0).cgColor // #cccccc
        outer.borderWidth = 1.0
        outer.borderColor = NSColor.black.cgColor
        outer.shadowColor = NSColor.black.cgColor
        outer.shadowOffset = CGSize(width: 2, height: 4)
        outer.shadowPath = CGPath(rect: CGRect(origin: .zero, size: frame.size), transform: nil)
        outer.contentsScale = scale

        addBevel(to: outer, size: frame.size, inset: 1, scale: scale)

        let bar = CALayer()
        bar.frame = CGRect(x: 1, y: 1, width: frame.width - 2, height: titleH)
        bar.contentsScale = scale
        outer.addSublayer(bar)

        let barLine = CALayer()
        barLine.frame = CGRect(x: 0, y: titleH - 1, width: bar.frame.width, height: 1)
        barLine.backgroundColor = NSColor.black.cgColor
        bar.addSublayer(barLine)

        let btnLeft = CALayer()
        btnLeft.frame = CGRect(x: 0, y: 0, width: 24, height: titleH - 1)
        btnLeft.contentsScale = scale
        let dash = CALayer()
        dash.frame = CGRect(x: 6, y: 9.5, width: 12, height: 2)
        dash.backgroundColor = NSColor.black.cgColor
        btnLeft.addSublayer(dash)
        let divL = CALayer()
        divL.frame = CGRect(x: 23, y: 0, width: 1, height: titleH - 1)
        divL.backgroundColor = NSColor(white: 0.533, alpha: 1.0).cgColor
        btnLeft.addSublayer(divL)
        bar.addSublayer(btnLeft)

        let btnUp = CALayer()
        btnUp.frame = CGRect(x: bar.frame.width - 22, y: 0, width: 22, height: titleH - 1)
        btnUp.contentsScale = scale
        let divU = CALayer()
        divU.frame = CGRect(x: 0, y: 0, width: 1, height: titleH - 1)
        divU.backgroundColor = NSColor(white: 0.533, alpha: 1.0).cgColor
        btnUp.addSublayer(divU)
        let upTxt = CATextLayer()
        upTxt.string = "▲"
        upTxt.font = NSFont(name: "Arial", size: 9) ?? NSFont.systemFont(ofSize: 9)
        upTxt.fontSize = 9
        upTxt.foregroundColor = NSColor.black.cgColor
        upTxt.alignmentMode = .center
        upTxt.contentsScale = scale
        upTxt.frame = CGRect(x: 1, y: 4, width: 21, height: 13)
        btnUp.addSublayer(upTxt)
        bar.addSublayer(btnUp)

        let btnDown = CALayer()
        btnDown.frame = CGRect(x: bar.frame.width - 44, y: 0, width: 22, height: titleH - 1)
        btnDown.contentsScale = scale
        let divD = CALayer()
        divD.frame = CGRect(x: 0, y: 0, width: 1, height: titleH - 1)
        divD.backgroundColor = NSColor(white: 0.533, alpha: 1.0).cgColor
        btnDown.addSublayer(divD)
        let downTxt = CATextLayer()
        downTxt.string = "▼"
        downTxt.font = NSFont(name: "Arial", size: 9) ?? NSFont.systemFont(ofSize: 9)
        downTxt.fontSize = 9
        downTxt.foregroundColor = NSColor.black.cgColor
        downTxt.alignmentMode = .center
        downTxt.contentsScale = scale
        downTxt.frame = CGRect(x: 1, y: 4, width: 21, height: 13)
        btnDown.addSublayer(downTxt)
        bar.addSublayer(btnDown)

        let titleLayer = CATextLayer()
        titleLayer.string = title
        titleLayer.font = NSFont(name: "Arial", size: 12) ?? NSFont.systemFont(ofSize: 12)
        titleLayer.fontSize = 12
        titleLayer.alignmentMode = .left
        titleLayer.truncationMode = .end
        titleLayer.contentsScale = scale
        titleLayer.frame = CGRect(x: 31, y: 4, width: max(10, bar.frame.width - 78), height: 15)
        bar.addSublayer(titleLayer)

        let wrapRect = CGRect(
            x: 1 + bezel,
            y: 1 + titleH + bezel,
            width: frame.width - 2 - bezel * 2,
            height: frame.height - 2 - titleH - bezel * 2
        )
        let wrapper = CALayer()
        wrapper.frame = wrapRect
        wrapper.borderWidth = 1.0
        wrapper.borderColor = NSColor(white: 0.40, alpha: 1.0).cgColor
        wrapper.masksToBounds = true
        wrapper.contentsScale = scale
        outer.addSublayer(wrapper)

        contentBuilder(wrapper, CGRect(x: 1, y: 1, width: wrapRect.width - 2, height: wrapRect.height - 2))

        let handle = CincoTileHandle(
            outer: outer, titleBar: bar, titleLayer: titleLayer,
            btnLeft: btnLeft, btnDown: btnDown, btnUp: btnUp
        )
        setCincoActive(handle, active: active)
        return handle
    }

    private func makeGifTile(
        frame: CGRect,
        title: String,
        clip: (GifData, CAKeyframeAnimation?)?,
        scale: CGFloat
    ) -> CincoTileHandle {
        return makeCincoFrame(frame: frame, title: title, active: true, scale: scale) { wrapper, innerRect in
            if let (gif, anim) = clip {
                wrapper.backgroundColor = NSColor.white.cgColor
                let imgLayer = CALayer()
                imgLayer.frame = innerRect
                imgLayer.contents = gif.frames[0]
                imgLayer.contentsGravity = .resizeAspectFill
                imgLayer.masksToBounds = true
                imgLayer.contentsScale = scale
                if let anim = anim {
                    imgLayer.add(anim, forKey: "gif")
                }
                wrapper.addSublayer(imgLayer)
                if let scan = scanlineColor {
                    let scanLayer = CALayer()
                    scanLayer.frame = innerRect
                    scanLayer.backgroundColor = scan
                    wrapper.addSublayer(scanLayer)
                }
            } else {
                wrapper.backgroundColor = NSColor(calibratedRed: 0.122, green: 0.165, blue: 0.267, alpha: 1.0).cgColor
                let cardTxt = CATextLayer()
                cardTxt.string = title
                cardTxt.font = NSFont(name: "Georgia-BoldItalic", size: 24) ?? NSFont.boldSystemFont(ofSize: 24)
                cardTxt.fontSize = 24
                cardTxt.foregroundColor = NSColor(calibratedRed: 0.965, green: 0.769, blue: 0.282, alpha: 1.0).cgColor
                cardTxt.alignmentMode = .center
                cardTxt.contentsScale = scale
                cardTxt.frame = CGRect(x: 8, y: (innerRect.height - 32) / 2, width: innerRect.width - 16, height: 34)
                wrapper.addSublayer(cardTxt)
            }
        }
    }

    private func makeRetroButton(rect: CGRect, label: String, scale: CGFloat) -> CALayer {
        let btn = CALayer()
        btn.frame = rect
        btn.backgroundColor = NSColor(white: 0.80, alpha: 1.0).cgColor
        btn.borderWidth = 1.0
        btn.borderColor = NSColor.black.cgColor
        btn.shadowColor = NSColor.black.cgColor
        btn.shadowOpacity = 0.35
        btn.shadowRadius = 6
        btn.shadowOffset = CGSize(width: 1, height: 3)
        btn.contentsScale = scale
        addBevel(to: btn, size: rect.size, inset: 1, scale: scale)

        let txt = CATextLayer()
        txt.string = label
        txt.font = NSFont(name: "Arial-BoldMT", size: 12) ?? NSFont.boldSystemFont(ofSize: 12)
        txt.fontSize = 12
        txt.foregroundColor = NSColor.black.cgColor
        txt.alignmentMode = .center
        txt.contentsScale = scale
        txt.frame = CGRect(x: 6, y: (rect.height - 15) / 2, width: rect.width - 12, height: 16)
        btn.addSublayer(txt)
        return btn
    }

    // Choreographed scattered Cinco 2.5 positions inspired by celeryman.alexmeub.com
    private static let scatterSlots: [(CGFloat, CGFloat, Bool)] = [
        (0.50, 0.28, false),
        (0.71, 0.48, true),
        (0.30, 0.50, true),
        (0.18, 0.42, true),
        (0.82, 0.38, true),
        (0.45, 0.52, false),
        (0.28, 0.24, false),
        (0.72, 0.24, false),
        (0.58, 0.58, true),
        (0.22, 0.64, false),
        (0.78, 0.64, false),
        (0.40, 0.22, true),
        (0.61, 0.28, true),
        (0.34, 0.62, true),
        (0.67, 0.60, true),
        (0.50, 0.56, false),
        (0.20, 0.28, true),
        (0.80, 0.50, true),
        (0.38, 0.40, false),
        (0.62, 0.42, false),
    ]

    private func tileRectForIndex(_ idx: Int, clip: (GifData, CAKeyframeAnimation?)?, count: Int) -> CGRect {
        let chromeW: CGFloat = 10
        let chromeH: CGFloat = 32
        let sw = activeScreenFrame.width
        let sh = activeScreenFrame.height
        let usableH = (count > 1) ? max(320, sh - 190) : sh

        if count == 1 {
            let cw = max(180, clip?.0.width ?? 360)
            let ch = max(140, clip?.0.height ?? 200)
            let tw = cw + chromeW
            let th = ch + chromeH
            return CGRect(x: round((sw - tw) / 2), y: round(max(40, sh / 5)), width: tw, height: th)
        }

        let slot = OverlayController.scatterSlots[idx % OverlayController.scatterSlots.count]
        let ring = idx / OverlayController.scatterSlots.count
        let isPortrait = slot.2
        let baseW: CGFloat = isPortrait ? 196 : 296
        let baseH: CGFloat = isPortrait ? 286 : 210
        let tw = baseW + chromeW
        let th = baseH + chromeH

        let jx = CGFloat((ring * 31 + idx * 7) % 41 - 20) * (ring > 0 ? 1.3 : 0.35)
        let jy = CGFloat((ring * 23 + idx * 11) % 31 - 15) * (ring > 0 ? 1.3 : 0.35)
        let x = min(max(36, round(slot.0 * sw - tw / 2 + jx)), max(36, sw - tw - 36))
        let y = min(max(36, round(slot.1 * usableH - th / 2 + jy)), max(36, usableH - th + 65))
        return CGRect(x: x, y: y, width: tw, height: th)
    }

    private func spawnTileAt(_ idx: Int, title: String) {
        guard let view = rootView else { return }
        let clip: (GifData, CAKeyframeAnimation?)? = loadedClips.isEmpty ? nil : loadedClips[idx % loadedClips.count]
        let rect = tileRectForIndex(idx, clip: clip, count: max(2, activeReq?.count ?? 2))
        let tile = makeGifTile(frame: rect, title: title, clip: clip, scale: activeScale)

        CATransaction.begin()
        CATransaction.setDisableActions(true)
        if let prev = view.tiles.last {
            setCincoActive(prev, active: false)
        }
        if let term = view.terminalLayer {
            view.layer?.insertSublayer(tile.outer, below: term)
        } else {
            view.layer?.addSublayer(tile.outer)
        }
        view.tiles.append(tile)
        CATransaction.commit()
    }

    private func kick4d3d3d3() {
        guard isVisible, let req = activeReq else { return }
        fourDLevel += 1
        let msg = fourDLevel == 1 ? "4d3d3d3 engaged." : "4d3d3d3 MAXIMUM (x\(fourDLevel))."
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        terminalTextLayer?.string = msg
        CATransaction.commit()

        let burst = 8
        let startIdx = spawnedCount
        spawnedCount += burst
        for k in 0..<burst {
            let tileIdx = startIdx + k
            let item = DispatchWorkItem { [weak self] in
                guard let self = self, self.isVisible else { return }
                self.spawnTileAt(tileIdx, title: req.title)
            }
            pendingWork.append(item)
            DispatchQueue.main.asyncAfter(deadline: .now() + .milliseconds(55 * k), execute: item)
        }
    }

    private func clearAllLayers(_ view: CascadeView) {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        for t in view.tiles { t.outer.removeFromSuperlayer() }
        view.tiles.removeAll()
        view.terminalLayer?.removeFromSuperlayer()
        view.terminalLayer = nil
        fourDBtnLayer?.removeFromSuperlayer()
        fourDBtnLayer = nil
        dismissBtnLayer?.removeFromSuperlayer()
        dismissBtnLayer = nil
        terminalTextLayer = nil
        view.fourDBtnRect = .zero
        view.dismissBtnRect = .zero
        CATransaction.commit()
    }

    func show(_ req: ShowRequest) {
        cancelPending()
        idleWork?.cancel()
        idleWork = nil

        activeReq = req
        fourDLevel = 0
        loadedClips = req.gifPaths.compactMap { cache.load(path: $0, maxW: max(req.boxW, 300), maxH: max(req.boxH, 320)) }

        let screen = activeScreen()
        activeScreenFrame = screen.visibleFrame
        activeScale = screen.backingScaleFactor
        let (win, view) = ensureWindow(for: screen)
        clearAllLayers(view)

        let count = max(1, min(40, req.count))
        spawnedCount = count
        let showTerminal = (count > 1) || !req.message.isEmpty

        if showTerminal {
            let sw = activeScreenFrame.width
            let sh = activeScreenFrame.height
            let termW = min(680, sw - 60)
            let termH: CGFloat = 104
            let termX = round((sw - termW) / 2)
            let termY = round(sh - termH - 110)
            let termRect = CGRect(x: termX, y: termY, width: termW, height: termH)

            let termHandle = makeCincoFrame(frame: termRect, title: "Paul's COMPUTER", active: true, scale: activeScale) { wrapper, innerRect in
                wrapper.backgroundColor = NSColor.black.cgColor
                wrapper.borderColor = NSColor.black.cgColor
                let txt = CATextLayer()
                txt.string = req.message.isEmpty ? "Yes, Paul." : req.message
                txt.font = NSFont(name: "Menlo", size: 19) ?? NSFont.monospacedSystemFont(ofSize: 19, weight: .medium)
                txt.fontSize = 19
                txt.foregroundColor = NSColor.white.cgColor
                txt.alignmentMode = .left
                txt.isWrapped = true
                txt.contentsScale = activeScale
                txt.frame = CGRect(x: 12, y: 10, width: innerRect.width - 24, height: innerRect.height - 20)
                wrapper.addSublayer(txt)
                self.terminalTextLayer = txt
            }
            CATransaction.begin()
            CATransaction.setDisableActions(true)
            view.layer?.addSublayer(termHandle.outer)
            view.terminalLayer = termHandle.outer

            let btnY = termY + termH + 10
            let btnH: CGFloat = 34
            let b1W: CGFloat = 178
            let b2W: CGFloat = 132
            let gap: CGFloat = 12
            let startX = round((sw - (b1W + gap + b2W)) / 2)
            let b1Rect = CGRect(x: startX, y: btnY, width: b1W, height: btnH)
            let b2Rect = CGRect(x: startX + b1W + gap, y: btnY, width: b2W, height: btnH)
            let b1 = makeRetroButton(rect: b1Rect, label: "Kick up the 4d3d3d3", scale: activeScale)
            let b2 = makeRetroButton(rect: b2Rect, label: "Dismiss (Esc)", scale: activeScale)
            view.layer?.addSublayer(b1)
            view.layer?.addSublayer(b2)
            fourDBtnLayer = b1
            dismissBtnLayer = b2
            view.fourDBtnRect = b1Rect
            view.dismissBtnRect = b2Rect
            CATransaction.commit()
        }

        win.orderFrontRegardless()
        isVisible = true

        if count == 1 {
            let clip = loadedClips.first
            let rect = tileRectForIndex(0, clip: clip, count: 1)
            let tile = makeGifTile(frame: rect, title: req.title, clip: clip, scale: activeScale)
            CATransaction.begin()
            CATransaction.setDisableActions(true)
            if let term = view.terminalLayer {
                view.layer?.insertSublayer(tile.outer, below: term)
            } else {
                view.layer?.addSublayer(tile.outer)
            }
            view.tiles.append(tile)
            CATransaction.commit()
        } else {
            spawnTileAt(0, title: req.title)
            let staggerMs = 70
            for i in 1..<count {
                let item = DispatchWorkItem { [weak self] in
                    guard let self = self, self.isVisible else { return }
                    self.spawnTileAt(i, title: req.title)
                }
                pendingWork.append(item)
                DispatchQueue.main.asyncAfter(deadline: .now() + .milliseconds(staggerMs * i), execute: item)
            }
        }

        if req.closeAfter > 0 {
            let item = DispatchWorkItem { [weak self] in self?.dismiss() }
            autoCloseWork = item
            DispatchQueue.main.asyncAfter(deadline: .now() + req.closeAfter, execute: item)
        }
    }

    func dismiss() {
        cancelPending()
        if let view = rootView {
            clearAllLayers(view)
        }
        window?.orderOut(nil)
        isVisible = false

        if !daemonMode {
            NSApp.terminate(nil)
            return
        }
        idleWork?.cancel()
        let item = DispatchWorkItem { [weak self] in
            guard let self = self, !self.isVisible else { return }
            NSApp.terminate(nil)
        }
        idleWork = item
        DispatchQueue.main.asyncAfter(deadline: .now() + idleExitSec, execute: item)
    }
}

final class SocketServer {
    private let sockPath: String
    private var listenFD: Int32 = -1
    private var source: DispatchSourceRead?

    init(sockPath: String) {
        self.sockPath = sockPath
    }

    func start(onRequest: @escaping (ShowRequest) -> Void, onQuit: @escaping () -> Void) -> Bool {
        unlink(sockPath)
        let fd = socket(AF_UNIX, SOCK_STREAM, 0)
        guard fd >= 0 else { return false }

        var addr = sockaddr_un()
        addr.sun_family = sa_family_t(AF_UNIX)
        let bytes = Array(sockPath.utf8)
        let maxLen = MemoryLayout.size(ofValue: addr.sun_path)
        guard bytes.count < maxLen else {
            close(fd)
            return false
        }
        withUnsafeMutablePointer(to: &addr.sun_path) { ptr in
            ptr.withMemoryRebound(to: UInt8.self, capacity: maxLen) { dst in
                for (i, b) in bytes.enumerated() { dst[i] = b }
                dst[bytes.count] = 0
            }
        }

        let bindRes = withUnsafePointer(to: &addr) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sptr in
                bind(fd, sptr, socklen_t(MemoryLayout<sockaddr_un>.size))
            }
        }
        guard bindRes == 0, listen(fd, 8) == 0 else {
            close(fd)
            return false
        }
        chmod(sockPath, 0o600)
        _ = fcntl(fd, F_SETFL, O_NONBLOCK)
        listenFD = fd

        let src = DispatchSource.makeReadSource(fileDescriptor: fd, queue: DispatchQueue.global(qos: .userInteractive))
        src.setEventHandler {
            while true {
                let cfd = accept(fd, nil, nil)
                if cfd < 0 { break }
                _ = fcntl(cfd, F_SETFL, 0)
                var tv = timeval(tv_sec: 0, tv_usec: 250_000)
                _ = setsockopt(cfd, SOL_SOCKET, SO_RCVTIMEO, &tv, socklen_t(MemoryLayout<timeval>.size))
                var buf = [UInt8](repeating: 0, count: 8192)
                var data = Data()
                while true {
                    let n = read(cfd, &buf, buf.count)
                    if n <= 0 { break }
                    data.append(buf, count: n)
                    if data.contains(UInt8(ascii: "\n")) || data.count > 65536 { break }
                }
                close(cfd)
                guard let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { continue }
                if (obj["cmd"] as? String) == "quit" {
                    DispatchQueue.main.async { onQuit() }
                    continue
                }
                var paths: [String] = []
                if let list = obj["gifs"] as? [String] {
                    paths = list.filter { !$0.isEmpty }
                } else if let single = obj["gif"] as? String, !single.isEmpty {
                    paths = [single]
                }
                let req = ShowRequest(
                    gifPaths: paths,
                    title: obj["title"] as? String ?? "Celery Man",
                    boxW: CGFloat((obj["w"] as? NSNumber)?.doubleValue ?? 240),
                    boxH: CGFloat((obj["h"] as? NSNumber)?.doubleValue ?? 360),
                    count: (obj["count"] as? NSNumber)?.intValue ?? 1,
                    closeAfter: (obj["close_after"] as? NSNumber)?.doubleValue ?? 0,
                    message: obj["message"] as? String ?? ""
                )
                DispatchQueue.main.async { onRequest(req) }
            }
        }
        src.resume()
        source = src
        return true
    }

    func cleanup() {
        source?.cancel()
        source = nil
        if listenFD >= 0 {
            close(listenFD)
            listenFD = -1
        }
        unlink(sockPath)
    }
}

func parseRequest(_ args: [String]) -> ShowRequest? {
    guard args.count >= 6 else { return nil }
    let rawGifs = args[0]
    let paths = rawGifs.isEmpty ? [] : rawGifs.split(separator: "\u{1F}").map(String.init).filter { !$0.isEmpty }
    return ShowRequest(
        gifPaths: paths,
        title: args[1],
        boxW: CGFloat(Double(args[2]) ?? 240),
        boxH: CGFloat(Double(args[3]) ?? 360),
        count: Int(args[4]) ?? 1,
        closeAfter: Double(args[5]) ?? 0,
        message: args.count >= 7 ? args[6] : ""
    )
}

let rawArgs = Array(CommandLine.arguments.dropFirst())
var daemonSock: String? = nil
var reqArgs = rawArgs
if rawArgs.count >= 2 && rawArgs[0] == "--daemon" {
    daemonSock = rawArgs[1]
    reqArgs = Array(rawArgs.dropFirst(2))
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)

let controller = OverlayController(daemonMode: daemonSock != nil)
var server: SocketServer? = nil

func cleanupAndExit() {
    server?.cleanup()
    NSApp.terminate(nil)
}

if let sock = daemonSock {
    let srv = SocketServer(sockPath: sock)
    if srv.start(onRequest: { controller.show($0) }, onQuit: { cleanupAndExit() }) {
        server = srv
    }
}

signal(SIGTERM, SIG_IGN)
signal(SIGINT, SIG_IGN)
let sigTerm = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
sigTerm.setEventHandler { cleanupAndExit() }
sigTerm.resume()
let sigInt = DispatchSource.makeSignalSource(signal: SIGINT, queue: .main)
sigInt.setEventHandler { cleanupAndExit() }
sigInt.resume()

NSEvent.addGlobalMonitorForEvents(matching: .keyDown) { ev in
    if ev.keyCode == 53 { controller.dismiss() }
}
NSEvent.addLocalMonitorForEvents(matching: .keyDown) { ev in
    if ev.keyCode == 53 || ev.keyCode == 36 || ev.keyCode == 49 {
        controller.dismiss()
        return nil
    }
    return ev
}

if let initial = parseRequest(reqArgs) {
    DispatchQueue.main.async {
        controller.show(initial)
    }
} else if daemonSock == nil {
    fputs("usage: celebrate_mac [--daemon sock] <gifs> <title> <w> <h> <count> <close_after> [message]\n", stderr)
    exit(2)
}

app.run()
server?.cleanup()
