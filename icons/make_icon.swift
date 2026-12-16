// Draws the 1024 x 1024 px master PNG for the Serial Terminal app icon.
// Usage: swift make_icon.swift <out.png>
// Layout follows Apple's macOS icon grid: a 824 px rounded tile centred on a 1024 px canvas
// (100 px margin each side), corner radius 185 px.
import AppKit

let out = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "AppIcon.png"
let size = 1024

let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: size, pixelsHigh: size,
                           bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                           colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)

func rgb(_ r: CGFloat, _ g: CGFloat, _ b: CGFloat) -> NSColor {
    NSColor(srgbRed: r / 255, green: g / 255, blue: b / 255, alpha: 1)
}

// 1. Tile: dark slate, lighter at the top.
let tile = NSBezierPath(roundedRect: NSRect(x: 100, y: 100, width: 824, height: 824),
                        xRadius: 185, yRadius: 185)
NSGradient(starting: rgb(44, 58, 70), ending: rgb(16, 22, 28))!.draw(in: tile, angle: -90)

// 2. Terminal prompt ">_" in green, upper half of the tile.
let font = NSFont(name: "Menlo-Bold", size: 300) ?? NSFont.monospacedSystemFont(ofSize: 300, weight: .bold)
let prompt = NSAttributedString(string: ">_", attributes: [.font: font, .foregroundColor: rgb(80, 220, 120)])
let ps = prompt.size()
prompt.draw(at: NSPoint(x: 512 - ps.width / 2, y: 470))

// 3. DE-9 serial connector face in the lower half: trapezoid shell, 5 pins over 4 pins.
let grey = rgb(200, 208, 214)
let shell = NSBezierPath()
shell.move(to: NSPoint(x: 262, y: 410))   // top edge 500 px wide
shell.line(to: NSPoint(x: 762, y: 410))
shell.line(to: NSPoint(x: 712, y: 210))   // bottom edge 400 px wide
shell.line(to: NSPoint(x: 312, y: 210))
shell.close()
shell.lineWidth = 24
shell.lineJoinStyle = .round
grey.setStroke()
shell.stroke()

grey.setFill()
let pitch: CGFloat = 82, r: CGFloat = 21
for i in 0..<5 {
    let x = 512 + (CGFloat(i) - 2) * pitch
    NSBezierPath(ovalIn: NSRect(x: x - r, y: 340 - r, width: 2 * r, height: 2 * r)).fill()
}
for i in 0..<4 {
    let x = 512 + (CGFloat(i) - 1.5) * pitch
    NSBezierPath(ovalIn: NSRect(x: x - r, y: 270 - r, width: 2 * r, height: 2 * r)).fill()
}

NSGraphicsContext.restoreGraphicsState()
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: out))
