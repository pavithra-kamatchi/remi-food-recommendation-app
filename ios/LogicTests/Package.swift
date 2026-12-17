// swift-tools-version:5.9
// Logic tests for the Remmi app: ingredient matching, recipe availability, cooking deductions and ranking.
// Sources/RemmiLogic holds symlinks to the app's own files, so these tests run the exact code the app ships.
// Run from this folder with: swift test
import PackageDescription

let package = Package(
    name: "RemmiLogicTests",
    platforms: [.macOS(.v14)],
    targets: [
        // ingredient-rules.json links to the app's bundled copy of data/ingredient-rules/ingredient-rules.json.
        .target(name: "RemmiLogic", path: "Sources/RemmiLogic", resources: [.copy("ingredient-rules.json")]),
        .testTarget(name: "RemmiLogicTests", dependencies: ["RemmiLogic"], path: "Tests/RemmiLogicTests"),
    ]
)
