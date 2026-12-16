import CoreText
import SwiftUI

/// The text roles in the design. Body copy (`dmSans`) and small headings and
/// figures (`manrope`) are set in SF Pro, Apple's system font; the role names are
/// kept so the call sites did not have to change. Titles (`display`) use the
/// hand-lettered `DisplayFace`.
enum FontFamily {
    case dmSans
    case manrope
    case display

    /// (ascent + descent) / unitsPerEm from the font's `hhea` table, relative to
    /// the requested size: the height SwiftUI gives a single line of text before
    /// any extra line spacing. SF Pro: (1950 + 494) / 2048.
    var naturalLineHeight: CGFloat {
        switch self {
        case .dmSans, .manrope: 1.193
        case .display: DisplayFace.current.lineHeight * DisplayFace.current.scale
        }
    }

    /// The ascender relative to the requested size. SF Pro: 1950 / 2048.
    var ascent: CGFloat {
        switch self {
        case .dmSans, .manrope: 0.952
        case .display: DisplayFace.current.ascent * DisplayFace.current.scale
        }
    }
}

/// The hand-lettered typeface for titles: Patrick Hand.
struct DisplayFace {
    static let current = DisplayFace()

    let postScriptName = "PatrickHand-Regular"

    /// Patrick Hand draws slightly smaller letters than SF Pro at the same point
    /// size, so titles are scaled up a little to match SF's lowercase height.
    let scale: CGFloat = 1.05

    /// From the font's `hhea` table, divided by unitsPerEm.
    let ascent: CGFloat = 1.042
    let lineHeight: CGFloat = 1.042 + 0.312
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

    /// How much larger body text is drawn than the size written at each call site.
    /// The sizes in the code come from a web prototype (8–14 pt), well below what
    /// reads comfortably on a phone; +4 pt brings them to 12–18 pt, close to
    /// Apple's text styles, without touching titles, which are already large.
    static let bodyBoost: CGFloat = 4

    /// The "REMMI" wordmark, set in Agbalumo.
    static func logotype(size: CGFloat) -> Font {
        .custom("Agbalumo-Regular", fixedSize: size)
    }

    /// SF Pro at `size` points and a CSS-style numeric `weight` (100–900).
    /// iOS switches between SF Pro Text and SF Pro Display by size on its own.
    /// The display face has a single weight, so `weight` does not apply to it.
    static func font(_ family: FontFamily, size: CGFloat, weight: CGFloat) -> Font {
        switch family {
        case .dmSans, .manrope:
            .system(size: size, weight: fontWeight(weight))
        case .display:
            .custom(DisplayFace.current.postScriptName, fixedSize: size * DisplayFace.current.scale)
        }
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
        modifier(CSSTextStyle(
            family: .dmSans, size: size + RemmiFonts.bodyBoost, weight: weight,
            lineHeight: lineHeight, tracking: tracking, color: color
        ))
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

    /// `h1` / `h2` style: titles in the hand-lettered display face.
    func heading(_ size: CGFloat, lineHeight: CGFloat = 1.5, color: Color? = nil) -> some View {
        // Hand-lettered faces run taller than SF, so a title never gets less than
        // its natural line height (tight values would overlap neighbouring text).
        let natural = FontFamily.display.naturalLineHeight
        // Section and sheet titles get the same boost as body text so they stay
        // clearly larger than it; page titles (26 pt and up) are big enough already.
        let size = size < 26 ? size + RemmiFonts.bodyBoost : size
        return modifier(CSSTextStyle(
            family: .display, size: size, weight: 400,
            lineHeight: max(lineHeight, natural), tracking: 0, color: color
        ))
    }

    /// Places body text on a 1.5× line box whose baseline matches a (16 + boost)pt strut,
    /// which is how inline text inside a block element renders on the web.
    func strutLine(_ size: CGFloat, weight: CGFloat = 400, color: Color? = nil) -> some View {
        let size = size + RemmiFonts.bodyBoost
        let strut: CGFloat = 16 + RemmiFonts.bodyBoost
        let lineBox: CGFloat = strut * 1.5
        let baseline = (lineBox - FontFamily.dmSans.naturalLineHeight * strut) / 2 + FontFamily.dmSans.ascent * strut
        let top = baseline - FontFamily.dmSans.ascent * size
        let bottom = lineBox - top - FontFamily.dmSans.naturalLineHeight * size
        return modifier(CSSTextStyle(family: .dmSans, size: size, weight: weight, lineHeight: FontFamily.dmSans.naturalLineHeight, tracking: 0, color: color))
            .padding(.top, top)
            .padding(.bottom, bottom)
    }
}
