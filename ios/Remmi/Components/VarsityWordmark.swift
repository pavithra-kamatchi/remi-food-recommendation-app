import CoreText
import SwiftUI

/// The "REMMI" wordmark in the style of a varsity-jacket letter: each letter in
/// Agbalumo, ringed by a see-through gap and then a thin outline that follows
/// the letter's shape.
struct VarsityWordmark: View {
    let text: String
    var size: CGFloat = 46
    /// Extra space between letters, so each letter's outline stays separate.
    var tracking: CGFloat = 7
    /// Width of the gap between a letter and its outline.
    var gap: CGFloat = 3
    /// Width of the outline.
    var line: CGFloat = 2
    var color: Color = Palette.forest

    var body: some View {
        let glyphs = Self.glyphPath(text, size: size, tracking: tracking)
        let pad = gap + line
        let bounds = glyphs.boundingRect
        let letters = glyphs.offsetBy(dx: pad - bounds.minX, dy: pad - bounds.minY)

        ZStack {
            // The outline: the letters grown by gap + line…
            ZStack {
                letters.fill(color)
                letters.stroke(color, style: StrokeStyle(lineWidth: 2 * pad, lineJoin: .round))
            }
            // …with the letters grown by just the gap cut out of it…
            ZStack {
                letters.fill(.black)
                letters.stroke(.black, style: StrokeStyle(lineWidth: 2 * gap, lineJoin: .round))
            }
            .compositingGroup()
            .blendMode(.destinationOut)
            // …and the letters themselves on top.
            letters.fill(color)
        }
        .compositingGroup()
        .frame(width: bounds.width + 2 * pad, height: bounds.height + 2 * pad)
        .accessibilityElement()
        .accessibilityLabel(text.capitalized)
    }

    /// The outlines of `text`'s glyphs in Agbalumo, in SwiftUI's y-down coordinates.
    private static func glyphPath(_ text: String, size: CGFloat, tracking: CGFloat) -> Path {
        let font = CTFontCreateWithName("Agbalumo-Regular" as CFString, size, nil)
        let string = NSAttributedString(string: text, attributes: [
            NSAttributedString.Key(kCTFontAttributeName as String): font,
            NSAttributedString.Key(kCTKernAttributeName as String): tracking,
        ])
        let ctLine = CTLineCreateWithAttributedString(string)
        let path = CGMutablePath()

        for run in CTLineGetGlyphRuns(ctLine) as? [CTRun] ?? [] {
            let count = CTRunGetGlyphCount(run)
            var glyphs = [CGGlyph](repeating: 0, count: count)
            var positions = [CGPoint](repeating: .zero, count: count)
            CTRunGetGlyphs(run, CFRange(), &glyphs)
            CTRunGetPositions(run, CFRange(), &positions)
            for (glyph, position) in zip(glyphs, positions) {
                guard let outline = CTFontCreatePathForGlyph(font, glyph, nil) else { continue }
                // Glyphs are drawn y-up; flip them for SwiftUI.
                let transform = CGAffineTransform(translationX: position.x, y: position.y).scaledBy(x: 1, y: -1)
                path.addPath(outline, transform: transform)
            }
        }
        return Path(path)
    }
}
