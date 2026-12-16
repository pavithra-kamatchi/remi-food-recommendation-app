import XCTest
@testable import RemmiLogic

/// The fridge-scan reply as the app decodes it. The fixture is the server's own contract file
/// (backend/api/tests/fixtures/fridge_scan_response.json), which the server's tests check it produces.
final class FridgeScanTests: XCTestCase {

    private func fixture() throws -> Data {
        let url = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()  // RemmiLogicTests
            .deletingLastPathComponent()  // Tests
            .deletingLastPathComponent()  // LogicTests
            .deletingLastPathComponent()  // ios
            .deletingLastPathComponent()  // repository root
            .appendingPathComponent("backend/api/tests/fixtures/fridge_scan_response.json")
        return try Data(contentsOf: url)
    }

    func testDecodesTheServersContractFixture() throws {
        let response = try FridgeScanResult.decode(fixture())
        XCTAssertEqual(response.schema, "remmi-scan-api/1")
        XCTAssertEqual(response.fridge.items.map(\.name), ["Banana", "Carrot", "Pizza"])
        XCTAssertEqual(response.fridge.items.first?.daysLeft, 10)
        XCTAssertEqual(response.fridge.detections.count, 6)
        XCTAssertEqual(response.fridge.detections.filter(\.isFood).count, 5)
        XCTAssertEqual(response.fridge.knownFoods, FridgeScanResult.defaultKnownFoods)
        XCTAssertEqual(response.seconds?["detect"] ?? nil, 0.084)
    }

    func testMapsItemsOntoTheReviewScreen() throws {
        let results = FridgeScanResult.scanResults(try FridgeScanResult.decode(fixture()))
        XCTAssertEqual(results.map(\.name), ["Banana", "Carrot", "Pizza"])
        XCTAssertEqual(results.map(\.quantity), ["3", "1", "1"])
        XCTAssertEqual(results.map(\.location), [.pantry, .fridge, .freezer])
        XCTAssertEqual(results.map(\.daysLeft), [10, 14, 10])
        XCTAssertEqual(results.map { $0.detection?.count }, [3, 1, 1])
        XCTAssertNil(results[0].receiptLine)
    }

    func testOnlyUnsureDetectionsAreFlagged() throws {
        let results = FridgeScanResult.scanResults(try FridgeScanResult.decode(fixture()))
        XCTAssertEqual(results.map { $0.detection?.isLowConfidence }, [false, true, false])  // carrot 0.418
        XCTAssertFalse(FoodDetection(detectedName: "apple", count: 1, confidence: 0.5).isLowConfidence)
        XCTAssertTrue(FoodDetection(detectedName: "apple", count: 1, confidence: 0.49).isLowConfidence)
    }

    func testCountsAndLocationsAreReadDefensively() {
        XCTAssertEqual(FridgeScanResult.count(in: "3 items"), 3)
        XCTAssertEqual(FridgeScanResult.count(in: "1 item"), 1)
        XCTAssertEqual(FridgeScanResult.count(in: "12 items"), 12)
        XCTAssertEqual(FridgeScanResult.count(in: "some"), 1)
        XCTAssertEqual(FridgeScanResult.count(in: "0 items"), 1)
        XCTAssertEqual(FridgeScanResult.location("Fridge"), .fridge)
        XCTAssertEqual(FridgeScanResult.location("counter"), .pantry)
    }

    func testAnEmptyResultDecodesAsNoItems() throws {
        let json = """
        {"schema": "remmi-scan-api/1",
         "fridge": {"items": [], "detections": [{"class_id": 39, "class_name": "bottle", "confidence": 0.8,
                    "bbox": [0, 0, 1, 1], "is_food": false}], "known_foods": ["banana"]},
         "image": {"format": "jpeg", "bytes": 10, "width": 1, "height": 1},
         "detector": {"algorithm": "x", "model": "yolo11n.pt", "classes": "COCO", "confidence_threshold": 0.25},
         "seconds": {"detect": 0.05, "load": null}}
        """
        let response = try FridgeScanResult.decode(Data(json.utf8))
        XCTAssertTrue(FridgeScanResult.scanResults(response).isEmpty)
        XCTAssertEqual(response.fridge.knownFoods, ["banana"])
    }

    /// Confirming the review adds the items to the kitchen, and recipe availability and recommendations
    /// recompute from the new inventory with no further step.
    func testConfirmedItemsUpdateTheKitchenAndRecommendations() throws {
        let state = AppState()
        state.items = []
        state.communityRecipes = [CommunityRecipe(
            name: "Carrot banana bread", minutes: 30, ability: "Easy", cuisine: "Test",
            ingredients: ["2 carrots", "2 bananas", "1 cup flour"], instructions: ["Bake."], dietary: [],
            budget: "Under $5", authorName: "Test", authorYear: "", quote: "")]
        let recipe = try XCTUnwrap(state.allRecipes.first { $0.name == "Carrot banana bread" })
        XCTAssertEqual(state.recipeMatches[recipe.id]?.kitchenMatchedCount, 0)
        XCTAssertFalse(state.topRecommendations.contains { $0.id == recipe.id })

        let results = FridgeScanResult.scanResults(try FridgeScanResult.decode(fixture()))
        state.importScanResults(results)

        XCTAssertEqual(Set(state.items.map(\.name)), ["Banana", "Carrot", "Pizza"])
        let match = try XCTUnwrap(state.recipeMatches[recipe.id])
        // 1 carrot detected for 2 needed, 3 bananas for 2, no flour.
        XCTAssertEqual(match.lines.map(\.status), [.notEnough, .have, .missing])
        XCTAssertEqual(match.kitchenMatchedCount, 1)
        XCTAssertTrue(state.recommendedRecipes.contains { $0.recipe.id == recipe.id && $0.matchedIngredients == 1 })
    }
}
