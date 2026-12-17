import XCTest
@testable import RemmiLogic

/// Parsing: which ingredient a text names, and how much of it. The expected answers come from
/// data/ingredient-rules/test-cases.json, which the backend's test_ingredient_parsing.py checks too, so the
/// app and the server read every text the same way.
final class IngredientParsingTests: XCTestCase {

    func testTheAppBundlesTheSameRulesAsTheBackend() throws {
        let shared = try Data(contentsOf: repositoryRoot.appendingPathComponent("data/ingredient-rules/ingredient-rules.json"))
        let bundled = try Data(contentsOf: repositoryRoot.appendingPathComponent("ios/Remmi/Resources/ingredient-rules.json"))
        XCTAssertEqual(shared, bundled, "copy data/ingredient-rules/ingredient-rules.json to ios/Remmi/Resources/")
    }

    func testSharedIdentities() throws {
        let cases = try XCTUnwrap(try sharedCases()["identities"] as? [[String]])
        XCTAssertFalse(cases.isEmpty)
        for _ in 0..<2 {  // fixed answers: no dependence on hashing or dictionary order
            for entry in cases {
                XCTAssertEqual(IngredientMatcher.identity(of: entry[0]), entry[1], entry[0])
            }
        }
    }

    func testSharedAmounts() throws {
        let cases = try XCTUnwrap(try sharedCases()["amounts"] as? [[Any]])
        XCTAssertFalse(cases.isEmpty)
        for entry in cases {
            let text = try XCTUnwrap(entry[0] as? String)
            let amount = IngredientMatcher.parse(text).amount
            if let base = entry[1] as? Double, let dimension = entry[2] as? String {
                let found = try XCTUnwrap(amount, text)
                XCTAssertEqual(found.base, base, accuracy: 1e-3, text)
                XCTAssertEqual(caseName(found.unit.dimension), dimension, text)
            } else {
                XCTAssertNil(amount, text)
            }
        }
    }

    func testVagueAmountsNeverCompare() throws {
        let handful = try XCTUnwrap(IngredientMatcher.parse("Handful baby spinach").amount)
        XCTAssertFalse(handful.isComparable(with: handful))
        let bottle = try XCTUnwrap(IngredientMatcher.amount(ofQuantity: "1 bottle"))
        let spoons = try XCTUnwrap(IngredientMatcher.parse("2 tbsp soy sauce").amount)
        XCTAssertFalse(bottle.isComparable(with: spoons), "a bottle is not a number of spoons")
    }

    func testQuantityTextKeepsTheKitchenUnit() throws {
        let eggs = try XCTUnwrap(IngredientMatcher.amount(ofQuantity: "6 eggs"))
        XCTAssertEqual(eggs.countNoun, "eggs")
        XCTAssertEqual(IngredientMatcher.quantityText(4, like: eggs), "4 eggs")
        XCTAssertEqual(IngredientMatcher.quantityText(1, like: eggs), "1 egg")
        let cups = try XCTUnwrap(IngredientMatcher.amount(ofQuantity: "2 cups"))
        XCTAssertEqual(IngredientMatcher.quantityText(1.5, like: cups), "1.5 cups")
        XCTAssertEqual(IngredientMatcher.quantityText(1, like: cups), "1 cup")
        let kg = try XCTUnwrap(IngredientMatcher.amount(ofQuantity: "0.778 kg"))
        XCTAssertEqual(IngredientMatcher.quantityText(0.578, like: kg), "0.578 kg")
    }

    /// All 3,897 catalog lines: the name read from the full line ("3 tbs Olive Oil") is the catalog's stored
    /// name ("Olive Oil"), with the juice or zest its measure asks for, except the listed lines (each with its
    /// reason in test-cases.json). The backend checks the same.
    func testEveryCatalogLineReadsAsItsStoredIngredient() throws {
        let data = try Data(contentsOf: repositoryRoot.appendingPathComponent("data/recipe-catalog/themealdb/catalog.json"))
        let recipes = try XCTUnwrap(try JSONSerialization.jsonObject(with: data) as? [[String: Any]])
        let lines = recipes.flatMap { $0["ingredients"] as? [[String: String]] ?? [] }
        XCTAssertEqual(lines.count, 3897)

        let exceptionList = try XCTUnwrap(try sharedCases()["catalogExceptions"] as? [[String: String]])
        var exceptions: [String: String] = [:]
        for entry in exceptionList { exceptions[entry["line"] ?? ""] = entry["identity"] }

        func stored(_ line: [String: String]) -> String {
            let name = IngredientMatcher.identity(of: line["name"] ?? "")
            let measure = (line["measure"] ?? "").lowercased()
            let juice = measure.contains("juice"), zest = measure.contains("zest")
            if juice && zest { return name }  // zest and juice together need the whole fruit
            return juice ? "\(name) juice" : zest ? "\(name) zest" : name
        }

        var wrong: [String] = []
        for line in lines {
            let text = line["line"] ?? ""
            let found = IngredientMatcher.identity(of: text)
            if let expected = exceptions[text] {
                XCTAssertEqual(found, expected, text)
                XCTAssertNotEqual(found, stored(line), "\(text) now reads as stored: remove it from the exceptions")
            } else if found != stored(line) {
                wrong.append("\(text) → \(found), stored \(stored(line))")
            }
        }
        XCTAssertEqual(wrong, [])
    }
}
