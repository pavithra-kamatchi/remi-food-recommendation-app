import CoreText
import SwiftUI

/// The two text roles in the design: body copy (`dmSans`) and headings (`manrope`).
/// Both are now set in SF Pro, Apple's system font; the role names are kept so the
/// call sites did not have to change.
enum FontFamily {
    case dmSans
    case manrope

    /// (ascent + descent) / unitsPerEm from SF Pro's `hhea` table (1950 + 494) / 2048:
    /// the height SwiftUI gives a single line of text before any extra line spacing.
    var naturalLineHeight: CGFloat { 1.193 }

    /// SF Pro's ascender, 1950 / 2048.
    var ascent: CGFloat { 0.952 }
}

enum RemmiFonts {
    /// Registers the bundled font files (the Agbalumo logotype) with the process.
    /// Call once at launch. SF Pro is built into iOS and needs no registering.
    static func register(bundle: Bundle = .main) {
        let urls = bundle.urls(forResourcesWithExtension: "ttf", subdirectory: nil) ?? []
        for url in urls {
            CTFontManagerRegisterFontsForURL(url as CFURL, .process, nil)
        }
    }

    /// The "REMMI" wordmark, set in Agbalumo.
    static func logotype(size: CGFloat) -> Font {
        .custom("Agbalumo-Regular", fixedSize: size)
    }

    /// SF Pro at `size` points and a CSS-style numeric `weight` (100–900).
    /// iOS switches between SF Pro Text and SF Pro Display by size on its own.
    static func font(_ family: FontFamily, size: CGFloat, weight: CGFloat) -> Font {
        .system(size: size, weight: fontWeight(weight))
    }

    /// Maps a CSS weight to the nearest SwiftUI weight.
    private static func fontWeight(_ weight: CGFloat) -> Font.Weight {
        switch weight {
        case ..<150: .ultraLight
        case ..<250: .thin
        case ..<350: .light
        case ..<450: .regular
        case ..<550: .medium
        case ..<650: .semibold
        case ..<750: .bold
        case ..<850: .heavy
        default: .black
        }
    }
}

/// Reproduces CSS text metrics: font, `letter-spacing` (in em), and `line-height`
/// (as a multiple of the font size, distributed as half-leading above and below).
private struct CSSTextStyle: ViewModifier {
    let family: FontFamily
    let size: CGFloat
    let weight: CGFloat
    let lineHeight: CGFloat
    let tracking: CGFloat
    let color: Color?

    @ViewBuilder
    func body(content: Content) -> some View {
        let extra = (lineHeight - family.naturalLineHeight) * size
        let styled = content
            .font(RemmiFonts.font(family, size: size, weight: weight))
            .tracking(tracking * size)
            .lineSpacing(max(0, extra))
            .padding(.vertical, extra / 2)
        if let color {
            styled.foregroundStyle(color)
        } else {
            styled // inherit the parent's colour, like CSS `color`
        }
    }
}

extension View {
    /// Body copy in DM Sans. `lineHeight` defaults to the global CSS value of 1.5.
    func dmSans(
        _ size: CGFloat,
        weight: CGFloat = 400,
        lineHeight: CGFloat = 1.5,
        tracking: CGFloat = 0,
        color: Color? = nil
    ) -> some View {
        modifier(CSSTextStyle(family: .dmSans, size: size, weight: weight, lineHeight: lineHeight, tracking: tracking, color: color))
    }

    /// Text set in Manrope without heading letter-spacing (e.g. stat values, nav titles).
    func manrope(
        _ size: CGFloat,
        weight: CGFloat = 700,
        lineHeight: CGFloat = 1.5,
        tracking: CGFloat = 0,
        color: Color? = nil
    ) -> some View {
        modifier(CSSTextStyle(family: .manrope, size: size, weight: weight, lineHeight: lineHeight, tracking: tracking, color: color))
    }

    /// `h1` / `h2` style: Manrope 500 with -0.045em letter-spacing.
    func heading(_ size: CGFloat, lineHeight: CGFloat = 1.5, color: Color? = nil) -> some View {
        manrope(size, weight: 500, lineHeight: lineHeight, tracking: -0.045, color: color)
    }

    /// Places DM Sans text on a 24pt line box whose baseline matches a 16pt strut,
    /// which is how inline text inside a block element renders on the web.
    func strutLine(_ size: CGFloat, weight: CGFloat = 400, color: Color? = nil) -> some View {
        let strut: CGFloat = 16
        let lineBox: CGFloat = strut * 1.5
        let baseline = (lineBox - FontFamily.dmSans.naturalLineHeight * strut) / 2 + FontFamily.dmSans.ascent * strut
        let top = baseline - FontFamily.dmSans.ascent * size
        let bottom = lineBox - top - FontFamily.dmSans.naturalLineHeight * size
        return modifier(CSSTextStyle(family: .dmSans, size: size, weight: weight, lineHeight: FontFamily.dmSans.naturalLineHeight, tracking: 0, color: color))
            .padding(.top, top)
            .padding(.bottom, bottom)
    }
}
