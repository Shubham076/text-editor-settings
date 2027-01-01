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
  img.draw(in: NSRect(x: 0, y: 0, width: size, height: size), from: .zero, operation: .copy, fraction: 1)
  NSGraphicsContext.restoreGraphicsState()
  try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: p[1]))
}
if fails > 0 { exit(1) }
