import XCTest
@testable import RemmiLogic

/// Identity (same ingredient) versus compatibility (can stand in), and the cases the old substring
/// matching got wrong.
final class IngredientMatcherTests: XCTestCase {

    private func fit(_ have: String, _ need: String) -> IngredientMatcher.Compatibility {
        IngredientMatcher.compatibility(have: have, need: need)
    }

    // MARK: Regressions

    func testOnionAndScallionsAreDistinct() {
        XCTAssertEqual(fit("Onion", "2 green onions"), .none)
        XCTAssertEqual(fit("Green onions", "1 onion"), .none)
        XCTAssertEqual(fit("Spring onion", "1 onion"), .none)
        XCTAssertEqual(fit("Shallots", "1 onion"), .none)
        XCTAssertEqual(fit("Scallions", "2 green onions"), .exact)
        XCTAssertEqual(fit("Spring onion", "Scallion"), .exact)
        XCTAssertEqual(IngredientMatcher.identity(of: "onion"), "onion")
        XCTAssertEqual(IngredientMatcher.identity(of: "\u{00BD} onion"), "onion")
    }

    func testSaltIsNotUnsaltedButter() {
        XCTAssertEqual(fit("Unsalted butter", "1 tsp salt"), .none)
        XCTAssertEqual(fit("Salt", "1 tbsp unsalted butter"), .none)
        XCTAssertEqual(fit("Salted butter", "1 tbsp butter"), .exact)
        XCTAssertEqual(fit("Sea salt", "Pinch of salt"), .exact)
        XCTAssertEqual(IngredientMatcher.identity(of: "salt"), "salt")
    }

    func testCoconutMilkIsNotDairyMilk() {
        XCTAssertEqual(fit("Coconut milk", "1 cup milk"), .none)
        XCTAssertEqual(fit("Milk", "1 can coconut milk"), .none)
        XCTAssertEqual(fit("Whole milk", "1 can coconut milk"), .none)
        XCTAssertEqual(fit("Oat milk", "1 cup milk"), .none, "plant milk is not dairy milk")
        XCTAssertEqual(fit("Whole milk", "1 cup milk"), .variant)
        XCTAssertEqual(fit("Oat milk", "1 cup oat milk"), .exact)
    }

    func testSpecificVariantSatisfiesGenericButNotTheReverse() {
        XCTAssertEqual(fit("Basmati rice", "2 cups cooked rice"), .variant)
        XCTAssertEqual(fit("Rice", "1 cup basmati rice"), .none)
        XCTAssertEqual(fit("Brown rice", "1 cup basmati rice"), .none, "sibling variants are distinct")
        XCTAssertEqual(fit("Cherry tomatoes", "\u{00BD} punnet tomatoes"), .variant)
        XCTAssertEqual(fit("Tomatoes", "Handful cherry tomatoes"), .none)
        XCTAssertEqual(fit("Olive oil", "1 tbsp oil"), .variant)
        XCTAssertEqual(fit("Oil", "1 tbsp olive oil"), .none)
        XCTAssertEqual(fit("Chicken thighs", "500g chicken"), .variant)
        XCTAssertEqual(fit("Chicken thighs", "1 chicken breast"), .none)
        XCTAssertEqual(fit("Spaghetti", "200g pasta"), .variant)
        XCTAssertEqual(fit("Baby spinach", "2 cups spinach"), .variant)
    }

    func testNamesContainingAnotherNameAreDistinct() {
        XCTAssertEqual(fit("Peanut butter", "1 tbsp butter"), .none)
        XCTAssertEqual(fit("Butter", "2 tbsp peanut butter"), .none)
        XCTAssertEqual(fit("Ice cream", "1 cup cream"), .none)
        XCTAssertEqual(fit("Tomato paste", "2 tomatoes"), .none)
        XCTAssertEqual(fit("Rice cakes", "1 cup rice"), .none)
        XCTAssertEqual(fit("Pepper", "1 bell pepper"), .none, "plain pepper means black pepper")
        XCTAssertEqual(fit("Garlic powder", "3 cloves garlic"), .none)
    }

    func testMadeFromIsOneWay() {
        XCTAssertEqual(fit("Lemon", "1 tbsp lemon juice"), .substitute)
        XCTAssertEqual(fit("Limes", "Juice of 1 lime"), .none, "unknown phrasing is not guessed")
        XCTAssertEqual(fit("Lemon juice", "1 lemon"), .none)
    }

    // MARK: Identity

    func testSameIngredientWrittenDifferently() {
        XCTAssertEqual(fit("Chicken breast", "2 chicken breasts"), .exact)
        XCTAssertEqual(fit("Free-range eggs", "2 eggs"), .exact)
        XCTAssertEqual(fit("Sourdough bread", "2 slices sourdough"), .exact)
        XCTAssertEqual(fit("Avocados", "1 ripe avocado"), .exact)
        XCTAssertEqual(fit("Limes", "1 fresh lime"), .exact)
        XCTAssertEqual(fit("Black beans", "1 can black beans"), .exact)
        XCTAssertEqual(fit("Basmati rice", "2 cups cooked basmati rice"), .exact)
    }

    /// Fixed expected values: any dependence on hashing or dictionary order would make this flaky across
    /// processes (every `swift test` run is a new process with a new hash seed).
    func testIdentitiesAreFixed() {
        let expected: [(String, String)] = [
            ("2 cups cooked basmati rice", "basmati rice"), ("Free-range eggs", "egg"), ("2 eggs", "egg"),
            ("\u{00BD} onion", "onion"), ("2 green onions", "scallion"), ("1 tsp chilli flakes", "chili flakes"),
            ("2 slices sourdough", "sourdough bread"), ("Handful baby spinach", "baby spinach"),
            ("200g spaghetti", "spaghetti"), ("1 jalape\u{00F1}o", "jalapeno"), ("Cherry tomatoes", "cherry tomato"),
            ("Whole milk", "whole milk"), ("Salt", "salt"), ("Unsalted butter", "butter"),
            ("Chicken breast, diced", "chicken breast"), ("1 cup boiling water", "water"), ("Pepper", "black pepper"),
            ("1 tbsp olive oil", "olive oil"), ("Coconut milk", "coconut milk"), ("Zuchinni Gireen", "zuchinni gireen"),
        ]
        for _ in 0..<3 {
            for (text, identity) in expected {
                XCTAssertEqual(IngredientMatcher.identity(of: text), identity, text)
            }
        }
    }

    func testWaterIsTheOnlyImplicitIngredient() {
        XCTAssertTrue(IngredientMatcher.isImplicit(IngredientMatcher.identity(of: "1 cup water")))
        for staple in ["salt", "pepper", "olive oil", "oil", "sugar", "flour"] {
            XCTAssertFalse(IngredientMatcher.isImplicit(IngredientMatcher.identity(of: staple)), staple)
        }
    }

    // MARK: Amounts

    func testAmountsAreRead() throws {
        let kg = try XCTUnwrap(IngredientMatcher.amount(ofQuantity: "0.778 kg"))
        XCTAssertEqual(kg.base, 778, accuracy: 0.001)
        XCTAssertEqual(kg.unit.dimension, .mass)

        let grams = try XCTUnwrap(IngredientMatcher.parse("200g spaghetti").amount)
        XCTAssertEqual(grams.base, 200, accuracy: 0.001)
        XCTAssertTrue(grams.isComparable(with: kg))

        let half = try XCTUnwrap(IngredientMatcher.parse("\u{00BD} cup Greek yogurt").amount)
        XCTAssertEqual(half.value, 0.5, accuracy: 0.0001)
        XCTAssertEqual(half.unit.dimension, .volume)

        let mixed = try XCTUnwrap(IngredientMatcher.parse("1 1/2 cups milk").amount)
        XCTAssertEqual(mixed.value, 1.5, accuracy: 0.0001)

        let eggs = try XCTUnwrap(IngredientMatcher.amount(ofQuantity: "6 eggs"))
        XCTAssertEqual(eggs.unit.dimension, .count)
        XCTAssertEqual(eggs.countNoun, "eggs")

        let bottle = try XCTUnwrap(IngredientMatcher.amount(ofQuantity: "1 bottle"))
        XCTAssertFalse(bottle.isComparable(with: half), "a bottle is not a number of cups")

        let handful = try XCTUnwrap(IngredientMatcher.parse("Handful baby spinach").amount)
        XCTAssertFalse(handful.isComparable(with: handful), "vague amounts never compare")
        XCTAssertNil(IngredientMatcher.parse("Fresh cilantro").amount)
    }

    func testQuantityTextKeepsTheKitchenUnit() throws {
        let eggs = try XCTUnwrap(IngredientMatcher.amount(ofQuantity: "6 eggs"))
        XCTAssertEqual(IngredientMatcher.quantityText(4, like: eggs), "4 eggs")
        XCTAssertEqual(IngredientMatcher.quantityText(1, like: eggs), "1 egg")
        let cups = try XCTUnwrap(IngredientMatcher.amount(ofQuantity: "2 cups"))
        XCTAssertEqual(IngredientMatcher.quantityText(1.5, like: cups), "1.5 cups")
        XCTAssertEqual(IngredientMatcher.quantityText(1, like: cups), "1 cup")
        let kg = try XCTUnwrap(IngredientMatcher.amount(ofQuantity: "0.778 kg"))
        XCTAssertEqual(IngredientMatcher.quantityText(0.578, like: kg), "0.578 kg")
    }
}
