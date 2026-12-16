import Foundation

/// Decides whether a kitchen item can be used for a recipe ingredient, and reads the amounts on both.
///
/// Two separate questions:
/// - **Identity**: are two texts the same ingredient? ("2 chicken breasts" and "Chicken breast": yes.)
/// - **Compatibility**: can what the kitchen holds stand in for what the recipe asks for? A specific variant
///   satisfies its generic family ("basmati rice" for "rice"), and a few ingredients are made from another
///   ("lemon" for "lemon juice"). Compatibility never goes the other way: "rice" does not satisfy
///   "basmati rice", and "milk" is never "coconut milk".
///
/// Matching is by whole names only, never by substring ("salt" is not inside "unsalted butter", and "onion"
/// is not "green onion"). Every result depends only on the input text: the tables are looked up by key and
/// never iterated, so results are identical across processes and app launches.
///
/// This is deliberately separate from `IngredientNormalizer`, which another workstream owns.
enum IngredientMatcher {

    // MARK: - Compatibility

    enum Compatibility: Equatable {
        /// The same ingredient.
        case exact
        /// The kitchen holds a specific variant of the generic ingredient the recipe asks for.
        case variant
        /// The recipe ingredient can be made from the kitchen item ("lemon" for "lemon juice").
        case substitute
        case none

        var isUsable: Bool { self != .none }
    }

    /// Whether the kitchen item `have` can be used where a recipe asks for `need`.
    static func compatibility(have: String, need: String) -> Compatibility {
        compatibility(haveIdentity: identity(of: have), needIdentity: identity(of: need))
    }

    static func compatibility(haveIdentity have: String, needIdentity need: String) -> Compatibility {
        guard !have.isEmpty, !need.isEmpty else { return .none }
        if have == need { return .exact }
        if family(of: have) == need { return .variant }
        if let sources = madeFrom[need], sources.contains(have) || sources.contains(family(of: have)) {
            return .substitute
        }
        return .none
    }

    /// Ingredients that never need to be in the kitchen.
    static func isImplicit(_ identity: String) -> Bool { identity == "water" }

    // MARK: - Identity

    /// The canonical name of an ingredient: amount, unit and preparation words removed, last word made
    /// singular, then whole-name aliases applied ("sourdough" → "sourdough bread", "scallions" → "scallion").
    static func identity(of text: String) -> String {
        identityCache.value(for: text) { canonicalName(parse(text).nameWords) }
    }

    /// The generic ingredient a specific variant belongs to ("basmati rice" → "rice"), or the identity
    /// itself when it has none. Only listed variants have a family: "peanut butter" is not "butter".
    static func family(of identity: String) -> String {
        families[identity] ?? identity
    }

    private static func canonicalName(_ words: [String]) -> String {
        guard !words.isEmpty else { return "" }
        var words = words
        words[words.count - 1] = singular(words[words.count - 1])
        let name = words.joined(separator: " ")
        return aliases[name] ?? name
    }

    // MARK: - Amounts

    enum Dimension: Hashable {
        case count
        case mass    // grams
        case volume  // millilitres
        /// A package or portion that only compares with itself ("can", "bag", "slice").
        case container(String)
        /// "handful", "pinch": never compared.
        case vague
    }

    struct Unit: Equatable {
        let singular: String
        let plural: String
        let dimension: Dimension
        /// Size of one unit in the dimension's base (grams, millilitres, or one item).
        let factor: Double

        func label(for value: Double) -> String { abs(value - 1) < 0.0001 ? singular : plural }
    }

    struct Amount: Equatable {
        let value: Double
        let unit: Unit
        /// For a bare count, the word that followed the number ("eggs" in "6 eggs"), kept for display.
        let countNoun: String?

        var base: Double { value * unit.factor }

        func isComparable(with other: Amount) -> Bool {
            unit.dimension == other.unit.dimension && unit.dimension != .vague
        }
    }

    struct Parsed: Equatable {
        let original: String
        let amount: Amount?
        let nameWords: [String]
    }

    /// Reads "2 cups cooked basmati rice", "½ onion", "200g spaghetti", "Handful baby spinach",
    /// "6 eggs" or "0.778 kg" into an amount and the ingredient's name words.
    ///
    /// Results are remembered per text: every kitchen change re-ranks thousands of recipes, whose ingredient
    /// lines never change. The result depends only on the text, so remembering it changes nothing else.
    static func parse(_ text: String) -> Parsed {
        parseCache.value(for: text) { parseUncached(text) }
    }

    private static let parseCache = MemoCache<Parsed>()
    private static let identityCache = MemoCache<String>()

    private static func parseUncached(_ text: String) -> Parsed {
        var working = text.lowercased()
        for (glyph, value) in unicodeFractions {
            working = working.replacingOccurrences(of: glyph, with: " \(value) ")
        }
        // "chicken breast, diced" or "rice (cooked)": the name ends at a comma or bracket.
        if let cut = working.firstIndex(where: { $0 == "," || $0 == "(" }) {
            working = String(working[..<cut])
        }
        var tokens = working
            .replacingOccurrences(of: "\u{2013}", with: "-")
            .split(whereSeparator: { $0 == " " || $0 == "\t" || $0 == "\n" })
            .map { $0.trimmingCharacters(in: CharacterSet(charactersIn: ".;:!?\"'")) }
            .filter { !$0.isEmpty }

        // Leading number(s): "2", "1.5", "1/2", "1 1/2", "1-2" (the first), "200g" (number and unit).
        var value: Double?
        var attachedUnit: String?
        while let first = tokens.first {
            if let number = number(from: first) {
                value = (value ?? 0) + number
                tokens.removeFirst()
            } else if value == nil, let (number, unit) = numberWithUnit(first) {
                value = number
                attachedUnit = unit
                tokens.removeFirst()
                break
            } else {
                break
            }
        }

        var unit: Unit?
        if let attachedUnit { unit = unitsByName[attachedUnit] }
        // A unit word counts as a unit only after a number ("2 whole"), or when it is vague ("handful
        // spinach"): "Whole milk" and "Head lettuce" are names.
        if unit == nil, let first = tokens.first, let found = unitsByName[first],
           value != nil || found.dimension == .vague {
            unit = found
            tokens.removeFirst()
            if tokens.first == "of" { tokens.removeFirst() }
        }

        var nameWords = tokens.filter { !preparationWords.contains($0) }
        if nameWords.isEmpty { nameWords = tokens }

        var countNoun: String?
        if unit == nil, value != nil {
            unit = countUnit
            countNoun = nameWords.isEmpty ? nil : nameWords.joined(separator: " ")
        }
        if value == nil, let found = unit, found.dimension == .vague { value = 1 }

        let amount: Amount? = if let value, let unit, value > 0 {
            Amount(value: value, unit: unit, countNoun: countNoun)
        } else {
            nil
        }
        return Parsed(original: text, amount: amount, nameWords: nameWords)
    }

    /// The amount in a kitchen quantity text such as "1 bag", "6 eggs", "0.778 kg" or "3 whole".
    static func amount(ofQuantity text: String) -> Amount? {
        parse(text).amount
    }

    /// Writes an amount back as kitchen quantity text ("4 eggs", "1.5 cups", "0.578 kg").
    static func quantityText(_ value: Double, like amount: Amount) -> String {
        let number = formatted(value)
        if let noun = amount.countNoun {
            var words = noun.split(separator: " ").map(String.init)
            if abs(value - 1) < 0.0001, let last = words.popLast() {
                words.append(singular(last))
            }
            return "\(number) \(words.joined(separator: " "))"
        }
        return "\(number) \(amount.unit.label(for: value))"
    }

    static func formatted(_ value: Double) -> String {
        let rounded = (value * 1000).rounded() / 1000
        if rounded == rounded.rounded() { return String(Int(rounded)) }
        var text = String(format: "%.3f", rounded)
        while text.hasSuffix("0") { text.removeLast() }
        return text
    }

    // MARK: - Words

    private static func number(from token: String) -> Double? {
        if let value = Double(token) { return value }
        let parts = token.split(separator: "/")
        if parts.count == 2, let top = Double(parts[0]), let bottom = Double(parts[1]), bottom > 0 {
            return top / bottom
        }
        let range = token.split(separator: "-")
        if range.count == 2, let low = Double(range[0]), Double(range[1]) != nil { return low }
        return nil
    }

    private static func numberWithUnit(_ token: String) -> (Double, String)? {
        guard let split = token.firstIndex(where: { $0.isLetter }), split != token.startIndex else { return nil }
        guard let value = Double(token[..<split]) else { return nil }
        let unit = String(token[split...])
        return unitsByName[unit] == nil ? nil : (value, unit)
    }

    /// Makes the last word of a name singular. The same rule is applied to both sides of every comparison.
    static func singular(_ word: String) -> String {
        if word.count <= 3 || keepAsIs.contains(word) { return word }
        if word.hasSuffix("ies") { return String(word.dropLast(3)) + "y" }
        if word.hasSuffix("oes") { return String(word.dropLast(2)) }
        for ending in ["ches", "shes", "sses", "xes", "zes"] where word.hasSuffix(ending) {
            return String(word.dropLast(2))
        }
        if word.hasSuffix("s"), !word.hasSuffix("ss"), !word.hasSuffix("us"), !word.hasSuffix("is") {
            return String(word.dropLast())
        }
        return word
    }

    private static let keepAsIs: Set<String> = [
        "hummus", "couscous", "asparagus", "molasses", "swiss", "grits", "series", "species", "chips",
    ]

    /// Words that describe preparation or state, not which ingredient it is. "Hot", "whole", "baby" and
    /// "sweet" are not here on purpose: "hot sauce", "whole milk", "baby spinach", "sweet potato".
    private static let preparationWords: Set<String> = [
        "fresh", "ripe", "chopped", "diced", "minced", "sliced", "grated", "shredded", "cooked", "uncooked",
        "raw", "organic", "free-range", "boneless", "skinless", "large", "small", "medium", "frozen",
        "peeled", "halved", "finely", "roughly", "thinly", "softened", "melted", "beaten", "rinsed", "drained",
    ]

    private static let unicodeFractions: [(String, String)] = [
        ("\u{00BD}", "0.5"), ("\u{2153}", "0.333"), ("\u{2154}", "0.667"), ("\u{00BC}", "0.25"), ("\u{00BE}", "0.75"),
    ]

    private static let countUnit = Unit(singular: "item", plural: "items", dimension: .count, factor: 1)

    private static let unitList: [(names: [String], unit: Unit)] = {
        func unit(_ singular: String, _ plural: String, _ dimension: Dimension, _ factor: Double) -> Unit {
            Unit(singular: singular, plural: plural, dimension: dimension, factor: factor)
        }
        func container(_ singular: String, _ plural: String) -> Unit {
            unit(singular, plural, .container(singular), 1)
        }
        return [
            (["whole"], unit("whole", "whole", .count, 1)),
            (["item", "items"], unit("item", "items", .count, 1)),
            (["piece", "pieces", "pc", "pcs"], unit("piece", "pieces", .count, 1)),
            (["dozen"], unit("dozen", "dozen", .count, 12)),
            (["g", "gram", "grams"], unit("g", "g", .mass, 1)),
            (["kg", "kilogram", "kilograms"], unit("kg", "kg", .mass, 1000)),
            (["oz", "ounce", "ounces"], unit("oz", "oz", .mass, 28.3495)),
            (["lb", "lbs", "pound", "pounds"], unit("lb", "lb", .mass, 453.592)),
            (["ml", "millilitre", "milliliter", "millilitres", "milliliters"], unit("ml", "ml", .volume, 1)),
            (["l", "litre", "liter", "litres", "liters"], unit("l", "l", .volume, 1000)),
            (["tsp", "teaspoon", "teaspoons"], unit("tsp", "tsp", .volume, 4.92892)),
            (["tbsp", "tablespoon", "tablespoons"], unit("tbsp", "tbsp", .volume, 14.7868)),
            (["cup", "cups"], unit("cup", "cups", .volume, 236.588)),
            (["pint", "pints"], unit("pint", "pints", .volume, 473.176)),
            (["quart", "quarts"], unit("quart", "quarts", .volume, 946.353)),
            (["gallon", "gallons", "gal"], unit("gallon", "gallons", .volume, 3785.41)),
            (["bag", "bags"], container("bag", "bags")),
            (["can", "cans", "tin", "tins"], container("can", "cans")),
            (["carton", "cartons"], container("carton", "cartons")),
            (["bottle", "bottles"], container("bottle", "bottles")),
            (["jar", "jars"], container("jar", "jars")),
            (["box", "boxes"], container("box", "boxes")),
            (["pack", "packs", "packet", "packets", "package", "packages"], container("pack", "packs")),
            (["punnet", "punnets"], container("punnet", "punnets")),
            (["loaf", "loaves"], container("loaf", "loaves")),
            (["head", "heads"], container("head", "heads")),
            (["bunch", "bunches"], container("bunch", "bunches")),
            (["block", "blocks"], container("block", "blocks")),
            (["tub", "tubs"], container("tub", "tubs")),
            (["clove", "cloves"], container("clove", "cloves")),
            (["slice", "slices"], container("slice", "slices")),
            (["stick", "sticks"], container("stick", "sticks")),
            (["handful", "handfuls"], unit("handful", "handfuls", .vague, 1)),
            (["pinch", "pinches"], unit("pinch", "pinches", .vague, 1)),
            (["dash", "dashes"], unit("dash", "dashes", .vague, 1)),
            (["splash", "splashes"], unit("splash", "splashes", .vague, 1)),
        ]
    }()

    private static let unitsByName: [String: Unit] = {
        var table: [String: Unit] = [:]
        for entry in unitList {
            for name in entry.names where table[name] == nil { table[name] = entry.unit }
        }
        return table
    }()

    // MARK: - Ingredient tables

    /// Whole-name aliases to one identity. Keys are written as `canonicalName` produces them before the
    /// lookup (lowercase, preparation words removed, last word singular).
    private static let aliases: [String: String] = [
        "egg": "egg",
        "sourdough": "sourdough bread",
        "green onion": "scallion", "spring onion": "scallion", "scallion": "scallion",
        "garlic clove": "garlic",
        "chilli flake": "chili flakes", "chili flake": "chili flakes", "red pepper flake": "chili flakes",
        "chilli": "chili", "chile": "chili",
        "pepper": "black pepper", "ground black pepper": "black pepper", "ground pepper": "black pepper",
        "sea salt": "salt", "kosher salt": "salt", "table salt": "salt", "fine salt": "salt",
        "unsalted butter": "butter", "salted butter": "butter",
        "jalape\u{00F1}o": "jalapeno",
        "coriander leaf": "cilantro", "fresh coriander": "cilantro",
        "garbanzo bean": "chickpea",
        "greek yoghurt": "greek yogurt", "yoghurt": "yogurt", "natural yoghurt": "natural yogurt",
        "extra virgin olive oil": "olive oil", "cooking oil": "oil",
        "cheddar cheese": "cheddar", "parmesan cheese": "parmesan", "mozzarella cheese": "mozzarella",
        "feta cheese": "feta",
        "soya sauce": "soy sauce",
        "cold water": "water", "warm water": "water", "hot water": "water", "boiling water": "water",
        "tap water": "water",
        "dairy milk": "milk", "cow milk": "milk",
        "plain flour": "flour", "all-purpose flour": "flour",
    ]

    /// Specific variants and the generic ingredient they satisfy. Anything not listed has no family.
    private static let families: [String: String] = [
        // Rice
        "basmati rice": "rice", "jasmine rice": "rice", "brown rice": "rice", "white rice": "rice",
        "wild rice": "rice", "arborio rice": "rice", "sushi rice": "rice", "long grain rice": "rice",
        // Fresh tomatoes (not paste, sauce or canned)
        "cherry tomato": "tomato", "grape tomato": "tomato", "roma tomato": "tomato", "plum tomato": "tomato",
        "heirloom tomato": "tomato", "vine tomato": "tomato", "beefsteak tomato": "tomato",
        // Leaves and onions
        "baby spinach": "spinach",
        "red onion": "onion", "white onion": "onion", "yellow onion": "onion", "sweet onion": "onion",
        // Dairy milk only; plant milks are their own family, and coconut milk has none.
        "whole milk": "milk", "skim milk": "milk", "semi-skimmed milk": "milk", "2% milk": "milk",
        "oat milk": "plant milk", "almond milk": "plant milk", "soy milk": "plant milk", "rice milk": "plant milk",
        "greek yogurt": "yogurt", "plain yogurt": "yogurt", "natural yogurt": "yogurt",
        "cheddar": "cheese", "mozzarella": "cheese", "parmesan": "cheese", "feta": "cheese", "gouda": "cheese",
        "swiss cheese": "cheese", "monterey jack": "cheese",
        // Meat
        "chicken breast": "chicken", "chicken thigh": "chicken", "chicken drumstick": "chicken",
        "chicken wing": "chicken", "ground chicken": "chicken",
        "ground beef": "beef", "beef steak": "beef", "sirloin": "beef", "ribeye": "beef",
        // Pantry
        "spaghetti": "pasta", "penne": "pasta", "fusilli": "pasta", "linguine": "pasta", "fettuccine": "pasta",
        "macaroni": "pasta", "rigatoni": "pasta",
        "sourdough bread": "bread", "white bread": "bread", "whole wheat bread": "bread", "rye bread": "bread",
        "olive oil": "oil", "vegetable oil": "oil", "canola oil": "oil", "sunflower oil": "oil",
        "avocado oil": "oil", "sesame oil": "oil", "coconut oil": "oil",
        "black bean": "bean", "kidney bean": "bean", "pinto bean": "bean", "cannellini bean": "bean",
        "red lentil": "lentil", "green lentil": "lentil", "brown lentil": "lentil",
        "red bell pepper": "bell pepper", "green bell pepper": "bell pepper", "yellow bell pepper": "bell pepper",
        "russet potato": "potato", "yukon gold potato": "potato", "red potato": "potato",
        "corn tortilla": "tortilla", "flour tortilla": "tortilla",
    ]

    /// Ingredients a recipe can get from a different kitchen item.
    private static let madeFrom: [String: Set<String>] = [
        "lemon juice": ["lemon"],
        "lime juice": ["lime"],
        "lemon zest": ["lemon"],
        "lime zest": ["lime"],
    ]
}

/// A thread-safe memo of results by input text, for pure functions of that text.
final class MemoCache<Value>: @unchecked Sendable {
    private var values: [String: Value] = [:]
    private let lock = NSLock()

    func value(for key: String, compute: () -> Value) -> Value {
        lock.lock()
        if let cached = values[key] {
            lock.unlock()
            return cached
        }
        lock.unlock()
        let computed = compute()
        lock.lock()
        values[key] = computed
        lock.unlock()
        return computed
    }
}
