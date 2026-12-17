import Foundation
@testable import RemmiLogic

/// The repository root, from this file's location (ios/LogicTests/Tests/RemmiLogicTests/).
let repositoryRoot = URL(fileURLWithPath: #filePath)
    .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    .deletingLastPathComponent().deletingLastPathComponent()

/// data/ingredient-rules/test-cases.json: the expected answers the backend's tests check too.
func sharedCases() throws -> [String: Any] {
    let data = try Data(contentsOf: repositoryRoot.appendingPathComponent("data/ingredient-rules/test-cases.json"))
    return try JSONSerialization.jsonObject(with: data) as? [String: Any] ?? [:]
}

/// The names the shared cases (and the backend) use.
func caseName(_ dimension: IngredientMatcher.Dimension) -> String {
    switch dimension {
    case .count: "count"
    case .mass: "mass"
    case .volume: "volume"
    case .vague: "vague"
    case .container(let name): "container:\(name)"
    }
}

func caseName(_ fit: IngredientMatcher.Compatibility) -> String {
    switch fit {
    case .exact: "exact"
    case .variant: "variant"
    case .substitute: "substitute"
    case .none: "none"
    }
}
