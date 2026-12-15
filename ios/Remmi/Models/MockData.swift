import Foundation

/// Mock content copied verbatim from the Figma Make prototype.
/// Replace with backend data later.
enum MockData {
    static let profile = UserProfile(
        firstName: "Alex",
        fullName: "Alex Morgan",
        initials: "AM",
        plan: "Student plan",
        stats: [
            ProfileStat(value: "8", label: "items saved"),
            ProfileStat(value: "12", label: "meals made"),
            ProfileStat(value: "£24", label: "saved"),
        ],
        preferences: ["Diet & allergies", "Expiry reminders", "Household settings"]
    )

    static let starterItems: [KitchenItem] = [
        KitchenItem(id: 1, name: "Baby spinach", quantity: "1 bag", location: .fridge, daysLeft: 1, added: "Today"),
        KitchenItem(id: 2, name: "Greek yogurt", quantity: "2 cups", location: .fridge, daysLeft: 2, added: "Nov 9"),
        KitchenItem(id: 3, name: "Avocados", quantity: "3 whole", location: .pantry, daysLeft: 3, added: "Nov 8"),
        KitchenItem(id: 4, name: "Cherry tomatoes", quantity: "1 punnet", location: .fridge, daysLeft: 5, added: "Nov 7"),
        KitchenItem(id: 5, name: "Free-range eggs", quantity: "6 eggs", location: .fridge, daysLeft: 8, added: "Nov 4"),
        KitchenItem(id: 6, name: "Oat milk", quantity: "1 carton", location: .fridge, daysLeft: 12, added: "Nov 6"),
        KitchenItem(id: 7, name: "Sourdough bread", quantity: "1 loaf", location: .freezer, daysLeft: 21, added: "Nov 1"),
        KitchenItem(id: 8, name: "Basmati rice", quantity: "1 bag", location: .pantry, daysLeft: 80, added: "Oct 18"),
    ]

    static let recipes: [Recipe] = [
        Recipe(
            name: "Creamy spinach toast", meta: "12 min · Easy", cuisine: "Everyday", minutes: 12, ability: "Easy",
            budget: "Under $5", dietary: ["Vegetarian"], match: 4, total: 5, tone: .sage,
            ingredients: [
                Ingredient(name: "2 slices sourdough", available: true),
                Ingredient(name: "1 bag baby spinach", available: true),
                Ingredient(name: "½ cup Greek yogurt", available: true),
                Ingredient(name: "2 eggs", available: true),
                Ingredient(name: "1 tsp chilli flakes", available: false),
            ],
            sharedBy: "Maya, 2nd year",
            quote: "My go-to after a late lecture—quick, comforting, and only one pan.",
            cooked: 186,
            instructions: [
                "Toast the sourdough until golden and crisp.",
                "Wilt the spinach in a nonstick pan over medium heat for 2–3 minutes.",
                "Season the yogurt, then spread it generously over each toast.",
                "Top with spinach and a soft egg. Finish with chilli flakes.",
            ]
        ),
        Recipe(
            name: "Avocado breakfast bowl", meta: "10 min · Easy", cuisine: "Fresh", minutes: 10, ability: "Easy",
            budget: "$5–$10", dietary: ["Vegetarian", "Gluten-free"], match: 5, total: 6, tone: .oat,
            ingredients: [
                Ingredient(name: "1 ripe avocado", available: true),
                Ingredient(name: "2 eggs", available: true),
                Ingredient(name: "½ punnet tomatoes", available: true),
                Ingredient(name: "½ cup Greek yogurt", available: true),
                Ingredient(name: "Handful baby spinach", available: true),
                Ingredient(name: "1 fresh lime", available: false),
            ],
            sharedBy: "Noah, 1st year",
            quote: "Fresh, filling and easy to make before a morning seminar.",
            cooked: 243,
            instructions: [
                "Boil the eggs for 7 minutes, then cool and peel.",
                "Slice the avocado and cherry tomatoes.",
                "Spoon the yogurt into a bowl and add the spinach.",
                "Arrange everything on top and finish with lime, salt and pepper.",
            ]
        ),
        Recipe(
            name: "Tomato & egg skillet", meta: "18 min · Easy", cuisine: "One pan", minutes: 18, ability: "Easy",
            budget: "Under $5", dietary: ["Vegetarian", "Gluten-free", "Dairy-free", "No nuts"], match: 4, total: 4, tone: .clay,
            ingredients: [
                Ingredient(name: "4 eggs", available: true),
                Ingredient(name: "1 punnet tomatoes", available: true),
                Ingredient(name: "Handful baby spinach", available: true),
                Ingredient(name: "2 slices sourdough", available: true),
            ],
            sharedBy: "Priya, 3rd year",
            quote: "Warm, simple and perfect when the tomatoes need using up.",
            cooked: 158,
            instructions: [
                "Halve the tomatoes and cook in a covered skillet for 6 minutes.",
                "Stir in the spinach and season well.",
                "Make four wells and crack in the eggs.",
                "Cover and cook for 5–7 minutes. Serve with toasted sourdough.",
            ]
        ),
    ]

    /// The two recipes featured under "Tonight's best matches" on Home.
    static var homeMatches: [Recipe] { [recipes[0], recipes[2]] }

    static let communityPosts: [CommunityPost] = [
        CommunityPost(
            title: "One-pan fried rice",
            imageName: "community-fried-rice",
            imageDescription: "One-pan vegetable fried rice in a ceramic bowl",
            attribution: "Shared by a Cornell student"
        ),
        CommunityPost(
            title: "$5 creamy pasta",
            imageName: "community-creamy-pasta",
            imageDescription: "Creamy tomato pasta with basil and parmesan",
            attribution: "Shared by a Cornell student"
        ),
    ]

    /// Placeholder results until receipt/fridge recognition is implemented.
    static func scanResults(for type: ScanType) -> [ScanResult] {
        switch type {
        case .receipt:
            [
                ScanResult(name: "Brown rice", quantity: "1 bag", location: .pantry, daysLeft: 90),
                ScanResult(name: "Coconut milk", quantity: "2 cans", location: .pantry, daysLeft: 120),
                ScanResult(name: "Limes", quantity: "3 whole", location: .fridge, daysLeft: 10),
            ]
        case .fridge:
            [
                ScanResult(name: "Carrots", quantity: "4 whole", location: .fridge, daysLeft: 9),
                ScanResult(name: "Cheddar", quantity: "1 block", location: .fridge, daysLeft: 16),
            ]
        }
    }
}
