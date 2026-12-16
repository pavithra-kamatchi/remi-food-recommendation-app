import Foundation

/// Mock content expanded with diverse cuisines, difficulty levels, and dietary options
/// to exercise the recommendation engine. Replace with backend data later.
enum MockData {
    static let profile = UserProfile(
        firstName: "Alex",
        fullName: "Alex Morgan",
        initials: "AM",
        plan: "Student plan",
        stats: [
            ProfileStat(value: "8", label: "items saved"),
            ProfileStat(value: "12", label: "meals made"),
            ProfileStat(value: "$24", label: "saved"),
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
        KitchenItem(id: 9, name: "Chicken breast", quantity: "2 pieces", location: .fridge, daysLeft: 3, added: "Nov 8"),
        KitchenItem(id: 10, name: "Garlic", quantity: "1 head", location: .pantry, daysLeft: 20, added: "Nov 1"),
        KitchenItem(id: 11, name: "Onion", quantity: "2 whole", location: .pantry, daysLeft: 25, added: "Oct 28"),
        KitchenItem(id: 12, name: "Soy sauce", quantity: "1 bottle", location: .pantry, daysLeft: 180, added: "Sep 15"),
        KitchenItem(id: 13, name: "Olive oil", quantity: "1 bottle", location: .pantry, daysLeft: 120, added: "Oct 1"),
        KitchenItem(id: 14, name: "Black beans", quantity: "2 cans", location: .pantry, daysLeft: 365, added: "Oct 10"),
        KitchenItem(id: 15, name: "Limes", quantity: "3 whole", location: .fridge, daysLeft: 6, added: "Nov 6"),
    ]

    /// The original recipes, each with a photo bundled in the app (public-domain / CC0 photos from
    /// Wikimedia Commons; sources in data/sample-recipe-photos/sources.json).
    static let sampleRecipes: [Recipe] = sampleRecipeData.map { recipe in
        var recipe = recipe
        recipe.imageURL = samplePhotoFiles[recipe.name].flatMap {
            Bundle.main.url(forResource: $0, withExtension: "jpg")
        }
        return recipe
    }

    private static let samplePhotoFiles: [String: String] = [
        "Creamy spinach toast": "sample-creamy-spinach-toast",
        "Avocado breakfast bowl": "sample-avocado-breakfast-bowl",
        "Tomato & egg skillet": "sample-tomato--egg-skillet",
        "Garlic chicken stir-fry": "sample-garlic-chicken-stir-fry",
        "Black bean tacos": "sample-black-bean-tacos",
        "One-pan fried rice": "sample-one-pan-fried-rice",
        "Chicken & rice bowl": "sample-chicken--rice-bowl",
        "Spinach & garlic pasta": "sample-spinach--garlic-pasta",
        "Egg fried rice with lime": "sample-egg-fried-rice-with-lime",
        "Greek yogurt chicken marinade": "sample-greek-yogurt-chicken-marinade",
        "Avocado lime rice bowl": "sample-avocado-lime-rice-bowl",
        "Garlic butter mushroom toast": "sample-garlic-butter-mushroom-toast",
        "Spicy black bean soup": "sample-spicy-black-bean-soup",
    ]

    private static let sampleRecipeData: [Recipe] = [
        // Original recipes
        Recipe(
            name: "Creamy spinach toast", meta: "12 min \u{00B7} Easy", cuisine: "Everyday", minutes: 12, ability: "Easy",
            budget: "Under $5", dietary: ["Vegetarian"], tone: .sage,
            ingredients: [
                Ingredient(name: "2 slices sourdough"),
                Ingredient(name: "1 bag baby spinach"),
                Ingredient(name: "\u{00BD} cup Greek yogurt"),
                Ingredient(name: "2 eggs"),
                Ingredient(name: "1 tsp chilli flakes"),
            ],
            sharedBy: "Maya, 2nd year",
            quote: "My go-to after a late lecture\u{2014}quick, comforting, and only one pan.",
            cooked: 186,
            instructions: [
                "Toast the sourdough until golden and crisp.",
                "Wilt the spinach in a nonstick pan over medium heat for 2\u{2013}3 minutes.",
                "Season the yogurt, then spread it generously over each toast.",
                "Top with spinach and a soft egg. Finish with chilli flakes.",
            ],
            upvotes: 24, downvotes: 2, netVotes: 22
        ),
        Recipe(
            name: "Avocado breakfast bowl", meta: "10 min \u{00B7} Easy", cuisine: "Fresh", minutes: 10, ability: "Easy",
            budget: "$5\u{2013}$10", dietary: ["Vegetarian", "Gluten-free"], tone: .oat,
            ingredients: [
                Ingredient(name: "1 ripe avocado"),
                Ingredient(name: "2 eggs"),
                Ingredient(name: "\u{00BD} punnet tomatoes"),
                Ingredient(name: "\u{00BD} cup Greek yogurt"),
                Ingredient(name: "Handful baby spinach"),
                Ingredient(name: "1 fresh lime"),
            ],
            sharedBy: "Noah, 1st year",
            quote: "Fresh, filling and easy to make before a morning seminar.",
            cooked: 243,
            instructions: [
                "Boil the eggs for 7 minutes, then cool and peel.",
                "Slice the avocado and cherry tomatoes.",
                "Spoon the yogurt into a bowl and add the spinach.",
                "Arrange everything on top and finish with lime, salt and pepper.",
            ],
            upvotes: 18, downvotes: 1, netVotes: 17
        ),
        Recipe(
            name: "Tomato & egg skillet", meta: "18 min \u{00B7} Easy", cuisine: "One pan", minutes: 18, ability: "Easy",
            budget: "Under $5", dietary: ["Vegetarian", "Gluten-free", "Dairy-free", "No nuts"], tone: .clay,
            ingredients: [
                Ingredient(name: "4 eggs"),
                Ingredient(name: "1 punnet tomatoes"),
                Ingredient(name: "Handful baby spinach"),
                Ingredient(name: "2 slices sourdough"),
            ],
            sharedBy: "Priya, 3rd year",
            quote: "Warm, simple and perfect when the tomatoes need using up.",
            cooked: 158,
            instructions: [
                "Halve the tomatoes and cook in a covered skillet for 6 minutes.",
                "Stir in the spinach and season well.",
                "Make four wells and crack in the eggs.",
                "Cover and cook for 5\u{2013}7 minutes. Serve with toasted sourdough.",
            ],
            upvotes: 31, downvotes: 3, netVotes: 28
        ),

        // New diverse recipes
        Recipe(
            name: "Garlic chicken stir-fry", meta: "20 min \u{00B7} Easy", cuisine: "Asian", minutes: 20, ability: "Easy",
            budget: "$5\u{2013}$10", dietary: ["Dairy-free", "No nuts"], tone: .sage,
            ingredients: [
                Ingredient(name: "2 chicken breasts"),
                Ingredient(name: "3 cloves garlic"),
                Ingredient(name: "2 tbsp soy sauce"),
                Ingredient(name: "1 cup basmati rice"),
                Ingredient(name: "1 tbsp olive oil"),
                Ingredient(name: "1 bell pepper"),
            ],
            sharedBy: "Leo, 2nd year",
            quote: "My quick weeknight dinner\u{2014}protein and rice, done in 20 min.",
            cooked: 312,
            instructions: [
                "Cook the rice according to package directions.",
                "Slice the chicken into thin strips and mince the garlic.",
                "Heat oil in a wok or large pan over high heat. Sear the chicken for 4\u{2013}5 minutes.",
                "Add garlic and soy sauce, toss for 1 minute. Serve over rice.",
            ],
            upvotes: 15, downvotes: 4, netVotes: 11
        ),
        Recipe(
            name: "Black bean tacos", meta: "15 min \u{00B7} Easy", cuisine: "Mexican", minutes: 15, ability: "Easy",
            budget: "Under $5", dietary: ["Vegetarian", "Vegan", "Dairy-free", "No nuts"], tone: .clay,
            ingredients: [
                Ingredient(name: "1 can black beans"),
                Ingredient(name: "1 ripe avocado"),
                Ingredient(name: "1 lime"),
                Ingredient(name: "\u{00BD} onion"),
                Ingredient(name: "4 corn tortillas"),
                Ingredient(name: "\u{00BD} cup cilantro"),
            ],
            sharedBy: "Sofia, 3rd year",
            quote: "The ultimate struggle meal\u{2014}$3 and you eat like royalty.",
            cooked: 421,
            instructions: [
                "Drain and rinse the black beans, then warm in a pan with cumin and salt.",
                "Dice the onion and avocado. Squeeze lime over the avocado.",
                "Warm the tortillas in a dry pan for 30 seconds each side.",
                "Assemble: beans, avocado, onion, cilantro. Squeeze more lime on top.",
            ],
            upvotes: 42, downvotes: 1, netVotes: 41
        ),
        Recipe(
            name: "One-pan fried rice", meta: "15 min \u{00B7} Easy", cuisine: "Asian", minutes: 15, ability: "Easy",
            budget: "Under $5", dietary: ["Dairy-free"], tone: .oat,
            ingredients: [
                Ingredient(name: "2 cups cooked basmati rice"),
                Ingredient(name: "2 eggs"),
                Ingredient(name: "2 tbsp soy sauce"),
                Ingredient(name: "1 tbsp olive oil"),
                Ingredient(name: "\u{00BD} onion"),
                Ingredient(name: "1 cup frozen peas"),
                Ingredient(name: "2 green onions"),
            ],
            sharedBy: "Jake, 1st year",
            quote: "Leftover rice + whatever's in the fridge = best meal ever.",
            cooked: 567,
            instructions: [
                "Heat oil in a large pan or wok over high heat.",
                "Scramble the eggs and set aside. Saut\u{00E9} the diced onion for 2 minutes.",
                "Add the rice and soy sauce, stir-fry for 3\u{2013}4 minutes until slightly crispy.",
                "Mix in the peas and eggs. Top with sliced green onions.",
            ],
            upvotes: 28, downvotes: 2, netVotes: 26
        ),
        Recipe(
            name: "Chicken & rice bowl", meta: "25 min \u{00B7} Medium", cuisine: "Mediterranean", minutes: 25, ability: "Medium",
            budget: "$5\u{2013}$10", dietary: ["Gluten-free", "No nuts"], tone: .sage,
            ingredients: [
                Ingredient(name: "1 chicken breast"),
                Ingredient(name: "1 cup basmati rice"),
                Ingredient(name: "\u{00BD} cup Greek yogurt"),
                Ingredient(name: "Handful cherry tomatoes"),
                Ingredient(name: "Handful baby spinach"),
                Ingredient(name: "2 cloves garlic"),
                Ingredient(name: "1 cucumber"),
                Ingredient(name: "1 tsp paprika"),
            ],
            sharedBy: "Amara, 2nd year",
            quote: "Meal prep Sunday staple. Make a double batch and eat all week.",
            cooked: 289,
            instructions: [
                "Cook the rice. Season and grill the chicken for 6\u{2013}7 min per side.",
                "Make the sauce: mix yogurt with minced garlic, salt, and lemon.",
                "Dice the tomatoes and cucumber. Let the chicken rest, then slice.",
                "Bowl it up: rice, chicken, veggies, spinach, drizzle with yogurt sauce.",
            ],
            upvotes: 12, downvotes: 3, netVotes: 9
        ),
        Recipe(
            name: "Spinach & garlic pasta", meta: "20 min \u{00B7} Easy", cuisine: "Italian", minutes: 20, ability: "Easy",
            budget: "Under $5", dietary: ["Vegetarian", "Vegan", "Dairy-free"], tone: .sage,
            ingredients: [
                Ingredient(name: "200g spaghetti"),
                Ingredient(name: "1 bag baby spinach"),
                Ingredient(name: "4 cloves garlic"),
                Ingredient(name: "2 tbsp olive oil"),
                Ingredient(name: "\u{00BD} lemon"),
                Ingredient(name: "Chilli flakes"),
            ],
            sharedBy: "Emma, 3rd year",
            quote: "Five-dollar dinner that tastes like a restaurant made it.",
            cooked: 394,
            instructions: [
                "Cook the spaghetti in salted boiling water until al dente. Reserve 1 cup pasta water.",
                "Slice garlic thinly and saut\u{00E9} in olive oil over low heat until golden.",
                "Add spinach and toss until wilted. Season with chilli flakes.",
                "Toss with pasta and a splash of pasta water. Finish with lemon juice.",
            ],
            upvotes: 20, downvotes: 1, netVotes: 19
        ),
        Recipe(
            name: "Egg fried rice with lime", meta: "12 min \u{00B7} Easy", cuisine: "Asian fusion", minutes: 12, ability: "Easy",
            budget: "Under $5", dietary: ["Dairy-free", "Vegetarian"], tone: .oat,
            ingredients: [
                Ingredient(name: "2 cups cooked rice"),
                Ingredient(name: "2 eggs"),
                Ingredient(name: "1 tbsp soy sauce"),
                Ingredient(name: "1 lime"),
                Ingredient(name: "1 tbsp olive oil"),
                Ingredient(name: "1 green onion"),
            ],
            sharedBy: "Mia, 1st year",
            quote: "Added lime to fried rice on a whim and never looked back.",
            cooked: 203,
            instructions: [
                "Heat oil in a wok over high heat.",
                "Scramble eggs, then push to one side. Add rice and soy sauce.",
                "Stir-fry together for 3 minutes until rice is hot and slightly crispy.",
                "Squeeze lime over the top and garnish with sliced green onions.",
            ],
            upvotes: 9, downvotes: 2, netVotes: 7
        ),
        Recipe(
            name: "Greek yogurt chicken marinade", meta: "30 min \u{00B7} Medium", cuisine: "Mediterranean", minutes: 30, ability: "Medium",
            budget: "$5\u{2013}$10", dietary: ["Gluten-free", "No nuts"], tone: .oat,
            ingredients: [
                Ingredient(name: "2 chicken breasts"),
                Ingredient(name: "\u{00BD} cup Greek yogurt"),
                Ingredient(name: "3 cloves garlic"),
                Ingredient(name: "1 lemon"),
                Ingredient(name: "1 tbsp olive oil"),
                Ingredient(name: "1 tsp cumin"),
                Ingredient(name: "Fresh parsley"),
            ],
            sharedBy: "Zara, 2nd year",
            quote: "Yogurt marinade makes the chicken so tender it falls apart.",
            cooked: 178,
            instructions: [
                "Mix yogurt, minced garlic, lemon juice, olive oil, cumin, salt and pepper.",
                "Coat the chicken in the marinade. Let sit for at least 15 minutes.",
                "Grill or pan-sear the chicken for 6\u{2013}7 minutes per side.",
                "Let rest 5 minutes, slice and serve with fresh parsley.",
            ],
            upvotes: 16, downvotes: 0, netVotes: 16
        ),
        Recipe(
            name: "Avocado lime rice bowl", meta: "15 min \u{00B7} Easy", cuisine: "Fresh", minutes: 15, ability: "Easy",
            budget: "Under $5", dietary: ["Vegetarian", "Vegan", "Gluten-free", "Dairy-free", "No nuts"], tone: .sage,
            ingredients: [
                Ingredient(name: "1 cup cooked rice"),
                Ingredient(name: "1 ripe avocado"),
                Ingredient(name: "1 lime"),
                Ingredient(name: "\u{00BD} can black beans"),
                Ingredient(name: "Handful cherry tomatoes"),
                Ingredient(name: "Fresh cilantro"),
            ],
            sharedBy: "Carlos, 1st year",
            quote: "My go-to girl dinner. Healthy, cheap, and actually delicious.",
            cooked: 456,
            instructions: [
                "Warm the rice and black beans separately.",
                "Slice the avocado and halve the cherry tomatoes.",
                "Build the bowl: rice, beans, avocado, tomatoes.",
                "Squeeze lime generously over everything. Add cilantro and salt.",
            ],
            upvotes: 35, downvotes: 2, netVotes: 33
        ),
        Recipe(
            name: "Garlic butter mushroom toast", meta: "10 min \u{00B7} Easy", cuisine: "Everyday", minutes: 10, ability: "Easy",
            budget: "Under $5", dietary: ["Vegetarian"], tone: .oat,
            ingredients: [
                Ingredient(name: "2 slices sourdough"),
                Ingredient(name: "3 cloves garlic"),
                Ingredient(name: "1 tbsp olive oil"),
                Ingredient(name: "1 cup mushrooms"),
                Ingredient(name: "1 tbsp butter"),
            ],
            sharedBy: "Will, 2nd year",
            quote: "When you want something fancy but only have 10 minutes.",
            cooked: 267,
            instructions: [
                "Slice mushrooms and mince garlic.",
                "Melt butter with olive oil, saut\u{00E9} mushrooms until golden (5 min).",
                "Add garlic and cook 1 more minute. Season with salt and pepper.",
                "Pile onto toasted sourdough. Finish with fresh thyme if you have it.",
            ],
            upvotes: 14, downvotes: 3, netVotes: 11
        ),
        Recipe(
            name: "Spicy black bean soup", meta: "25 min \u{00B7} Medium", cuisine: "Latin American", minutes: 25, ability: "Medium",
            budget: "Under $5", dietary: ["Vegetarian", "Vegan", "Gluten-free", "Dairy-free", "No nuts"], tone: .clay,
            ingredients: [
                Ingredient(name: "2 cans black beans"),
                Ingredient(name: "1 onion"),
                Ingredient(name: "3 cloves garlic"),
                Ingredient(name: "1 tbsp olive oil"),
                Ingredient(name: "1 lime"),
                Ingredient(name: "1 tsp cumin"),
                Ingredient(name: "1 jalape\u{00F1}o"),
            ],
            sharedBy: "Daniela, 3rd year",
            quote: "My abuela's recipe simplified for a dorm kitchen. Still hits.",
            cooked: 334,
            instructions: [
                "Dice the onion and mince the garlic. Seed and dice the jalape\u{00F1}o.",
                "Saut\u{00E9} onion in olive oil for 3 minutes. Add garlic, jalape\u{00F1}o, and cumin.",
                "Add beans (with liquid) and 1 cup water. Simmer 15 minutes.",
                "Blend half the soup for creaminess. Squeeze in lime juice. Serve hot.",
            ],
            upvotes: 22, downvotes: 5, netVotes: 17
        ),
    ]

    /// Curated public-domain recipes bundled for offline search and testing.
    static let recipes: [Recipe] = sampleRecipes + RecipeCatalog.recipes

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
