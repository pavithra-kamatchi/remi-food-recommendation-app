import Foundation

/// The five destinations in the bottom navigation bar.
enum AppTab: String, CaseIterable, Identifiable {
    case home, kitchen, recipes, grocery, profile

    var id: String { rawValue }

    var title: String {
        switch self {
        case .home: "Home"
        case .kitchen: "Kitchen"
        case .recipes: "Recipes"
        case .grocery: "Grocery"
        case .profile: "Profile"
        }
    }

    var icon: IconName {
        switch self {
        case .home: .home
        case .kitchen: .kitchen
        case .recipes: .recipes
        case .grocery: .grocery
        case .profile: .user
        }
    }
}

enum StorageLocation: String, CaseIterable, Identifiable {
    case fridge = "Fridge"
    case pantry = "Pantry"
    case freezer = "Freezer"

    var id: String { rawValue }
}

/// The storage filter chips on the Kitchen screen.
enum LocationFilter: String, CaseIterable, Identifiable {
    case all = "All"
    case fridge = "Fridge"
    case pantry = "Pantry"
    case freezer = "Freezer"

    var id: String { rawValue }

    func matches(_ location: StorageLocation) -> Bool {
        self == .all || rawValue == location.rawValue
    }
}

/// Bottom sheets presented over the main screens.
enum ActiveSheet: Equatable {
    case scan, add, item, preferences, addRecipe
}

enum ScanType: Equatable {
    case receipt, fridge
}

enum RecipeStep: Equatable {
    case detail, instructions
}

struct KitchenItem: Identifiable, Equatable {
    let id: Int
    var name: String
    var quantity: String
    var location: StorageLocation
    var daysLeft: Int
    var added: String
    var expirationDate: Date?
    var addedDate: Date?

    init(id: Int, name: String, quantity: String, location: StorageLocation, daysLeft: Int, added: String) {
        self.id = id
        self.name = name
        self.quantity = quantity
        self.location = location
        self.daysLeft = daysLeft
        self.added = added
        self.addedDate = Date()
        self.expirationDate = Calendar.current.date(byAdding: .day, value: daysLeft, to: Date())
    }

    /// Computed days remaining based on actual expiration date.
    var computedDaysLeft: Int {
        guard let expirationDate else { return daysLeft }
        let days = Calendar.current.dateComponents([.day], from: Date(), to: expirationDate).day ?? daysLeft
        return max(0, days)
    }

    /// Whether the item has expired.
    var isExpired: Bool { computedDaysLeft <= 0 }

    /// Formatted expiration date string.
    var expirationText: String {
        guard let expirationDate else { return "\(daysLeft) days" }
        let formatter = DateFormatter()
        formatter.dateStyle = .medium
        return formatter.string(from: expirationDate)
    }
}

/// One line of a recipe, as written ("2 cups cooked basmati rice"). Whether the kitchen has it is
/// computed from the inventory (`RecipeMatch`), never stored here.
struct Ingredient: Hashable {
    let name: String
}

/// Colour family used for a recipe's artwork tiles.
enum RecipeTone: String {
    case sage, oat, clay
}

struct Recipe: Identifiable, Equatable {
    /// Stable identifier: `key` when set (community recipes), otherwise derived from the name.
    var id: String { key ?? "recipe:\(name)" }
    let name: String
    let meta: String
    let cuisine: String
    /// Cooking time, difficulty and price. Student and original recipes give them; for catalog recipes
    /// (TheMealDB gives none) they are estimated from the recipe's ingredients and steps, and
    /// `isEstimated` is set. Nil when neither is available.
    let minutes: Int?
    let ability: String?
    let budget: String?
    let dietary: [String]
    let tone: RecipeTone
    let ingredients: [Ingredient]
    let sharedBy: String
    let quote: String
    let cooked: Int
    let instructions: [String]
    /// Stable identifier shared with the backend: `mealdb:<id>` for catalog recipes, `community:<uuid>` for
    /// community recipes. Sample recipes leave it nil and use their name.
    var key: String? = nil
    /// Source credit for catalog recipes. Student recipes leave this nil.
    var attribution: RecipeAttribution? = nil
    /// The recipe's photograph, when the source has one.
    var imageURL: URL? = nil
    /// Community vote counts.
    var upvotes: Int = 0
    var downvotes: Int = 0
    var netVotes: Int = 0
    /// Whether `minutes`, `ability` and `budget` are estimates (catalog recipes) rather than the author's.
    var isEstimated: Bool = false
}

/// Where a catalog recipe comes from, shown on the recipe and kept with it.
struct RecipeAttribution: Equatable, Decodable {
    /// "TheMealDB".
    let provider: String
    /// The recipe's page at the provider.
    let pageURL: String
    /// The site the provider credits for the recipe, if any.
    let originalSourceURL: String?
    let license: String
}

struct GroceryItem: Identifiable, Equatable {
    let id: Int
    var name: String
    var source: String
    var checked: Bool
}

enum RecipeFilterKind: String, Identifiable {
    case time, ability, budget, dietary

    var id: String { rawValue }

    var title: String {
        switch self {
        case .time: "Cooking time"
        case .ability: "Cooking ability"
        case .budget: "Budget"
        case .dietary: "Dietary restrictions"
        }
    }

    var options: [String] {
        switch self {
        case .time: ["Any time", "Under 15 min", "20 min", "25 minutes", "30 min", "45 min", "1 hour", "Over 1 hour"]
        case .ability: ["Any", "Easy", "Medium", "Hard"]
        case .budget: ["Any", "Under $5", "$5–$10", "$10–$15", "Over $15"]
        case .dietary: ["None", "Vegetarian", "Vegan", "Halal", "Gluten-free", "Dairy-free", "No nuts"]
        }
    }
}

struct RecipeFilters: Equatable {
    var time = "Any time"
    var ability = "Any"
    var budget = "Any"
    var dietary: [String] = []

    func value(for kind: RecipeFilterKind) -> String {
        switch kind {
        case .time: time
        case .ability: ability
        case .budget: budget
        case .dietary: dietary.isEmpty ? "None" : "\(dietary.count) selected"
        }
    }
}

struct CheckIn: Equatable {
    static let effortOptions = ["Low effort", "Medium effort", "Any effort"]
    static let timeOptions = ["15 minutes", "20 minutes", "30 minutes"]

    var effort = "Low effort"
    var time = "20 minutes"
}

/// Draft state for the "Add an item" sheet.
struct ItemForm: Equatable {
    static let expiryOptions: [(days: Int, label: String)] = [(3, "3 days"), (7, "1 week"), (14, "2 weeks"), (30, "1 month")]

    var name = ""
    var quantity = ""
    var location: StorageLocation = .fridge
    var daysLeft = 7
}

/// A single ingredient returned by a (mock) receipt or fridge scan.
struct ScanResult: Hashable {
    var name: String
    var quantity: String
    var location: StorageLocation
    var daysLeft: Int
    /// What the Remmi OCR server read for this receipt line. Nil for Apple Vision and demo results.
    var receiptLine: ReceiptLine? = nil
    /// What the Remmi food detector saw for this item (fridge scans). Nil for receipts and demo results.
    var detection: FoodDetection? = nil
}

/// One food the fridge detector found: its class, how many times it was detected and its best confidence.
/// The user's edits change `ScanResult`, never this.
struct FoodDetection: Hashable {
    /// The detector's class name as returned, e.g. "banana".
    let detectedName: String
    /// Number of boxes of this class in the photo.
    let count: Int
    /// The highest confidence among those boxes, 0...1.
    let confidence: Double

    /// Below this, the review screen asks the user to check the item.
    static let lowConfidenceThreshold = 0.5
    var isLowConfidence: Bool { confidence < Self.lowConfidenceThreshold }
}

/// One purchased line as the OCR pipeline read it (`receipt-items/1`), kept so the user can see what was
/// read, corrected and flagged before importing. The user's edits change `ScanResult`, never this.
struct ReceiptLine: Hashable {
    /// The OCR text of the product description, sizes included, as read.
    let descriptionRaw: String
    /// The description without trailing numbers or quantity tokens. Never spell-corrected.
    let nameRaw: String
    /// The purchased quantity when the receipt prints one ("0.778 kg", "2").
    let quantityText: String?
    /// "weight" or "count" when a quantity was printed.
    let quantityKind: String?
    /// One package's size from the description, with its status ("64 oz", "1 gal (corrected)").
    let packageSize: String?
    /// purchased_weight, purchased_count or assumed_one_package.
    let inventoryBasis: String?
    let inventoryAssumed: Bool
    let lineTotal: Double?
    /// observed, corrected, ...
    let priceProvenance: String?
    /// The parser's "uncertain" lines: possibly not a purchase.
    let uncertain: Bool
    let reviewRequired: Bool
    /// Review reasons in plain words.
    let reviewReasons: [String]
    /// Corrections the pipeline made while reading the line ("price: digit 8->6").
    let corrections: [String]
}

struct CommunityPost: Identifiable {
    var id: String { title }
    let title: String
    let imageName: String
    let imageDescription: String
    let attribution: String
}

struct ProfileStat: Identifiable {
    var id: String { label }
    let value: String
    let label: String
}

struct UserProfile {
    let firstName: String
    let fullName: String
    let initials: String
    let plan: String
    var stats: [ProfileStat]
    let preferences: [String]
}

/// User's food and cooking preferences, used by the recommendation engine.
struct UserPreferencesData: Equatable {
    var dietaryRestrictions: [String] = []
    var cookingAbility: String = "Easy"
    var budgetPreference: String = "Any"
    var timeAvailable: Int = 30             // minutes
    var fitnessGoal: String = "None"

    static let abilityOptions = ["Easy", "Medium", "Hard"]
    static let budgetOptions = ["Any", "Under $5", "$5–$10", "$10–$15", "Over $15"]
    static let dietaryOptions = ["Vegetarian", "Vegan", "Halal", "Gluten-free", "Dairy-free", "No nuts"]
    static let fitnessOptions = ["None", "High protein", "Low carb", "Low calorie"]
    static let timeOptions = [15, 20, 30, 45, 60]

    /// Converts to the format used by the recommendation engine.
    func toEnginePreferences() -> RecommendationEngine.UserPreferences {
        RecommendationEngine.UserPreferences(
            dietaryRestrictions: dietaryRestrictions,
            cookingAbility: cookingAbility,
            budgetPreference: budgetPreference,
            timeAvailable: timeAvailable,
            fitnessGoal: fitnessGoal
        )
    }
}

/// A recipe submitted by a community member.
struct CommunityRecipe: Identifiable, Equatable {
    let id = UUID()
    var name: String
    var minutes: Int
    var ability: String
    var cuisine: String
    var ingredients: [String]
    var instructions: [String]
    var dietary: [String]
    var budget: String
    var authorName: String
    var authorYear: String
    var quote: String
}
