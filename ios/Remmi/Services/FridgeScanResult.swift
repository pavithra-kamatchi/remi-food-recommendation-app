import Foundation

/// The Remmi server's fridge-scan reply (`POST /v1/fridge/scan`, schema `remmi-scan-api/1`) and its mapping onto
/// the review screen's `ScanResult`. Foundation only, so the logic tests decode the same contract fixture as the
/// server's tests (backend/api/tests/fixtures/fridge_scan_response.json).
///
/// The server runs the YOLO food detector (by default the pretrained COCO model, 10 food classes), one item per class
/// with the number of detections as its quantity and the best detection's confidence.
struct FridgeScanResponse: Decodable {
    let schema: String
    let fridge: Fridge
    let seconds: [String: Double?]?

    struct Fridge: Decodable {
        let items: [Item]
        let detections: [Detection]
        /// Every food the detector can recognise.
        let knownFoods: [String]
    }

    struct Item: Decodable {
        let name: String
        /// e.g. "3 items".
        let quantity: String
        /// "fridge", "freezer" or "pantry".
        let location: String
        let daysLeft: Int
        let confidence: Double
        let foodClass: String?
    }

    struct Detection: Decodable {
        let classId: Int
        let className: String
        let confidence: Double
        let bbox: [Double]
        let isFood: Bool
    }
}

enum FridgeScanResult {
    /// Decodes the server's JSON (snake_case keys).
    static func decode(_ data: Data) throws -> FridgeScanResponse {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try decoder.decode(FridgeScanResponse.self, from: data)
    }

    /// One review row per detected food, in the order the server returned them.
    static func scanResults(_ response: FridgeScanResponse) -> [ScanResult] {
        response.fridge.items.map(scanResult(for:))
    }

    static func scanResult(for item: FridgeScanResponse.Item) -> ScanResult {
        let count = count(in: item.quantity)
        return ScanResult(
            name: item.name,
            quantity: "\(count)",
            location: location(item.location),
            daysLeft: max(1, item.daysLeft),
            detection: FoodDetection(detectedName: item.name.lowercased(), count: count, confidence: item.confidence)
        )
    }

    /// "3 items" -> 3; anything unreadable counts as one.
    static func count(in quantity: String) -> Int {
        let digits = quantity.prefix { $0.isNumber }
        return max(1, Int(digits) ?? 1)
    }

    static func location(_ text: String) -> StorageLocation {
        switch text.lowercased() {
        case "fridge": .fridge
        case "freezer": .freezer
        default: .pantry
        }
    }

    /// "banana, apple, …" for the empty-result and capture screens.
    static func knownFoodsText(_ foods: [String]) -> String {
        foods.joined(separator: ", ")
    }

    /// The detector's foods as the server lists them; shown before the first scan. The server's own list wins
    /// once a scan has returned.
    static let defaultKnownFoods = ["banana", "apple", "sandwich", "orange", "broccoli", "carrot", "hot dog",
                                    "pizza", "donut", "cake"]
}
