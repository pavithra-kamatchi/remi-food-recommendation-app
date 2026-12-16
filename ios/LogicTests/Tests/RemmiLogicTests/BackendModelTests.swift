import XCTest
@testable import RemmiLogic

/// Recipes from the accounts backend (`GET /recipes`) become ordinary app recipes: availability comes from the
/// kitchen through the same matcher, never stored on the recipe, and the id and look are stable across launches.
final class BackendModelTests: XCTestCase {

    private let json = """
    {"id": 7, "name": "Spinach omelette", "cuisine": "Breakfast", "minutes": 10, "ability": "Easy",
     "budget": "Under $5", "dietary": ["Vegetarian"], "ingredients": ["2 eggs", "1 cup spinach", "1 pinch salt"],
     "instructions": ["Whisk.", "Cook."], "source": "default", "author_name": null, "author_year": null,
     "quote": null, "avg_rating": 4.5, "times_cooked": 3, "created_at": "2026-12-15T00:00:00"}
    """

    func testBackendRecipeUsesTheKitchenForAvailability() throws {
        let recipe = try JSONDecoder().decode(APIRecipe.self, from: Data(json.utf8)).toRecipe()
        XCTAssertEqual(recipe.id, "backend:7")
        XCTAssertEqual(recipe.ingredients.map(\.name), ["2 eggs", "1 cup spinach", "1 pinch salt"])

        let empty = RecipeAvailability.match(recipe: recipe, inventory: [])
        XCTAssertEqual(empty.kitchenMatchedCount, 0)
        let kitchen = [makeItem(1, "Eggs", "6"), makeItem(2, "Spinach", "1 bag")]
        let stocked = RecipeAvailability.match(recipe: recipe, inventory: kitchen)
        XCTAssertEqual(stocked.lines.map(\.status), [.have, .uncertain, .missing])  // no salt in the kitchen
    }

    func testBackendRecipeLooksTheSameEveryTime() throws {
        let a = try JSONDecoder().decode(APIRecipe.self, from: Data(json.utf8)).toRecipe()
        let b = try JSONDecoder().decode(APIRecipe.self, from: Data(json.utf8)).toRecipe()
        XCTAssertEqual(a, b)
    }

    /// A catalog recipe from the backend keeps the key the app uses, and unknown facts stay unknown.
    func testBackendCatalogRecipeKeepsTheSharedKey() throws {
        let catalog = """
        {"id": 40, "key": "mealdb:53077", "name": "Cabbage Soup (Shchi)", "cuisine": "Russian", "minutes": null,
         "ability": null, "budget": null, "dietary": ["Vegetarian"], "ingredients": ["3 tbs Unsalted Butter"],
         "instructions": ["Melt the butter."], "source": "catalog",
         "image_url": "https://www.themealdb.com/images/media/meals/60oc3k1699009846.jpg",
         "author_name": "TheMealDB", "author_year": null, "quote": null, "avg_rating": null, "times_cooked": 0,
         "created_at": "2026-12-15T00:00:00"}
        """
        let recipe = try JSONDecoder().decode(APIRecipe.self, from: Data(catalog.utf8)).toRecipe()
        XCTAssertEqual(recipe.id, "mealdb:53077")
        XCTAssertNil(recipe.minutes)
        XCTAssertEqual(recipe.meta, "")
        XCTAssertNotNil(recipe.imageURL)
    }
}

/// Signing out forgets the account on this device and returns to the sign-in screen.
final class SignOutTests: XCTestCase {
    func testSignOutClearsTheAccountAndShowsLogin() throws {
        let state = AppState()
        let user = try JSONDecoder().decode(APIUser.self, from: Data("""
        {"id": 1, "email": "t@example.com", "username": "tester", "first_name": "Tess",
         "dietary_restrictions": [], "cooking_ability": "Easy", "budget_preference": "Any",
         "time_available": 30, "fitness_goal": "None"}
        """.utf8))
        state.didLogin(user: user)
        state.items = [makeItem(1, "Spinach", "1 bag")]
        state.groceryItems = [GroceryItem(id: 1, name: "Milk", source: "Manual", checked: false)]
        XCTAssertTrue(state.isLoggedIn)
        XCTAssertEqual(state.displayFirstName, "Tess")
        XCTAssertEqual(state.displayInitials, "T")

        state.logout()

        XCTAssertFalse(state.isLoggedIn)
        XCTAssertNil(state.currentUser)
        XCTAssertTrue(state.showingLogin)
        XCTAssertTrue(state.groceryItems.isEmpty)
        XCTAssertEqual(state.items.map(\.id), MockData.starterItems.map(\.id), "a signed-out guest gets the sample kitchen")
        XCTAssertNil(state.signInMessage)
        XCTAssertNil(state.displayFirstName)
        XCTAssertNil(state.displayInitials)
        XCTAssertEqual(state.displayFullName, "Guest")
    }
}
