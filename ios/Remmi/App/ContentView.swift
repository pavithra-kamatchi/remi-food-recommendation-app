import SwiftUI

/// Root layout: the active tab page, the bottom navigation bar, the full-screen
/// recipe page and any bottom sheet, stacked in the same order as the web build.
struct ContentView: View {
    @EnvironmentObject private var state: AppState

    /// Full screen height, home indicator and status bar included.
    private var screenHeight: CGFloat {
        let scene = UIApplication.shared.connectedScenes.first { $0 is UIWindowScene } as? UIWindowScene
        return scene?.screen.bounds.height ?? 932
    }

    var body: some View {
        mainContent
            .blur(radius: state.isOverlayPresented ? 3 : 0)
            .animation(state.isOverlayPresented ? .timingCurve(0.25, 0.1, 0.25, 1, duration: 0.2) : nil, value: state.isOverlayPresented)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            // Sheets are drawn over the main screen, which always fills the
            // iPhone, so they always span its full width and sit on its
            // bottom edge. (Inside a GeometryReader + ZStack, iOS 27 gave them
            // almost no size: a narrow panel, or one centred on the corner.)
            .overlay {
                ZStack(alignment: .bottom) {
                    if state.sheet != nil {
                        BottomSheet(onDismiss: state.dismissSheet) {
                            sheetContent
                        }
                        .zIndex(2)
                    }

                    if let kind = state.activeRecipeFilter {
                        BottomSheet(
                            showsCloseButton: false,
                            maxHeight: min(720, screenHeight * 0.88),
                            onDismiss: state.dismissRecipeFilter
                        ) {
                            RecipeFilterSheet(kind: kind)
                        }
                        .id(kind)
                        .zIndex(3)
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottom)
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
                    .padding(.bottom, BottomNav.height + 30)
                    .enterAnimation()
            }
            .scrollDismissesKeyboard(.interactively)
            // A fresh page (and scroll position) for each tab, as in the prototype.
            .id(state.tab)

            if let removed = state.recentlyRemoved {
                UndoBanner(itemName: removed.item.name, onUndo: state.undoRemove)
                    .padding(.horizontal, 22)
                    .padding(.bottom, BottomNav.height + 10)
                    .transition(.move(edge: .bottom).combined(with: .opacity))
                    .id(removed.item.id)
            }

            // Pinned to the bottom edge of the screen, home-indicator strip
            // included, so every part of the bar is inside its own bounds and
            // receives taps.
            VStack(spacing: 0) {
                Spacer(minLength: 0)
                BottomNav()
            }
            .ignoresSafeArea(edges: .bottom)

            if let recipe = state.selectedRecipe {
                RecipeModalView(recipe: recipe)
                    .enterAnimation()
                    .id(recipe.id)
                    .zIndex(1)
            }
        }
        // Keep the tab bar in place when the keyboard appears.
        .ignoresSafeArea(.keyboard)
        .animation(.easeOut(duration: 0.22), value: state.recentlyRemoved?.item.id)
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
