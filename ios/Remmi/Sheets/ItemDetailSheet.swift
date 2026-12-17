import SwiftUI

/// Details for a single kitchen item, opened from an inventory row.
struct ItemDetailSheet: View {
    @EnvironmentObject private var state: AppState
    let item: KitchenItem

    @State private var editing = false
    @State private var draftName = ""
    @State private var draftQuantity = ""
    @State private var draftLocation: StorageLocation = .fridge
    @State private var draftExpires = Date()

    var body: some View {
        if editing {
            editForm
        } else {
            details
        }
    }

    // MARK: Editing

    private func startEditing() {
        draftName = item.name
        draftQuantity = item.quantity
        draftLocation = item.location
        draftExpires = item.expirationDate
            ?? Calendar.current.date(byAdding: .day, value: item.daysLeft, to: Date()) ?? Date()
        editing = true
    }

    private var canSave: Bool {
        !draftName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    private func save() {
        let quantity = draftQuantity.trimmingCharacters(in: .whitespacesAndNewlines)
        state.updateItem(
            id: item.id,
            name: draftName.trimmingCharacters(in: .whitespacesAndNewlines),
            quantity: quantity.isEmpty ? "1 item" : quantity,
            location: draftLocation,
            expires: draftExpires
        )
        editing = false
    }

    @ViewBuilder
    private var editForm: some View {
        SheetHeader(title: "Edit item", intro: "Fix a detail or update when it expires.")

        VStack(spacing: 12) {
            FormField(caption: "ITEM NAME") {
                StyledTextField(placeholder: "e.g. Broccoli", text: $draftName, style: .form)
            }
            HStack(alignment: .top, spacing: 9) {
                FormField(caption: "QUANTITY") {
                    StyledTextField(placeholder: "e.g. 1 head", text: $draftQuantity, style: .form)
                }
                FormField(caption: "STORAGE") {
                    SelectField(
                        options: StorageLocation.allCases.map { (value: $0, label: $0.rawValue) },
                        selection: $draftLocation, height: 44, radius: 6, horizontalPadding: 11, fontSize: 11,
                        textColor: Color(hex: 0x2B352D), fill: .white, border: Palette.controlBorder
                    )
                }
            }
            FormField(caption: "EXPIRES ON") {
                DatePicker("Expires on", selection: $draftExpires, displayedComponents: .date)
                    .labelsHidden()
                    .tint(Palette.forest)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 6)
                    .frame(height: 44)
                    .background(RoundedRectangle(cornerRadius: 6).fill(Color.white))
                    .overlay(RoundedRectangle(cornerRadius: 6).stroke(Palette.controlBorder, lineWidth: 1))
            }
        }
        .padding(.bottom, 20)

        SheetPrimaryButton(title: "Save changes", isEnabled: canSave, action: save)
        SheetSecondaryButton(title: "Cancel") { editing = false }
    }

    // MARK: Details

    @ViewBuilder
    private var details: some View {
        SheetHeader(
            title: item.name,
            intro: "\(item.quantity) \u{00B7} \(item.location.rawValue) \u{00B7} Added \(item.added)"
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
        .background(RoundedRectangle(cornerRadius: 8).fill(freshnessBackground))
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
            .background(RoundedRectangle(cornerRadius: 6).fill(Color(hex: 0xFFF8EC)))
            .padding(.bottom, 10)
        }

        // Normalized name info
        normalizedInfo
            .padding(.bottom, 18)

        SheetPrimaryButton(title: "Find matching recipes", action: state.goToRecipes)
        SheetSecondaryButton(title: "Edit item", action: startEditing)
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
                .card(radius: 5, fill: Color.white.opacity(0.6), border: Palette.cardBorder)
            }
        }
    }
}
