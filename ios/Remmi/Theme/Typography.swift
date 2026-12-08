import CoreText
import SwiftUI

/// The two typefaces used by the design (DM Sans for body copy, Manrope for headings).
/// Both ship as variable fonts so weights and optical size match the web build exactly.
enum FontFamily {
    case dmSans
    case manrope

    fileprivate var postScriptName: String {
        switch self {
        case .dmSans: "DMSans-9ptRegular"
        case .manrope: "Manrope-ExtraLight"
        }
    }

    /// (ascent + descent) / unitsPerEm from each font's `hhea` table: the height
    /// SwiftUI gives a single line of text before any extra line spacing.
    var naturalLineHeight: CGFloat {
        switch self {
        case .dmSans: 1.302
        case .manrope: 1.366
        }
    }

    var ascent: CGFloat {
        switch self {
        case .dmSans: 0.992
        case .manrope: 1.066
        }
    }
}

enum RemmiFonts {
    private static let weightAxis = NSNumber(value: 0x7767_6874) // 'wght'
    private static let opticalSizeAxis = NSNumber(value: 0x6F70_737A) // 'opsz'
    private static var cache: [String: Font] = [:]

    /// Registers the bundled font files with the process. Call once at launch.
    static func register(bundle: Bundle = .main) {
        let urls = bundle.urls(forResourcesWithExtension: "ttf", subdirectory: nil) ?? []
        for url in urls {
            CTFontManagerRegisterFontsForURL(url as CFURL, .process, nil)
        }
    }

    static func font(_ family: FontFamily, size: CGFloat, weight: CGFloat) -> Font {
        let key = "\(family)-\(size)-\(weight)"
        if let cached = cache[key] { return cached }

        var variations: [NSNumber: NSNumber] = [weightAxis: NSNumber(value: Double(weight))]
        if family == .dmSans {
            // The design loads DM Sans from Google Fonts without the opsz axis, which
            // serves it pinned at the default 14pt optical size.
            variations[opticalSizeAxis] = NSNumber(value: 14)
        }
        let attributes: [CFString: Any] = [
            kCTFontNameAttribute: family.postScriptName,
            kCTFontVariationAttribute: variations,
        ]
        let descriptor = CTFontDescriptorCreateWithAttributes(attributes as CFDictionary)
        let font = Font(CTFontCreateWithFontDescriptor(descriptor, size, nil))
        cache[key] = font
        return font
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
