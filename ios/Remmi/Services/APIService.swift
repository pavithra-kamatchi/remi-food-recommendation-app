import Foundation

/// Async networking layer for the Remmi backend API.
/// Falls back gracefully when the backend is unavailable (offline mode).
actor APIService {
    static let shared = APIService()

    /// Set only by `setBaseURL`; otherwise the server address the scan screen saved (one server serves scanning,
    /// accounts, inventory and recipes), or the simulator's default.
    private var overrideURL: String?
    private var token: String?
    private var _isAvailable: Bool?

    private var baseURL: String {
        var text = (overrideURL ?? UserDefaults.standard.string(forKey: "remmiServerURL") ?? Self.simulatorDefault)
            .trimmingCharacters(in: .whitespacesAndNewlines)
        if !text.isEmpty, !text.contains("://") { text = "http://" + text }
        while text.hasSuffix("/") { text.removeLast() }
        return text
    }

    /// Same default as the scan screen's (`ReceiptScanAPI.defaultServerURL`): the Mac itself on the simulator.
    private static var simulatorDefault: String {
        #if targetEnvironment(simulator)
        return "http://127.0.0.1:8000"
        #else
        return ""
        #endif
    }

    // MARK: - Configuration

    func setBaseURL(_ url: String) {
        overrideURL = url
        _isAvailable = nil
    }

    func setToken(_ token: String?) {
        self.token = token
    }

    var isAuthenticated: Bool { token != nil }

    /// Check if the backend is reachable.
    func checkAvailability() async -> Bool {
        do {
            // Only "status" is read: the server's health reply also carries booleans and nulls.
            let health: HealthResponse = try await request("GET", "/health")
            guard health.status == "ok" else { throw APIError.invalidResponse }
            _isAvailable = true
            return true
        } catch {
            _isAvailable = false
            return false
        }
    }

    var isAvailable: Bool { _isAvailable ?? false }

    // MARK: - Auth

    func register(email: String, username: String, password: String, firstName: String) async throws -> AuthResponse {
        let body = RegisterRequest(email: email, username: username, password: password, first_name: firstName)
        let response: AuthResponse = try await request("POST", "/auth/register", body: body)
        token = response.access_token
        return response
    }

    func login(email: String, password: String) async throws -> AuthResponse {
        let body = LoginRequest(email: email, password: password)
        let response: AuthResponse = try await request("POST", "/auth/login", body: body)
        token = response.access_token
        return response
    }

    func logout() {
        token = nil
    }

    // MARK: - User Profile

    func getProfile() async throws -> ProfileResponse {
        try await request("GET", "/users/me")
    }

    func updatePreferences(_ prefs: PreferencesUpdateRequest) async throws -> APIUser {
        try await request("PUT", "/users/me/preferences", body: prefs)
    }

    // MARK: - Kitchen Items

    func getItems(location: String? = nil) async throws -> [APIItem] {
        var path = "/items"
        if let loc = location { path += "?location=\(loc)" }
        return try await request("GET", path)
    }

    func createItem(_ item: ItemCreateRequest) async throws -> APIItem {
        try await request("POST", "/items", body: item)
    }

    func bulkCreateItems(_ items: [ItemCreateRequest]) async throws -> [APIItem] {
        let body = BulkItemRequest(items: items)
        return try await request("POST", "/items/bulk", body: body)
    }

    func updateItem(id: Int, _ update: ItemUpdateRequest) async throws -> APIItem {
        try await request("PUT", "/items/\(id)", body: update)
    }

    func deleteItem(id: Int) async throws {
        let _: EmptyResponse? = try? await request("DELETE", "/items/\(id)")
    }

    // MARK: - Scanning

    func scanReceipt(imageData: Data) async throws -> [APIScanItem] {
        try await uploadImage("/scan/receipt", data: imageData, filename: "receipt.jpg")
    }

    func scanFridge(imageData: Data) async throws -> [APIScanItem] {
        try await uploadImage("/scan/fridge", data: imageData, filename: "fridge.jpg")
    }

    // MARK: - Recipes

    func getRecipes(query: String? = nil, filters: RecipeFilterParams? = nil) async throws -> [APIRecipe] {
        var params: [String] = []
        if let q = query, !q.isEmpty { params.append("q=\(q)") }
        if let f = filters {
            if f.ability != "Any" { params.append("ability=\(f.ability)") }
            if f.budget != "Any" { params.append("budget=\(f.budget)") }
            if let max = f.maxMinutes { params.append("max_minutes=\(max)") }
            if let d = f.dietary, !d.isEmpty { params.append("dietary=\(d.joined(separator: ","))") }
        }
        let path = params.isEmpty ? "/recipes" : "/recipes?\(params.joined(separator: "&"))"
        return try await request("GET", path)
    }

    /// The backend's copy of a recipe, found by the id the app and the backend share (`Recipe.id`).
    func getRecipe(key: String) async throws -> APIRecipe {
        let encoded = key.addingPercentEncoding(withAllowedCharacters: .alphanumerics) ?? key
        return try await request("GET", "/recipes/by-key?key=\(encoded)")
    }

    func getCommunityRecipes() async throws -> [APIRecipe] {
        try await request("GET", "/recipes/community")
    }

    func submitRecipe(_ recipe: CommunityRecipeRequest) async throws -> APIRecipe {
        try await request("POST", "/recipes", body: recipe)
    }

    // MARK: - Recommendations

    func getRecommendations(limit: Int = 20) async throws -> [APIRecommendation] {
        try await request("GET", "/recommendations?limit=\(limit)")
    }

    // MARK: - Ratings

    func rateRecipe(recipeId: Int, score: Double, cooked: Bool) async throws -> APIRating {
        let body = RatingRequest(recipe_id: recipeId, score: score, cooked: cooked)
        return try await request("POST", "/ratings", body: body)
    }

    func getMyRatings() async throws -> [APIRating] {
        try await request("GET", "/ratings/me")
    }

    // MARK: - Votes

    func castVote(recipeId: Int, value: Int) async throws -> APIVote {
        let body = VoteRequest(recipe_id: recipeId, value: value)
        return try await request("POST", "/votes", body: body)
    }

    func getRecipeVotes(recipeId: Int) async throws -> APIVoteSummary {
        try await request("GET", "/votes/recipe/\(recipeId)")
    }

    // MARK: - Grocery

    func getGroceryList() async throws -> [APIGroceryItem] {
        try await request("GET", "/grocery")
    }

    func addGroceryItem(name: String, source: String) async throws -> APIGroceryItem {
        let body = GroceryCreateRequest(name: name, source: source)
        return try await request("POST", "/grocery", body: body)
    }

    func toggleGroceryItem(id: Int) async throws -> APIGroceryItem {
        try await request("PUT", "/grocery/\(id)/toggle")
    }

    func deleteGroceryItem(id: Int) async throws {
        let _: EmptyResponse? = try? await request("DELETE", "/grocery/\(id)")
    }

    func addGroceryFromRecipe(recipeId: Int) async throws -> [APIGroceryItem] {
        try await request("POST", "/grocery/from-recipe/\(recipeId)")
    }

    // MARK: - Networking Helpers

    private func request<T: Decodable>(_ method: String, _ path: String, body: Encodable? = nil) async throws -> T {
        guard let url = URL(string: baseURL + path) else {
            throw APIError.invalidURL
        }

        var req = URLRequest(url: url)
        req.httpMethod = method
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")

        if let token {
            req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }

        if let body {
            req.httpBody = try JSONEncoder().encode(body)
        }

        let (data, response) = try await URLSession.shared.data(for: req)

        guard let httpResponse = response as? HTTPURLResponse else {
            throw APIError.invalidResponse
        }

        if httpResponse.statusCode == 204 {
            // No content response - return empty
            if let empty = EmptyResponse() as? T {
                return empty
            }
            throw APIError.noContent
        }

        guard (200...299).contains(httpResponse.statusCode) else {
            let detail = try? JSONDecoder().decode(APIErrorResponse.self, from: data)
            throw APIError.httpError(httpResponse.statusCode, detail?.detail ?? "Unknown error")
        }

        return try JSONDecoder().decode(T.self, from: data)
    }

    private func uploadImage<T: Decodable>(_ path: String, data imageData: Data, filename: String) async throws -> T {
        guard let url = URL(string: baseURL + path) else {
            throw APIError.invalidURL
        }

        let boundary = UUID().uuidString
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")

        if let token {
            req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }

        var body = Data()
        body.append("--\(boundary)\r\n".data(using: .utf8)!)
        body.append("Content-Disposition: form-data; name=\"file\"; filename=\"\(filename)\"\r\n".data(using: .utf8)!)
        body.append("Content-Type: image/jpeg\r\n\r\n".data(using: .utf8)!)
        body.append(imageData)
        body.append("\r\n--\(boundary)--\r\n".data(using: .utf8)!)
        req.httpBody = body

        let (responseData, response) = try await URLSession.shared.data(for: req)

        guard let httpResponse = response as? HTTPURLResponse,
              (200...299).contains(httpResponse.statusCode) else {
            throw APIError.invalidResponse
        }

        return try JSONDecoder().decode(T.self, from: responseData)
    }
}

// MARK: - Error Types

enum APIError: LocalizedError {
    case invalidURL
    case invalidResponse
    case noContent
    case httpError(Int, String)

    var errorDescription: String? {
        switch self {
        case .invalidURL: return "Invalid URL"
        case .invalidResponse: return "Invalid response"
        case .noContent: return "No content"
        case .httpError(let code, let message): return "HTTP \(code): \(message)"
        }
    }
}

struct APIErrorResponse: Decodable {
    let detail: String
}

struct EmptyResponse: Decodable {}

private struct HealthResponse: Decodable {
    let status: String
}
