import XCTest
@testable import RemmiLogic

/// The bundled open recipe catalog (ios/Remmi/Resources/recipe-catalog.json) with the real engine.
final class RecipeCatalogTests: XCTestCase {

    private func catalog() throws -> [Recipe] {
        let url = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent()  // ios
            .appendingPathComponent("Remmi/Resources/recipe-catalog.json")
        return RecipeCatalog.decode(try Data(contentsOf: url))
    }

    func testCatalogDecodesWithUniqueIdsWithinLimits() throws {
        let recipes = try catalog()
        XCTAssertEqual(recipes.count, 3_770)
        XCTAssertEqual(Set(recipes.map(\.id)).count, recipes.count)
        XCTAssertTrue(recipes.allSatisfy { $0.ingredients.count <= 8 && $0.instructions.count <= 8 })
        let sampleIDs = Set(MockData.sampleRecipes.map(\.id))
        XCTAssertTrue(recipes.allSatisfy { !sampleIDs.contains($0.id) }, "catalog ids never collide with the sample recipes")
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
