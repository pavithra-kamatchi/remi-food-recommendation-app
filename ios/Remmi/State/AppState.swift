import Combine
import Foundation

/// Single source of UI state, mirroring the React state in the Figma Make prototype.
final class AppState: ObservableObject {
    @Published var tab: AppTab = .kitchen
    @Published var filter: LocationFilter = .all
    @Published var items: [KitchenItem] = MockData.starterItems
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
    @Published var editingCheckIn = false
    @Published var checkIn = CheckIn()
    @Published var form = ItemForm()

    private var lastID = 1_000

    private func nextID() -> Int {
        lastID += 1
        return lastID
    }

    // MARK: Derived data

    var useSoon: [KitchenItem] { items.filter { $0.daysLeft <= 3 } }

    var filteredItems: [KitchenItem] { items.filter { filter.matches($0.location) } }

    var filteredUseSoon: [KitchenItem] { useSoon.filter { filter.matches($0.location) } }

    var filteredStored: [KitchenItem] { filteredItems.filter { $0.daysLeft > 3 } }

    var filteredRecipes: [Recipe] {
        let query = recipeSearch.lowercased()
        return MockData.recipes.filter { recipe in
            (query.isEmpty || recipe.name.lowercased().contains(query))
                && timeMatches(recipe.minutes)
                && (recipeFilters.ability == "Any" || recipe.ability == recipeFilters.ability)
                && (recipeFilters.budget == "Any" || recipe.budget == recipeFilters.budget)
                && recipeFilters.dietary.allSatisfy { recipe.dietary.contains($0) }
        }
    }

    var uncheckedGroceryCount: Int { groceryItems.filter { !$0.checked }.count }

    var isOverlayPresented: Bool { sheet != nil || activeRecipeFilter != nil }

    private func timeMatches(_ minutes: Int) -> Bool {
        switch recipeFilters.time {
        case "Any time": return true
        case "Under 15 min": return minutes < 15
        case "Over 1 hour": return minutes > 60
        default:
            let limits = ["20 min": 20, "25 minutes": 25, "30 min": 30, "45 min": 45, "1 hour": 60]
            return minutes <= (limits[recipeFilters.time] ?? .max)
        }
    }

    func isCooked(_ recipe: Recipe) -> Bool { cookedRecipes.contains(recipe.name) }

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
        items.removeAll { $0.id == selectedItem.id }
        sheet = nil
    }

    func addManualItem() {
        let name = form.name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty else { return }
        let quantity = form.quantity.trimmingCharacters(in: .whitespacesAndNewlines)
        items.append(KitchenItem(
            id: nextID(),
            name: name,
            quantity: quantity.isEmpty ? "1 item" : quantity,
            location: form.location,
            daysLeft: max(1, form.daysLeft),
            added: "Today"
        ))
        form = ItemForm()
        sheet = nil
        tab = .kitchen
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
    }

    // MARK: Recipes

    func openRecipe(_ recipe: Recipe) {
        selectedRecipe = recipe
        recipeStep = .detail
        groceryAdded = false
    }

    func closeRecipe() {
        selectedRecipe = nil
    }

    func markCooked(_ recipe: Recipe) {
        if !cookedRecipes.contains(recipe.name) {
            cookedRecipes.append(recipe.name)
        }
    }

    func finishCooking(_ recipe: Recipe) {
        markCooked(recipe)
        selectedRecipe = nil
    }

    func addMissingToGroceryList() {
        guard let recipe = selectedRecipe else { return }
        let existing = Set(groceryItems.map { $0.name.lowercased() })
        let additions = recipe.ingredients
            .filter { !$0.available && !existing.contains($0.name.lowercased()) }
            .map { GroceryItem(id: nextID(), name: $0.name, source: recipe.name, checked: false) }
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
}
