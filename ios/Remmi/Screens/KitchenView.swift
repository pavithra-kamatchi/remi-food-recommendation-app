import SwiftUI

struct KitchenView: View {
    @EnvironmentObject private var state: AppState
    /// The row whose Delete button is showing, if any.
    @State private var openRowID: Int?
    @State private var lastSwipe = Date.distantPast

    /// Tapping a row opens it, unless another row is swiped open: then the
    /// tap just closes that row, as in Messages.
    private func tap(_ item: KitchenItem) {
        // The tap iOS reports at the end of a swipe: the swipe has already opened or closed the row.
        guard !Date.isSwipeTap(after: lastSwipe) else { return }
        if openRowID != nil {
            openRowID = nil
        } else {
            state.openItem(item)
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            SimpleHeader(title: "Kitchen", subtitle: "\(state.items.count) ingredients")
                .padding(.bottom, 23)
            primaryActions
            locationFilters
                .padding(.top, 20)
                .padding(.bottom, 27)
            VStack(spacing: 24) {
                if !state.filteredUseSoon.isEmpty {
                    useSoonSection
                }
                storedSection
            }
        }
    }

    // MARK: Actions

    private var primaryActions: some View {
        GeometryReader { proxy in
            HStack(spacing: 10) {
                Button {
                    state.present(.scan)
                } label: {
                    HStack(spacing: 8) {
                        Icon(.camera, size: 19)
                        Text("Scan groceries").dmSans(12, weight: 700)
                    }
                    .foregroundStyle(.white)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .card(radius: 8, fill: Palette.forest, border: Palette.forest)
                    .boxShadow(Color(red: 52 / 255, green: 91 / 255, blue: 63 / 255, opacity: 0.13), y: 8, blur: 18)
                }
                .buttonStyle(.flat)
                // `grid-template-columns: 1.2fr 1fr`
                .frame(width: (proxy.size.width - 10) * 1.2 / 2.2)

                Button {
                    state.present(.add)
                } label: {
                    HStack(spacing: 8) {
                        Icon(.plus, size: 19)
                        Text("Add item").dmSans(12, weight: 700)
                    }
                    .foregroundStyle(Color(hex: 0x273129))
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .card(radius: 8, fill: Color.white.opacity(0.76), border: Palette.controlBorder)
                }
                .buttonStyle(.flat)
            }
        }
        .frame(height: 52)
    }

    private var locationFilters: some View {
        let chips = HStack(spacing: 7) {
            ForEach(LocationFilter.allCases) { location in
                let active = state.filter == location
                Button {
                    state.filter = location
                } label: {
                    Text(location.rawValue)
                        .dmSans(10, weight: 600, color: active ? .white : Color(hex: 0x667168))
                        .padding(.vertical, 9)
                        .padding(.horizontal, 14)
                        .background(RoundedRectangle(cornerRadius: 6).fill(active ? Palette.forest : Color.white.opacity(0.68)))
                        .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(active ? Palette.forest : Color(hex: 0xE2E0D8), lineWidth: 1))
                }
                .buttonStyle(.flat)
                .accessibilityAddTraits(active ? .isSelected : [])
            }
        }
        return ViewThatFits(in: .horizontal) {
            chips.frame(maxWidth: .infinity, alignment: .leading)
            ScrollView(.horizontal, showsIndicators: false) { chips }
        }
    }

    // MARK: Sections

    private var useSoonSection: some View {
        let soon = state.filteredUseSoon
        return VStack(alignment: .leading, spacing: 0) {
            SectionTitle(title: "Use soon", count: "\(soon.count) items")
            InventoryCard(urgent: true) {
                ForEach(soon) { item in
                    SwipeToDelete(id: item.id, openID: $openRowID, lastSwipe: $lastSwipe, onDelete: { state.removeItem(item) }) {
                        InventoryRow(item: item, style: .urgent, isLast: item.id == soon.last?.id) {
                            tap(item)
                        }
                    }
                }
            }
            Button {
                state.goToRecipes()
            } label: {
                HStack(spacing: 4) {
                    Text("See recipes that use these").dmSans(11, weight: 700)
                    Icon(.chevron, size: 16)
                }
                .foregroundStyle(Color(hex: 0x304B37))
                .frame(maxWidth: .infinity)
                .frame(height: 50)
                .card(radius: 8, fill: Palette.cardFill, border: Palette.controlBorder)
            }
            .buttonStyle(.flat)
            .padding(.top, 10)
        }
    }

    private var storedSection: some View {
        let stored = state.filteredStored
        return VStack(alignment: .leading, spacing: 0) {
            // An empty kitchen shows only the empty message, no heading over it.
            if !state.items.isEmpty {
                SectionTitle(
                    title: state.filter == .all ? "Everything else" : state.filter.rawValue,
                    count: "\(stored.count) items"
                )
            }
            InventoryCard {
                ForEach(stored) { item in
                    SwipeToDelete(id: item.id, openID: $openRowID, lastSwipe: $lastSwipe, onDelete: { state.removeItem(item) }) {
                        InventoryRow(item: item, style: .stored, isLast: item.id == stored.last?.id) {
                            tap(item)
                        }
                    }
                }
                if stored.isEmpty {
                    Text(state.items.isEmpty ? "Your kitchen is empty. Scan or add groceries above." : "No items in this location yet.")
                        .dmSans(10, color: Color(hex: 0x8C938D))
                        .multilineTextAlignment(.center)
                        .padding(.horizontal, 20)
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 25)
                }
            }
        }
    }
}
