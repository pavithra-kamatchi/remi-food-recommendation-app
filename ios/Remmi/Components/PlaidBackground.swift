import SwiftUI

/// A soft, hand-drawn periwinkle plaid on the cream page, with a faint print
/// grain. Stripes wobble slightly and vary in strength so it reads as drawn,
/// not ruled. Drawn once into a single layer; it never takes taps.
struct PlaidBackground: View {
    var base: Color = Palette.page
    var ink: Color = Color(hex: 0x9EA6F4)

    /// One stripe in the repeating weave: its offset inside the repeat, its
    /// width and how strongly it is inked.
    private struct Stripe {
        let offset: CGFloat
        let width: CGFloat
        let opacity: Double
    }

    /// Vertical stripes: a wide band, a pair of fine lines, a medium band and
    /// a lone fine line.
    private static let columns: [Stripe] = [
        .init(offset: 0, width: 26, opacity: 0.30),
        .init(offset: 42, width: 3, opacity: 0.38),
        .init(offset: 50, width: 3, opacity: 0.38),
        .init(offset: 80, width: 13, opacity: 0.22),
        .init(offset: 108, width: 2, opacity: 0.30),
    ]
    private static let columnRepeat: CGFloat = 126

    /// Horizontal stripes use a different rhythm so the weave isn't a grid.
    private static let rows: [Stripe] = [
        .init(offset: 0, width: 22, opacity: 0.28),
        .init(offset: 36, width: 3, opacity: 0.36),
        .init(offset: 70, width: 15, opacity: 0.20),
        .init(offset: 98, width: 3, opacity: 0.34),
        .init(offset: 105, width: 2, opacity: 0.30),
    ]
    private static let rowRepeat: CGFloat = 140

    var body: some View {
        Canvas { context, size in
            context.fill(Path(CGRect(origin: .zero, size: size)), with: .color(base))
            var random = SeededRandom(seed: 7)

            // Vertical stripes.
            var x: CGFloat = -18
            while x < size.width {
                for stripe in Self.columns {
                    let path = Self.wobblyBand(
                        start: x + stripe.offset, width: stripe.width,
                        length: size.height, vertical: true, random: &random
                    )
                    context.fill(path, with: .color(ink.opacity(stripe.opacity * random.next(in: 0.8...1.1))))
                }
                x += Self.columnRepeat
            }

            // Horizontal stripes; where they cross the vertical ones the ink
            // doubles up, which is what makes it read as plaid.
            var y: CGFloat = -10
            while y < size.height {
                for stripe in Self.rows {
                    let path = Self.wobblyBand(
                        start: y + stripe.offset, width: stripe.width,
                        length: size.width, vertical: false, random: &random
                    )
                    context.fill(path, with: .color(ink.opacity(stripe.opacity * random.next(in: 0.8...1.1))))
                }
                y += Self.rowRepeat
            }

            // A faint print grain over everything.
            let dots = Int(size.width * size.height / 55)
            for _ in 0..<dots {
                let point = CGPoint(x: random.next(in: 0...size.width), y: random.next(in: 0...size.height))
                let dot = Path(ellipseIn: CGRect(x: point.x, y: point.y, width: 1.1, height: 1.1))
                let shade: Color = random.next(in: 0...1) < 0.5 ? .white : ink
                context.fill(dot, with: .color(shade.opacity(0.22)))
            }
        }
        .drawingGroup()
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }

    /// A band whose two edges wander a little along its length, like a stripe
    /// painted by hand.
    private static func wobblyBand(
        start: CGFloat, width: CGFloat, length: CGFloat, vertical: Bool, random: inout SeededRandom
    ) -> Path {
        let step: CGFloat = 14
        let amplitude = min(1.4, 0.6 + width * 0.04)
        let phaseA = random.next(in: 0...(2 * .pi))
        let phaseB = random.next(in: 0...(2 * .pi))
        let frequency = random.next(in: 0.025...0.045)

        func point(_ along: CGFloat, _ across: CGFloat) -> CGPoint {
            vertical ? CGPoint(x: across, y: along) : CGPoint(x: along, y: across)
        }

        var path = Path()
        var t: CGFloat = -step
        path.move(to: point(t, start + sin(t * frequency + phaseA) * amplitude))
        while t <= length + step {
            t += step
            path.addLine(to: point(t, start + sin(t * frequency + phaseA) * amplitude))
        }
        while t >= -step {
            path.addLine(to: point(t, start + width + sin(t * frequency + phaseB) * amplitude))
            t -= step
        }
        path.closeSubpath()
        return path
    }
}

/// A small deterministic random generator, so the plaid looks the same on
/// every launch and every redraw.
private struct SeededRandom {
    private var state: UInt64

    init(seed: UInt64) { state = seed &* 0x9E37_79B9_7F4A_7C15 | 1 }

    mutating func next(in range: ClosedRange<CGFloat>) -> CGFloat {
        // xorshift64*
        state ^= state >> 12
        state ^= state << 25
        state ^= state >> 27
        let value = state &* 0x2545_F491_4F6C_DD1D
        let unit = CGFloat(value >> 11) / CGFloat(1 << 53)
        return range.lowerBound + unit * (range.upperBound - range.lowerBound)
    }
}
