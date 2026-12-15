import SwiftUI

/// Sheet for community members to submit their own recipes.
struct AddRecipeSheet: View {
    @EnvironmentObject private var state: AppState

    private var canSubmit: Bool {
        let draft = state.draftCommunityRecipe
        return !draft.name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            && !draft.ingredients.isEmpty
            && !draft.instructions.isEmpty
    }

    var body: some View {
        SheetHeader(
            label: "SHARE A RECIPE",
            title: "Submit your recipe",
            intro: "Share a meal with the Remmi community. Other students can discover and cook it."
        )

        VStack(spacing: 14) {
            FormField(caption: "RECIPE NAME") {
                StyledTextField(
                    placeholder: "e.g. Five-minute ramen upgrade",
                    text: $state.draftCommunityRecipe.name,
                    style: .form,
                    autoFocus: true
                )
            }

            HStack(alignment: .top, spacing: 9) {
                FormField(caption: "COOK TIME (MIN)") {
                    formSelect(
                        options: [5, 10, 15, 20, 25, 30, 45, 60].map { (value: $0, label: "\($0) min") },
                        selection: $state.draftCommunityRecipe.minutes
                    )
                }
                FormField(caption: "DIFFICULTY") {
                    formSelect(
                        options: UserPreferencesData.abilityOptions.map { (value: $0, label: $0) },
                        selection: $state.draftCommunityRecipe.ability
                    )
                }
            }

            HStack(alignment: .top, spacing: 9) {
                FormField(caption: "CUISINE") {
                    StyledTextField(
                        placeholder: "e.g. Korean, Italian",
                        text: $state.draftCommunityRecipe.cuisine,
                        style: .form
                    )
                }
                FormField(caption: "BUDGET") {
                    formSelect(
                        options: UserPreferencesData.budgetOptions.filter { $0 != "Any" }.map { (value: $0, label: $0) },
                        selection: $state.draftCommunityRecipe.budget
                    )
                }
            }

            // Ingredients list
            ingredientsList

            // Instructions list
            instructionsList

            // Dietary tags
            dietaryTags

            // Author info
            HStack(alignment: .top, spacing: 9) {
                FormField(caption: "YOUR NAME") {
                    StyledTextField(
                        placeholder: "e.g. Maya",
                        text: $state.draftCommunityRecipe.authorName,
                        style: .form
                    )
                }
                FormField(caption: "YEAR") {
                    StyledTextField(
                        placeholder: "e.g. 2nd year",
                        text: $state.draftCommunityRecipe.authorYear,
                        style: .form
                    )
                }
            }

            FormField(caption: "SAY SOMETHING ABOUT IT") {
                StyledTextField(
                    placeholder: "e.g. My go-to after a late lecture",
                    text: $state.draftCommunityRecipe.quote,
                    style: .form
                )
            }
        }
        .padding(.bottom, 20)

        SheetPrimaryButton(title: "Share with community", isEnabled: canSubmit, action: state.submitCommunityRecipe)
    }

    // MARK: - Ingredients

    private var ingredientsList: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("INGREDIENTS").dmSans(8, weight: 700, tracking: 0.1, color: Color(hex: 0x758078))

            ForEach(Array(state.draftCommunityRecipe.ingredients.enumerated()), id: \.offset) { index, ingredient in
                HStack(spacing: 8) {
                    Text("\(index + 1).").dmSans(10, color: Color(hex: 0x8B928B))
                    Text(ingredient).dmSans(10)
                    Spacer()
                    Button { state.removeDraftIngredient(at: index) } label: {
                        Icon(.close, size: 12)
                            .foregroundStyle(Color(hex: 0x9BA19C))
                            .padding(4)
                    }
                    .buttonStyle(.flat)
                }
                .padding(.vertical, 4)
            }

            HStack(spacing: 8) {
                StyledTextField(
                    placeholder: "e.g. 2 eggs",
                    text: $state.draftIngredientText,
                    style: .form,
                    onSubmit: state.addDraftIngredient
                )
                Button(action: state.addDraftIngredient) {
                    Icon(.plus, size: 16)
                        .foregroundStyle(.white)
                        .frame(width: 36, height: 36)
                        .background(RoundedRectangle(cornerRadius: 10).fill(Palette.forest))
                }
                .buttonStyle(.flat)
                .disabled(state.draftIngredientText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                .opacity(state.draftIngredientText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? 0.4 : 1)
            }
        }
    }

    // MARK: - Instructions

    private var instructionsList: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("INSTRUCTIONS").dmSans(8, weight: 700, tracking: 0.1, color: Color(hex: 0x758078))

            ForEach(Array(state.draftCommunityRecipe.instructions.enumerated()), id: \.offset) { index, step in
                HStack(alignment: .top, spacing: 8) {
                    Text("\(index + 1).").dmSans(10, weight: 700, color: Color(hex: 0x315A3D))
                    Text(step).dmSans(10)
                    Spacer()
                    Button { state.removeDraftInstruction(at: index) } label: {
                        Icon(.close, size: 12)
                            .foregroundStyle(Color(hex: 0x9BA19C))
                            .padding(4)
                    }
                    .buttonStyle(.flat)
                }
                .padding(.vertical, 4)
            }

            HStack(spacing: 8) {
                StyledTextField(
                    placeholder: "e.g. Boil water and add pasta",
                    text: $state.draftInstructionText,
                    style: .form,
                    onSubmit: state.addDraftInstruction
                )
                Button(action: state.addDraftInstruction) {
                    Icon(.plus, size: 16)
                        .foregroundStyle(.white)
                        .frame(width: 36, height: 36)
                        .background(RoundedRectangle(cornerRadius: 10).fill(Palette.forest))
                }
                .buttonStyle(.flat)
                .disabled(state.draftInstructionText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                .opacity(state.draftInstructionText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? 0.4 : 1)
            }
        }
    }

    // MARK: - Dietary Tags

    private var dietaryTags: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("DIETARY TAGS").dmSans(8, weight: 700, tracking: 0.1, color: Color(hex: 0x758078))

            let columns = [GridItem(.adaptive(minimum: 90, maximum: 150))]
            LazyVGrid(columns: columns, spacing: 6) {
                ForEach(UserPreferencesData.dietaryOptions, id: \.self) { option in
                    let selected = state.draftCommunityRecipe.dietary.contains(option)
                    Button {
                        if selected {
                            state.draftCommunityRecipe.dietary.removeAll { $0 == option }
                        } else {
                            state.draftCommunityRecipe.dietary.append(option)
                        }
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
        }
    }

    private func formSelect<Value: Hashable>(options: [(value: Value, label: String)], selection: Binding<Value>) -> some View {
        SelectField(
            options: options, selection: selection, height: 44, radius: 12, horizontalPadding: 11, fontSize: 11,
            textColor: Color(hex: 0x2B352D), fill: .white, border: Palette.controlBorder
        )
    }
}
