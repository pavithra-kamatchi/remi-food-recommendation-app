import SwiftUI

struct GroceryView: View {
    @EnvironmentObject private var state: AppState

    private var canAdd: Bool {
        !state.newGroceryItem.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            SimpleHeader(label: "SHOPPING", title: "Grocery list", subtitle: "\(state.uncheckedGroceryCount) items left to pick up")
                .padding(.bottom, 23)
            addField.padding(.bottom, 28)
            if state.groceryItems.isEmpty {
                emptyState
            } else {
                list
            }
        }
    }

    private var addField: some View {
        HStack(spacing: 8) {
            StyledTextField(
                placeholder: "Add a grocery item",
                text: $state.newGroceryItem,
                style: .grocery,
                onSubmit: state.addGroceryItem
            )
            Button(action: state.addGroceryItem) {
                Icon(.plus, size: 19)
                    .foregroundStyle(.white)
                    .frame(width: 48, height: 48)
                    .background(RoundedRectangle(cornerRadius: 15).fill(Palette.forest))
            }
            .buttonStyle(.flat)
            .disabled(!canAdd)
            .opacity(canAdd ? 1 : 0.4)
            .accessibilityLabel("Add grocery item")
        }
    }

    private var list: some View {
        VStack(spacing: 0) {
            HStack(spacing: 0) {
                SectionLabel("YOUR LIST", bottomSpacing: 0)
                Spacer(minLength: 0)
                Text("\(state.groceryItems.count) items").dmSans(9, color: Color(hex: 0x899089))
            }
            .padding(.bottom, 9)

            VStack(spacing: 0) {
                ForEach(state.groceryItems) { item in
                    GroceryRow(
                        item: item,
                        isLast: item.id == state.groceryItems.last?.id,
                        onToggle: { state.toggleGroceryItem(item.id) },
                        onDelete: { state.removeGroceryItem(item.id) }
                    )
                }
            }
            .padding(.vertical, 4)
            .padding(.horizontal, 16)
            .card(radius: 20, fill: Palette.cardFill, border: Palette.cardBorder)

            if state.groceryItems.contains(where: \.checked) {
                Button(action: state.clearCompletedGroceries) {
                    Text("Clear completed items")
                        .dmSans(9, weight: 700, color: Color(hex: 0x69776C))
                        .padding(8)
                }
                .buttonStyle(.flat)
                .padding(.top, 14)
            }
        }
    }

    private var emptyState: some View {
        VStack(spacing: 0) {
            Icon(.grocery, size: 29)
                .foregroundStyle(Color(hex: 0x4A6952))
                .frame(width: 62, height: 62)
                .background(RoundedRectangle(cornerRadius: 20).fill(Color(hex: 0xE4EDE1)))
            Text("Your list is empty")
                .heading(18)
                .padding(.top, 17)
                .padding(.bottom, 6)
            Text("Add something above, or add missing ingredients from a recipe.")
                .dmSans(10, color: Color(hex: 0x858D86))
                .multilineTextAlignment(.center)
                .frame(maxWidth: 240)
                .fixedSize(horizontal: false, vertical: true)
            Button {
                state.select(.recipes)
            } label: {
                Text("Browse recipes")
                    .dmSans(10, weight: 700, color: Color(hex: 0x3D5E45))
                    .padding(.vertical, 11)
                    .padding(.horizontal, 16)
                    .card(radius: 12, fill: Color.white.opacity(0.7), border: Color(hex: 0xD9DED7))
            }
            .buttonStyle(.flat)
            .padding(.top, 18)
        }
        .padding(.vertical, 56)
        .padding(.horizontal, 26)
        .frame(maxWidth: .infinity)
    }
}

/// `.grocery-row`: check circle, name/source and a delete button.
struct GroceryRow: View {
    let item: GroceryItem
    let isLast: Bool
    let onToggle: () -> Void
    let onDelete: () -> Void

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 0) {
                Button(action: onToggle) {
                    ZStack {
                        Circle().fill(item.checked ? Color(hex: 0x477052) : .clear)
                        Circle().strokeBorder(item.checked ? Color(hex: 0x477052) : Color(hex: 0x9EAAA0), lineWidth: 1.5)
                        if item.checked {
                            Icon(.check, size: 14).foregroundStyle(.white)
                        }
                    }
                    .frame(width: 23, height: 23)
                }
                .buttonStyle(.flat)
                .accessibilityLabel(item.checked ? "Mark \(item.name) incomplete" : "Mark \(item.name) complete")

                VStack(alignment: .leading, spacing: 0) {
                    Text(item.name)
                        .strikethrough(item.checked)
                        .dmSans(12, weight: 700, color: item.checked ? Color(hex: 0x8B928B) : nil)
                    Text("For \(item.source)")
                        .dmSans(8, color: Color(hex: 0x8B928B))
                        .lineLimit(1)
                        .padding(.top, 3)
                }
                .padding(.leading, 11)
                .frame(maxWidth: .infinity, alignment: .leading)

                Button(action: onDelete) {
                    Icon(.trash, size: 17)
                        .foregroundStyle(Color(hex: 0x9BA19C))
                        .padding(7)
                }
                .buttonStyle(.flat)
                .accessibilityLabel("Remove \(item.name)")
            }
            .frame(minHeight: isLast ? 66 : 65)

            if !isLast {
                Rectangle().fill(Palette.rowDivider).frame(height: 1)
            }
        }
    }
}
