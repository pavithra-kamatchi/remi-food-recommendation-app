import SwiftUI

extension Color {
    /// Creates a colour from a 0xRRGGBB literal, matching the hex values in the CSS.
    init(hex: UInt32, opacity: Double = 1) {
        self.init(
            .sRGB,
            red: Double((hex >> 16) & 0xFF) / 255,
            green: Double((hex >> 8) & 0xFF) / 255,
            blue: Double(hex & 0xFF) / 255,
            opacity: opacity
        )
    }
}

/// Colours that recur across the design. One-off colours are written inline
/// next to the component that uses them, exactly as in the source CSS.
enum Palette {
    static let ink = Color(hex: 0x1D2820)
    static let page = Color(hex: 0xFBF8F2)
    static let forest = Color(hex: 0x3F7350) // soft clover; was 0x356043
    static let sectionLabel = Color(hex: 0x718075)
    static let subtitle = Color(hex: 0x818981)
    static let cardFill = Color.white.opacity(0.78)
    static let cardBorder = Color(hex: 0xE2E0D8)
    static let controlBorder = Color(hex: 0xDFDED7)
    static let rowDivider = Color(hex: 0xEBE9E3)
    static let mintFill = Color(hex: 0xE5EEE2)
    static let focusBorder = Color(hex: 0x77927D)
    static let focusRing = Color(red: 82 / 255, green: 111 / 255, blue: 89 / 255, opacity: 0.08)
}

extension RecipeTone {
    /// `.recipe-art` gradient stops.
    var artGradient: [Color] {
        switch self {
        case .sage: [Color(hex: 0xD7E5D2), Color(hex: 0xB8D0B5)]
        case .oat: [Color(hex: 0xEEE4CE), Color(hex: 0xD8C49D)]
        case .clay: [Color(hex: 0xEFD9D0), Color(hex: 0xDBA998)]
        }
    }

    var artForeground: Color {
        switch self {
        case .sage: Color(hex: 0x47694F)
        case .oat: Color(hex: 0x806B45)
        case .clay: Color(hex: 0x8B594B)
        }
    }

    /// `.compact-recipe-art` (Home). The design only defines sage and clay;
    /// oat is never shown there.
    var compactFill: Color {
        switch self {
        case .sage: Color(hex: 0xD9E8D5)
        case .oat: .clear
        case .clay: Color(hex: 0xEED8CF)
        }
    }

    var heroFill: Color {
        switch self {
        case .sage: Color(hex: 0xDCEBD8)
        case .oat: Color(hex: 0xF0E3C4)
        case .clay: Color(hex: 0xEFD7CE)
        }
    }

    var heroForeground: Color {
        switch self {
        case .sage: Color(hex: 0x41674A)
        case .oat: Color(hex: 0x806A41)
        case .clay: Color(hex: 0x8D5748)
        }
    }
}
