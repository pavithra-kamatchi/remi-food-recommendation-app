import SwiftUI

/// Hand-drawn tab bar icons in a comic-strip style: inked outlines with round
/// ends and slightly uneven curves. The selected tab is coloured in.
///
/// Each icon is drawn on a 24×24 grid in three layers: `fill` (the areas
/// coloured in when selected), `ink` (outlines and details) and `dots` (small
/// solid marks such as eyes).
struct DoodleTabIcon: View {
    let tab: AppTab
    let selected: Bool
    var ink: Color
    var fill: Color
    var size: CGFloat = 26

    var body: some View {
        let drawing = DoodleTabIcon.drawing(for: tab)
        let scale = CGAffineTransform(scaleX: size / 24, y: size / 24)
        ZStack {
            if selected {
                drawing.fill.applying(scale).fill(fill)
            }
            drawing.ink.applying(scale)
                .stroke(ink, style: StrokeStyle(lineWidth: size / 24 * 1.7, lineCap: .round, lineJoin: .round))
            drawing.dots.applying(scale).fill(ink)
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }

    private struct Drawing {
        var fill = Path()
        var ink = Path()
        var dots = Path()
    }

    private static func drawing(for tab: AppTab) -> Drawing {
        var d = Drawing()
        switch tab {
        case .home:
            // A little house: peaked roof, chimney, slightly bowed floor, door.
            d.fill.move(to: p(5.6, 10.2))
            d.fill.addLine(to: p(12, 4.6))
            d.fill.addLine(to: p(18.5, 10.2))
            d.fill.addLine(to: p(18.4, 19.9))
            d.fill.addQuadCurve(to: p(5.8, 20), control: p(12, 20.5))
            d.fill.closeSubpath()

            d.ink.move(to: p(3.2, 11.6))
            d.ink.addQuadCurve(to: p(12, 4), control: p(8, 7.5))
            d.ink.addQuadCurve(to: p(20.8, 11.3), control: p(16, 7.3))
            d.ink.move(to: p(5.6, 10.4))
            d.ink.addLine(to: p(5.8, 20))
            d.ink.addQuadCurve(to: p(18.4, 19.9), control: p(12, 20.5))
            d.ink.addLine(to: p(18.5, 10.4))
            d.ink.move(to: p(10.2, 20))
            d.ink.addLine(to: p(10.2, 15.4))
            d.ink.addQuadCurve(to: p(13.8, 15.4), control: p(12, 13.9))
            d.ink.addLine(to: p(13.8, 20))
            d.ink.move(to: p(15.8, 6.6))
            d.ink.addLine(to: p(15.8, 4.1))
            d.ink.addLine(to: p(17.6, 4.2))
            d.ink.addLine(to: p(17.6, 8.1))

        case .kitchen:
            // A cooking pot with a lid, handles and two wisps of steam.
            var body = Path()
            body.move(to: p(4.6, 12))
            body.addLine(to: p(19.4, 12))
            body.addLine(to: p(18.6, 18.2))
            body.addQuadCurve(to: p(16.2, 20.2), control: p(18.3, 20.2))
            body.addLine(to: p(7.8, 20.2))
            body.addQuadCurve(to: p(5.4, 18.2), control: p(5.7, 20.2))
            body.closeSubpath()
            var lid = Path()
            lid.move(to: p(6.6, 12))
            lid.addQuadCurve(to: p(17.4, 12), control: p(12, 7.6))
            lid.closeSubpath()
            d.fill.addPath(body)
            d.fill.addPath(lid)

            d.ink.addPath(body)
            d.ink.move(to: p(6.6, 12))
            d.ink.addQuadCurve(to: p(17.4, 12), control: p(12, 7.6))
            d.ink.move(to: p(3.4, 12))
            d.ink.addQuadCurve(to: p(20.6, 12), control: p(12, 11.4))
            d.ink.move(to: p(4.8, 14))
            d.ink.addQuadCurve(to: p(2.9, 15.6), control: p(2.7, 14))
            d.ink.move(to: p(19.2, 14))
            d.ink.addQuadCurve(to: p(21.1, 15.6), control: p(21.3, 14))
            d.ink.move(to: p(9.4, 6.4))
            d.ink.addQuadCurve(to: p(9.6, 2.6), control: p(8, 4.6))
            d.ink.move(to: p(14.6, 6.4))
            d.ink.addQuadCurve(to: p(14.8, 2.6), control: p(13.2, 4.6))
            d.dots.addEllipse(in: CGRect(x: 11.1, y: 8.1, width: 1.8, height: 1.8))

        case .recipes:
            // An open book with a few lines written on each page.
            var left = Path()
            left.move(to: p(12, 6.6))
            left.addQuadCurve(to: p(3.4, 5.6), control: p(8, 4.4))
            left.addLine(to: p(3.5, 18.2))
            left.addQuadCurve(to: p(12, 19.2), control: p(8, 17))
            left.closeSubpath()
            var right = Path()
            right.move(to: p(12, 6.6))
            right.addQuadCurve(to: p(20.6, 5.6), control: p(16, 4.4))
            right.addLine(to: p(20.5, 18.2))
            right.addQuadCurve(to: p(12, 19.2), control: p(16, 17))
            right.closeSubpath()
            d.fill.addPath(left)
            d.fill.addPath(right)
            d.ink.addPath(left)
            d.ink.addPath(right)
            for y in [9.2, 12.2] as [CGFloat] {
                d.ink.move(to: p(6, y))
                d.ink.addQuadCurve(to: p(9.6, y + 0.3), control: p(7.8, y - 0.5))
                d.ink.move(to: p(14.4, y + 0.3))
                d.ink.addQuadCurve(to: p(18, y), control: p(16.2, y - 0.5))
            }

        case .grocery:
            // A paper grocery bag with a handle and a leaf poking out the top.
            var bag = Path()
            bag.move(to: p(5.4, 9.2))
            bag.addLine(to: p(18.6, 9.2))
            bag.addLine(to: p(19.4, 20.2))
            bag.addQuadCurve(to: p(4.6, 20.2), control: p(12, 20.8))
            bag.closeSubpath()
            var leaf = Path()
            leaf.move(to: p(15.6, 9.2))
            leaf.addQuadCurve(to: p(20, 3.8), control: p(16, 4.8))
            leaf.addQuadCurve(to: p(17.8, 9.2), control: p(20.6, 7.2))
            d.fill.addPath(bag)
            d.fill.addPath(leaf)
            d.ink.addPath(leaf)
            d.ink.addPath(bag)
            d.ink.move(to: p(8.2, 9.2))
            d.ink.addQuadCurve(to: p(13.4, 9.2), control: p(10.8, 3.6))
            d.ink.move(to: p(5.6, 11.6))
            d.ink.addQuadCurve(to: p(18.8, 11.6), control: p(12, 12.2))

        case .profile:
            // A round face with dot eyes and a smile.
            var head = Path()
            head.move(to: p(12, 4))
            head.addQuadCurve(to: p(20.2, 12.2), control: p(20.3, 4.1))
            head.addQuadCurve(to: p(12, 20.4), control: p(20.1, 20.3))
            head.addQuadCurve(to: p(3.8, 12.1), control: p(3.9, 20.4))
            head.addQuadCurve(to: p(12, 4), control: p(3.7, 3.9))
            head.closeSubpath()
            d.fill.addPath(head)
            d.ink.addPath(head)
            d.ink.move(to: p(8.9, 14.6))
            d.ink.addQuadCurve(to: p(15.1, 14.6), control: p(12, 17.6))
            d.dots.addEllipse(in: CGRect(x: 8.4, y: 9.6, width: 1.9, height: 2.1))
            d.dots.addEllipse(in: CGRect(x: 13.7, y: 9.6, width: 1.9, height: 2.1))
        }
        return d
    }

    private static func p(_ x: CGFloat, _ y: CGFloat) -> CGPoint { CGPoint(x: x, y: y) }
}
