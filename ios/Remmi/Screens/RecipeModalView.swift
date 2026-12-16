import SwiftUI

/// `.recipe-modal`: full-screen recipe page with a sticky back bar,
/// switching between the recipe detail and its instructions.
struct RecipeModalView: View {
    @EnvironmentObject private var state: AppState
    let recipe: Recipe

    private var navHeight: CGFloat { state.recipeStep == .detail ? 78 : 84 }

    var body: some View {
        ZStack(alignment: .top) {
            Palette.page.ignoresSafeArea()

            ScrollView {
                VStack(spacing: 0) {
                    Color.clear.frame(height: navHeight)
                    switch state.recipeStep {
                    case .detail: RecipeDetailContent(recipe: recipe)
                    case .instructions: RecipeInstructionsContent(recipe: recipe)
                    }
                }
                .padding(.bottom, 30)
            }
            // Start each step at the top.
            .id(state.recipeStep)

            navBar
        }
        .alert(
            "How much did you use?",
            isPresented: Binding(
                get: { state.pendingCooking != nil },
                set: { if !$0 { state.cancelCooking() } }
            ),
            presenting: state.pendingCooking
        ) { _ in
            Button("Keep them in my kitchen") { state.confirmCooking(removeUnsure: false) }
            Button("Remove them", role: .destructive) { state.confirmCooking(removeUnsure: true) }
            Button("Cancel", role: .cancel) { state.cancelCooking() }
        } message: { plan in
            Text(cookingMessage(plan))
        }
    }

    /// Lists what changes for certain, and the items whose used amount could not be worked out.
    private func cookingMessage(_ plan: CookingPlan) -> String {
        let unsure = plan.unsure.map { "\($0.itemName) (\($0.quantity))" }.joined(separator: ", ")
        var text = "Remmi can't tell how much of these the recipe used: \(unsure)."
        let certain = plan.changes.map { change in
            change.newQuantity.map { "\(change.itemName) \u{2192} \($0)" } ?? "\(change.itemName) used up"
        }
        if !certain.isEmpty {
            text += "\n\nAlso updating: " + certain.joined(separator: ", ") + "."
        }
        return text
    }

    private var navBar: some View {
        let isDetail = state.recipeStep == .detail
        return HStack(spacing: 0) {
            Button {
                if isDetail {
                    state.closeRecipe()
                } else {
                    state.recipeStep = .detail
                }
            } label: {
                HStack(spacing: 6) {
                    Icon(.back, size: 21)
                    Text(isDetail ? "Recipe" : "Recipe instructions").manrope(15, weight: 700)
                }
                .foregroundStyle(Color(hex: 0x273129))
                .padding(.vertical, 6)
            }
            .buttonStyle(.flat)
            Spacer(minLength: 0)
        }
        .padding(.top, 25)
        .padding(.horizontal, 20)
        .padding(.bottom, 10)
        .frame(height: navHeight)
        .background {
            ZStack {
                Rectangle().fill(.ultraThinMaterial)
                Palette.page.opacity(0.94)
            }
            .ignoresSafeArea(edges: .top)
        }
    }
}

struct RecipeDetailContent: View {
    @EnvironmentObject private var state: AppState
    let recipe: Recipe

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            RecipePhoto(url: recipe.imageURL.map { RecipeCatalog.photoURL($0, size: .large) }) {
                Icon(.recipes, size: 47)
                    .foregroundStyle(recipe.tone.heroForeground)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .background(recipe.tone.heroFill)
            }
            .frame(maxWidth: .infinity)
            .frame(height: recipe.imageURL == nil ? 135 : 190)
            .clipped()

            VStack(alignment: .leading, spacing: 0) {
                Text(recipe.name).heading(25)
                Text("\(recipe.meta) · \(recipe.cuisine)")
                    .dmSans(10, color: Color(hex: 0x848D85))
                    .padding(.top, 4)
                    .padding(.bottom, 15)
                studentNote
                let match = state.recipeMatch(for: recipe)
                Text("You already have \(match.matchedCount) of \(match.totalCount) ingredients in your kitchen.")
                    .dmSans(9, weight: 600, color: Color(hex: 0x41664A))
                    .padding(.vertical, 11)
                    .padding(.horizontal, 13)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(RoundedRectangle(cornerRadius: 13).fill(Color(hex: 0xE3EFE0)))
                    .padding(.top, 12)
                    .padding(.bottom, 16)
                ingredients
                actions
            }
            .padding(.top, 18)
            .padding(.horizontal, 22)
            .padding(.bottom, 25)
        }
    }

    /// Says which facts Remmi estimated, for a catalog recipe whose source does not give them.
    private var estimateNote: String {
        var facts: [String] = []
        if let minutes = recipe.minutes { facts.append("time (~\(RecipeCatalog.duration(minutes)))") }
        if let ability = recipe.ability { facts.append("difficulty (\(ability))") }
        if let budget = recipe.budget { facts.append("price (\(budget))") }
        guard !facts.isEmpty else { return "" }
        return " Cooking \(ListFormatter.localizedString(byJoining: facts)) are Remmi's estimates from the ingredients and steps; "
            + "the source does not list them."
    }

    private var studentNote: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let attribution = recipe.attribution {
                Text("Recipe from \(attribution.provider)").strutLine(11, weight: 700)
                Text("Recipe data and photo: \(attribution.provider). Ingredients, amounts and steps are shown as published.\(recipe.isEstimated ? estimateNote : "")")
                    .dmSans(10, lineHeight: 1.45, color: Color(hex: 0x465148))
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.vertical, 6)
                HStack(spacing: 14) {
                    if let url = URL(string: attribution.pageURL) {
                        Link("View on \(attribution.provider)", destination: url)
                    }
                    if let url = attribution.originalSourceURL.flatMap(URL.init(string:)) {
                        Link("Original recipe", destination: url)
                    }
                }
                .dmSans(9, weight: 700, color: Color(hex: 0x41664A))
            } else {
                Text("Shared by \(recipe.sharedBy)").strutLine(11, weight: 700)
                Text("“\(recipe.quote)”")
                    .dmSans(10, lineHeight: 1.45, color: Color(hex: 0x465148))
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.vertical, 6)
                HStack(spacing: 12) {
                    Text("\(recipe.cooked) students cooked this").strutLine(8, color: Color(hex: 0x8A928B))
                    if recipe.netVotes != 0 || recipe.upvotes != 0 {
                        Text("\(recipe.upvotes) upvotes").strutLine(8, color: Color(hex: 0x8A928B))
                    }
                }
            }

            // Vote buttons
            recipeVoteButtons
        }
        .padding(15)
        .frame(maxWidth: .infinity, alignment: .leading)
        .card(radius: 16, fill: Color.white.opacity(0.76), border: Color(hex: 0xE1DFD8))
    }

    private var recipeVoteButtons: some View {
        HStack(spacing: 8) {
            Button {
                state.upvoteRecipe(recipe)
            } label: {
                HStack(spacing: 4) {
                    Image(systemName: state.currentUserVote == 1 ? "hand.thumbsup.fill" : "hand.thumbsup")
                        .font(.system(size: 13))
                    Text(recipe.upvotes > 0 ? "\(recipe.upvotes)" : "")
                        .dmSans(9, weight: 600)
                }
                .foregroundStyle(state.currentUserVote == 1 ? Color(hex: 0x41664A) : Color(hex: 0x8A928B))
                .padding(.horizontal, 10)
                .padding(.vertical, 6)
                .background(
                    RoundedRectangle(cornerRadius: 8)
                        .fill(state.currentUserVote == 1 ? Color(hex: 0xE3EFE0) : Color.clear)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 8)
                        .strokeBorder(state.currentUserVote == 1 ? Color(hex: 0xC5DBBD) : Color(hex: 0xDDD9D2), lineWidth: 1)
                )
            }
            .buttonStyle(.flat)

            Button {
                state.downvoteRecipe(recipe)
            } label: {
                HStack(spacing: 4) {
                    Image(systemName: state.currentUserVote == -1 ? "hand.thumbsdown.fill" : "hand.thumbsdown")
                        .font(.system(size: 13))
                    Text(recipe.downvotes > 0 ? "\(recipe.downvotes)" : "")
                        .dmSans(9, weight: 600)
                }
                .foregroundStyle(state.currentUserVote == -1 ? Color(hex: 0x9A594B) : Color(hex: 0x8A928B))
                .padding(.horizontal, 10)
                .padding(.vertical, 6)
                .background(
                    RoundedRectangle(cornerRadius: 8)
                        .fill(state.currentUserVote == -1 ? Color(hex: 0xFBEFEA) : Color.clear)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 8)
                        .strokeBorder(state.currentUserVote == -1 ? Color(hex: 0xEBCFC5) : Color(hex: 0xDDD9D2), lineWidth: 1)
                )
            }
            .buttonStyle(.flat)

            Spacer()

            if recipe.netVotes != 0 {
                Text("\(recipe.netVotes > 0 ? "+" : "")\(recipe.netVotes) net")
                    .dmSans(9, weight: 600, color: recipe.netVotes > 0 ? Color(hex: 0x41664A) : Color(hex: 0x9A594B))
            }
        }
        .padding(.top, 10)
    }

    private var ingredients: some View {
        let match = state.recipeMatch(for: recipe)
        return VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .firstTextBaseline, spacing: 0) {
                Text("Ingredients").heading(17)
                Spacer(minLength: 0)
                Text("\(match.totalCount) items").dmSans(9, color: Color(hex: 0x909790))
            }
            .padding(.bottom, 7)

            ForEach(match.lines) { line in
                HStack(spacing: 10) {
                    Text(line.ingredient.name).dmSans(10)
                    Spacer(minLength: 0)
                    Group {
                        switch line.status {
                        case .have, .uncertain:
                            if let substitute = line.substituteName {
                                Text("Using \(substitute)").dmSans(8, color: Color(hex: 0x718076))
                            } else {
                                Text("In your kitchen").dmSans(8, color: Color(hex: 0x718076))
                            }
                        case .implicit:
                            Text("Always available").dmSans(8, color: Color(hex: 0x718076))
                        case .notEnough:
                            Text("Not enough").dmSans(8, weight: 700, color: Color(hex: 0xB3762A))
                        case .missing:
                            Text("Missing").dmSans(8, weight: 700, color: Color(hex: 0xB3762A))
                        }
                    }
                    .fixedSize()
                }
                .frame(minHeight: 28)
            }
        }
        .padding(.bottom, 15)
    }

    @ViewBuilder
    private var actions: some View {
        OutlineActionButton(action: { state.recipeStep = .instructions }) {
            Text("View instructions").dmSans(11, weight: 700)
        }

        if state.recipeMatch(for: recipe).hasMissingIngredients {
            OutlineActionButton(confirmed: state.groceryAdded, action: {
                if state.groceryAdded {
                    state.viewGroceryListFromRecipe()
                } else {
                    state.addMissingToGroceryList()
                }
            }) {
                if state.groceryAdded {
                    Icon(.check, size: 16)
                    Text("View grocery list").dmSans(11, weight: 700)
                } else {
                    Text("Add missing ingredients to grocery list").dmSans(11, weight: 700)
                }
            }
            .padding(.top, 8)
        }

        // Star rating
        VStack(alignment: .leading, spacing: 6) {
            Text("Rate this recipe").dmSans(10, weight: 700, color: Color(hex: 0x506056))
            StarRating(rating: $state.currentRating, size: 28)
                .onChange(of: state.currentRating) {
                    state.rateCurrentRecipe(score: state.currentRating)
                }
        }
        .padding(.top, 14)

        let cooked = state.isCooked(recipe)
        CookedActionButton(done: cooked, action: { state.markCooked(recipe) }) {
            if cooked {
                Icon(.check, size: 16)
                Text("Marked as cooked").dmSans(11, weight: 700)
            } else {
                Text("I cooked this").dmSans(11, weight: 700)
            }
        }
        .padding(.top, 12)
    }
}

struct RecipeInstructionsContent: View {
    @EnvironmentObject private var state: AppState
    let recipe: Recipe

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            SectionLabel(recipe.name.uppercased())
            Text("Let’s get cooking").heading(25)

            VStack(alignment: .leading, spacing: 19) {
                ForEach(Array(recipe.instructions.enumerated()), id: \.offset) { index, step in
                    ZStack(alignment: .topLeading) {
                        Text(step)
                            .dmSans(11, color: Color(hex: 0x3E4941))
                            .fixedSize(horizontal: false, vertical: true)
                            .padding(.leading, 33)
                            .frame(maxWidth: .infinity, minHeight: 28, alignment: .topLeading)
                        Text("\(index + 1)")
                            .dmSans(9, weight: 700, color: Color(hex: 0x315A3D))
                            .frame(width: 24, height: 24)
                            .background(Circle().fill(Color(hex: 0xE2ECE0)))
                            .offset(y: -3)
                    }
                }
            }
            .padding(.top, 25)
            .padding(.bottom, 30)

            CookedActionButton(action: { state.finishCooking(recipe) }) {
                Text("Done").dmSans(11, weight: 700)
            }
        }
        .padding(.vertical, 25)
        .padding(.horizontal, 22)
    }
}
