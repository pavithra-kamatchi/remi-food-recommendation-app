import SwiftUI

/// Details for a single kitchen item, opened from an inventory row.
struct ItemDetailSheet: View {
    @EnvironmentObject private var state: AppState
    let item: KitchenItem

    var body: some View {
        SheetHeader(
            label: item.location.rawValue.uppercased(),
            title: item.name,
            intro: "\(item.quantity) \u{00B7} Added \(item.added)"
        )

        // Expiration info card
        HStack(spacing: 12) {
            Icon(.clock)
            VStack(alignment: .leading, spacing: 0) {
                Text("ESTIMATED FRESHNESS").dmSans(8, weight: 700, tracking: 0.1, color: Color(hex: 0x768279))
                Text(freshnessLabel)
                    .dmSans(11, weight: 700, color: freshnessColor)
                    .padding(.top, 3)
                if item.expirationDate != nil {
                    Text("Expires: \(item.expirationText)")
                        .dmSans(9, color: Color(hex: 0x768279))
                        .padding(.top, 2)
                }
            }
        }
        .foregroundStyle(Color(hex: 0x47624D))
        .padding(15)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 16).fill(freshnessBackground))
        .padding(.bottom, 10)

        // Expiration urgency indicator
        if item.computedDaysLeft <= 3 {
            HStack(spacing: 8) {
                Icon(.leaf, size: 16)
                Text("This item is expiring soon. Recipes using it will be prioritised.")
                    .dmSans(9, color: Color(hex: 0x8B6E2A))
            }
            .foregroundStyle(Color(hex: 0x8B6E2A))
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 12).fill(Color(hex: 0xFFF8EC)))
            .padding(.bottom, 10)
        }

        // Normalized name info
        normalizedInfo
            .padding(.bottom, 18)

        SheetPrimaryButton(title: "Find matching recipes", action: state.goToRecipes)
        SheetSecondaryButton(title: "Remove item", isDestructive: true, action: state.removeSelectedItem)
    }

    private var freshnessLabel: String {
        if item.isExpired {
            return "Expired"
        } else if item.computedDaysLeft == 1 {
            return "Best used tomorrow"
        } else {
            return "\(item.computedDaysLeft) days remaining"
        }
    }

    private var freshnessColor: Color {
        if item.isExpired {
            return Color(hex: 0x9A594B)
        } else if item.computedDaysLeft <= 3 {
            return Color(hex: 0xB57A2D)
        } else {
            return Color(hex: 0x304037)
        }
    }

    private var freshnessBackground: Color {
        if item.isExpired {
            return Color(hex: 0xFFF0EE)
        } else if item.computedDaysLeft <= 3 {
            return Color(hex: 0xFFF8EC)
        } else {
            return Palette.mintFill
        }
    }

    private var normalizedInfo: some View {
        // The name recipe matching uses (see IngredientMatcher), so this always agrees with the recipes.
        let normalized = IngredientMatcher.identity(of: item.name)
        let isNormalized = normalized.lowercased() != item.name.lowercased()

        return Group {
            if isNormalized {
                HStack(spacing: 8) {
                    Icon(.search, size: 14)
                    Text("Matched as \"\(normalized)\" for recipe recommendations.")
                        .dmSans(9, color: Color(hex: 0x768279))
                }
                .foregroundStyle(Color(hex: 0x768279))
                .padding(10)
                .frame(maxWidth: .infinity, alignment: .leading)
                .card(radius: 10, fill: Color.white.opacity(0.6), border: Palette.cardBorder)
            }
        }
    }
}
