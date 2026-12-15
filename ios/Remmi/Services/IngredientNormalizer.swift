import Foundation

/// Normalizes ingredient names using synonym mapping and string matching.
/// Maps variant names (e.g., "roma tomatoes") to canonical forms ("tomatoes").
/// Also separates quantities/units from ingredient names for matching.
enum IngredientNormalizer {

    // MARK: - Synonym Map

    /// Maps common variant names to a canonical ingredient name.
    private static let synonyms: [String: String] = [
        // Tomatoes
        "roma tomatoes": "tomatoes",
        "roma tomato": "tomatoes",
        "cherry tomatoes": "tomatoes",
        "grape tomatoes": "tomatoes",
        "plum tomatoes": "tomatoes",
        "heirloom tomatoes": "tomatoes",
        "beefsteak tomatoes": "tomatoes",
        "vine tomatoes": "tomatoes",
        "diced tomatoes": "tomatoes",
        "crushed tomatoes": "tomatoes",
        "canned tomatoes": "tomatoes",
        "tomato paste": "tomatoes",
        "sun-dried tomatoes": "tomatoes",

        // Eggs
        "free-range eggs": "eggs",
        "large eggs": "eggs",
        "medium eggs": "eggs",
        "egg": "eggs",
        "organic eggs": "eggs",

        // Spinach
        "baby spinach": "spinach",
        "fresh spinach": "spinach",
        "frozen spinach": "spinach",

        // Yogurt
        "greek yogurt": "yogurt",
        "plain yogurt": "yogurt",
        "natural yogurt": "yogurt",
        "low-fat yogurt": "yogurt",
        "full-fat yogurt": "yogurt",

        // Rice
        "basmati rice": "rice",
        "brown rice": "rice",
        "jasmine rice": "rice",
        "white rice": "rice",
        "long grain rice": "rice",
        "short grain rice": "rice",
        "sushi rice": "rice",
        "wild rice": "rice",
        "arborio rice": "rice",

        // Bread
        "sourdough bread": "bread",
        "sourdough": "bread",
        "whole wheat bread": "bread",
        "white bread": "bread",
        "rye bread": "bread",
        "pita bread": "bread",
        "naan bread": "bread",
        "naan": "bread",
        "tortillas": "flatbread",
        "flour tortillas": "flatbread",
        "corn tortillas": "flatbread",
        "wraps": "flatbread",

        // Milk
        "oat milk": "milk",
        "whole milk": "milk",
        "skim milk": "milk",
        "almond milk": "milk",
        "soy milk": "milk",
        "coconut milk": "milk",
        "2% milk": "milk",

        // Cheese
        "cheddar cheese": "cheese",
        "cheddar": "cheese",
        "mozzarella": "cheese",
        "parmesan": "cheese",
        "feta": "cheese",
        "cream cheese": "cheese",
        "gouda": "cheese",
        "swiss cheese": "cheese",
        "monterey jack": "cheese",

        // Chicken
        "chicken breast": "chicken",
        "chicken thighs": "chicken",
        "chicken thigh": "chicken",
        "chicken drumsticks": "chicken",
        "boneless chicken": "chicken",
        "ground chicken": "chicken",
        "rotisserie chicken": "chicken",

        // Beef
        "ground beef": "beef",
        "beef steak": "beef",
        "steak": "beef",
        "sirloin": "beef",
        "ribeye": "beef",
        "chuck roast": "beef",

        // Pasta
        "spaghetti": "pasta",
        "penne": "pasta",
        "fusilli": "pasta",
        "linguine": "pasta",
        "fettuccine": "pasta",
        "macaroni": "pasta",
        "rigatoni": "pasta",
        "angel hair": "pasta",
        "elbow pasta": "pasta",

        // Onion
        "red onion": "onion",
        "white onion": "onion",
        "yellow onion": "onion",
        "sweet onion": "onion",
        "green onion": "scallions",
        "spring onion": "scallions",
        "shallot": "onion",
        "shallots": "onion",

        // Garlic
        "garlic cloves": "garlic",
        "garlic clove": "garlic",
        "minced garlic": "garlic",
        "fresh garlic": "garlic",

        // Pepper
        "bell pepper": "pepper",
        "red bell pepper": "pepper",
        "green bell pepper": "pepper",
        "yellow bell pepper": "pepper",
        "sweet pepper": "pepper",
        "jalape\u{00F1}o": "hot pepper",
        "serrano pepper": "hot pepper",

        // Potato
        "sweet potato": "sweet potato",
        "russet potato": "potato",
        "yukon gold potato": "potato",
        "red potato": "potato",
        "potatoes": "potato",

        // Oil
        "olive oil": "oil",
        "vegetable oil": "oil",
        "canola oil": "oil",
        "coconut oil": "oil",
        "sesame oil": "oil",
        "avocado oil": "oil",

        // Butter
        "unsalted butter": "butter",
        "salted butter": "butter",

        // Avocado
        "ripe avocado": "avocado",
        "avocados": "avocado",

        // Lemon/Lime
        "fresh lemon": "lemon",
        "lemons": "lemon",
        "lemon juice": "lemon",
        "fresh lime": "lime",
        "limes": "lime",
        "lime juice": "lime",

        // Herbs
        "fresh basil": "basil",
        "fresh cilantro": "cilantro",
        "fresh parsley": "parsley",
        "fresh mint": "mint",
        "fresh rosemary": "rosemary",
        "fresh thyme": "thyme",
        "dried oregano": "oregano",
        "dried basil": "basil",
        "dried thyme": "thyme",

        // Legumes
        "black beans": "beans",
        "kidney beans": "beans",
        "pinto beans": "beans",
        "cannellini beans": "beans",
        "chickpeas": "chickpeas",
        "garbanzo beans": "chickpeas",
        "lentils": "lentils",
        "red lentils": "lentils",
        "green lentils": "lentils",

        // Sauces
        "soy sauce": "soy sauce",
        "teriyaki sauce": "soy sauce",
        "sriracha": "hot sauce",
        "hot sauce": "hot sauce",
        "tomato sauce": "tomato sauce",
        "marinara sauce": "tomato sauce",
    ]

    // MARK: - Quantity/Unit Parsing

    /// Common units that appear before or after ingredient names.
    private static let units: Set<String> = [
        "cup", "cups", "tbsp", "tsp", "tablespoon", "tablespoons",
        "teaspoon", "teaspoons", "oz", "ounce", "ounces", "lb", "lbs",
        "pound", "pounds", "g", "gram", "grams", "kg", "ml", "liter",
        "liters", "can", "cans", "bag", "bags", "bunch", "bunches",
        "head", "heads", "clove", "cloves", "slice", "slices",
        "piece", "pieces", "whole", "pinch", "dash", "handful",
        "punnet", "carton", "block", "loaf", "item", "items",
        "small", "medium", "large", "ripe", "fresh", "frozen",
        "chopped", "diced", "minced", "sliced", "grated", "shredded",
    ]

    /// Fraction characters and their numeric values.
    private static let fractions: [String: String] = [
        "\u{00BD}": "0.5", "\u{2153}": "0.33", "\u{2154}": "0.67",
        "\u{00BC}": "0.25", "\u{00BE}": "0.75",
    ]

    struct ParsedIngredient {
        let name: String
        let quantity: Double?
        let unit: String?
        let originalText: String
    }

    /// Parses a recipe ingredient string like "2 cups chopped tomatoes" into
    /// its component parts.
    static func parse(_ text: String) -> ParsedIngredient {
        var working = text.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()

        // Replace unicode fractions
        for (frac, num) in fractions {
            working = working.replacingOccurrences(of: frac, with: num)
        }

        // Replace "½" style fractions written as digit+slash+digit
        let fractionPattern = try? NSRegularExpression(pattern: #"(\d+)/(\d+)"#)
        if let match = fractionPattern?.firstMatch(in: working, range: NSRange(working.startIndex..., in: working)),
           let numRange = Range(match.range(at: 1), in: working),
           let denRange = Range(match.range(at: 2), in: working),
           let num = Double(working[numRange]),
           let den = Double(working[denRange]), den > 0 {
            let replacement = String(format: "%.2f", num / den)
            working = fractionPattern!.stringByReplacingMatches(
                in: working, range: NSRange(working.startIndex..., in: working),
                withTemplate: replacement
            )
        }

        let words = working.split(separator: " ").map(String.init)
        var quantity: Double?
        var unit: String?
        var nameWords: [String] = []
        var pastQuantity = false

        for word in words {
            if !pastQuantity, let num = Double(word) {
                quantity = (quantity ?? 0) + num
            } else if !pastQuantity, quantity != nil, units.contains(word) {
                unit = word
                pastQuantity = true
            } else if quantity == nil, units.contains(word) {
                // Leading descriptor like "handful"
                unit = word
                pastQuantity = true
            } else {
                pastQuantity = true
                if !units.contains(word) || nameWords.isEmpty {
                    nameWords.append(word)
                }
            }
        }

        let name = nameWords.joined(separator: " ")
        return ParsedIngredient(name: name, quantity: quantity, unit: unit, originalText: text)
    }

    // MARK: - Normalization

    /// Returns the canonical name for an ingredient string.
    static func normalize(_ ingredient: String) -> String {
        let parsed = parse(ingredient)
        let lowered = parsed.name.lowercased()

        // Direct synonym match
        if let canonical = synonyms[lowered] {
            return canonical
        }

        // Try matching by removing trailing 's' (simple pluralization)
        let singular = lowered.hasSuffix("s") ? String(lowered.dropLast()) : lowered
        if let canonical = synonyms[singular] {
            return canonical
        }

        // Try partial match: check if any synonym key is contained in the ingredient
        for (variant, canonical) in synonyms {
            if lowered.contains(variant) || variant.contains(lowered) {
                return canonical
            }
        }

        return lowered
    }

    /// Returns a similarity score (0–1) between two ingredient names after normalization.
    static func similarity(_ a: String, _ b: String) -> Double {
        let normA = normalize(a)
        let normB = normalize(b)

        if normA == normB { return 1.0 }

        // Check if one contains the other
        if normA.contains(normB) || normB.contains(normA) {
            return 0.8
        }

        // Jaccard similarity on character bigrams
        let bigramsA = Set(bigrams(normA))
        let bigramsB = Set(bigrams(normB))
        guard !bigramsA.isEmpty || !bigramsB.isEmpty else { return 0 }
        let intersection = bigramsA.intersection(bigramsB).count
        let union = bigramsA.union(bigramsB).count
        return Double(intersection) / Double(union)
    }

    private static func bigrams(_ s: String) -> [String] {
        let chars = Array(s)
        guard chars.count >= 2 else { return [s] }
        return (0..<chars.count - 1).map { String(chars[$0...$0 + 1]) }
    }

    /// Checks if a kitchen item matches a recipe ingredient requirement.
    /// Returns true if the normalized names match.
    static func matches(kitchenItem: String, recipeIngredient: String) -> Bool {
        similarity(kitchenItem, recipeIngredient) >= 0.8
    }
}
