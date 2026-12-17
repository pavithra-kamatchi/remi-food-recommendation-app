import Combine
import Foundation

/// Single source of UI state, mirroring the React state in the Figma Make prototype.
/// Supports both offline mode (mock data) and online mode (backend API).
final class AppState: ObservableObject {
    @Published var tab: AppTab = .home
    @Published var filter: LocationFilter = .all
    /// The kitchen. A guest starts with the sample kitchen (so a demo has something
    /// to show); a signed-in account's items are loaded from the server. Every
    /// change re-runs the matching and the recommendations.
    @Published var items: [KitchenItem] = MockData.starterItems {
        didSet { updateRecommendations() }
    }
    @Published var sheet: ActiveSheet?
    @Published var scanType: ScanType?
    @Published var selectedItem: KitchenItem?
    @Published var selectedRecipe: Recipe?
    @Published var recipeStep: RecipeStep = .detail
    @Published var recipeSearch = ""
    @Published var activeRecipeFilter: RecipeFilterKind?
    @Published var recipeFilters = RecipeFilters()
    @Published var draftDietary: [String] = []
    @Published var groceryAdded = false
    @Published var groceryItems: [GroceryItem] = []
    @Published var newGroceryItem = ""
    @Published var cookedRecipes: [String] = []
    @Published var checkIn = CheckIn()
    @Published var form = ItemForm()

    // User preferences for recommendation engine
    @Published var userPreferences = UserPreferencesData() {
        didSet { if userPreferences != oldValue { updateRecommendations() } }
    }
    @Published var showingPreferencesEditor = false
    @Published var editingPreferenceType: String?

    // Community recipes
    @Published var communityRecipes: [CommunityRecipe] = [] {
        didSet { updateRecommendations() }
    }
    @Published var showingAddRecipe = false
    @Published var draftCommunityRecipe = CommunityRecipe(
        name: "", minutes: 15, ability: "Easy", cuisine: "",
        ingredients: [], instructions: [], dietary: [], budget: "Under $5",
        authorName: "", authorYear: "", quote: ""
    )
    @Published var draftIngredientText = ""
    @Published var draftInstructionText = ""

    // Recommendation scores (cached)
    @Published var recommendedRecipes: [RecommendationEngine.ScoredRecipe] = []
    /// What the current kitchen covers for every recipe, keyed by recipe id. Recomputed with the scores.
    @Published private(set) var recipeMatches: [String: RecipeMatch] = [:]
    /// Each recipe's position in the recommendation ranking, keyed by recipe id.
    private var recommendationRank: [String: Int] = [:]
    /// A finished recipe whose effect on the kitchen needs the user's confirmation.
    @Published var pendingCooking: CookingPlan?

    // MARK: Backend Integration

    /// Whether to use the backend API or run in offline mode with mock data.
    @Published var useBackend = false
    @Published var isLoggedIn = false
    @Published var currentUser: APIUser?
    @Published var showingLogin = false
    @Published var backendRecipes: [Recipe] = []

    /// Rating state for the currently selected recipe.
    @Published var currentRating: Double = 0

    /// Vote state for the currently selected recipe (from backend).
    @Published var currentUserVote: Int = 0  // +1 upvote, -1 downvote, 0 none

    /// The last item removed from the kitchen, kept briefly so it can be undone.
    struct RemovedItem {
        let item: KitchenItem
        let index: Int
    }

    @Published var recentlyRemoved: RemovedItem?
    private var undoTimer: DispatchWorkItem?

    /// Ids for things made on this device. Negative, so they never collide with an id the server assigned
    /// (an item keeps one only until the server has saved it).
    private var lastID = 0

    private func nextID() -> Int {
        lastID -= 1
        return lastID
    }

    init() {
        updateRecommendations()
        // Check if backend is available on startup
        Task {
            let available = await APIService.shared.checkAvailability()
            await MainActor.run {
                self.useBackend = available
                if available {
                    self.showingLogin = true
                }
            }
        }
    }

    // MARK: Auth

    func didLogin(user: APIUser) {
        currentUser = user
        isLoggedIn = true
        showingLogin = false
        // Sync preferences from backend
        userPreferences.dietaryRestrictions = user.dietary_restrictions
        userPreferences.cookingAbility = user.cooking_ability
        userPreferences.budgetPreference = user.budget_preference
        userPreferences.timeAvailable = user.time_available
        userPreferences.fitnessGoal = user.fitness_goal
        // Load data from backend
        syncFromBackend()
    }

    func skipLogin() {
        showingLogin = false
        useBackend = false
    }

    /// The signed-in account's first name (or username); nil for a guest.
    var displayFirstName: String? {
        guard let user = currentUser else { return nil }
        let first = user.first_name.trimmingCharacters(in: .whitespaces)
        return first.isEmpty ? user.username : first
    }

    /// Name for the Profile card: the account's name, or "Guest".
    var displayFullName: String {
        displayFirstName ?? "Guest"
    }

    /// The account's initial for the avatar; nil for a guest, who gets a person icon.
    var displayInitials: String? {
        displayFirstName.map { String($0.prefix(1)).uppercased() }
    }

    /// Why "Sign in" could not open the login screen (the server could not be reached), for the Profile screen.
    @Published var signInMessage: String?

    /// From the Profile screen after "Continue without an account" or signing out: checks the server again (it
    /// may have been started, or its address saved, since launch) and opens the login screen if it answers.
    func showSignIn() {
        signInMessage = nil
        Task {
            let available = await APIService.shared.checkAvailability()
            await MainActor.run {
                self.useBackend = available
                if available {
                    self.showingLogin = true
                } else {
                    self.signInMessage = "Couldn't reach the Remmi server. Start it on your Mac (python -m api --host 0.0.0.0) and check the address saved on the scan screen."
                }
            }
        }
    }

    /// Signs out: forgets the login token and the account's data on this device, and shows the login screen.
    /// Everything saved to the account stays on the server.
    func logout() {
        Task { await APIService.shared.logout() }
        currentUser = nil
        isLoggedIn = false
        currentRating = 0
        signInMessage = nil
        showingLogin = true
        items = MockData.starterItems
        backendRecipes = []
        groceryItems = []
    }

    /// Sync inventory, recipes, and grocery list from the backend.
    func syncFromBackend() {
        guard useBackend, isLoggedIn else { return }

        Task {
            // Load items
            if let apiItems = try? await APIService.shared.getItems() {
                await MainActor.run {
                    self.items = apiItems.map { $0.toKitchenItem() }
                    self.updateRecommendations()
                }
            }

            // Load grocery list
            if let apiGrocery = try? await APIService.shared.getGroceryList() {
                await MainActor.run {
                    self.groceryItems = apiGrocery.map {
                        GroceryItem(id: $0.id, name: $0.name, source: $0.source, checked: $0.checked)
                    }
                }
            }
        }
    }

    // MARK: Rating

    func rateCurrentRecipe(score: Double) {
        guard let recipe = selectedRecipe, useBackend, isLoggedIn else { return }
        currentRating = score

        // The app and the backend share recipe ids, so ratings and community rankings refer to the
        // same recipe even when two recipes have the same name.
        Task {
            if let backendID = await Self.backendRecipeID(for: recipe) {
                _ = try? await APIService.shared.rateRecipe(recipeId: backendID, score: score, cooked: false)
            }
        }
    }

    /// The backend's id for `recipe`, found by the id the app and the backend share (never by name).
    private static func backendRecipeID(for recipe: Recipe) async -> Int? {
        if recipe.id.hasPrefix("backend:") {
            return Int(recipe.id.dropFirst("backend:".count))
        }
        return try? await APIService.shared.getRecipe(key: recipe.id).id
    }

    // MARK: Backend Inventory Sync

    // A signed-in kitchen lives on the server. Each change is made here first, so the screen updates at once,
    // then sent to the server. The kitchen is never reloaded after a change: a reload that came back before
    // the server had the change would undo it on screen. A guest's kitchen stays on the device.

    private var savesToServer: Bool { useBackend && isLoggedIn }

    /// Saves items just added here, then gives each the id the server assigned, so later changes reach it.
    private func saveNewItems(_ added: [KitchenItem]) {
        guard savesToServer, !added.isEmpty else { return }
        let requests = added.map {
            ItemCreateRequest(name: $0.name, quantity: $0.quantity, location: $0.location.rawValue.lowercased(),
                              days_left: $0.daysLeft)
        }
        Task { @MainActor in
            do {
                let saved = try await APIService.shared.bulkCreateItems(requests)
                var updated = self.items
                for (local, server) in zip(added, saved) {
                    if let index = updated.firstIndex(where: { $0.id == local.id }) {
                        let item = updated[index]
                        var renumbered = KitchenItem(id: server.id, name: item.name, quantity: item.quantity,
                                                     location: item.location, daysLeft: item.daysLeft, added: item.added)
                        renumbered.expirationDate = item.expirationDate
                        renumbered.addedDate = item.addedDate
                        updated[index] = renumbered
                    } else {
                        // Removed here while it was being saved: remove the saved copy too.
                        try? await APIService.shared.deleteItem(id: server.id)
                    }
                }
                self.items = updated
            } catch {
                print("[Remmi] Could not save new kitchen items: \(error)")
            }
        }
    }

    private func deleteItemsOnServer(ids: [Int]) {
        // A negative id was never saved (or is still being saved, and `saveNewItems` removes it then).
        let saved = ids.filter { $0 > 0 }
        guard savesToServer, !saved.isEmpty else { return }
        Task {
            for id in saved { try? await APIService.shared.deleteItem(id: id) }
        }
    }

    private func updateQuantitiesOnServer(_ changes: [(id: Int, quantity: String)]) {
        guard savesToServer, !changes.isEmpty else { return }
        Task {
            for change in changes {
                do {
                    _ = try await APIService.shared.updateItem(id: change.id, ItemUpdateRequest(quantity: change.quantity))
                } catch {
                    print("[Remmi] Could not update kitchen item \(change.id): \(error)")
                }
            }
        }
    }

    // MARK: Derived data

    var useSoon: [KitchenItem] { items.filter { $0.daysLeft <= 3 } }

    var filteredItems: [KitchenItem] { items.filter { filter.matches($0.location) } }

    var filteredUseSoon: [KitchenItem] { useSoon.filter { filter.matches($0.location) } }

    var filteredStored: [KitchenItem] { filteredItems.filter { $0.daysLeft > 3 } }

    /// All recipes including community-submitted ones converted to Recipe format.
    var allRecipes: [Recipe] {
        MockData.recipes + communityRecipes.map { $0.toRecipe() }
    }

    /// Recipes matching the search and filters, best recommendation first. Recipes the engine leaves out
    /// (they conflict with the profile's dietary restrictions) follow, by name, then id.
    var filteredRecipes: [Recipe] {
        let query = recipeSearch.lowercased()
        return allRecipes.filter { recipe in
            (query.isEmpty || recipe.name.lowercased().contains(query))
                && Self.timeMatches(recipe.minutes, filter: recipeFilters.time)
                && (recipeFilters.ability == "Any" || recipe.ability == recipeFilters.ability)
                && (recipeFilters.budget == "Any" || recipe.budget == recipeFilters.budget)
                && recipeFilters.dietary.allSatisfy { recipe.dietary.contains($0) }
        }
        .sorted { a, b in
            let rankA = recommendationRank[a.id] ?? .max, rankB = recommendationRank[b.id] ?? .max
            if rankA != rankB { return rankA < rankB }
            let nameA = a.name.lowercased(), nameB = b.name.lowercased()
            if nameA != nameB { return nameA < nameB }
            return a.id < b.id
        }
    }

    var uncheckedGroceryCount: Int { groceryItems.filter { !$0.checked }.count }

    var isOverlayPresented: Bool { sheet != nil || activeRecipeFilter != nil }

    /// Top recipe recommendations based on current inventory and preferences: only recipes that use
    /// something actually in the kitchen.
    var topRecommendations: [Recipe] {
        Array(recommendedRecipes.filter { $0.match.kitchenMatchedCount > 0 }.prefix(2).map(\.recipe))
    }

    /// What the current kitchen covers for `recipe`.
    func recipeMatch(for recipe: Recipe) -> RecipeMatch {
        recipeMatches[recipe.id] ?? RecipeAvailability.match(recipe: recipe, inventory: items)
    }

    /// A time filter keeps only recipes whose time is known to fit; a recipe without a stated time
    /// passes only "Any time".
    static func timeMatches(_ minutes: Int?, filter: String) -> Bool {
        if filter == "Any time" { return true }
        guard let minutes else { return false }
        switch filter {
        case "Under 15 min": return minutes < 15
        case "Over 1 hour": return minutes > 60
        default:
            let limits = ["20 min": 20, "25 minutes": 25, "30 min": 30, "45 min": 45, "1 hour": 60]
            return minutes <= (limits[filter] ?? .max)
        }
    }

    func isCooked(_ recipe: Recipe) -> Bool { cookedRecipes.contains(recipe.name) }

    // MARK: Recommendations

    /// Re-runs the matching and the recommendation engine with the current inventory and preferences.
    /// Called automatically whenever the kitchen, the preferences or the community recipes change.
    func updateRecommendations() {
        let recipes = allRecipes
        var matches: [String: RecipeMatch] = [:]
        for recipe in recipes where matches[recipe.id] == nil {
            matches[recipe.id] = RecipeAvailability.match(recipe: recipe, inventory: items)
        }
        let ranked = RecommendationEngine.recommend(
            recipes: recipes,
            inventory: items,
            preferences: userPreferences.toEnginePreferences(),
            matches: matches
        )
        var rank: [String: Int] = [:]
        for (index, scored) in ranked.enumerated() where rank[scored.recipe.id] == nil {
            rank[scored.recipe.id] = index
        }
        recipeMatches = matches
        recommendationRank = rank
        recommendedRecipes = ranked
    }

    // MARK: Navigation

    func select(_ tab: AppTab) {
        self.tab = tab
    }

    func showAllKitchenItems() {
        filter = .all
        tab = .kitchen
    }

    func present(_ sheet: ActiveSheet) {
        self.sheet = sheet
    }

    func dismissSheet() {
        sheet = nil
        scanType = nil
    }

    func goToRecipes() {
        sheet = nil
        tab = .recipes
    }

    // MARK: Kitchen

    func openItem(_ item: KitchenItem) {
        selectedItem = item
        sheet = .item
    }

    func removeSelectedItem() {
        guard let selectedItem else { return }
        sheet = nil
        removeItem(selectedItem)
    }

    /// Removes an item and offers a short-lived undo.
    func removeItem(_ item: KitchenItem) {
        guard let index = items.firstIndex(where: { $0.id == item.id }) else { return }
        items.remove(at: index)
        recentlyRemoved = RemovedItem(item: item, index: index)
        deleteItemsOnServer(ids: [item.id])

        undoTimer?.cancel()
        let timer = DispatchWorkItem { [weak self] in self?.recentlyRemoved = nil }
        undoTimer = timer
        DispatchQueue.main.asyncAfter(deadline: .now() + 4, execute: timer)
    }

    /// Puts the most recently removed item back where it was.
    func undoRemove() {
        guard let removed = recentlyRemoved else { return }
        undoTimer?.cancel()
        items.insert(removed.item, at: min(removed.index, items.count))
        recentlyRemoved = nil
        // The server copy was deleted with it: save it again (it gets a new id there).
        saveNewItems([removed.item])
    }

    /// Saves changes made to an item from its detail sheet: its name, amount, storage or expiry date.
    func updateItem(id: Int, name: String, quantity: String, location: StorageLocation, expires: Date) {
        guard let index = items.firstIndex(where: { $0.id == id }) else { return }
        let calendar = Calendar.current
        let days = calendar.dateComponents([.day], from: calendar.startOfDay(for: Date()),
                                           to: calendar.startOfDay(for: expires)).day ?? 0
        var item = items[index]
        item.name = name
        item.quantity = quantity
        item.location = location
        item.daysLeft = days
        item.expirationDate = calendar.startOfDay(for: expires)
        items[index] = item
        selectedItem = item

        guard savesToServer, id > 0 else { return }
        let formatter = DateFormatter()
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyy-MM-dd"
        let update = ItemUpdateRequest(name: name, quantity: quantity, location: location.rawValue.lowercased(),
                                       expiration_date: formatter.string(from: expires))
        Task {
            do {
                _ = try await APIService.shared.updateItem(id: id, update)
            } catch {
                print("[Remmi] Could not update kitchen item \(id): \(error)")
            }
        }
    }

    func addManualItem() {
        let name = form.name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty else { return }
        let quantity = form.quantity.trimmingCharacters(in: .whitespacesAndNewlines)
        let item = KitchenItem(
            id: nextID(),
            name: name,
            quantity: quantity.isEmpty ? "1 item" : quantity,
            location: form.location,
            daysLeft: max(1, form.daysLeft),
            added: "Today"
        )
        items.append(item)
        form = ItemForm()
        sheet = nil
        tab = .kitchen
        saveNewItems([item])
    }

    func importScan() {
        guard let scanType else { return }
        let scanned = MockData.scanResults(for: scanType).map {
            KitchenItem(id: nextID(), name: $0.name, quantity: $0.quantity, location: $0.location, daysLeft: $0.daysLeft, added: "Today")
        }
        items.append(contentsOf: scanned)
        self.scanType = nil
        sheet = nil
        tab = .kitchen
        saveNewItems(scanned)
    }

    /// Import results from the real OCR scanner or edited scan items.
    func importScanResults(_ results: [ScanResult]) {
        let scanned = results.map {
            KitchenItem(id: nextID(), name: $0.name, quantity: $0.quantity, location: $0.location, daysLeft: $0.daysLeft, added: "Today")
        }
        items.append(contentsOf: scanned)
        scanType = nil
        sheet = nil
        tab = .kitchen
        saveNewItems(scanned)
    }

    // MARK: Recipes

    func openRecipe(_ recipe: Recipe) {
        selectedRecipe = recipe
        recipeStep = .detail
        groceryAdded = false
        currentUserVote = 0
    }

    func closeRecipe() {
        selectedRecipe = nil
    }

    func markCooked(_ recipe: Recipe) {
        if !cookedRecipes.contains(recipe.name) {
            cookedRecipes.append(recipe.name)
        }
    }

    /// "Done" after the instructions: takes what the recipe used out of the kitchen. Known amounts are
    /// subtracted (an item is removed only when used up). If the amount used from any item cannot be worked
    /// out, nothing changes until the user confirms (`confirmCooking`).
    func finishCooking(_ recipe: Recipe) {
        let plan = RecipeAvailability.cookingPlan(recipe: recipe, inventory: items)
        if plan.unsure.isEmpty {
            completeCooking(recipe, plan: plan, removeUnsure: false)
        } else {
            pendingCooking = plan
        }
    }

    /// The user's answer for items whose used amount is uncertain: keep them as they are, or remove them.
    func confirmCooking(removeUnsure: Bool) {
        guard let plan = pendingCooking else { return }
        pendingCooking = nil
        guard let recipe = allRecipes.first(where: { $0.id == plan.recipeID }) ?? selectedRecipe else { return }
        completeCooking(recipe, plan: plan, removeUnsure: removeUnsure)
    }

    func cancelCooking() {
        pendingCooking = nil
    }

    private func completeCooking(_ recipe: Recipe, plan: CookingPlan, removeUnsure: Bool) {
        markCooked(recipe)
        apply(plan, removeUnsure: removeUnsure)
        selectedRecipe = nil
    }

    /// Applies a cooking plan in one change to `items`, so the recommendations update once, and makes the
    /// same changes on the server for a signed-in kitchen.
    func apply(_ plan: CookingPlan, removeUnsure: Bool) {
        var updated = items
        var newQuantities: [(id: Int, quantity: String)] = []
        var removedIDs: [Int] = []
        for change in plan.changes {
            guard let index = updated.firstIndex(where: { $0.id == change.itemID }) else { continue }
            if let quantity = change.newQuantity {
                updated[index].quantity = quantity
                if change.itemID > 0 { newQuantities.append((change.itemID, quantity)) }
            } else {
                updated.remove(at: index)
                removedIDs.append(change.itemID)
            }
        }
        if removeUnsure {
            let ids = Set(plan.unsure.map(\.itemID))
            removedIDs += updated.filter { ids.contains($0.id) }.map(\.id)
            updated.removeAll { ids.contains($0.id) }
        }
        items = updated
        updateQuantitiesOnServer(newQuantities)
        deleteItemsOnServer(ids: removedIDs)
    }

    /// Adds what the open recipe still needs (missing, or not enough in the kitchen) to the grocery list.
    func addMissingToGroceryList() {
        guard let recipe = selectedRecipe else { return }
        var existing = Set(groceryItems.map { $0.name.lowercased() })
        var additions: [GroceryItem] = []
        for line in recipeMatch(for: recipe).linesToBuy where existing.insert(line.ingredient.name.lowercased()).inserted {
            additions.append(GroceryItem(id: nextID(), name: line.ingredient.name, source: recipe.name, checked: false))
        }
        groceryItems.append(contentsOf: additions)
        groceryAdded = true
    }

    func viewGroceryListFromRecipe() {
        selectedRecipe = nil
        tab = .grocery
    }

    func openRecipeFilter(_ kind: RecipeFilterKind) {
        if kind == .dietary { draftDietary = recipeFilters.dietary }
        activeRecipeFilter = kind
    }

    func isFilterOptionSelected(_ option: String, for kind: RecipeFilterKind) -> Bool {
        switch kind {
        case .dietary: option == "None" ? draftDietary.isEmpty : draftDietary.contains(option)
        default: recipeFilters.value(for: kind) == option
        }
    }

    func chooseFilterOption(_ option: String, for kind: RecipeFilterKind) {
        switch kind {
        case .dietary:
            if option == "None" {
                draftDietary = []
            } else if draftDietary.contains(option) {
                draftDietary.removeAll { $0 == option }
            } else {
                draftDietary.append(option)
            }
        case .time:
            recipeFilters.time = option
            activeRecipeFilter = nil
        case .ability:
            recipeFilters.ability = option
            activeRecipeFilter = nil
        case .budget:
            recipeFilters.budget = option
            activeRecipeFilter = nil
        }
    }

    func applyDietaryFilter() {
        recipeFilters.dietary = draftDietary
        activeRecipeFilter = nil
    }

    func dismissRecipeFilter() {
        activeRecipeFilter = nil
    }

    // MARK: Grocery

    func addGroceryItem() {
        let name = newGroceryItem.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty else { return }
        groceryItems.append(GroceryItem(id: nextID(), name: name, source: "Added manually", checked: false))
        newGroceryItem = ""
    }

    func toggleGroceryItem(_ id: Int) {
        guard let index = groceryItems.firstIndex(where: { $0.id == id }) else { return }
        groceryItems[index].checked.toggle()
    }

    func removeGroceryItem(_ id: Int) {
        groceryItems.removeAll { $0.id == id }
    }

    func clearCompletedGroceries() {
        groceryItems.removeAll { $0.checked }
    }

    // MARK: User Preferences

    func savePreferences() {
        showingPreferencesEditor = false
    }

    func toggleDietaryRestriction(_ restriction: String) {
        if userPreferences.dietaryRestrictions.contains(restriction) {
            userPreferences.dietaryRestrictions.removeAll { $0 == restriction }
        } else {
            userPreferences.dietaryRestrictions.append(restriction)
        }
    }

    // MARK: Voting

    func voteOnRecipe(_ recipe: Recipe, value: Int) {
        // Toggle: if already voted the same way, remove it
        let newValue = currentUserVote == value ? 0 : value
        currentUserVote = newValue

        guard useBackend, isLoggedIn else { return }
        Task {
            if let backendID = await Self.backendRecipeID(for: recipe) {
                _ = try? await APIService.shared.castVote(recipeId: backendID, value: newValue)
            }
        }
    }

    func upvoteRecipe(_ recipe: Recipe) {
        voteOnRecipe(recipe, value: 1)
    }

    func downvoteRecipe(_ recipe: Recipe) {
        voteOnRecipe(recipe, value: -1)
    }

    // MARK: Community Recipes

    func submitCommunityRecipe() {
        guard !draftCommunityRecipe.name.isEmpty else { return }
        communityRecipes.append(draftCommunityRecipe)
        draftCommunityRecipe = CommunityRecipe(
            name: "", minutes: 15, ability: "Easy", cuisine: "",
            ingredients: [], instructions: [], dietary: [], budget: "Under $5",
            authorName: "", authorYear: "", quote: ""
        )
        draftIngredientText = ""
        draftInstructionText = ""
        showingAddRecipe = false
    }

    func addDraftIngredient() {
        let text = draftIngredientText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        draftCommunityRecipe.ingredients.append(text)
        draftIngredientText = ""
    }

    func addDraftInstruction() {
        let text = draftInstructionText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        draftCommunityRecipe.instructions.append(text)
        draftInstructionText = ""
    }

    func removeDraftIngredient(at index: Int) {
        guard draftCommunityRecipe.ingredients.indices.contains(index) else { return }
        draftCommunityRecipe.ingredients.remove(at: index)
    }

    func removeDraftInstruction(at index: Int) {
        guard draftCommunityRecipe.instructions.indices.contains(index) else { return }
        draftCommunityRecipe.instructions.remove(at: index)
    }
}

// MARK: - CommunityRecipe → Recipe conversion

extension CommunityRecipe {
    /// Deterministic tone based on name hash so it doesn't change on re-render.
    static func toneForName(_ name: String) -> RecipeTone {
        let tones: [RecipeTone] = [.sage, .oat, .clay]
        let hash = abs(name.hashValue)
        return tones[hash % tones.count]
    }

    func toRecipe() -> Recipe {
        let inventoryIngredients = ingredients.map { Ingredient(name: $0) }

        return Recipe(
            name: name,
            meta: "\(minutes) min \u{00B7} \(ability)",
            cuisine: cuisine.isEmpty ? "Student recipe" : cuisine,
            minutes: minutes,
            ability: ability,
            budget: budget,
            dietary: dietary,
            tone: Self.toneForName(name),
            ingredients: inventoryIngredients,
            sharedBy: "\(authorName)\(authorYear.isEmpty ? "" : ", \(authorYear)")",
            quote: quote.isEmpty ? "A recipe shared by a fellow student." : quote,
            cooked: 0,
            instructions: instructions,
            key: "community:\(id.uuidString)"
        )
    }
}
