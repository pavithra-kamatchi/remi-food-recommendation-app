import SwiftUI

/// `.bottom-nav`: five-tab bar with a short indicator above the selected tab.
struct BottomNav: View {
    /// Bar height above the bottom safe area.
    static let height: CGFloat = 58

    /// Colour of the selected tab's icon, label and underline.
    private static let selectedColor = Color(hex: 0x2F7048)
    private static let idleColor = Color(hex: 0x969E97)

    @Binding var selection: AppTab

    /// The home-indicator strip at the bottom of the screen. Read from the
    /// window rather than the layout, so the keyboard never changes it.
    private var bottomInset: CGFloat {
        let scene = UIApplication.shared.connectedScenes.first { $0 is UIWindowScene } as? UIWindowScene
        return scene?.keyWindow?.safeAreaInsets.bottom ?? 0
    }

    var body: some View {
        HStack(spacing: 0) {
            ForEach(AppTab.allCases) { tab in
                let selected = selection == tab
                Button {
                    selection = tab
                } label: {
                    VStack(spacing: 6) {
                        Image(systemName: symbol(for: tab, selected: selected))
                            .font(.system(size: 24, weight: selected ? .semibold : .regular))
                            .frame(width: 28, height: 26)
                            .foregroundStyle(selected ? BottomNav.selectedColor : BottomNav.idleColor)
                        Text(tab.title)
                            .dmSans(10, weight: selected ? 700 : 600)
                            .foregroundStyle(selected ? BottomNav.selectedColor : BottomNav.idleColor)
                    }
                    .padding(.horizontal, 10)
                    .padding(.vertical, 7)
                    .background {
                        if selected {
                            Capsule().fill(Palette.mintFill.opacity(0.8))
                        }
                    }
                    // Centred in the whole bar, home-indicator strip included.
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .overlay(alignment: .top) {
                        if selected {
                            RoundedRectangle(cornerRadius: 1.5)
                                .fill(BottomNav.selectedColor)
                                .frame(width: 24, height: 3)
                        }
                    }
                }
                .buttonStyle(.flat)
                .accessibilityAddTraits(selected ? .isSelected : [])
                .accessibilityLabel(tab.title)
            }
        }
        .padding(.horizontal, 18)
        // The bar runs to the bottom edge of the screen, with the tabs centred
        // in its full height.
        .frame(height: BottomNav.height + bottomInset)
        // Keeps the selected tab's underline clear of the 1pt divider.
        .padding(.top, 1)
        .frame(maxWidth: .infinity)
        .background {
            ZStack {
                Rectangle().fill(.ultraThinMaterial)
                Palette.page.opacity(0.94)
            }
        }
        .overlay(alignment: .top) {
            Rectangle()
                .fill(Color(red: 218 / 255, green: 218 / 255, blue: 210 / 255, opacity: 0.9))
                .frame(height: 1)
        }
        .animation(.easeInOut(duration: 0.18), value: selection)
    }

    /// Use distinct filled and outline SF Symbols so selection is visible even
    /// if a custom path icon ignores inherited SwiftUI foreground styling.
    private func symbol(for tab: AppTab, selected: Bool) -> String {
        switch tab {
        case .home: selected ? "house.fill" : "house"
        case .kitchen: selected ? "square.grid.2x2.fill" : "square.grid.2x2"
        case .recipes: selected ? "book.closed.fill" : "book.closed"
        case .grocery: selected ? "cart.fill" : "cart"
        case .profile: selected ? "person.crop.circle.fill" : "person.crop.circle"
        }
    }
}
