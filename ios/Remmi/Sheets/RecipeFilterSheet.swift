import SwiftUI

/// Option picker for one of the four recipe filters. Single-choice filters apply
/// immediately; dietary restrictions are multi-select and need "Apply".
struct RecipeFilterSheet: View {
    @EnvironmentObject private var state: AppState
    let kind: RecipeFilterKind

    var body: some View {
        SectionLabel("RECIPE FILTER")
        Text(kind.title)
            .heading(24)
            .padding(.trailing, 42)
            // `.filter-sheet h2` margin 15, collapsed with the helper's -8 margin.
            .padding(.bottom, kind == .dietary ? 7 : 15)
        if kind == .dietary {
            Text("Choose all that apply.")
                .dmSans(10, color: Color(hex: 0x7F8880))
                .padding(.bottom, 14)
        }

        VStack(spacing: 7) {
            ForEach(kind.options, id: \.self) { option in
                let selected = state.isFilterOptionSelected(option, for: kind)
                Button {
                    state.chooseFilterOption(option, for: kind)
                } label: {
                    HStack(spacing: 0) {
                        Text(option).dmSans(11, weight: 500)
                        Spacer(minLength: 0)
                        if selected {
                            Icon(.check, size: 16)
                        }
                    }
                    .foregroundStyle(selected ? .white : Color(hex: 0x364139))
                    .padding(.horizontal, 15)
                    .frame(minHeight: 44)
                    .card(
                        radius: 13,
                        fill: selected ? Palette.forest : Color.white.opacity(0.82),
                        border: selected ? Palette.forest : Palette.cardBorder
                    )
                }
                .buttonStyle(.flat)
                .accessibilityAddTraits(selected ? .isSelected : [])
            }
        }
        .padding(.bottom, 14)

        if kind == .dietary {
            SheetPrimaryButton(title: "Apply", action: state.applyDietaryFilter)
        } else {
            Button(action: state.dismissRecipeFilter) {
                Text("Cancel")
                    .dmSans(11, weight: 700, color: Color(hex: 0x3E6247))
                    .frame(maxWidth: .infinity)
                    .frame(height: 49)
                    .card(radius: 15, fill: Color(hex: 0xEDF2EB), border: Color(hex: 0xDBE1DA))
            }
            .buttonStyle(.flat)
        }
    }
}
