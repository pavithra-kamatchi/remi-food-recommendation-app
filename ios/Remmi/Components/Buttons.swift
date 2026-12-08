import SwiftUI

/// `.sheet-primary`: full-width filled button used in sheets.
struct SheetPrimaryButton: View {
    let title: String
    var isEnabled = true
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(title)
                .dmSans(11, weight: 700, color: .white)
                .frame(maxWidth: .infinity)
                .frame(height: 49)
                .background(RoundedRectangle(cornerRadius: 15).fill(Color(hex: 0x355B40)))
        }
        .buttonStyle(.flat)
        .disabled(!isEnabled)
        .opacity(isEnabled ? 1 : 0.45)
    }
}

/// `.sheet-secondary`: borderless text button below a primary action.
struct SheetSecondaryButton: View {
    let title: String
    var isDestructive = false
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(title)
                .dmSans(11, weight: 700, color: isDestructive ? Color(hex: 0x9A594B) : Color(hex: 0x4F6254))
                .frame(maxWidth: .infinity)
                .frame(height: 49)
        }
        .buttonStyle(.flat)
        .padding(.top, 7)
    }
}

/// `.outline-action`: bordered full-width button on the recipe page.
struct OutlineActionButton<Label: View>: View {
    var confirmed = false
    let action: () -> Void
    @ViewBuilder let label: Label

    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) { label }
                .foregroundStyle(confirmed ? Color(hex: 0x41664A) : Color(hex: 0x354139))
                .frame(maxWidth: .infinity)
                .frame(height: 48)
                .card(
                    radius: 14,
                    fill: confirmed ? Color(hex: 0xE8F0E5) : Color.white.opacity(0.75),
                    border: confirmed ? Color(hex: 0xCBDAC8) : Palette.controlBorder
                )
        }
        .buttonStyle(.flat)
    }
}

/// `.cooked-action`: filled green full-width button on the recipe pages.
struct CookedActionButton<Label: View>: View {
    var done = false
    let action: () -> Void
    @ViewBuilder let label: Label

    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) { label }
                .foregroundStyle(.white)
                .frame(maxWidth: .infinity)
                .frame(height: 48)
                .background(RoundedRectangle(cornerRadius: 14).fill(done ? Color(hex: 0x55745C) : Palette.forest))
        }
        .buttonStyle(.flat)
    }
}
