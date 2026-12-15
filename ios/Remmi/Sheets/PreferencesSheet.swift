import SwiftUI

/// Sheet for editing user dietary restrictions, cooking ability, budget, and fitness goals.
/// These preferences feed directly into the recommendation engine.
struct PreferencesSheet: View {
    @EnvironmentObject private var state: AppState

    var body: some View {
        SheetHeader(
            label: "PREFERENCES",
            title: "Diet & allergies",
            intro: "Tell Remmi about your dietary needs and cooking preferences so we can personalise your recommendations."
        )

        VStack(spacing: 18) {
            // Dietary restrictions (multi-select)
            dietarySection

            // Cooking ability
            FormField(caption: "COOKING ABILITY") {
                formSelect(
                    options: UserPreferencesData.abilityOptions.map { (value: $0, label: $0) },
                    selection: $state.userPreferences.cookingAbility
                )
            }

            // Budget preference
            FormField(caption: "BUDGET PREFERENCE") {
                formSelect(
                    options: UserPreferencesData.budgetOptions.map { (value: $0, label: $0) },
                    selection: $state.userPreferences.budgetPreference
                )
            }

            // Time available
            FormField(caption: "TIME AVAILABLE TO COOK") {
                formSelect(
                    options: UserPreferencesData.timeOptions.map { (value: $0, label: "\($0) min") },
                    selection: $state.userPreferences.timeAvailable
                )
            }

            // Fitness goals
            FormField(caption: "FITNESS GOAL") {
                formSelect(
                    options: UserPreferencesData.fitnessOptions.map { (value: $0, label: $0) },
                    selection: $state.userPreferences.fitnessGoal
                )
            }
        }
        .padding(.bottom, 20)

        SheetPrimaryButton(title: "Save preferences", action: state.savePreferences)
    }

    private var dietarySection: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("DIETARY RESTRICTIONS").dmSans(8, weight: 700, tracking: 0.1, color: Color(hex: 0x758078))

            let columns = [GridItem(.adaptive(minimum: 90, maximum: 150))]
            LazyVGrid(columns: columns, spacing: 6) {
                ForEach(UserPreferencesData.dietaryOptions, id: \.self) { option in
                    let selected = state.userPreferences.dietaryRestrictions.contains(option)
                    Button {
                        state.toggleDietaryRestriction(option)
                    } label: {
                        Text(option)
                            .dmSans(9, weight: selected ? 700 : 500, color: selected ? .white : Color(hex: 0x364139))
                            .padding(.vertical, 7)
                            .padding(.horizontal, 10)
                            .frame(maxWidth: .infinity)
                            .card(
                                radius: 10,
                                fill: selected ? Palette.forest : Color.white.opacity(0.82),
                                border: selected ? Palette.forest : Palette.cardBorder
                            )
                    }
                    .buttonStyle(.flat)
                }
            }

            if state.userPreferences.dietaryRestrictions.isEmpty {
                Text("No restrictions set \u{2014} all recipes will be shown.")
                    .dmSans(9, color: Color(hex: 0x8D958E))
                    .padding(.top, 2)
            }
        }
    }

    private func formSelect<Value: Hashable>(options: [(value: Value, label: String)], selection: Binding<Value>) -> some View {
        SelectField(
            options: options, selection: selection, height: 44, radius: 12, horizontalPadding: 11, fontSize: 11,
            textColor: Color(hex: 0x2B352D), fill: .white, border: Palette.controlBorder
        )
    }
}
