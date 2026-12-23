import Cocoa
import Darwin
import ImageIO
import QuartzCore

// Single-window GPU-composited transparent cascade overlay for macOS.
// One borderless transparent NSWindow hosts up to 40 CALayer mini-windows sharing a single
// decoded [CGImage] CAKeyframeAnimation (near-zero CPU during playback).
// Clicking any tile or pressing Escape/Return/Space dismisses the entire cascade at once.
//
// Usage:
//   celebrate_mac --daemon <sock_path> [gif_path title box_w box_h count close_after]
//   celebrate_mac <gif_path> <title> <box_w> <box_h> <count> <close_after>

struct GifData {
    let frames: [CGImage]
    let delays: [Double]
    let width: CGFloat
    let height: CGFloat
}

struct ShowRequest {
    let gifPath: String
    let title: String
    let boxW: CGFloat
    let boxH: CGFloat
    let count: Int
    let closeAfter: Double
}

struct TileHandle {
    let outer: CALayer
    let body: CALayer
    let bar: CALayer
    let dots: [CALayer]
    let titleLayer: CATextLayer
    let closeCross: CATextLayer
    let closeDotRect: CGRect // in tile-local (flipped) coordinates
}

final class GifCache {
    private var entries: [String: (GifData, CAKeyframeAnimation?)] = [:]
    private var order: [String] = []
    private let maxEntries = 8

    func load(path: String, maxW: CGFloat, maxH: CGFloat) -> (GifData, CAKeyframeAnimation?)? {
        guard !path.isEmpty else { return nil }
        let key = "\(path)|\(Int(maxW))x\(Int(maxH))"
        if let hit = entries[key] {
            return hit
        }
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

final class CascadeView: NSView {
    var tiles: [TileHandle] = []
    var onDismiss: (() -> Void)?
    private var trackingArea: NSTrackingArea?

    override var isFlipped: Bool { true }
    override var acceptsFirstResponder: Bool { true }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let ta = trackingArea { removeTrackingArea(ta) }
        let ta = NSTrackingArea(
            rect: bounds,
            options: [.mouseMoved, .activeAlways, .inVisibleRect],
            owner: self,
            userInfo: nil
        )
        addTrackingArea(ta)
        trackingArea = ta
    }

    override func mouseMoved(with event: NSEvent) {
        let pt = convert(event.locationInWindow, from: nil)
        guard let top = tiles.last else { return }
        let localPt = CGPoint(x: pt.x - top.outer.frame.origin.x, y: pt.y - top.outer.frame.origin.y)
        let hovering = top.closeDotRect.insetBy(dx: -4, dy: -4).contains(localPt)
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        top.closeCross.opacity = hovering ? 1.0 : 0.0
        CATransaction.commit()
    }

    override func mouseDown(with event: NSEvent) {
        let pt = convert(event.locationInWindow, from: nil)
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
    private var window: NSWindow?
    private var rootView: CascadeView?
    private var pendingWork: [DispatchWorkItem] = []
    private var autoCloseWork: DispatchWorkItem?
    private var idleWork: DispatchWorkItem?
    private var isVisible = false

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
        win.acceptsMouseMovedEvents = true

        let view = CascadeView(frame: CGRect(origin: .zero, size: frame.size))
        view.wantsLayer = true
        view.layer?.backgroundColor = NSColor.clear.cgColor
        view.onDismiss = { [weak self] in self?.dismiss() }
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

    private func setActiveStyle(_ tile: TileHandle, active: Bool) {
        let activeColors: [CGColor] = [
            NSColor(calibratedRed: 1.0, green: 0.373, blue: 0.341, alpha: 1.0).cgColor,
            NSColor(calibratedRed: 0.996, green: 0.737, blue: 0.180, alpha: 1.0).cgColor,
            NSColor(calibratedRed: 0.157, green: 0.784, blue: 0.251, alpha: 1.0).cgColor,
        ]
        let inactiveColor = NSColor(white: 0.34, alpha: 1.0).cgColor
        tile.outer.shadowOpacity = active ? 0.55 : 0.32
        tile.outer.shadowRadius = active ? 18 : 10
        tile.body.borderColor = NSColor(white: 1.0, alpha: active ? 0.22 : 0.12).cgColor
        tile.bar.backgroundColor = NSColor(white: active ? 0.18 : 0.14, alpha: 0.98).cgColor
        tile.titleLayer.foregroundColor = NSColor(white: active ? 0.92 : 0.58, alpha: 1.0).cgColor
        for (idx, dot) in tile.dots.enumerated() {
            dot.backgroundColor = active ? activeColors[idx] : inactiveColor
        }
        if !active {
            tile.closeCross.opacity = 0.0
        }
    }

    private func makeTile(
        frame: CGRect,
        title: String,
        gif: GifData?,
        anim: CAKeyframeAnimation?,
        scale: CGFloat
    ) -> TileHandle {
        let titleH: CGFloat = 26
        let cornerR: CGFloat = 10

        let outer = CALayer()
        outer.frame = frame
        outer.shadowColor = NSColor.black.cgColor
        outer.shadowOffset = CGSize(width: 0, height: 6)
        outer.shadowPath = CGPath(roundedRect: CGRect(origin: .zero, size: frame.size),
                                  cornerWidth: cornerR, cornerHeight: cornerR, transform: nil)
        outer.contentsScale = scale

        let body = CALayer()
        body.frame = CGRect(origin: .zero, size: frame.size)
        body.cornerRadius = cornerR
        body.masksToBounds = true
        body.backgroundColor = (gif != nil)
            ? NSColor.black.cgColor
            : NSColor(calibratedRed: 0.122, green: 0.165, blue: 0.267, alpha: 1.0).cgColor
        body.borderWidth = 1.0
        body.contentsScale = scale
        outer.addSublayer(body)

        let bar = CALayer()
        bar.frame = CGRect(x: 0, y: 0, width: frame.width, height: titleH)
        bar.contentsScale = scale
        body.addSublayer(bar)

        let sep = CALayer()
        sep.frame = CGRect(x: 0, y: titleH - 1, width: frame.width, height: 1)
        sep.backgroundColor = NSColor(white: 0.0, alpha: 0.5).cgColor
        bar.addSublayer(sep)

        var dots: [CALayer] = []
        var closeDotRect = CGRect.zero
        for idx in 0..<3 {
            let dot = CALayer()
            let r = CGRect(x: 10 + CGFloat(idx) * 18, y: (titleH - 11) / 2, width: 11, height: 11)
            dot.frame = r
            dot.cornerRadius = 5.5
            dot.contentsScale = scale
            bar.addSublayer(dot)
            dots.append(dot)
            if idx == 0 { closeDotRect = r }
        }

        let closeCross = CATextLayer()
        closeCross.string = "×"
        closeCross.font = NSFont.systemFont(ofSize: 10, weight: .bold)
        closeCross.fontSize = 10
        closeCross.foregroundColor = NSColor(calibratedRed: 0.30, green: 0.0, blue: 0.0, alpha: 0.9).cgColor
        closeCross.alignmentMode = .center
        closeCross.contentsScale = scale
        closeCross.frame = CGRect(x: closeDotRect.minX, y: closeDotRect.minY - 1.5, width: 11, height: 12)
        closeCross.opacity = 0.0
        bar.addSublayer(closeCross)

        let txt = CATextLayer()
        txt.string = title
        txt.font = NSFont.systemFont(ofSize: 12, weight: .semibold)
        txt.fontSize = 12
        txt.alignmentMode = .center
        txt.truncationMode = .end
        txt.contentsScale = scale
        txt.frame = CGRect(x: 62, y: 5, width: max(10, frame.width - 74), height: 18)
        bar.addSublayer(txt)

        let contentRect = CGRect(x: 0, y: titleH, width: frame.width, height: frame.height - titleH)
        if let gif = gif {
            let imgLayer = CALayer()
            imgLayer.frame = contentRect
            imgLayer.contents = gif.frames[0]
            imgLayer.contentsGravity = .resizeAspect
            imgLayer.backgroundColor = NSColor.black.cgColor
            imgLayer.contentsScale = scale
            if let anim = anim {
                imgLayer.add(anim, forKey: "gif")
            }
            body.addSublayer(imgLayer)
        } else {
            let cardTxt = CATextLayer()
            cardTxt.string = title
            cardTxt.font = NSFont(name: "Georgia-BoldItalic", size: 26) ?? NSFont.boldSystemFont(ofSize: 26)
            cardTxt.fontSize = 26
            cardTxt.foregroundColor = NSColor(calibratedRed: 0.965, green: 0.769, blue: 0.282, alpha: 1.0).cgColor
            cardTxt.alignmentMode = .center
            cardTxt.contentsScale = scale
            cardTxt.frame = CGRect(x: 8, y: titleH + (contentRect.height - 34) / 2, width: frame.width - 16, height: 36)
            body.addSublayer(cardTxt)
        }

        let handle = TileHandle(
            outer: outer, body: body, bar: bar, dots: dots,
            titleLayer: txt, closeCross: closeCross, closeDotRect: closeDotRect
        )
        setActiveStyle(handle, active: true)
        return handle
    }

    func show(_ req: ShowRequest) {
        cancelPending()
        idleWork?.cancel()
        idleWork = nil

        let loaded = cache.load(path: req.gifPath, maxW: req.boxW, maxH: req.boxH)
        let gif = loaded?.0
        let anim = loaded?.1

        let screen = activeScreen()
        let scale = screen.backingScaleFactor
        let (win, view) = ensureWindow(for: screen)

        CATransaction.begin()
        CATransaction.setDisableActions(true)
        for t in view.tiles { t.outer.removeFromSuperlayer() }
        view.tiles.removeAll()
        CATransaction.commit()

        let titleH: CGFloat = 26
        let contentW = gif?.width ?? 360
        let contentH = gif?.height ?? 200
        let tileW = max(contentW, 180)
        let tileH = contentH + titleH
        let count = max(1, min(40, req.count))
        let dx: CGFloat = count > 1 ? 28 : 0
        let dy: CGFloat = count > 1 ? 22 : 0
        let screenFrame = screen.visibleFrame
        let x0 = max(12, (screenFrame.width - tileW - dx * CGFloat(count - 1)) / 2)
        let y0 = count > 1
            ? max(12, (screenFrame.height - tileH - dy * CGFloat(count - 1)) / 2)
            : max(40, screenFrame.height / 5)

        func spawnOne(_ i: Int) {
            let rect = CGRect(x: x0 + dx * CGFloat(i), y: y0 + dy * CGFloat(i), width: tileW, height: tileH)
            let tile = makeTile(frame: rect, title: req.title, gif: gif, anim: anim, scale: scale)
            CATransaction.begin()
            CATransaction.setDisableActions(true)
            if let prev = view.tiles.last {
                setActiveStyle(prev, active: false)
            }
            view.layer?.addSublayer(tile.outer)
            view.tiles.append(tile)
            CATransaction.commit()
        }

        win.orderFrontRegardless()
        isVisible = true
        spawnOne(0)

        let staggerMs = 60
        for i in 1..<count {
            let item = DispatchWorkItem { [weak self] in
                guard self != nil else { return }
                spawnOne(i)
            }
            pendingWork.append(item)
            DispatchQueue.main.asyncAfter(deadline: .now() + .milliseconds(staggerMs * i), execute: item)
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
            CATransaction.begin()
            CATransaction.setDisableActions(true)
            for t in view.tiles { t.outer.removeFromSuperlayer() }
            view.tiles.removeAll()
            CATransaction.commit()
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
                // macOS accept() inherits O_NONBLOCK from listenFD; make client fd blocking with a short recv timeout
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
                let req = ShowRequest(
                    gifPath: obj["gif"] as? String ?? "",
                    title: obj["title"] as? String ?? "Celery Man",
                    boxW: CGFloat((obj["w"] as? NSNumber)?.doubleValue ?? 240),
                    boxH: CGFloat((obj["h"] as? NSNumber)?.doubleValue ?? 360),
                    count: (obj["count"] as? NSNumber)?.intValue ?? 1,
                    closeAfter: (obj["close_after"] as? NSNumber)?.doubleValue ?? 0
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
    return ShowRequest(
        gifPath: args[0],
        title: args[1],
        boxW: CGFloat(Double(args[2]) ?? 240),
        boxH: CGFloat(Double(args[3]) ?? 360),
        count: Int(args[4]) ?? 1,
        closeAfter: Double(args[5]) ?? 0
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

// Clean up socket on SIGTERM / SIGINT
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
    fputs("usage: celebrate_mac [--daemon sock] <gif> <title> <w> <h> <count> <close_after>\n", stderr)
    exit(2)
}

app.run()
server?.cleanup()
