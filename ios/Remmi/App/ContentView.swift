import SwiftUI

/// Root layout: the active tab page, the bottom navigation bar, the full-screen
/// recipe page and any bottom sheet, stacked in the same order as the web build.
struct ContentView: View {
    @EnvironmentObject private var state: AppState

    var body: some View {
        GeometryReader { proxy in
            ZStack {
                mainContent
                    .blur(radius: state.isOverlayPresented ? 3 : 0)
                    .animation(state.isOverlayPresented ? .timingCurve(0.25, 0.1, 0.25, 1, duration: 0.2) : nil, value: state.isOverlayPresented)

                if state.sheet != nil {
                    BottomSheet(onDismiss: state.dismissSheet) {
                        sheetContent
                    }
                    .zIndex(2)
                }

                if let kind = state.activeRecipeFilter {
                    BottomSheet(
                        showsCloseButton: false,
                        maxHeight: min(720, (proxy.size.height + proxy.safeAreaInsets.top + proxy.safeAreaInsets.bottom) * 0.88),
                        onDismiss: state.dismissRecipeFilter
                    ) {
                        RecipeFilterSheet(kind: kind)
                    }
                    .id(kind)
                    .zIndex(3)
                }
            }
        }
        .foregroundStyle(Palette.ink)
        .tint(Palette.forest)
    }

    private var mainContent: some View {
        ZStack(alignment: .bottom) {
            Palette.page.ignoresSafeArea()

            ScrollView {
                page
                    .padding(.top, 42)
                    .padding(.horizontal, 22)
                    .padding(.bottom, 112)
                    .enterAnimation()
            }
            .scrollDismissesKeyboard(.interactively)
            // A fresh page (and scroll position) for each tab, as in the prototype.
            .id(state.tab)

            BottomNav()

            if let recipe = state.selectedRecipe {
                RecipeModalView(recipe: recipe)
                    .enterAnimation()
                    .id(recipe.id)
                    .zIndex(1)
            }
        }
        // Keep the tab bar in place when the keyboard appears.
        .ignoresSafeArea(.keyboard)
    }

    @ViewBuilder
    private var page: some View {
        switch state.tab {
        case .home: HomeView()
        case .kitchen: KitchenView()
        case .recipes: RecipesView()
        case .grocery: GroceryView()
        case .profile: ProfileView()
        }
    }

    @ViewBuilder
    private var sheetContent: some View {
        switch state.sheet {
        case .scan:
            ScanSheet()
        case .add:
            AddItemSheet()
        case .item:
            if let item = state.selectedItem {
                ItemDetailSheet(item: item)
            }
        case .preferences:
            PreferencesSheet()
        case .addRecipe:
            AddRecipeSheet()
        case nil:
            EmptyView()
        }
    }
}

struct ContentView_Previews: PreviewProvider {
    static var previews: some View {
        RemmiFonts.register()
        return ContentView().environmentObject(AppState())
    }
}
