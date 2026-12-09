import SwiftUI

/// Details for a single kitchen item, opened from an inventory row.
struct ItemDetailSheet: View {
    @EnvironmentObject private var state: AppState
    let item: KitchenItem

    var body: some View {
        SheetHeader(
            label: item.location.rawValue.uppercased(),
            title: item.name,
            intro: "\(item.quantity) · Added \(item.added)"
        )

        HStack(spacing: 12) {
            Icon(.clock)
            VStack(alignment: .leading, spacing: 0) {
                Text("ESTIMATED FRESHNESS").dmSans(8, weight: 700, tracking: 0.1, color: Color(hex: 0x768279))
                Text(item.daysLeft == 1 ? "Best used tomorrow" : "\(item.daysLeft) days remaining")
                    .dmSans(11, weight: 700, color: Color(hex: 0x304037))
                    .padding(.top, 3)
            }
        }
        .foregroundStyle(Color(hex: 0x47624D))
        .padding(15)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 16).fill(Palette.mintFill))
        .padding(.bottom, 18)

        SheetPrimaryButton(title: "Find matching recipes", action: state.goToRecipes)
        SheetSecondaryButton(title: "Remove item", isDestructive: true, action: state.removeSelectedItem)
    }
}
