import SwiftUI

/// `.bottom-nav`: five-tab bar with a short indicator above the selected tab.
struct BottomNav: View {
    @EnvironmentObject private var state: AppState

    var body: some View {
        HStack(spacing: 0) {
            ForEach(AppTab.allCases) { tab in
                let selected = state.tab == tab
                Button {
                    state.select(tab)
                } label: {
                    VStack(spacing: 6) {
                        Icon(tab.icon, size: 21)
                        Text(tab.title).dmSans(9, weight: 600)
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .overlay(alignment: .top) {
                        if selected {
                            RoundedRectangle(cornerRadius: 2)
                                .fill(Color(hex: 0x35563F))
                                .frame(width: 23, height: 2)
                                .offset(y: -10)
                        }
                    }
                    .foregroundStyle(selected ? Color(hex: 0x35563F) : Color(hex: 0x969E97))
                }
                .buttonStyle(.flat)
                .accessibilityAddTraits(selected ? .isSelected : [])
            }
        }
        .padding(.top, 10)
        .padding(.horizontal, 18)
        .padding(.bottom, 14)
        .frame(height: 83)
        .padding(.top, 1)
        .frame(maxWidth: .infinity)
        .background {
            ZStack {
                Rectangle().fill(.ultraThinMaterial)
                Palette.page.opacity(0.94)
            }
            .ignoresSafeArea(edges: .bottom)
        }
        .overlay(alignment: .top) {
            Rectangle()
                .fill(Color(red: 218 / 255, green: 218 / 255, blue: 210 / 255, opacity: 0.9))
                .frame(height: 1)
        }
    }
}
