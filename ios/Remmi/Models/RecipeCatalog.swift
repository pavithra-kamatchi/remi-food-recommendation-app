import Foundation

/// Loads the bundled recipe catalog (`recipe-catalog.json`, built from TheMealDB by
/// `tools/build_mealdb_catalog.py`) without a network request. The backend seeds the same file, so a
/// recipe's `key` (`mealdb:<id>`) names the same recipe on both sides.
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

    /// TheMealDB serves smaller copies of each photo at `<url>/small` (200 px) and `/medium` (350 px).
    enum PhotoSize: String {
        case small, medium, large
    }

    static func photoURL(_ url: URL, size: PhotoSize) -> URL {
        url.host?.hasSuffix("themealdb.com") == true ? url.appendingPathComponent(size.rawValue) : url
    }

    /// "40 min", "1 h 30 min", "12 h".
    static func duration(_ minutes: Int) -> String {
        guard minutes >= 60 else { return "\(minutes) min" }
        let hours = minutes / 60, rest = minutes % 60
        return rest == 0 ? "\(hours) h" : "\(hours) h \(rest) min"
    }
}

private struct CatalogRecipe: Decodable {
    struct Line: Decodable {
        let line: String
        let measure: String
        let name: String
    }

    let key: String
    let name: String
    let category: String
    let cuisine: String
    let minutes: Int?
    let ability: String?
    let budget: String?
    /// Which of minutes, ability and budget `tools/recipe_estimates.py` worked out (TheMealDB gives none).
    let estimated: [String]?
    let dietary: [String]
    let ingredients: [Line]
    let instructions: [String]
    let imageURL: String?
    let attribution: RecipeAttribution

    var recipe: Recipe {
        let tones: [RecipeTone] = [.sage, .oat, .clay]
        let number = Int(key.split(separator: ":").last ?? "") ?? 0
        let isEstimated = !(estimated ?? []).isEmpty
        var meta = "\(category) \u{00B7} \(ingredients.count) ingredients"
        if let minutes, let ability {
            let time = (isEstimated ? "~" : "") + RecipeCatalog.duration(minutes)
            meta = "\(category) \u{00B7} \(time) \u{00B7} \(ability)\(isEstimated ? " (est.)" : "")"
        }
        return Recipe(
            name: name,
            meta: meta,
            cuisine: cuisine,
            minutes: minutes,
            ability: ability,
            budget: budget,
            dietary: dietary,
            tone: tones[number % tones.count],
            ingredients: ingredients.map { Ingredient(name: $0.line) },
            sharedBy: attribution.provider,
            quote: "",
            cooked: 0,
            instructions: instructions,
            key: key,
            attribution: attribution,
            imageURL: imageURL.flatMap(URL.init(string:)),
            isEstimated: isEstimated
        )
    }
}
