import XCTest
@testable import RemmiLogic

/// The bundled TheMealDB catalog (ios/Remmi/Resources/recipe-catalog.json) with the real engine.
final class RecipeCatalogTests: XCTestCase {

    private func catalog() throws -> [Recipe] {
        let url = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent()  // ios
            .appendingPathComponent("Remmi/Resources/recipe-catalog.json")
        return RecipeCatalog.decode(try Data(contentsOf: url))
    }

    func testCatalogDecodesWithSharedKeysAndCredit() throws {
        let recipes = try catalog()
        XCTAssertEqual(recipes.count, 471)
        XCTAssertEqual(Set(recipes.map(\.id)).count, recipes.count)
        XCTAssertTrue(recipes.allSatisfy { $0.id.hasPrefix("mealdb:") && $0.key == $0.id })
        XCTAssertTrue(recipes.allSatisfy { $0.ingredients.count <= 12 && !$0.instructions.isEmpty })
        XCTAssertTrue(recipes.allSatisfy { $0.attribution?.provider == "TheMealDB" && $0.imageURL != nil })
        let sampleIDs = Set(MockData.sampleRecipes.map(\.id))
        XCTAssertTrue(recipes.allSatisfy { !sampleIDs.contains($0.id) }, "catalog ids never collide with the sample recipes")
    }

    /// The source gives no cooking time, difficulty or price, so every catalog recipe carries estimates,
    /// marked as such, that the engine and the filters can use.
    func testCatalogCarriesLabelledEstimates() throws {
        let recipes = try catalog()
        let levels: Set<String> = ["Easy", "Medium", "Hard"]
        let bands = Set(UserPreferencesData.budgetOptions).subtracting(["Any"])
        XCTAssertTrue(recipes.allSatisfy(\.isEstimated))
        XCTAssertTrue(recipes.allSatisfy { ($0.minutes ?? 0) >= 5 })
        XCTAssertTrue(recipes.allSatisfy { recipe in recipe.ability.map { levels.contains($0) } ?? false })
        XCTAssertTrue(recipes.allSatisfy { recipe in recipe.budget.map { bands.contains($0) } ?? false })
        XCTAssertTrue(recipes.allSatisfy { $0.meta.contains("~") && $0.meta.hasSuffix("(est.)") })
        XCTAssertTrue(recipes.allSatisfy { Set($0.dietary).isSubset(of: ["Vegetarian", "Vegan"]) })
        XCTAssertFalse(MockData.sampleRecipes.contains(where: \.isEstimated), "the authors' own values")
        // The estimates spread out, so they can separate recipes in the ranking.
        XCTAssertEqual(Set(recipes.compactMap(\.ability)), levels)
        XCTAssertEqual(Set(recipes.compactMap(\.budget)), bands)
        XCTAssertGreaterThan(recipes.filter { ($0.minutes ?? .max) <= 30 }.count, 100)
    }

    func testDurationsReadNaturally() {
        XCTAssertEqual(RecipeCatalog.duration(40), "40 min")
        XCTAssertEqual(RecipeCatalog.duration(60), "1 h")
        XCTAssertEqual(RecipeCatalog.duration(95), "1 h 35 min")
    }

    /// With the same ingredients, a cheaper, quicker and easier recipe ranks above one that misses the user's
    /// budget, time and ability, for catalog estimates as for authors' values.
    func testEstimatedFactsChangeTheRanking() throws {
        let recipes = try catalog()
        var preferences = UserPreferencesData().toEnginePreferences()
        preferences.timeAvailable = 30
        preferences.cookingAbility = "Easy"
        preferences.budgetPreference = "Under $5"
        let fits = try XCTUnwrap(recipes.first { $0.minutes! <= 30 && $0.ability == "Easy" && $0.budget == "Under $5" })
        let misses = try XCTUnwrap(recipes.first { $0.minutes! > 60 && $0.ability != "Easy" && $0.budget == "Over $15" })
        func twin(_ recipe: Recipe) -> Recipe {
            Recipe(name: recipe.name, meta: "", cuisine: "", minutes: recipe.minutes, ability: recipe.ability,
                   budget: recipe.budget, dietary: [], tone: .sage, ingredients: [Ingredient(name: "2 eggs")],
                   sharedBy: "", quote: "", cooked: 0, instructions: [], isEstimated: true)
        }
        let ranked = RecommendationEngine.recommend(recipes: [twin(misses), twin(fits)],
                                                    inventory: MockData.starterItems, preferences: preferences)
        XCTAssertEqual(ranked.map(\.recipe.name), [fits.name, misses.name])
    }

    /// Amounts and units stay on each ingredient line ("3 tbs Unsalted Butter").
    func testIngredientLinesKeepTheirMeasures() throws {
        let soup = try XCTUnwrap(try catalog().first { $0.id == "mealdb:53077" })
        XCTAssertEqual(soup.name, "Cabbage Soup (Shchi)")
        XCTAssertEqual(soup.ingredients.first?.name, "3 tbs Unsalted Butter")
        XCTAssertTrue(soup.ingredients.contains { $0.name == "Sour Cream (garnish)" })
        XCTAssertEqual(soup.dietary, ["Vegetarian"])
    }

    func testPhotoSizesUseTheProvidersThumbnails() {
        let url = URL(string: "https://www.themealdb.com/images/media/meals/a.jpg")!
        XCTAssertEqual(RecipeCatalog.photoURL(url, size: .small).absoluteString, url.absoluteString + "/small")
        let other = URL(string: "https://example.com/a.jpg")!
        XCTAssertEqual(RecipeCatalog.photoURL(other, size: .small), other)
    }

    /// A time filter only shows recipes known to fit; recipes without a time remain under "Any time".
    func testTimeFilterNeverGuessesUnknownTimes() {
        XCTAssertTrue(AppState.timeMatches(nil, filter: "Any time"))
        for filter in ["Under 15 min", "20 min", "30 min", "1 hour", "Over 1 hour"] {
            XCTAssertFalse(AppState.timeMatches(nil, filter: filter), filter)
        }
        XCTAssertTrue(AppState.timeMatches(25, filter: "30 min"))
        XCTAssertFalse(AppState.timeMatches(40, filter: "30 min"))
    }

    /// With the same ingredients, a recipe known to fit the user's time ranks above one whose time is unknown,
    /// and the unknown one above a recipe known not to fit.
    func testUnknownTimeScoresBetweenFitAndMisfit() {
        func recipe(_ name: String, minutes: Int?) -> Recipe {
            Recipe(name: name, meta: "", cuisine: "", minutes: minutes, ability: "Easy", budget: "Any", dietary: [],
                   tone: .sage, ingredients: [Ingredient(name: "2 eggs")], sharedBy: "", quote: "", cooked: 0,
                   instructions: [])
        }
        let ranked = RecommendationEngine.recommend(
            recipes: [recipe("slow", minutes: 120), recipe("unknown", minutes: nil), recipe("quick", minutes: 10)],
            inventory: MockData.starterItems,
            preferences: UserPreferencesData().toEnginePreferences()
        )
        XCTAssertEqual(ranked.map(\.recipe.name), ["quick", "unknown", "slow"])
    }

    /// Every kitchen change re-ranks every recipe on the main thread, so a re-rank must stay quick. The first
    /// ranking after launch also reads every ingredient line once; later ones reuse that.
    func testRankingTheWholeCatalogIsQuick() throws {
        let recipes = MockData.sampleRecipes + (try catalog())
        let preferences = UserPreferencesData().toEnginePreferences()
        func timed() -> (Int, Double) {
            let start = Date()
            let ranked = RecommendationEngine.recommend(recipes: recipes, inventory: MockData.starterItems,
                                                        preferences: preferences)
            return (ranked.count, Date().timeIntervalSince(start))
        }
        let (count, first) = timed()
        let (_, again) = timed()
        print("Ranked \(count) recipes: first \(String(format: "%.3f", first)) s, again \(String(format: "%.3f", again)) s")
        XCTAssertEqual(count, recipes.count)
        XCTAssertLessThan(again, 1.0)
    }
}
