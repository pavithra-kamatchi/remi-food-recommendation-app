import XCTest
@testable import RemmiLogic

final class RecommendationTests: XCTestCase {

    private let neutral = UserPreferencesData().toEnginePreferences()

    func testEqualScoresAreOrderedByNameThenID() {
        let b = makeRecipe("B salad", ["1 cup spinach"])
        let a = makeRecipe("A salad", ["1 cup spinach"])
        let a2 = makeRecipe("A salad", ["1 cup spinach"], key: "community:2")
        let a1 = makeRecipe("A salad", ["1 cup spinach"], key: "community:1")
        let kitchen = [makeItem(1, "Spinach", "1 bag")]
        for order in [[b, a, a2, a1], [a1, a2, a, b], [a2, b, a1, a]] {
            let ids = RecommendationEngine.recommend(recipes: order, inventory: kitchen, preferences: neutral)
                .map(\.recipe.id)
            XCTAssertEqual(ids, ["community:1", "community:2", "recipe:A salad", "recipe:B salad"])
        }
    }

    func testRankingIsDeterministicForTheStarterKitchen() {
        let first = RecommendationEngine.recommend(recipes: MockData.recipes, inventory: MockData.starterItems,
                                                   preferences: neutral).map(\.recipe.id)
        for _ in 0..<5 {
            let again = RecommendationEngine.recommend(recipes: MockData.recipes.reversed(),
                                                       inventory: MockData.starterItems.reversed(),
                                                       preferences: neutral).map(\.recipe.id)
            XCTAssertEqual(again, first)
        }
    }

    func testScoresUseTheSameMatchesTheScreensShow() {
        let ranked = RecommendationEngine.recommend(recipes: MockData.recipes, inventory: MockData.starterItems,
                                                    preferences: neutral)
        for scored in ranked {
            let shown = RecipeAvailability.match(recipe: scored.recipe, inventory: MockData.starterItems)
            XCTAssertEqual(scored.matchedIngredients, shown.matchedCount, scored.recipe.name)
            XCTAssertEqual(scored.match, shown, scored.recipe.name)
        }
    }

    func testBaselineUsesTheSameMatching() {
        let recipe = makeRecipe("Rice bowl", ["2 cups cooked rice", "1 lime"])
        let scored = RecommendationEngine.baselineRecommend(recipes: [recipe],
                                                            inventory: [makeItem(1, "Basmati rice", "1 bag")])
        XCTAssertEqual(scored.first?.matchedIngredients, 1)
        XCTAssertEqual(scored.first?.totalScore ?? 0, 0.5, accuracy: 1e-9)
    }
}

final class AppStateTests: XCTestCase {

    private func recipe(_ state: AppState, _ name: String) throws -> Recipe {
        try XCTUnwrap(state.allRecipes.first { $0.name == name }, name)
    }

    func testRemovingAnItemUpdatesEveryRecipe() throws {
        let state = sampleKitchenState()
        let stirFry = try recipe(state, "Garlic chicken stir-fry")
        let before = state.recipeMatch(for: stirFry)
        XCTAssertEqual(before.lines[0].status, .have)

        let chicken = try XCTUnwrap(state.items.first { $0.name == "Chicken breast" })
        state.removeItem(chicken)
        let after = state.recipeMatch(for: stirFry)
        XCTAssertEqual(after.lines[0].status, .missing)
        XCTAssertEqual(after.matchedCount, before.matchedCount - 1)

        state.undoRemove()
        XCTAssertEqual(state.recipeMatch(for: stirFry), before)
    }

    func testAddingAnItemCompletesARecipe() throws {
        let state = sampleKitchenState()
        let stirFry = try recipe(state, "Garlic chicken stir-fry")
        XCTAssertEqual(state.recipeMatch(for: stirFry).linesToBuy.map(\.ingredient.name), ["1 bell pepper"])
        state.items.append(makeItem(500, "Bell pepper", "1 whole"))
        XCTAssertFalse(state.recipeMatch(for: stirFry).hasMissingIngredients)
    }

    func testRecipesTabFollowsTheRankingAndKeepsSearchAndFilters() {
        let state = sampleKitchenState()
        let ranked = state.recommendedRecipes.map(\.recipe.id)
        XCTAssertEqual(state.filteredRecipes.map(\.id), ranked)

        state.recipeSearch = "rice"
        let searched = state.filteredRecipes
        XCTAssertFalse(searched.isEmpty)
        XCTAssertTrue(searched.allSatisfy { $0.name.lowercased().contains("rice") })
        XCTAssertEqual(searched.map(\.id), ranked.filter { id in searched.contains { $0.id == id } })

        state.recipeSearch = ""
        state.recipeFilters.dietary = ["Vegan"]
        XCTAssertTrue(state.filteredRecipes.allSatisfy { $0.dietary.contains("Vegan") })
    }

    func testProfileRestrictionsPutExcludedRecipesLast() {
        let state = sampleKitchenState()
        state.userPreferences.dietaryRestrictions = ["Vegan"]
        let shown = state.filteredRecipes
        XCTAssertEqual(shown.count, state.allRecipes.count, "the Recipes tab still lists every recipe")
        let firstNonVegan = shown.firstIndex { !$0.dietary.contains("Vegan") } ?? shown.count
        XCTAssertTrue(shown[firstNonVegan...].allSatisfy { !$0.dietary.contains("Vegan") })
    }

    func testHomeShowsOnlyRecipesThatUseTheKitchen() {
        let state = sampleKitchenState()
        state.items = []
        XCTAssertTrue(state.topRecommendations.isEmpty)
        state.items = [makeItem(1, "Black beans", "2 cans")]
        XCTAssertFalse(state.topRecommendations.isEmpty)
        for recipe in state.topRecommendations {
            XCTAssertGreaterThan(state.recipeMatch(for: recipe).kitchenMatchedCount, 0, recipe.name)
        }
    }

    func testGroceryListGetsOnlyWhatIsMissing() throws {
        let state = sampleKitchenState()
        state.openRecipe(try recipe(state, "Garlic chicken stir-fry"))
        state.addMissingToGroceryList()
        XCTAssertEqual(state.groceryItems.map(\.name), ["1 bell pepper"])
        state.addMissingToGroceryList()
        XCTAssertEqual(state.groceryItems.count, 1, "no duplicates")
    }

    func testCookingWithKnownAmountsNeedsNoConfirmation() {
        let state = sampleKitchenState()
        let dish = makeRecipe("Scramble", ["2 eggs"])
        state.items = [makeItem(1, "Eggs", "6 eggs")]
        state.openRecipe(dish)
        state.finishCooking(dish)
        XCTAssertNil(state.pendingCooking)
        XCTAssertEqual(state.items.map(\.quantity), ["4 eggs"])
        XCTAssertTrue(state.isCooked(dish))
        XCTAssertNil(state.selectedRecipe)
    }

    func testUncertainAmountsWaitForConfirmation() {
        for (answer, expected) in [(false, ["4 eggs", "1 bottle"]), (true, ["4 eggs"])] {
            let state = sampleKitchenState()
            let dish = makeRecipe("Fried egg", ["2 eggs", "2 tbsp soy sauce"])
            state.items = [makeItem(1, "Eggs", "6 eggs"), makeItem(2, "Soy sauce", "1 bottle")]
            state.openRecipe(dish)
            state.finishCooking(dish)
            XCTAssertNotNil(state.pendingCooking)
            XCTAssertEqual(state.items.map(\.quantity), ["6 eggs", "1 bottle"], "nothing changes before confirming")
            state.confirmCooking(removeUnsure: answer)
            XCTAssertEqual(state.items.map(\.quantity), expected)
            XCTAssertNil(state.pendingCooking)
        }
    }

    func testCancellingCookingChangesNothing() {
        let state = sampleKitchenState()
        let dish = makeRecipe("Fried egg", ["2 eggs", "2 tbsp soy sauce"])
        state.items = [makeItem(1, "Eggs", "6 eggs"), makeItem(2, "Soy sauce", "1 bottle")]
        state.openRecipe(dish)
        state.finishCooking(dish)
        state.cancelCooking()
        XCTAssertEqual(state.items.map(\.quantity), ["6 eggs", "1 bottle"])
        XCTAssertFalse(state.isCooked(dish))
        XCTAssertNotNil(state.selectedRecipe, "the recipe stays open")
    }
}

/// An app state holding the sample kitchen, stated outright rather than relied on.
private func sampleKitchenState() -> AppState {
    let state = AppState()
    state.items = MockData.starterItems
    return state
}
