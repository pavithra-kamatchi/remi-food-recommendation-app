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
        if state.showingLogin {
            LoginView()
        } else {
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
        } // end if/else showingLogin
    }

    private var mainContent: some View {
        ZStack {
            Palette.page.ignoresSafeArea()

            TabView(selection: $state.tab) {
                ForEach(AppTab.allCases) { tab in
                    ScrollView {
                        page(for: tab)
                            .padding(.top, 42)
                            .padding(.horizontal, 22)
                            .padding(.bottom, 30)
                            .enterAnimation()
                    }
                    .scrollDismissesKeyboard(.interactively)
                    .tag(tab)
                    .tabItem {
                        Label(tab.title, systemImage: tabSymbol(tab, selected: state.tab == tab))
                    }
                }
            }
            .tint(Palette.forest)
            .toolbarBackground(Palette.page, for: .tabBar)
            .toolbarBackground(.visible, for: .tabBar)
            .ignoresSafeArea(.keyboard)

            if let removed = state.recentlyRemoved {
                VStack {
                    Spacer()
                    UndoBanner(itemName: removed.item.name, onUndo: state.undoRemove)
                        .padding(.horizontal, 22)
                        .padding(.bottom, 68)
                        .transition(.move(edge: .bottom).combined(with: .opacity))
                        .id(removed.item.id)
                }
                .allowsHitTesting(true)
            }

            if let recipe = state.selectedRecipe {
                RecipeModalView(recipe: recipe)
                    .enterAnimation()
                    .id(recipe.id)
                    .zIndex(1)
            }
        }
        .animation(.easeOut(duration: 0.22), value: state.recentlyRemoved?.item.id)
    }

    @ViewBuilder
    private func page(for tab: AppTab) -> some View {
        switch tab {
        case .home: HomeView()
        case .kitchen: KitchenView()
        case .recipes: RecipesView()
        case .grocery: GroceryView()
        case .profile: ProfileView()
        }
    }

    private func tabSymbol(_ tab: AppTab, selected: Bool) -> String {
        switch tab {
        case .home: selected ? "house.fill" : "house"
        case .kitchen: selected ? "square.grid.2x2.fill" : "square.grid.2x2"
        case .recipes: selected ? "book.closed.fill" : "book.closed"
        case .grocery: selected ? "cart.fill" : "cart"
        case .profile: selected ? "person.crop.circle.fill" : "person.crop.circle"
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
