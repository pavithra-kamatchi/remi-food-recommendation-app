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

    /// Time and difficulty each count once: changing only one of them moves the total by exactly its weight
    /// times the change in its fit, and leaves the preference-fit score alone.
    func testTimeAndDifficultyAreCountedOnce() {
        var preferences = neutral
        preferences.timeAvailable = 30
        preferences.cookingAbility = "Easy"
        func score(minutes: Int, ability: String) -> RecommendationEngine.ScoredRecipe {
            let recipe = Recipe(name: "Dish", meta: "", cuisine: "", minutes: minutes, ability: ability,
                                budget: "Under $5", dietary: [], tone: .sage, ingredients: [Ingredient(name: "2 eggs")],
                                sharedBy: "", quote: "", cooked: 0, instructions: [])
            return RecommendationEngine.recommend(recipes: [recipe], inventory: MockData.starterItems,
                                                  preferences: preferences)[0]
        }
        let weights = RecommendationEngine.Weights.default
        let base = score(minutes: 20, ability: "Easy")
        let slow = score(minutes: 120, ability: "Easy")
        let hard = score(minutes: 20, ability: "Hard")
        XCTAssertEqual(base.totalScore - slow.totalScore, weights.timeFit * (1.0 - 0.0), accuracy: 1e-9)
        XCTAssertEqual(base.totalScore - hard.totalScore, weights.difficultyFit * (1.0 - 0.3), accuracy: 1e-9)
        XCTAssertEqual(slow.preferenceScore, base.preferenceScore, accuracy: 1e-9)
        XCTAssertEqual(hard.preferenceScore, base.preferenceScore, accuracy: 1e-9)
    }

    func testTimeAndDifficultyFits() {
        XCTAssertEqual(RecommendationEngine.timeFit(30, available: 30), 1.0)
        XCTAssertEqual(RecommendationEngine.timeFit(60, available: 30), 0.4)
        XCTAssertEqual(RecommendationEngine.timeFit(61, available: 30), 0.0)
        XCTAssertEqual(RecommendationEngine.timeFit(nil, available: 30), RecommendationEngine.unknownFit)
        XCTAssertEqual(RecommendationEngine.difficultyFit("Medium", preferred: "Medium"), 1.0)
        XCTAssertEqual(RecommendationEngine.difficultyFit("Easy", preferred: "Medium"), 0.7)
        XCTAssertEqual(RecommendationEngine.difficultyFit("Hard", preferred: "Medium"), 0.3)
        XCTAssertEqual(RecommendationEngine.difficultyFit("Hard", preferred: "Any"), 1.0)
        XCTAssertEqual(RecommendationEngine.difficultyFit(nil, preferred: "Easy"), RecommendationEngine.unknownFit)
    }

    /// Urgency is how much of the recipe is expiring food: each line's most urgent kitchen item, averaged over
    /// all lines, so a line the kitchen does not have counts as 0.
    func testUrgencyIsTheShareOfTheRecipeThatIsExpiring() {
        let kitchen = [makeItem(1, "Spinach", "1 bag", days: 0), makeItem(2, "Eggs", "6 eggs", days: 15),
                       makeItem(3, "Tomatoes", "4 tomatoes", days: 45)]
        let recipe = makeRecipe("Bowl", ["1 bag spinach", "2 eggs", "2 tomatoes", "1 lemon"])
        let match = RecipeAvailability.match(recipe: recipe, inventory: kitchen)
        // spinach 1.0, eggs 0.5, tomatoes 0 (more than 30 days), lemon 0 (not in the kitchen); 4 lines
        XCTAssertEqual(RecommendationEngine.expirationUrgencyScore(inventory: kitchen, match: match), 1.5 / 4,
                       accuracy: 1e-9)
        XCTAssertEqual(RecommendationEngine.itemUrgency(daysLeft: -3), 1.0, "expired food caps at 1")
    }

    /// A recipe that uses most of the kitchen ranks above one that uses a single expiring item.
    func testUsingMoreOfTheKitchenBeatsOneExpiringItem() {
        let kitchen = [makeItem(1, "Spinach", "1 bag", days: 2), makeItem(2, "Eggs", "6 eggs", days: 10),
                       makeItem(3, "Onion", "2 onions", days: 14), makeItem(4, "Tomatoes", "4 tomatoes", days: 5)]
        let pancakes = makeRecipe("Pancakes", ["2 eggs", "1 cup flour", "1 cup milk", "1 tbsp sugar",
                                               "1 tsp baking powder", "2 tbsp butter"])
        let curry = makeRecipe("Spinach curry", ["1 bag spinach", "2 eggs", "1 onion", "2 tomatoes",
                                                 "1 tsp cumin", "1 cup rice"])
        let ranked = RecommendationEngine.recommend(recipes: [pancakes, curry], inventory: kitchen, preferences: neutral)
        XCTAssertEqual(ranked.map(\.recipe.name), ["Spinach curry", "Pancakes"])
        XCTAssertGreaterThan(ranked[0].expirationScore, ranked[1].expirationScore)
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
