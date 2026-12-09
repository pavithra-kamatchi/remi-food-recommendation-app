import SwiftUI

/// `.inventory-card`: rounded list container for kitchen items.
struct InventoryCard<Content: View>: View {
    var urgent = false
    @ViewBuilder let content: Content

    var body: some View {
        VStack(spacing: 0) { content }
            .padding(.vertical, 5)
            .padding(.horizontal, 18)
            .frame(maxWidth: .infinity)
            .card(
                radius: 20,
                fill: urgent ? Color(hex: 0xFFFDFA) : Palette.cardFill,
                border: urgent ? Color(hex: 0xE5DDD0) : Palette.cardBorder
            )
    }
}

/// `.inventory-row`: a tappable kitchen item with its freshness on the right.
struct InventoryRow: View {
    enum Style {
        /// "Use soon" rows: amber countdown, no chevron.
        case urgent
        /// "Stored" rows: muted duration, "added" date and a chevron.
        case stored
    }

    let item: KitchenItem
    let style: Style
    let isLast: Bool
    let action: () -> Void

    private var detail: String {
        switch style {
        case .urgent: "\(item.quantity) · \(item.location.rawValue)"
        case .stored: "\(item.quantity) · \(item.location.rawValue) · added \(item.added)"
        }
    }

    private var freshness: String {
        switch style {
        case .urgent:
            return item.daysLeft == 1 ? "Tomorrow" : "\(item.daysLeft) days left"
        case .stored:
            if item.daysLeft >= 30 {
                return "\(Int((Double(item.daysLeft) / 7).rounded())) weeks"
            }
            return "\(item.daysLeft) days"
        }
    }

    var body: some View {
        Button(action: action) {
            VStack(spacing: 0) {
                HStack(spacing: 0) {
                    VStack(alignment: .leading, spacing: 0) {
                        Text(item.name).dmSans(13, weight: 600)
                        Text(detail)
                            .dmSans(9, color: Color(hex: 0x8B928B))
                            .lineLimit(1)
                            .padding(.top, 4)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)

                    Group {
                        if style == .urgent {
                            Text(freshness).dmSans(9, weight: 700, color: Color(hex: 0xB57A2D))
                        } else {
                            Text(freshness).dmSans(9, weight: 500, color: Color(hex: 0x78837A))
                        }
                    }
                    .lineLimit(1)
                    .fixedSize()

                    if style == .stored {
                        Icon(.chevron, size: 17)
                            .foregroundStyle(Color(hex: 0x929A93))
                            .padding(.leading, 8)
                    }
                }
                .padding(.vertical, 11)
                .frame(minHeight: isLast ? 67 : 66)

                if !isLast {
                    Rectangle().fill(Palette.rowDivider).frame(height: 1)
                }
            }
        }
        .buttonStyle(.flat)
    }
}
