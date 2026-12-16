import SwiftUI

struct RecipesView: View {
    @EnvironmentObject private var state: AppState

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            // Same header as Kitchen and Grocery: title and a count.
            SimpleHeader(title: "Recipes", subtitle: recipeCountText)
                .padding(.bottom, 23)
            searchField
            filters.padding(.top, 13)

            // Share recipe button
            Button {
                state.present(.addRecipe)
            } label: {
                HStack(spacing: 6) {
                    Icon(.plus, size: 16)
                    Text("Share your recipe").dmSans(11, weight: 700)
                }
                .foregroundStyle(Color(hex: 0x354139))
                .frame(maxWidth: .infinity)
                .frame(height: 44)
                .card(radius: 7, fill: Color.white.opacity(0.75), border: Palette.controlBorder)
            }
            .buttonStyle(.flat)
            .padding(.top, 12)

            VStack(alignment: .leading, spacing: 0) {
                Text("Ready to cook").heading(19)
            }
            .padding(.top, 25)
            .padding(.bottom, 11)
            recipeList
        }
    }

    private var searchField: some View {
        HStack(spacing: 9) {
            Icon(.search, size: 18)
            TextField(
                "",
                text: $state.recipeSearch,
                prompt: Text("Search recipes").foregroundStyle(Color(hex: 0xA1A7A1))
            )
            .textFieldStyle(.plain)
            .dmSans(11, color: Color(hex: 0x29332B))
            .tint(Color(hex: 0x29332B))
            .submitLabel(.search)
            if !state.recipeSearch.isEmpty {
                Button {
                    state.recipeSearch = ""
                } label: {
                    Icon(.close, size: 14)
                        .foregroundStyle(Color(hex: 0x78817A))
                        .padding(4)
                }
                .buttonStyle(.flat)
                .accessibilityLabel("Clear search")
            }
        }
        .foregroundStyle(Color(hex: 0x7D877F))
        .padding(.horizontal, 14)
        .frame(height: 45)
        .card(radius: 7, fill: Color.white.opacity(0.8), border: Palette.controlBorder)
    }

    private var filters: some View {
        VStack(spacing: 9) {
            HStack(alignment: .top, spacing: 9) {
                filterControl("COOKING TIME", kind: .time)
                filterControl("BUDGET", kind: .budget)
            }
            HStack(alignment: .top, spacing: 9) {
                filterControl("COOKING ABILITY", kind: .ability)
                filterControl("DIETARY RESTRICTIONS", kind: .dietary)
            }
        }
    }

    private func filterControl(_ caption: String, kind: RecipeFilterKind) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(caption).dmSans(8, weight: 700, tracking: 0.08, color: Color(hex: 0x788279))
            Button {
                state.openRecipeFilter(kind)
            } label: {
                HStack(spacing: 0) {
                    Text(state.recipeFilters.value(for: kind)).dmSans(10, color: Color(hex: 0x3D4840))
                    Spacer(minLength: 0)
                    Icon(.chevron, size: 14)
                        .rotationEffect(.degrees(90))
                        .foregroundStyle(Color(hex: 0x89918A))
                }
                .padding(.horizontal, 11)
                .frame(height: 39)
                .card(radius: 6, fill: Color.white.opacity(0.8), border: Palette.controlBorder)
            }
            .buttonStyle(.flat)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// "484 recipes": how many match the search and filters.
    private var recipeCountText: String {
        let count = state.filteredRecipes.count
        return "\(count) \(count == 1 ? "recipe" : "recipes")"
    }

    private var recipeList: some View {
        let recipes = state.filteredRecipes
        return LazyVStack(spacing: 11) {
            ForEach(Array(recipes.enumerated()), id: \.element.id) { index, recipe in
                LargeRecipeRow(recipe: recipe, icon: index % 3 == 1 ? .clock : (index % 3 == 2 ? .snow : .leaf)) {
                    state.openRecipe(recipe)
                }
            }
            if recipes.isEmpty {
                Text("No recipes match that search.")
                    .dmSans(10, color: Color(hex: 0x899089))
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 30)
            }
        }
    }
}
