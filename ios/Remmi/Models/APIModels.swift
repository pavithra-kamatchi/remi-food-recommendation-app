import Foundation

// MARK: - Auth

struct RegisterRequest: Encodable {
    let email: String
    let username: String
    let password: String
    let first_name: String
}

struct LoginRequest: Encodable {
    let email: String
    let password: String
}

struct AuthResponse: Decodable {
    let access_token: String
    let token_type: String
    let user: APIUser
}

// MARK: - User

struct APIUser: Decodable {
    let id: Int
    let email: String
    let username: String
    let first_name: String
    let dietary_restrictions: [String]
    let cooking_ability: String
    let budget_preference: String
    let time_available: Int
    let fitness_goal: String
}

struct PreferencesUpdateRequest: Encodable {
    var dietary_restrictions: [String]?
    var cooking_ability: String?
    var budget_preference: String?
    var time_available: Int?
    var fitness_goal: String?
}

struct ProfileResponse: Decodable {
    let user: APIUser
    let stats: APIStats
}

struct APIStats: Decodable {
    let items_tracked: Int
    let meals_cooked: Int
    let recipes_shared: Int
    let expiring_soon: Int
}

// MARK: - Kitchen Items

struct ItemCreateRequest: Encodable {
    let name: String
    let quantity: String
    let location: String
    var days_left: Int?
    var expiration_date: String?
}

/// Fields left nil are not changed on the server.
struct ItemUpdateRequest: Encodable {
    var name: String?
    var quantity: String?
    var location: String?
    /// "yyyy-MM-dd".
    var expiration_date: String?
}

struct BulkItemRequest: Encodable {
    let items: [ItemCreateRequest]
}

struct APIItem: Decodable {
    let id: Int
    let name: String
    let normalized_name: String
    let quantity: String
    let location: String
    let days_left: Int
    let expiration_date: String?
    let added_date: String
}

// MARK: - Scan

struct APIScanItem: Decodable {
    let name: String
    let quantity: String
    let location: String
    let days_left: Int
    let confidence: Double
    let food_class: String
}

// MARK: - Recipes

struct APIRecipe: Decodable, Identifiable {
    let id: Int
    let name: String
    /// The recipe's shared key (`mealdb:<id>` for catalog recipes), when it has one.
    var key: String? = nil
    let cuisine: String
    /// nil when the recipe's source does not give one.
    let minutes: Int?
    let ability: String?
    let budget: String?
    let dietary: [String]
    let ingredients: [String]
    let instructions: [String]
    let source: String
    var image_url: String? = nil
    let author_name: String?
    let author_year: String?
    let quote: String?
    let avg_rating: Double?
    let times_cooked: Int
    let upvotes: Int?
    let downvotes: Int?
    let net_votes: Int?
    let created_at: String

    /// Convert to the local Recipe model for display. Which ingredients the kitchen covers is not stored on the
    /// recipe: the app works it out from the current inventory (`RecipeAvailability`), like every other recipe.
    func toRecipe() -> Recipe {
        let tones: [RecipeTone] = [.sage, .oat, .clay]
        return Recipe(
            name: name,
            meta: [minutes.map { "\($0) min" }, ability].compactMap { $0 }.joined(separator: " \u{00B7} "),
            cuisine: cuisine,
            minutes: minutes,
            ability: ability,
            budget: budget,
            dietary: dietary,
            tone: tones[abs(id) % tones.count],  // stable across launches (String.hashValue is not)
            ingredients: ingredients.map { Ingredient(name: $0) },
            sharedBy: [author_name, author_year].compactMap { $0 }.joined(separator: ", "),
            quote: quote ?? "A recipe from the Remmi community.",
            cooked: times_cooked,
            instructions: instructions,
            key: key ?? "backend:\(id)",
            imageURL: image_url.flatMap(URL.init(string:)),
            upvotes: upvotes ?? 0,
            downvotes: downvotes ?? 0,
            netVotes: net_votes ?? 0
        )
    }
}

struct CommunityRecipeRequest: Encodable {
    let name: String
    let cuisine: String
    let minutes: Int
    let ability: String
    let budget: String
    let dietary: [String]
    let ingredients: [String]
    let instructions: [String]
    let author_name: String
    let author_year: String
    let quote: String
}

struct RecipeFilterParams {
    var ability: String = "Any"
    var budget: String = "Any"
    var maxMinutes: Int?
    var dietary: [String]?
}

// MARK: - Recommendations

struct APIRecommendation: Decodable {
    let recipe: APIRecipe
    let total_score: Double
    let content_score: Double
    let cf_score: Double
    let expiration_score: Double
    let matched_ingredients: [String]
    let missing_ingredients: [String]
}

// MARK: - Ratings

struct RatingRequest: Encodable {
    let recipe_id: Int
    let score: Double
    let cooked: Bool
}

struct APIRating: Decodable {
    let id: Int
    let recipe_id: Int
    let score: Double
    let cooked: Bool
    let created_at: String
}

// MARK: - Votes

struct VoteRequest: Encodable {
    let recipe_id: Int
    let value: Int  // +1 upvote, -1 downvote, 0 remove
}

struct APIVote: Decodable {
    let id: Int
    let recipe_id: Int
    let value: Int
    let created_at: String
}

struct APIVoteSummary: Decodable {
    let recipe_id: Int
    let upvotes: Int
    let downvotes: Int
    let net_votes: Int
    let user_vote: Int?
}

// MARK: - Grocery

struct GroceryCreateRequest: Encodable {
    let name: String
    let source: String
}

struct APIGroceryItem: Decodable {
    let id: Int
    let name: String
    let source: String
    let checked: Bool
}

// MARK: - Conversions to local models

extension APIItem {
    func toKitchenItem() -> KitchenItem {
        KitchenItem(
            id: id,
            name: name,
            quantity: quantity,
            location: StorageLocation(rawValue: location.capitalized) ?? .fridge,
            daysLeft: days_left,
            added: "Synced"
        )
    }
}

extension APIScanItem {
    func toScanResult() -> ScanResult {
        ScanResult(
            name: name,
            quantity: quantity,
            location: StorageLocation(rawValue: location.capitalized) ?? .fridge,
            daysLeft: days_left
        )
    }
}
