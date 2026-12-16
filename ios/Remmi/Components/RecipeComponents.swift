import SwiftUI

/// A recipe photo, loaded only when it comes on screen and cached (`RecipePhotoLoader`). Until it
/// arrives, or when it cannot be loaded, `placeholder` shows instead.
struct RecipePhoto<Placeholder: View>: View {
    let url: URL?
    @ViewBuilder let placeholder: () -> Placeholder
    @State private var image: UIImage?

    var body: some View {
        ZStack {
            placeholder()
            if let image {
                Image(uiImage: image)
                    .resizable()
                    .scaledToFill()
                    .transition(.opacity)
            }
        }
        .accessibilityHidden(true)
        .task(id: url) {
            guard let url else { image = nil; return }
            if let cached = RecipePhotoLoader.shared.cachedImage(for: url) {
                image = cached
                return
            }
            image = nil
            let loaded = await RecipePhotoLoader.shared.image(for: url)
            withAnimation(.easeOut(duration: 0.2)) { image = loaded }
        }
    }
}

/// `.recipe-art`: gradient tile with an icon (Recipes list), or the recipe's photo when it has one.
struct RecipeArt: View {
    let tone: RecipeTone
    let icon: IconName
    var photo: URL? = nil
    var size: CGFloat = 77
    var iconSize: CGFloat = 30

    var body: some View {
        RecipePhoto(url: photo.map { RecipeCatalog.photoURL($0, size: .medium) }) {
            Icon(icon, size: iconSize)
                .foregroundStyle(tone.artForeground)
                .frame(width: size, height: size)
                .background(CSSLinearGradient(angle: 145, colors: tone.artGradient))
        }
        .frame(width: size, height: size)
        .clipShape(RoundedRectangle(cornerRadius: 8))
    }
}

/// `.compact-recipe-art`: flat 48pt tile used on Home, or the recipe's photo when it has one.
struct CompactRecipeArt: View {
    let tone: RecipeTone
    var photo: URL? = nil

    var body: some View {
        RecipePhoto(url: photo.map { RecipeCatalog.photoURL($0, size: .small) }) {
            Icon(.leaf, size: 23)
                .foregroundStyle(tone.artForeground)
                .frame(width: 48, height: 48)
                .background(tone.compactFill)
        }
        .frame(width: 48, height: 48)
        .clipShape(RoundedRectangle(cornerRadius: 6))
    }
}

/// How much of a recipe's ingredient list is in the kitchen: a small "Have it all"
/// tag when nothing is missing, otherwise "4 of 6 ingredients".
struct IngredientMatchTag: View {
    let match: RecipeMatch

    var body: some View {
        if match.totalCount > 0 && match.matchedCount >= match.totalCount {
            Text("Have it all")
                .dmSans(9, weight: 700, lineHeight: 1.2, color: Palette.forest)
                .padding(.horizontal, 6)
                .padding(.vertical, 2)
                .background(RoundedRectangle(cornerRadius: 4).fill(Palette.mintFill))
        } else {
            Text("\(match.matchedCount) of \(match.totalCount) ingredients")
                .dmSans(9, weight: 500, color: Color(hex: 0x477052))
        }
    }
}

/// `.home-recipe` row on the Home screen.
struct HomeRecipeRow: View {
    @EnvironmentObject private var state: AppState
    let recipe: Recipe
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 0) {
                CompactRecipeArt(tone: recipe.tone, photo: recipe.imageURL)
                VStack(alignment: .leading, spacing: 0) {
                    Text(recipe.name).dmSans(12, weight: 700)
                    Text(recipe.meta)
                        .dmSans(9, color: Color(hex: 0x858D86))
                        .padding(.vertical, 3)
                    IngredientMatchTag(match: state.recipeMatch(for: recipe))
                }
                .padding(.leading, 11)
                .frame(maxWidth: .infinity, alignment: .leading)
                Icon(.chevron, size: 17).foregroundStyle(Color(hex: 0x9DA49D))
            }
            .padding(11)
            .card(radius: 9, fill: Palette.cardFill, border: Color(hex: 0xE4E2DA))
        }
        .buttonStyle(.flat)
    }
}

/// `.large-recipe` row on the Recipes screen.
struct LargeRecipeRow: View {
    @EnvironmentObject private var state: AppState
    let recipe: Recipe
    let icon: IconName
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 0) {
                RecipeArt(tone: recipe.tone, icon: icon, photo: recipe.imageURL)
                VStack(alignment: .leading, spacing: 0) {
                    // Same order and style as the Home rows: name, then time and difficulty.
                    Text(recipe.name)
                        .dmSans(13, weight: 700)
                    Text(recipe.meta)
                        .dmSans(9, color: Color(hex: 0x858D86))
                        .padding(.top, 3)
                    Text(recipe.attribution.map {
                        [recipe.cuisine, "via \($0.provider)"].filter { !$0.isEmpty }.joined(separator: " · ")
                    } ?? "Shared by \(recipe.sharedBy)")
                        .dmSans(8, color: Color(hex: 0x899089))
                        .lineLimit(1)
                        .padding(.top, 4)
                    HStack(spacing: 6) {
                        IngredientMatchTag(match: state.recipeMatch(for: recipe))
                        if recipe.netVotes > 0 {
                            Text("\u{00B7}").dmSans(8, color: Color(hex: 0xC5C5C0))
                            HStack(spacing: 2) {
                                Image(systemName: "hand.thumbsup.fill")
                                    .font(.system(size: 11))
                                Text("\(recipe.netVotes)")
                                    .dmSans(8, weight: 600)
                            }
                            .foregroundStyle(Color(hex: 0x41664A))
                        }
                    }
                    .padding(.top, 8)
                }
                .padding(.leading, 13)
                .frame(maxWidth: .infinity, alignment: .leading)
                Icon(.chevron, size: 18).foregroundStyle(Color(hex: 0x9DA49D))
            }
            .padding(12)
            .card(radius: 9, fill: Palette.cardFill, border: Color(hex: 0xE4E2DA))
        }
        .buttonStyle(.flat)
    }
}
