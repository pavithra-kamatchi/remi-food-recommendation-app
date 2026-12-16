import XCTest
@testable import RemmiLogic

func makeRecipe(_ name: String, _ ingredients: [String], key: String? = nil) -> Recipe {
    Recipe(
        name: name, meta: "10 min \u{00B7} Easy", cuisine: "Test", minutes: 10, ability: "Easy",
        budget: "Under $5", dietary: [], tone: .sage, ingredients: ingredients.map { Ingredient(name: $0) },
        sharedBy: "Test", quote: "", cooked: 0, instructions: ["Cook."], key: key
    )
}

func makeItem(_ id: Int, _ name: String, _ quantity: String, days: Int = 7) -> KitchenItem {
    KitchenItem(id: id, name: name, quantity: quantity, location: .fridge, daysLeft: days, added: "Today")
}

final class RecipeAvailabilityTests: XCTestCase {

    private func statuses(_ match: RecipeMatch) -> [RecipeMatch.Status] { match.lines.map(\.status) }

    func testAvailabilityFollowsTheKitchen() {
        let recipe = makeRecipe("Stir-fry", ["2 chicken breasts", "1 bell pepper", "1 tsp salt"])
        let empty = RecipeAvailability.match(recipe: recipe, inventory: [])
        XCTAssertEqual(statuses(empty), [.missing, .missing, .missing])
        XCTAssertEqual(empty.matchedCount, 0)

        let kitchen = [makeItem(1, "Chicken breast", "2 pieces"), makeItem(2, "Bell pepper", "1 whole")]
        let some = RecipeAvailability.match(recipe: recipe, inventory: kitchen)
        XCTAssertEqual(statuses(some), [.have, .have, .missing])
        XCTAssertEqual(some.matchedCount, 2)
        XCTAssertEqual(some.totalCount, 3)
        XCTAssertEqual(some.linesToBuy.map(\.ingredient.name), ["1 tsp salt"])
    }

    func testTheSameQuantityIsNotCountedTwice() {
        let recipe = makeRecipe("Eggs twice", ["4 eggs", "2 eggs"])
        let match = RecipeAvailability.match(recipe: recipe, inventory: [makeItem(1, "Eggs", "5 eggs")])
        XCTAssertEqual(statuses(match), [.have, .notEnough])
        XCTAssertEqual(match.lines[1].uses.map(\.consumed), [1])
        XCTAssertEqual(match.matchedCount, 1)
        XCTAssertEqual(match.linesToBuy.map(\.ingredient.name), ["2 eggs"])
    }

    func testAmountsCombineAcrossItemsSoonestExpiringFirst() {
        let recipe = makeRecipe("Omelette", ["4 eggs"])
        let kitchen = [makeItem(1, "Free-range eggs", "3 eggs", days: 9), makeItem(2, "Eggs", "2 eggs", days: 3)]
        let match = RecipeAvailability.match(recipe: recipe, inventory: kitchen)
        XCTAssertEqual(statuses(match), [.have])
        XCTAssertEqual(match.lines[0].uses.map(\.itemID), [2, 1])
        XCTAssertEqual(match.lines[0].uses.map(\.consumed), [2, 2])
    }

    func testWaterIsImplicitButStaplesAreNot() {
        let recipe = makeRecipe("Soup", ["1 cup water", "1 tsp salt", "Pepper", "1 tbsp olive oil"])
        let match = RecipeAvailability.match(recipe: recipe, inventory: [])
        XCTAssertEqual(statuses(match), [.implicit, .missing, .missing, .missing])
        XCTAssertEqual(match.matchedCount, 1)
        XCTAssertEqual(match.kitchenMatchedCount, 0)
        XCTAssertEqual(match.linesToBuy.count, 3)
    }

    func testDifferentUnitsAreUncertainNotAssumed() {
        let recipe = makeRecipe("Sauce", ["2 tbsp soy sauce", "2 cups cooked rice", "Handful baby spinach"])
        let kitchen = [
            makeItem(1, "Soy sauce", "1 bottle"), makeItem(2, "Basmati rice", "1 bag"), makeItem(3, "Baby spinach", "1 bag"),
        ]
        let match = RecipeAvailability.match(recipe: recipe, inventory: kitchen)
        XCTAssertEqual(statuses(match), [.uncertain, .uncertain, .uncertain])
        XCTAssertEqual(match.matchedCount, 3)
        XCTAssertEqual(match.lines[1].substituteName, "Basmati rice")
        XCTAssertNil(match.lines[0].substituteName)
    }

    func testDistinctIngredientsDoNotMatch() {
        let recipe = makeRecipe("Checks", ["1 onion", "1 tsp salt", "1 cup milk", "1 cup basmati rice"])
        let kitchen = [
            makeItem(1, "Green onions", "1 bunch"), makeItem(2, "Unsalted butter", "1 block"),
            makeItem(3, "Coconut milk", "1 can"), makeItem(4, "Rice", "1 bag"),
        ]
        XCTAssertEqual(statuses(RecipeAvailability.match(recipe: recipe, inventory: kitchen)),
                       [.missing, .missing, .missing, .missing])
    }

    // MARK: Cooking

    func testCookingSubtractsKnownAmounts() {
        let recipe = makeRecipe("Bowl", ["2 eggs", "\u{00BD} cup Greek yogurt", "1 bag baby spinach", "200g zucchini"])
        let kitchen = [
            makeItem(1, "Eggs", "6 eggs"), makeItem(2, "Greek yogurt", "2 cups"),
            makeItem(3, "Baby spinach", "1 bag"), makeItem(4, "Zucchini", "0.778 kg"),
        ]
        let plan = RecipeAvailability.cookingPlan(recipe: recipe, inventory: kitchen)
        XCTAssertEqual(plan.unsure, [])
        XCTAssertEqual(plan.changes.map(\.newQuantity), ["4 eggs", "1.5 cups", nil, "0.578 kg"])
    }

    func testCookingNeverSubtractsTheSameAmountTwice() {
        let recipe = makeRecipe("Eggs twice", ["4 eggs", "2 eggs"])
        let plan = RecipeAvailability.cookingPlan(recipe: recipe, inventory: [makeItem(1, "Eggs", "5 eggs")])
        XCTAssertEqual(plan.changes, [CookingPlan.Change(itemID: 1, itemName: "Eggs", newQuantity: nil)])

        let enough = RecipeAvailability.cookingPlan(recipe: recipe, inventory: [makeItem(1, "Eggs", "12 eggs")])
        XCTAssertEqual(enough.changes.map(\.newQuantity), ["6 eggs"])
    }

    func testUncertainAmountsAreLeftForTheUser() {
        let recipe = makeRecipe("Fried rice", ["2 eggs", "2 tbsp soy sauce"])
        let kitchen = [makeItem(1, "Eggs", "6 eggs"), makeItem(2, "Soy sauce", "1 bottle")]
        let plan = RecipeAvailability.cookingPlan(recipe: recipe, inventory: kitchen)
        XCTAssertEqual(plan.changes.map(\.itemID), [1])
        XCTAssertEqual(plan.unsure, [CookingPlan.Unsure(itemID: 2, itemName: "Soy sauce", quantity: "1 bottle")])
    }
}
