import SwiftUI

/// The prototype's hand-drawn 24×24 stroke icons.
enum IconName: String, CaseIterable {
    case home, kitchen, recipes, grocery, user, camera, plus, chevron, back, close, check, snow, leaf, clock, search, trash, pencil
}

private enum IconElement {
    case path(String)
    case circle(cx: CGFloat, cy: CGFloat, r: CGFloat)
}

extension IconName {
    /// SVG geometry copied from the Figma Make prototype.
    fileprivate var elements: [IconElement] {
        switch self {
        case .home: [.path("m3 11 9-8 9 8"), .path("M5 10v10h14V10M9 20v-6h6v6")]
        case .kitchen: [.path("M5 4h14v16H5z"), .path("M5 10h14M8 7h2M8 14h2")]
        case .recipes: [.path("M6 3h12a2 2 0 0 1 2 2v16H7a3 3 0 0 1-3-3V5a2 2 0 0 1 2-2Z"), .path("M7 16h13M9 7h6M9 11h4")]
        case .grocery: [.path("M3 4h2l2.2 10.2a2 2 0 0 0 2 1.6h7.9a2 2 0 0 0 2-1.6L21 7H6"), .circle(cx: 10, cy: 20, r: 1), .circle(cx: 18, cy: 20, r: 1)]
        case .user: [.circle(cx: 12, cy: 8, r: 4), .path("M4 21a8 8 0 0 1 16 0")]
        case .camera: [.path("M4 7h3l2-3h6l2 3h3v13H4z"), .circle(cx: 12, cy: 13, r: 4)]
        case .plus: [.path("M12 5v14M5 12h14")]
        case .chevron: [.path("m9 18 6-6-6-6")]
        case .back: [.path("m15 18-6-6 6-6"), .path("M9 12h11")]
        case .close: [.path("m6 6 12 12M18 6 6 18")]
        case .check: [.path("m5 12 4 4L19 6")]
        case .snow: [.path("M12 2v20M4.2 6.5l15.6 11M4.2 17.5l15.6-11"), .path("m9 4 3 3 3-3M9 20l3-3 3 3")]
        case .leaf: [.path("M20 4C10 4 4 9 4 17c5 2 13 1 16-13Z"), .path("M4 20c3-6 7-9 13-12")]
        case .clock: [.circle(cx: 12, cy: 12, r: 9), .path("M12 7v5l3 2")]
        case .search: [.circle(cx: 11, cy: 11, r: 7), .path("m20 20-4-4")]
        case .trash: [.path("M4 7h16M9 7V4h6v3M7 7l1 14h8l1-14M10 11v6M14 11v6")]
        case .pencil: [.path("M4 20h4L19 9l-4-4L4 16z"), .path("m13 7 4 4")]
        }
    }
}

private enum IconPathCache {
    static let paths: [IconName: Path] = Dictionary(uniqueKeysWithValues: IconName.allCases.map { name in
        var path = Path()
        for element in name.elements {
            switch element {
            case .path(let data):
                path.addPath(SVGPathParser.parse(data))
            case let .circle(cx, cy, r):
                path.addEllipse(in: CGRect(x: cx - r, y: cy - r, width: 2 * r, height: 2 * r))
            }
        }
        return (name, path)
    })
}

struct IconShape: Shape {
    let name: IconName

    func path(in rect: CGRect) -> Path {
        let scale = min(rect.width, rect.height) / 24
        let transform = CGAffineTransform(translationX: rect.minX, y: rect.minY).scaledBy(x: scale, y: scale)
        return (IconPathCache.paths[name] ?? Path()).applying(transform)
    }
}

/// Renders an icon at `size` points with a 1.8/24 stroke, coloured by the foreground style.
struct Icon: View {
    let name: IconName
    var size: CGFloat = 20

    init(_ name: IconName, size: CGFloat = 20) {
        self.name = name
        self.size = size
    }

    var body: some View {
        IconShape(name: name)
            .stroke(style: StrokeStyle(lineWidth: 1.8 * size / 24, lineCap: .round, lineJoin: .round))
            .frame(width: size, height: size)
            .accessibilityHidden(true)
    }
}

/// Minimal SVG path-data parser covering the commands used by the icon set
/// (M, L, H, V, C, A, Z in absolute and relative forms).
enum SVGPathParser {
    private enum Token {
        case command(Character)
        case number(CGFloat)
    }

    static func parse(_ data: String) -> Path {
        let tokens = tokenize(data)
        var path = Path()
        var index = 0
        var command: Character = "M"
        var current = CGPoint.zero
        var subpathStart = CGPoint.zero

        func hasNumber() -> Bool {
            if index < tokens.count, case .number = tokens[index] { return true }
            return false
        }

        func number() -> CGFloat {
            guard index < tokens.count, case .number(let value) = tokens[index] else { return 0 }
            index += 1
            return value
        }

        while index < tokens.count {
            if case .command(let next) = tokens[index] {
                command = next
                index += 1
            }
            let relative = command.isLowercase

            switch command {
            case "M", "m":
                var point = CGPoint(x: number(), y: number())
                if relative { point.x += current.x; point.y += current.y }
                path.move(to: point)
                current = point
                subpathStart = point
                // Subsequent coordinate pairs are implicit line-to commands.
                command = relative ? "l" : "L"
            case "L", "l":
                var point = CGPoint(x: number(), y: number())
                if relative { point.x += current.x; point.y += current.y }
                path.addLine(to: point)
                current = point
            case "H", "h":
                let x = number()
                current.x = relative ? current.x + x : x
                path.addLine(to: current)
            case "V", "v":
                let y = number()
                current.y = relative ? current.y + y : y
                path.addLine(to: current)
            case "C", "c":
                var c1 = CGPoint(x: number(), y: number())
                var c2 = CGPoint(x: number(), y: number())
                var end = CGPoint(x: number(), y: number())
                if relative {
                    c1.x += current.x; c1.y += current.y
                    c2.x += current.x; c2.y += current.y
                    end.x += current.x; end.y += current.y
                }
                path.addCurve(to: end, control1: c1, control2: c2)
                current = end
            case "A", "a":
                let rx = number(), ry = number(), rotation = number()
                let largeArc = number() != 0, sweep = number() != 0
                var end = CGPoint(x: number(), y: number())
                if relative { end.x += current.x; end.y += current.y }
                addArc(to: &path, from: current, rx: rx, ry: ry, rotation: rotation, largeArc: largeArc, sweep: sweep, end: end)
                current = end
            case "Z", "z":
                path.closeSubpath()
                current = subpathStart
                if hasNumber() { return path } // malformed data; stop rather than loop
            default:
                return path
            }
        }
        return path
    }

    private static func tokenize(_ data: String) -> [Token] {
        var tokens: [Token] = []
        var buffer = ""
        var seenDot = false

        func flush() {
            if let value = Double(buffer) { tokens.append(.number(CGFloat(value))) }
            buffer = ""
            seenDot = false
        }

        for character in data {
            if character.isLetter, character != "e", character != "E" {
                flush()
                tokens.append(.command(character))
            } else if character == "-" || character == "+" {
                if let last = buffer.last, last == "e" || last == "E" {
                    buffer.append(character)
                } else {
                    flush()
                    buffer.append(character)
                }
            } else if character == "." {
                if seenDot { flush() }
                seenDot = true
                buffer.append(character)
            } else if character == "e" || character == "E" {
                buffer.append(character)
            } else if character.isNumber {
                buffer.append(character)
            } else {
                flush()
            }
        }
        flush()
        return tokens
    }

    /// Converts an SVG elliptical arc (endpoint parameterisation) to cubic Béziers.
    private static func addArc(
        to path: inout Path, from start: CGPoint, rx: CGFloat, ry: CGFloat, rotation: CGFloat,
        largeArc: Bool, sweep: Bool, end: CGPoint
    ) {
        if start == end { return }
        var rx = abs(rx), ry = abs(ry)
        guard rx > 0, ry > 0 else {
            path.addLine(to: end)
            return
        }

        let phi = rotation * .pi / 180
        let cosPhi = cos(phi), sinPhi = sin(phi)
        let dx = (start.x - end.x) / 2, dy = (start.y - end.y) / 2
        let x1 = cosPhi * dx + sinPhi * dy
        let y1 = -sinPhi * dx + cosPhi * dy

        let lambda = (x1 * x1) / (rx * rx) + (y1 * y1) / (ry * ry)
        if lambda > 1 {
            rx *= sqrt(lambda)
            ry *= sqrt(lambda)
        }

        let numerator = rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1
        let denominator = rx * rx * y1 * y1 + ry * ry * x1 * x1
        var coefficient = sqrt(max(0, numerator / denominator))
        if largeArc == sweep { coefficient = -coefficient }
        let cxPrime = coefficient * rx * y1 / ry
        let cyPrime = -coefficient * ry * x1 / rx
        let cx = cosPhi * cxPrime - sinPhi * cyPrime + (start.x + end.x) / 2
        let cy = sinPhi * cxPrime + cosPhi * cyPrime + (start.y + end.y) / 2

        func angle(_ ux: CGFloat, _ uy: CGFloat, _ vx: CGFloat, _ vy: CGFloat) -> CGFloat {
            atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        }

        let startAngle = angle(1, 0, (x1 - cxPrime) / rx, (y1 - cyPrime) / ry)
        var sweepAngle = angle((x1 - cxPrime) / rx, (y1 - cyPrime) / ry, (-x1 - cxPrime) / rx, (-y1 - cyPrime) / ry)
        if !sweep, sweepAngle > 0 { sweepAngle -= 2 * .pi }
        if sweep, sweepAngle < 0 { sweepAngle += 2 * .pi }

        let segments = max(1, Int(ceil(abs(sweepAngle) / (.pi / 2))))
        let delta = sweepAngle / CGFloat(segments)
        let t = 4 / 3 * tan(delta / 4)

        func map(_ x: CGFloat, _ y: CGFloat) -> CGPoint {
            CGPoint(x: cx + rx * cosPhi * x - ry * sinPhi * y, y: cy + rx * sinPhi * x + ry * cosPhi * y)
        }

        var theta = startAngle
        for _ in 0..<segments {
            let cos1 = cos(theta), sin1 = sin(theta)
            let theta2 = theta + delta
            let cos2 = cos(theta2), sin2 = sin(theta2)
            path.addCurve(
                to: map(cos2, sin2),
                control1: map(cos1 - t * sin1, sin1 + t * cos1),
                control2: map(cos2 + t * sin2, sin2 - t * cos2)
            )
            theta = theta2
        }
    }
}
