import XCTest
@testable import RemmiLogic

/// Matching: whether a kitchen item can stand in for a recipe ingredient. The cases come from
/// data/ingredient-rules/test-cases.json, which the backend's test_ingredient_matching.py checks too.
/// How kitchen amounts are shared out between a recipe's lines is in RecipeAvailabilityTests.
final class IngredientMatchingTests: XCTestCase {

    func testSharedCompatibility() throws {
        let cases = try XCTUnwrap(try sharedCases()["compatibility"] as? [[String]])
        XCTAssertFalse(cases.isEmpty)
        for entry in cases {
            let fit = IngredientMatcher.compatibility(have: entry[0], need: entry[1])
            XCTAssertEqual(caseName(fit), entry[2], "\(entry[0]) for \(entry[1])")
        }
    }

    func testWaterIsTheOnlyImplicitIngredient() {
        XCTAssertTrue(IngredientMatcher.isImplicit(IngredientMatcher.identity(of: "1 cup water")))
        for staple in ["salt", "pepper", "olive oil", "oil", "sugar", "flour"] {
            XCTAssertFalse(IngredientMatcher.isImplicit(IngredientMatcher.identity(of: staple)), staple)
        }
    }

    /// "Juice of 2 limes" takes two limes from the kitchen; a bottle of juice cannot be compared, so it is
    /// usable but uncertain.
    func testJuiceUsesWholeFruitByCount() {
        let recipe = makeRecipe("Dressing", ["Juice of 2 Limes"])
        func status(_ kitchen: [KitchenItem]) -> RecipeMatch.Status? {
            RecipeAvailability.match(recipe: recipe, inventory: kitchen).lines.first?.status
        }
        XCTAssertEqual(status([makeItem(1, "Limes", "3 limes")]), .have)
        XCTAssertEqual(status([makeItem(1, "Limes", "1 lime")]), .notEnough)
        XCTAssertEqual(status([makeItem(1, "Lime juice", "1 bottle")]), .uncertain)
    }
}
