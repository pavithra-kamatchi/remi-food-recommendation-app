import Foundation

/// Decides whether a kitchen item can be used for a recipe ingredient, and reads the amounts on both.
///
/// Two separate questions:
/// - **Identity** (parsing): are two texts the same ingredient? ("2 chicken breasts" and "Chicken breast":
///   yes.) Amount, unit and preparation words are removed; "juice of 1 lemon" is "lemon juice".
/// - **Compatibility** (matching): can what the kitchen holds stand in for what the recipe asks for? A
///   specific variant satisfies its generic family ("basmati rice" for "rice"), and a few ingredients are made
///   from another ("lemon" for "lemon juice", "egg" for "egg yolk"). Compatibility never goes the other way:
///   "rice" does not satisfy "basmati rice", and "milk" is never "coconut milk" or "almond milk".
///
/// Matching is by whole names only, never by substring ("salt" is not inside "unsalted butter", and "onion"
/// is not "green onion"). Every result depends only on the input text: the tables are looked up by key and
/// never iterated, so results are identical across processes and app launches.
///
/// The tables live in `ingredient-rules.json` (data/ingredient-rules/, bundled byte-identical in the app),
/// which the backend's `services/ingredient_matcher.py` reads too, and both test suites check the same
/// expected answers (data/ingredient-rules/test-cases.json). Keep the code here in step with that Python,
/// line for line, so the app and the server never read an ingredient differently.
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
    static func isImplicit(_ identity: String) -> Bool { implicitIngredients.contains(identity) }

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

    /// Reads "2 cups cooked basmati rice", "½ onion", "200g spaghetti", "Handful baby spinach", "6 eggs",
    /// "0.778 kg" or "Juice of 1 lemon" into an amount and the ingredient's name words.
    ///
    /// Results are remembered per text: every kitchen change re-ranks thousands of recipes, whose ingredient
    /// lines never change. The result depends only on the text, so remembering it changes nothing else.
    static func parse(_ text: String) -> Parsed {
        parseCache.value(for: text) { parseUncached(text) }
    }

    private static let parseCache = MemoCache<Parsed>()
    private static let identityCache = MemoCache<String>()

    private static func tokens(of text: String) -> [String] {
        var working = text.lowercased()
        for (glyph, value) in unicodeFractions {
            working = working.replacingOccurrences(of: glyph, with: " \(value) ")
        }
        // Notes in brackets are not part of the name: "rice (cooked)", "200g (soaked overnight) peas".
        working = working.replacingOccurrences(of: #"\([^()]*\)"#, with: " ", options: .regularExpression)
        // The name ends at a comma or an unclosed bracket: "chicken breast, diced".
        if let cut = working.firstIndex(where: { $0 == "," || $0 == "(" }) {
            working = String(working[..<cut])
        }
        return working
            .replacingOccurrences(of: "\u{2013}", with: "-")
            .split(whereSeparator: { $0 == " " || $0 == "\t" || $0 == "\n" })
            .map { $0.trimmingCharacters(in: CharacterSet(charactersIn: ".;:!?\"'")) }
            .filter { !$0.isEmpty }
    }

    private static func parseUncached(_ text: String) -> Parsed {
        var tokens = tokens(of: text)

        // Leading number(s): "2", "1.5", "1/2", "1 1/2", "1-2" (the first), "1 and 1/8", "200g" (number and
        // unit), "2 x 400g" (800 g), "half".
        var value: Double?
        var attachedUnit: String?
        if let first = tokens.first, let word = rules.leadingNumberWords[first], tokens.count > 1 {
            value = word  // "half garlic"
            tokens.removeFirst()
        }
        while let first = tokens.first {
            if let number = number(from: first) {
                value = (value ?? 0) + number
                tokens.removeFirst()
                continue
            }
            if value != nil, first == "and", tokens.count > 1, number(from: tokens[1]) != nil {
                tokens.removeFirst()  // "1 and 1/8 cup"
                continue
            }
            if let times = value, first == "x", tokens.count > 1, let (each, unit) = numberWithUnit(tokens[1]) {
                value = times * each  // "2 x 400g": 800 g
                attachedUnit = unit
                tokens.removeFirst(2)
                break
            }
            if value == nil, let (number, unit) = numberWithUnit(first) {
                value = number
                attachedUnit = unit
                tokens.removeFirst()
            }
            break
        }

        // "Juice of 1 lemon" is lemon juice, "zest of 2 limes" lime zest; zest and juice together need the
        // whole fruit. The amount is the number of fruit.
        if attachedUnit == nil, let (parts, found) = partOf(tokens) {
            var rest = found
            if let first = rest.first, let count = number(from: first) ?? rules.partNumbers[first] {
                value = count
                rest.removeFirst()
            }
            var fruit = named(rest)
            if !fruit.isEmpty {
                fruit[fruit.count - 1] = singular(fruit[fruit.count - 1])
                let words = parts.count == 1 ? fruit + parts.sorted() : fruit
                let amount: Amount? = if let value, value > 0 {
                    Amount(value: value, unit: countUnit, countNoun: nil)
                } else {
                    nil
                }
                return Parsed(original: text, amount: amount, nameWords: words)
            }
        }

        var unit: Unit? = attachedUnit.flatMap { unitsByName[$0] }
        // A unit word counts as a unit only after a number ("2 whole"), or when it is vague or can only be a
        // unit ("handful spinach", "bunch spring onions"): "Whole milk" and "Head lettuce" are names. Size and
        // preparation words may come first: "small bunch mint", "large piece ginger".
        var unitWord: String?
        if unit == nil {
            let at = tokens.firstIndex(where: { !preparationWords.contains($0) }) ?? tokens.count
            if at < tokens.count, let found = unitsByName[tokens[at]],
               value != nil || found.dimension == .vague || unitsWithoutNumber.contains(tokens[at]) {
                unit = found
                unitWord = tokens.remove(at: at)
                if at < tokens.count, tokens[at] == "of" { tokens.remove(at: at) }
            }
        }
        // A package or piece after the amount describes it ("14 oz jar enchilada sauce", "3cm piece ginger"),
        // when a name follows it: in "1/2 tsp cloves" the word is the ingredient.
        if unit != nil, tokens.count > 1, unitsWithoutNumber.contains(tokens[0]) {
            tokens.removeFirst()
        }

        // "400g chopped tomatoes" is the canned product; "3 chopped tomatoes" is fresh tomatoes, chopped.
        var nameWords = (unit != nil || value == nil) && isWholeName(tokens) ? tokens : named(tokens)
        if nameWords.isEmpty, let word = unitWord, unitWordsThatNameIngredients.contains(word) {
            nameWords = [word]  // "3 cloves" (the spice): the word is the ingredient, not its unit
            unit = nil
        }

        var countNoun: String?
        if unit == nil, value != nil {
            unit = countUnit
            countNoun = nameWords.isEmpty ? nil : nameWords.joined(separator: " ")
        }
        if value == nil, let found = unit,
           found.dimension == .vague || unitWord.map({ unitsWithoutNumber.contains($0) }) == true {
            value = 1
        }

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

    private static func decimal(_ token: String) -> Double? {
        if token.hasSuffix("-"), token.count > 1, isDecimal(String(token.dropLast())) {
            return Double(token.dropLast())  // "1-" in "1-1/3 cups" (a mixed number)
        }
        return isDecimal(token) ? Double(token) : nil
    }

    /// Digits only, as in the backend: Double(_:) alone would also read "inf", "nan" and hexadecimal.
    private static func isDecimal(_ token: String) -> Bool {
        token.range(of: #"^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$"#,
                    options: .regularExpression) != nil
    }

    private static func number(from token: String) -> Double? {
        if let value = decimal(token) { return value }
        let parts = token.split(separator: "/").map(String.init)
        if parts.count == 2, let top = decimal(parts[0]), let bottom = decimal(parts[1]), bottom > 0 {
            return top / bottom
        }
        let range = token.split(separator: "-").map(String.init)
        if range.count == 2, let low = decimal(range[0]), decimal(range[1]) != nil { return low }
        return nil
    }

    /// "200g" → (200, "g"); "1-2tbsp" → (1, "tbsp"); "150g/6oz" (two measures) → (150, "g").
    private static func numberWithUnit(_ token: String) -> (Double, String)? {
        guard let split = token.firstIndex(where: { $0.isLetter }), split != token.startIndex else { return nil }
        let unit = String(token[split...])
        if let value = number(from: String(token[..<split])), unitsByName[unit] != nil { return (value, unit) }
        if token.contains("/"), let first = token.split(separator: "/").first {
            return numberWithUnit(String(first))
        }
        return nil
    }

    /// A product whose name starts with a preparation word ("chopped tomatoes": the canned product).
    private static func isWholeName(_ words: [String]) -> Bool {
        guard let last = words.last else { return false }
        return wholeNames.contains((words.dropLast() + [singular(last)]).joined(separator: " "))
    }

    /// The words that name the ingredient: preparation words go, and so does an "and" joining them
    /// ("peeled and sliced oregano").
    private static func named(_ words: [String]) -> [String] {
        let kept = words.indices.filter { index in
            let word = words[index]
            if preparationWords.contains(word) { return false }
            if word == "and", index > 0, index < words.count - 1,
               preparationWords.contains(words[index - 1]), preparationWords.contains(words[index + 1]) {
                return false
            }
            return true
        }.map { words[$0] }
        return kept.isEmpty ? words : kept
    }

    /// "juice of 1 lemon", "zest and juice of 1 lime", "juice/zest of one lemon": the parts named ("juice",
    /// "zest" or both) and the tokens after them (the fruit, possibly with its count first).
    private static func partOf(_ tokens: [String]) -> (parts: Set<String>, rest: [String])? {
        var parts = Set<String>()
        var index = 0
        while index < tokens.count {
            let token = tokens[index]
            if let named = rules.partWords[token] {
                parts.formUnion(named)
            } else if !(!parts.isEmpty && token == "and") {
                break
            }
            index += 1
        }
        guard !parts.isEmpty else { return nil }
        if index < tokens.count, tokens[index] == "of" { index += 1 }
        return (parts, Array(tokens[index...]))
    }

    /// Makes the last word of a name singular. The same rule is applied to both sides of every comparison.
    /// Lengths are counted in Unicode scalars, as the backend counts them.
    static func singular(_ word: String) -> String {
        if word.unicodeScalars.count <= 3 || keepAsIs.contains(word) { return word }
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

    private static let unicodeFractions: [(String, String)] = [
        ("\u{00BD}", "0.5"), ("\u{2153}", "0.333"), ("\u{2154}", "0.667"), ("\u{00BC}", "0.25"), ("\u{00BE}", "0.75"),
    ]

    private static let countUnit = Unit(singular: "item", plural: "items", dimension: .count, factor: 1)

    // MARK: - Rules (data/ingredient-rules/ingredient-rules.json, shared with the backend)

    /// The tables, read from the bundled `ingredient-rules.json`. The backend reads the same file, so the two
    /// sides cannot disagree about units, preparation words, aliases, variant families or made-from pairs.
    struct Rules: Decodable {
        struct UnitEntry: Decodable {
            let names: [String]
            let singular: String
            let plural: String
            let dimension: String
            let factor: Double?
        }

        let units: [UnitEntry]
        let unitsWithoutNumber: [String]
        let unitWordsThatNameIngredients: [String]
        let leadingNumberWords: [String: Double]
        let partWords: [String: [String]]
        let partNumbers: [String: Double]
        let preparationWords: [String]
        let wholeNames: [String]
        let keepAsIs: [String]
        let implicit: [String]
        let aliases: [String: String]
        let families: [String: String]
        let madeFrom: [String: [String]]
    }

    static let rules: Rules = {
        #if SWIFT_PACKAGE
        let bundle = Bundle.module
        #else
        let bundle = Bundle.main
        #endif
        guard let url = bundle.url(forResource: "ingredient-rules", withExtension: "json") else {
            fatalError("ingredient-rules.json is missing from the bundle")
        }
        do {
            return try JSONDecoder().decode(Rules.self, from: Data(contentsOf: url))
        } catch {
            fatalError("ingredient-rules.json does not decode: \(error)")
        }
    }()

    private static let unitsByName: [String: Unit] = {
        var table: [String: Unit] = [:]
        for entry in rules.units {
            let dimension: Dimension
            switch entry.dimension {
            case "count": dimension = .count
            case "mass": dimension = .mass
            case "volume": dimension = .volume
            case "vague": dimension = .vague
            default: dimension = .container(entry.singular)
            }
            let unit = Unit(singular: entry.singular, plural: entry.plural, dimension: dimension,
                            factor: entry.factor ?? 1)
            for name in entry.names where table[name] == nil { table[name] = unit }
        }
        return table
    }()

    private static let unitsWithoutNumber = Set(rules.unitsWithoutNumber)
    private static let unitWordsThatNameIngredients = Set(rules.unitWordsThatNameIngredients)
    private static let preparationWords = Set(rules.preparationWords)
    private static let wholeNames = Set(rules.wholeNames)
    private static let keepAsIs = Set(rules.keepAsIs)
    private static let implicitIngredients = Set(rules.implicit)
    private static let aliases = rules.aliases
    private static let families = rules.families
    private static let madeFrom: [String: Set<String>] = rules.madeFrom.mapValues { Set($0) }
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
