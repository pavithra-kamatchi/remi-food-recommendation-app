import SwiftUI

/// A button style with no pressed state, matching the web build
/// (which disables the tap highlight and defines no :active styles).
struct FlatButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.contentShape(Rectangle())
    }
}

extension ButtonStyle where Self == FlatButtonStyle {
    static var flat: FlatButtonStyle { FlatButtonStyle() }
}

extension View {
    /// Rounded fill with an optional inset 1pt border, like the CSS cards.
    /// CSS borders add to an element's size, so callers add the border width to padding.
    func card(radius: CGFloat, fill: Color, border: Color? = nil, lineWidth: CGFloat = 1) -> some View {
        background(RoundedRectangle(cornerRadius: radius).fill(fill))
            .overlay {
                if let border {
                    RoundedRectangle(cornerRadius: radius).strokeBorder(border, lineWidth: lineWidth)
                }
            }
    }

    /// CSS `box-shadow: 0 <y> <blur> <color>`.
    func boxShadow(_ color: Color, y: CGFloat, blur: CGFloat) -> some View {
        shadow(color: color, radius: blur / 2, x: 0, y: y)
    }

    /// The `enter` keyframe: fade in while rising 5pt over 0.24s.
    func enterAnimation() -> some View {
        modifier(AppearAnimation(offset: 5, animation: .timingCurve(0.25, 0.1, 0.25, 1, duration: 0.24)))
    }

    /// The `sheet-up` keyframe: fade in while rising 35pt over 0.3s.
    func sheetUpAnimation() -> some View {
        modifier(AppearAnimation(offset: 35, animation: .timingCurve(0.2, 0.8, 0.2, 1, duration: 0.3)))
    }

    /// The `fade` keyframe: fade in over 0.2s.
    func fadeInAnimation() -> some View {
        modifier(AppearAnimation(offset: 0, animation: .timingCurve(0.25, 0.1, 0.25, 1, duration: 0.2)))
    }
}

/// Runs a one-shot entrance animation when the view first appears. Removal is
/// immediate, as on the web where the element is simply unmounted.
private struct AppearAnimation: ViewModifier {
    let offset: CGFloat
    let animation: Animation
    @Environment(\.entranceAnimationsEnabled) private var enabled
    @State private var shown = false

    func body(content: Content) -> some View {
        let visible = shown || !enabled
        content
            .opacity(visible ? 1 : 0)
            .offset(y: visible ? 0 : offset)
            .onAppear {
                withAnimation(animation) { shown = true }
            }
    }
}

private struct EntranceAnimationsEnabledKey: EnvironmentKey {
    static let defaultValue = true
}

extension EnvironmentValues {
    /// Set to `false` to render views in their final state (previews, snapshots).
    var entranceAnimationsEnabled: Bool {
        get { self[EntranceAnimationsEnabledKey.self] }
        set { self[EntranceAnimationsEnabledKey.self] = newValue }
    }
}

/// A CSS `linear-gradient(<angle>deg, ...)`, which depends on the box's aspect ratio.
struct CSSLinearGradient: View {
    let angle: Double
    let colors: [Color]

    var body: some View {
        GeometryReader { proxy in
            let points = Self.endpoints(angle: angle, size: proxy.size)
            LinearGradient(colors: colors, startPoint: points.start, endPoint: points.end)
        }
    }

    static func endpoints(angle: Double, size: CGSize) -> (start: UnitPoint, end: UnitPoint) {
        guard size.width > 0, size.height > 0 else { return (.top, .bottom) }
        let radians = CGFloat(angle) * .pi / 180
        let dx = sin(radians)
        let dy = -cos(radians)
        let length = abs(size.width * sin(radians)) + abs(size.height * cos(radians))
        let hx = dx * length / 2 / size.width
        let hy = dy * length / 2 / size.height
        return (UnitPoint(x: 0.5 - hx, y: 0.5 - hy), UnitPoint(x: 0.5 + hx, y: 0.5 + hy))
    }
}
