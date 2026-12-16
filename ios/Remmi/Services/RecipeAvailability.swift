import Foundation

/// What the current kitchen covers for one recipe. Computed from the inventory every time it changes,
/// never stored in the recipe.
struct RecipeMatch: Equatable {
    /// One kitchen item used for one recipe line.
    struct Use: Equatable {
        let itemID: Int
        let itemName: String
        /// How much of the item this line takes, in the item's base unit (grams, millilitres, items, or
        /// packages). Nil when it cannot be worked out, for example "2 tbsp" from "1 bottle".
        let consumed: Double?
        let compatibility: IngredientMatcher.Compatibility
    }

    enum Status: Equatable {
        /// Never needs to be in the kitchen (water).
        case implicit
        /// In the kitchen, in a known and sufficient amount.
        case have
        /// In the kitchen, but how much the recipe uses cannot be compared with what is there.
        case uncertain
        /// In the kitchen, but the known amount is too small (or already used by another line).
        case notEnough
        case missing
    }

    struct Line: Equatable, Identifiable {
        /// The line's position in the recipe.
        let id: Int
        let ingredient: Ingredient
        let identity: String
        let status: Status
        let uses: [Use]

        var isAvailable: Bool { status == .implicit || status == .have || status == .uncertain }
        var needsBuying: Bool { status == .notEnough || status == .missing }
        /// The kitchen item standing in when it is not the exact ingredient ("Basmati rice" for "rice").
        var substituteName: String? {
            guard let use = uses.first, use.compatibility != .exact else { return nil }
            return use.itemName
        }
    }

    let recipeID: String
    let lines: [Line]

    /// Lines the user can cook with now, water included: the "X" in "X of Y ingredients".
    var matchedCount: Int { lines.filter(\.isAvailable).count }
    var totalCount: Int { lines.count }
    /// Lines covered by something actually in the kitchen (water excluded).
    var kitchenMatchedCount: Int { lines.filter { $0.status == .have || $0.status == .uncertain }.count }
    var linesToBuy: [Line] { lines.filter(\.needsBuying) }
    var hasMissingIngredients: Bool { !linesToBuy.isEmpty }

    /// Kitchen items this recipe uses, each once, in recipe order.
    var usedItemIDs: [Int] {
        var seen = Set<Int>()
        return lines.flatMap(\.uses).map(\.itemID).filter { seen.insert($0).inserted }
    }
}

/// What cooking a recipe does to the kitchen.
struct CookingPlan: Equatable {
    struct Change: Equatable {
        let itemID: Int
        let itemName: String
        /// The quantity left, or nil when the item is used up.
        let newQuantity: String?
    }

    /// An item the recipe uses where the amount used cannot be worked out. The user decides.
    struct Unsure: Equatable {
        let itemID: Int
        let itemName: String
        let quantity: String
    }

    let recipeID: String
    let recipeName: String
    let changes: [Change]
    let unsure: [Unsure]
}

enum RecipeAvailability {

    /// A kitchen item with its identity and amount read once.
    private struct Entry {
        let item: KitchenItem
        let identity: String
        let amount: IngredientMatcher.Amount?
    }

    /// Matches every line of `recipe` against `inventory`.
    ///
    /// Each line takes kitchen amounts in order: the exact ingredient before a variant or substitute, then
    /// the item expiring soonest, then the lowest item id. An amount taken by one line is not available to
    /// a later line of the same recipe, so the same quantity is never counted twice.
    static func match(recipe: Recipe, inventory: [KitchenItem]) -> RecipeMatch {
        let kitchen = inventory.map {
            Entry(item: $0, identity: IngredientMatcher.identity(of: $0.name),
                  amount: IngredientMatcher.amount(ofQuantity: $0.quantity))
        }
        var remaining: [Int: Double] = [:]
        for entry in kitchen {
            if let amount = entry.amount { remaining[entry.item.id] = amount.base }
        }

        var lines: [RecipeMatch.Line] = []
        for (index, ingredient) in recipe.ingredients.enumerated() {
            let identity = IngredientMatcher.identity(of: ingredient.name)
            func line(_ status: RecipeMatch.Status, _ uses: [RecipeMatch.Use] = []) -> RecipeMatch.Line {
                RecipeMatch.Line(id: index, ingredient: ingredient, identity: identity, status: status, uses: uses)
            }
            if IngredientMatcher.isImplicit(identity) {
                lines.append(line(.implicit))
                continue
            }

            let candidates: [(entry: Entry, fit: IngredientMatcher.Compatibility)] = kitchen
                .compactMap { entry in
                    let fit = IngredientMatcher.compatibility(haveIdentity: entry.identity, needIdentity: identity)
                    return fit.isUsable ? (entry, fit) : nil
                }
                .sorted { a, b in
                    if rank(a.fit) != rank(b.fit) { return rank(a.fit) < rank(b.fit) }
                    if a.entry.item.daysLeft != b.entry.item.daysLeft { return a.entry.item.daysLeft < b.entry.item.daysLeft }
                    return a.entry.item.id < b.entry.item.id
                }
            guard !candidates.isEmpty else {
                lines.append(line(.missing))
                continue
            }

            func hasSomethingLeft(_ entry: Entry) -> Bool {
                guard let left = remaining[entry.item.id] else { return true }  // unknown amount
                return left > tolerance(entry.amount?.base ?? 1)
            }
            func use(_ entry: Entry, _ fit: IngredientMatcher.Compatibility, _ consumed: Double?) -> RecipeMatch.Use {
                RecipeMatch.Use(itemID: entry.item.id, itemName: entry.item.name, consumed: consumed, compatibility: fit)
            }

            let need = IngredientMatcher.parse(ingredient.name).amount
            guard let need, need.unit.dimension != .vague else {
                // No amount, or a vague one ("handful"): usable, but how much is used is unknown.
                if let first = candidates.first(where: { hasSomethingLeft($0.entry) }) {
                    lines.append(line(.uncertain, [use(first.entry, first.fit, nil)]))
                } else {
                    lines.append(line(.notEnough))
                }
                continue
            }

            var stillNeeded = need.base
            var uses: [RecipeMatch.Use] = []
            for candidate in candidates {
                guard stillNeeded > tolerance(need.base),
                      let amount = candidate.entry.amount, amount.isComparable(with: need),
                      let left = remaining[candidate.entry.item.id], left > tolerance(amount.base)
                else { continue }
                let taken = min(left, stillNeeded)
                remaining[candidate.entry.item.id] = left - taken
                stillNeeded -= taken
                uses.append(use(candidate.entry, candidate.fit, taken))
            }
            if stillNeeded <= tolerance(need.base) {
                lines.append(line(.have, uses))
            } else if let other = candidates.first(where: {
                !($0.entry.amount?.isComparable(with: need) ?? false) && hasSomethingLeft($0.entry)
            }) {
                // The rest may come from an item whose amount is in other units ("1 bottle").
                lines.append(line(.uncertain, uses + [use(other.entry, other.fit, nil)]))
            } else {
                lines.append(line(.notEnough, uses))
            }
        }
        return RecipeMatch(recipeID: recipe.id, lines: lines)
    }

    /// What cooking `recipe` takes from `inventory`. Known amounts are subtracted; an item is removed only
    /// when its known amount is used up. Items whose use cannot be worked out are listed separately for the
    /// user to decide, and are never changed by `changes`.
    static func cookingPlan(recipe: Recipe, inventory: [KitchenItem]) -> CookingPlan {
        let match = match(recipe: recipe, inventory: inventory)
        let uses = match.lines.flatMap(\.uses)
        let unsureIDs = Set(uses.filter { $0.consumed == nil }.map(\.itemID))
        var consumed: [Int: Double] = [:]
        for use in uses {
            if let amount = use.consumed { consumed[use.itemID, default: 0] += amount }
        }

        var changes: [CookingPlan.Change] = []
        var unsure: [CookingPlan.Unsure] = []
        for itemID in match.usedItemIDs {
            guard let item = inventory.first(where: { $0.id == itemID }) else { continue }
            if unsureIDs.contains(itemID) {
                unsure.append(CookingPlan.Unsure(itemID: itemID, itemName: item.name, quantity: item.quantity))
                continue
            }
            guard let amount = IngredientMatcher.amount(ofQuantity: item.quantity), let used = consumed[itemID] else {
                continue
            }
            let left = amount.base - used
            let newQuantity = left <= tolerance(amount.base)
                ? nil
                : IngredientMatcher.quantityText(left / amount.unit.factor, like: amount)
            changes.append(CookingPlan.Change(itemID: itemID, itemName: item.name, newQuantity: newQuantity))
        }
        return CookingPlan(recipeID: recipe.id, recipeName: recipe.name, changes: changes, unsure: unsure)
    }

    private static func rank(_ fit: IngredientMatcher.Compatibility) -> Int {
        switch fit {
        case .exact: 0
        case .variant: 1
        case .substitute: 2
        case .none: 3
        }
    }

    private static func tolerance(_ scale: Double) -> Double { max(abs(scale), 1) * 1e-6 }
}
