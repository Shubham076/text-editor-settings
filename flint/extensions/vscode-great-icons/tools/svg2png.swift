import AppKit
// usage: svg2png SIZE  (reads "in\tout" lines on stdin)
let size = Int(CommandLine.arguments[1])!
var fails = 0
while let line = readLine() {
  let p = line.split(separator: "\t").map(String.init)
  guard let img = NSImage(contentsOfFile: p[0]) else { FileHandle.standardError.write("fail \(p[0])\n".data(using:.utf8)!); fails += 1; continue }
  let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: size, pixelsHigh: size, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
  NSGraphicsContext.saveGraphicsState()
  NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
  NSGraphicsContext.current?.imageInterpolation = .high
  // fit the picture in the square, keeping its shape (some of these icons are not square)
  let s = CGFloat(size), w = img.size.width, h = img.size.height
  let k = (w > 0 && h > 0) ? min(s / w, s / h) : 0
  let box = k > 0 ? NSRect(x: (s - w * k) / 2, y: (s - h * k) / 2, width: w * k, height: h * k) : NSRect(x: 0, y: 0, width: s, height: s)
  NSColor.clear.set(); NSRect(x: 0, y: 0, width: s, height: s).fill(using: .copy)
  img.draw(in: box, from: .zero, operation: .sourceOver, fraction: 1)
  NSGraphicsContext.restoreGraphicsState()
  try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: p[1]))
}
if fails > 0 { exit(1) }
