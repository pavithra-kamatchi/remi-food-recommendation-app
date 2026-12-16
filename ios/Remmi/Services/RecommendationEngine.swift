import Foundation

/// TF-IDF based recipe recommendation engine with weighted scoring.
/// Implements content-based filtering with:
/// - TF-IDF cosine similarity for ingredient matching
/// - Constraint-based filtering (dietary restrictions as hard filters)
/// - Weighted scoring: ingredient overlap, expiration urgency, user preferences, cooking time
/// - Linear Combination Scoring model
///
/// Which kitchen item counts as which recipe ingredient is decided by `RecipeAvailability` (deterministic,
/// whole-name matching), so the scores, the "X of Y" counts and the missing lists always agree. The scoring
/// formulas and weights are unchanged. Equal scores are ordered by recipe name, then recipe id.
enum RecommendationEngine {

    // MARK: - Scoring Weights

    struct Weights {
        var ingredientMatch: Double = 0.30
        var expirationUrgency: Double = 0.25
        var preferencesFit: Double = 0.20
        var timeFit: Double = 0.08
        var difficultyFit: Double = 0.08
        var popularity: Double = 0.09

        static let `default` = Weights()
    }

    struct UserPreferences {
        var dietaryRestrictions: [String]
        var cookingAbility: String    // "Easy", "Medium", "Hard"
        var budgetPreference: String  // "Under $5", "$5–$10", "$10–$15", "Over $15"
        var timeAvailable: Int        // minutes
        var fitnessGoal: String       // "None", "High protein", "Low carb", "Low calorie"
    }

    struct ScoredRecipe {
        let recipe: Recipe
        let totalScore: Double
        let ingredientScore: Double
        let expirationScore: Double
        let preferenceScore: Double
        let matchedIngredients: Int
        let totalIngredients: Int
        /// Per-ingredient availability against the inventory the score was computed from.
        let match: RecipeMatch
    }

    // MARK: - TF-IDF

    /// Builds a simple TF-IDF vocabulary from a collection of ingredient lists.
    /// Each recipe's ingredients form a "document".
    private static func buildVocabulary(recipes: [Recipe]) -> [String: Double] {
        let totalDocs = Double(recipes.count)
        var documentFrequency: [String: Int] = [:]

        for recipe in recipes {
            let uniqueTerms = Set(recipe.ingredients.map { IngredientMatcher.identity(of: $0.name) })
            for term in uniqueTerms {
                documentFrequency[term, default: 0] += 1
            }
        }

        // IDF = log(N / df) where N = total documents, df = document frequency
        var idf: [String: Double] = [:]
        for (term, df) in documentFrequency {
            idf[term] = log(totalDocs / Double(df))
        }
        return idf
    }

    /// Computes the TF-IDF vector for a list of normalized ingredient terms.
    private static func tfidfVector(terms: [String], idf: [String: Double]) -> [String: Double] {
        let totalTerms = Double(terms.count)
        guard totalTerms > 0 else { return [:] }

        var termFrequency: [String: Int] = [:]
        for term in terms {
            termFrequency[term, default: 0] += 1
        }

        var vector: [String: Double] = [:]
        for (term, count) in termFrequency {
            let tf = Double(count) / totalTerms
            vector[term] = tf * (idf[term] ?? 1.0)
        }
        return vector
    }

    /// Cosine similarity between two sparse vectors.
    private static func cosineSimilarity(_ a: [String: Double], _ b: [String: Double]) -> Double {
        var dotProduct = 0.0
        var normA = 0.0
        var normB = 0.0

        let allKeys = Set(a.keys).union(b.keys)
        for key in allKeys {
            let va = a[key] ?? 0
            let vb = b[key] ?? 0
            dotProduct += va * vb
            normA += va * va
            normB += vb * vb
        }

        guard normA > 0, normB > 0 else { return 0 }
        return dotProduct / (sqrt(normA) * sqrt(normB))
    }

    // MARK: - Scoring Components

    /// Ingredient match score using TF-IDF cosine similarity, blended with quantity-aware overlap.
    ///
    /// A kitchen item used by a recipe line counts as that line's term (so "Basmati rice" counts as the
    /// recipe's "rice"); any other item counts as its own term. Implicit ingredients (water) count as present.
    ///
    /// Quantity awareness: lines with status `.notEnough` get partial credit (0.5) instead of full credit,
    /// and the final score blends TF-IDF similarity (60%) with quantity-aware overlap (40%).
    private static func ingredientMatchScore(
        inventory: [KitchenItem],
        match: RecipeMatch,
        idf: [String: Double]
    ) -> (score: Double, matched: Int) {
        var termForItem: [Int: String] = [:]
        for line in match.lines {
            for use in line.uses where termForItem[use.itemID] == nil { termForItem[use.itemID] = line.identity }
        }
        let inventoryTerms = inventory.map { termForItem[$0.id] ?? IngredientMatcher.identity(of: $0.name) }
            + match.lines.filter { $0.status == .implicit }.map(\.identity)
        let recipeTerms = match.lines.map(\.identity)

        let inventoryVector = tfidfVector(terms: inventoryTerms, idf: idf)
        let recipeVector = tfidfVector(terms: recipeTerms, idf: idf)

        let tfidfSimilarity = cosineSimilarity(inventoryVector, recipeVector)

        // Quantity-aware overlap: full credit for have/implicit/uncertain, partial for notEnough
        let total = Double(match.lines.count)
        guard total > 0 else { return (tfidfSimilarity, match.matchedCount) }
        var qtyScore = 0.0
        for line in match.lines {
            switch line.status {
            case .have, .implicit, .uncertain:
                qtyScore += 1.0
            case .notEnough:
                qtyScore += 0.5
            case .missing:
                break
            }
        }
        let qtyOverlap = qtyScore / total

        // Blend TF-IDF with quantity-aware overlap
        let blended = 0.6 * tfidfSimilarity + 0.4 * qtyOverlap
        return (blended, match.matchedCount)
    }

    /// Expiration urgency score: higher when recipe uses ingredients that expire soon.
    private static func expirationUrgencyScore(inventory: [KitchenItem], match: RecipeMatch) -> Double {
        let used = Set(match.usedItemIDs)

        var urgencySum = 0.0
        var matchCount = 0

        for item in inventory where used.contains(item.id) {
            // Items expiring sooner get higher urgency (1.0 for today, decays over 30 days)
            let urgency = max(0, 1.0 - Double(item.daysLeft) / 30.0)
            urgencySum += urgency
            matchCount += 1
        }

        guard matchCount > 0 else { return 0 }
        return urgencySum / Double(matchCount)
    }

    /// Score for a preference the recipe's source says nothing about (no cooking time, difficulty or
    /// price): halfway between a match (1.0) and the lowest mismatch, so a recipe that is known to fit
    /// ranks above one that might, and an unknown value is neither rewarded nor treated as a mismatch.
    static let unknownFit = 0.5

    private static func timeFit(_ minutes: Int?, available: Int) -> Double {
        guard let minutes else { return (1.0 + 0.3) / 2 }
        return minutes <= available ? 1.0 : 0.3
    }

    private static func difficultyFit(_ ability: String?, preferred: String) -> Double {
        if preferred == "Any" || ability == preferred { return 1.0 }
        return ability == nil ? (1.0 + 0.5) / 2 : 0.5
    }

    /// Preference fit score: how well the recipe matches the user's stated preferences.
    private static func preferenceFitScore(recipe: Recipe, preferences: UserPreferences) -> Double {
        var score = 0.0
        var factors = 0

        // Cooking ability match
        factors += 1
        if preferences.cookingAbility == "Any" || recipe.ability == preferences.cookingAbility {
            score += 1.0
        } else if recipe.ability == nil {
            score += unknownFit // the source gives no difficulty
        } else {
            let levels = ["Easy": 1, "Medium": 2, "Hard": 3]
            let userLevel = levels[preferences.cookingAbility] ?? 2
            let recipeLevel = recipe.ability.flatMap { levels[$0] } ?? 2
            if recipeLevel <= userLevel {
                score += 0.7 // Recipe is easier than user's level
            } else {
                score += 0.3 // Recipe is harder
            }
        }

        // Budget match
        factors += 1
        if preferences.budgetPreference == "Any" || recipe.budget == preferences.budgetPreference {
            score += 1.0
        } else if recipe.budget == nil {
            score += unknownFit // the source gives no price
        } else {
            score += 0.5
        }

        // Time match
        factors += 1
        if let minutes = recipe.minutes {
            if minutes <= preferences.timeAvailable {
                score += 1.0
            } else if minutes <= preferences.timeAvailable * 2 {
                score += 0.4
            }
        } else {
            score += unknownFit // the source gives no cooking time
        }

        // Fitness goal match (approximate based on dietary tags)
        if preferences.fitnessGoal != "None" {
            factors += 1
            switch preferences.fitnessGoal {
            case "High protein":
                if recipe.dietary.contains("High protein") || recipe.cuisine.lowercased().contains("protein") {
                    score += 1.0
                } else {
                    score += 0.5
                }
            case "Low carb":
                if recipe.dietary.contains("Low carb") || recipe.dietary.contains("Gluten-free") {
                    score += 0.8
                } else {
                    score += 0.4
                }
            case "Low calorie":
                if recipe.dietary.contains("Low calorie") || recipe.dietary.contains("Vegetarian") {
                    score += 0.7
                } else {
                    score += 0.5
                }
            default:
                score += 0.5
            }
        }

        guard factors > 0 else { return 0.5 }
        return score / Double(factors)
    }

    // MARK: - Community Popularity

    /// Score based on community votes. Log-scaled net votes to 0-1 range.
    /// A recipe with 0 net votes scores 0.5; positive votes push towards 1.0.
    private static func popularityScore(recipe: Recipe) -> Double {
        let net = recipe.netVotes
        guard net != 0 else { return 0.5 }
        let magnitude = log(1.0 + Double(abs(net))) / log(1.0 + 50.0)
        let capped = min(1.0, magnitude)
        return net > 0 ? 0.5 + 0.5 * capped : 0.5 - 0.5 * capped
    }

    // MARK: - Hard Constraints (Dietary Filtering)

    /// Returns true if the recipe satisfies all dietary hard constraints.
    private static func passesHardConstraints(recipe: Recipe, restrictions: [String]) -> Bool {
        guard !restrictions.isEmpty else { return true }
        return restrictions.allSatisfy { restriction in
            recipe.dietary.contains(restriction)
        }
    }

    // MARK: - Main Recommendation API

    /// Generates ranked recipe recommendations using the Linear Combination Scoring model.
    /// 1. Apply hard constraints (dietary restrictions)
    /// 2. Score each remaining recipe using weighted combination
    /// 3. Sort by total score descending (ties: recipe name, then recipe id)
    ///
    /// `matches` may carry availability already computed for this inventory, keyed by recipe id.
    static func recommend(
        recipes: [Recipe],
        inventory: [KitchenItem],
        preferences: UserPreferences,
        weights: Weights = .default,
        matches: [String: RecipeMatch] = [:]
    ) -> [ScoredRecipe] {
        // Build IDF vocabulary from all recipes
        let idf = buildVocabulary(recipes: recipes)

        // Filter by hard constraints
        let candidates = recipes.filter {
            passesHardConstraints(recipe: $0, restrictions: preferences.dietaryRestrictions)
        }

        // Score each candidate
        var scored: [ScoredRecipe] = candidates.map { recipe in
            let match = matches[recipe.id] ?? RecipeAvailability.match(recipe: recipe, inventory: inventory)
            let (ingredientScore, matched) = ingredientMatchScore(
                inventory: inventory, match: match, idf: idf
            )
            let expirationScore = expirationUrgencyScore(inventory: inventory, match: match)
            let preferenceScore = preferenceFitScore(recipe: recipe, preferences: preferences)

            // Community popularity score (log-scaled net votes)
            let popularityScore = Self.popularityScore(recipe: recipe)

            // Linear combination scoring
            let totalScore =
                weights.ingredientMatch * ingredientScore
                + weights.expirationUrgency * expirationScore
                + weights.preferencesFit * preferenceScore
                + weights.timeFit * timeFit(recipe.minutes, available: preferences.timeAvailable)
                + weights.difficultyFit * difficultyFit(recipe.ability, preferred: preferences.cookingAbility)
                + weights.popularity * popularityScore

            return ScoredRecipe(
                recipe: recipe,
                totalScore: totalScore,
                ingredientScore: ingredientScore,
                expirationScore: expirationScore,
                preferenceScore: preferenceScore,
                matchedIngredients: matched,
                totalIngredients: recipe.ingredients.count,
                match: match
            )
        }

        scored.sort(by: rankedBefore)
        return scored
    }

    /// Higher score first; equal scores by recipe name, then recipe id, so the order never depends on
    /// input order or on the process.
    static func rankedBefore(_ a: ScoredRecipe, _ b: ScoredRecipe) -> Bool {
        if a.totalScore != b.totalScore { return a.totalScore > b.totalScore }
        let nameA = a.recipe.name.lowercased(), nameB = b.recipe.name.lowercased()
        if nameA != nameB { return nameA < nameB }
        return a.recipe.id < b.recipe.id
    }

    /// Simple baseline recommendation that only considers ingredient overlap.
    /// Used for comparison/evaluation against the full weighted model.
    static func baselineRecommend(recipes: [Recipe], inventory: [KitchenItem]) -> [ScoredRecipe] {
        var scored: [ScoredRecipe] = recipes.map { recipe in
            let match = RecipeAvailability.match(recipe: recipe, inventory: inventory)
            let matched = match.matchedCount
            let overlapScore = match.totalCount == 0 ? 0 : Double(matched) / Double(match.totalCount)

            return ScoredRecipe(
                recipe: recipe,
                totalScore: overlapScore,
                ingredientScore: overlapScore,
                expirationScore: 0,
                preferenceScore: 0,
                matchedIngredients: matched,
                totalIngredients: recipe.ingredients.count,
                match: match
            )
        }

        scored.sort(by: rankedBefore)
        return scored
    }
}
