import Foundation

/// Loads the bundled, filtered open recipe catalog without a network request.
enum RecipeCatalog {
    static let recipes: [Recipe] = {
        guard
            let url = Bundle.main.url(forResource: "recipe-catalog", withExtension: "json"),
            let data = try? Data(contentsOf: url)
        else {
            return []
        }
        return decode(data)
    }()

    /// The catalog file's recipes (empty if it cannot be read).
    static func decode(_ data: Data) -> [Recipe] {
        guard let records = try? JSONDecoder().decode([CatalogRecipe].self, from: data) else { return [] }
        return records.map(\.recipe)
    }
}

private struct CatalogRecipe: Decodable {
    let key: String
    let name: String
    let meta: String
    let cuisine: String
    let minutes: Int
    let ability: String
    let budget: String
    let dietary: [String]
    let tone: String
    let ingredients: [String]
    let sharedBy: String
    let quote: String
    let cooked: Int
    let instructions: [String]
    let attribution: RecipeAttribution

    var recipe: Recipe {
        Recipe(
            name: name,
            meta: meta,
            cuisine: cuisine,
            minutes: minutes,
            ability: ability,
            budget: budget,
            dietary: dietary,
            tone: RecipeTone(rawValue: tone) ?? .sage,
            ingredients: ingredients.map { Ingredient(name: $0) },
            sharedBy: sharedBy,
            quote: quote,
            cooked: cooked,
            instructions: instructions,
            key: key,
            attribution: attribution
        )
    }
}
