import SwiftUI

/// Messages-style swipe to delete for a row inside a scroll view.
///
/// Swipe left to reveal a Delete button that covers about a third of the row;
/// the item is deleted only when the button is tapped, never by the swipe
/// alone. Tapping an open row, swiping right, or opening another row closes
/// it. Only one row is open at a time: rows that share `openID` close each
/// other.
struct SwipeToDelete<Content: View>: View {
    let id: Int
    @Binding var openID: Int?
    /// When a row was last dragged sideways. The row underneath is a button, and a short swipe ends on it,
    /// so iOS also reports a tap: the screen ignores taps that come right after a swipe (`isSwipeTap`).
    @Binding var lastSwipe: Date
    let onDelete: () -> Void
    @ViewBuilder let content: Content

    @State private var offset: CGFloat = 0
    @State private var startOffset: CGFloat = 0
    @State private var rowWidth: CGFloat = 0
    /// Direction of the current drag, decided by its first movement so that
    /// vertical drags keep scrolling the page.
    @State private var horizontal: Bool?
    @State private var deleting = false

    private let buttonWidth: CGFloat = 78
    /// How far the row slides open: a third of its width, never narrower than the button.
    private var revealWidth: CGFloat { max(buttonWidth, rowWidth / 3) }
    private var isOpen: Bool { openID == id }

    var body: some View {
        content
            .offset(x: offset)
            .overlay {
                // While open, a tap on the row closes it instead of opening it.
                if isOpen {
                    Color.clear
                        .contentShape(Rectangle())
                        .offset(x: offset)
                        .onTapGesture { close() }
                }
            }
            // Sized to the row, so the button never changes the row's height.
            .background(alignment: .trailing) { deleteButton }
            .clipped()
        .background {
            GeometryReader { proxy in
                Color.clear
                    .onAppear { rowWidth = proxy.size.width }
                    .onChange(of: proxy.size.width) { _, width in rowWidth = width }
            }
        }
        .simultaneousGesture(drag)
        .onChange(of: openID) { _, newID in
            if newID != id && !deleting && offset != 0 {
                withAnimation(.snappy(duration: 0.25)) { offset = 0 }
            }
        }
        .accessibilityAction(named: "Delete") { onDelete() }
    }

    private var deleteButton: some View {
        Button(action: performDelete) {
            VStack(spacing: 3) {
                Icon(.trash, size: 17)
                Text("Delete").dmSans(9, weight: 700)
            }
            .foregroundStyle(.white)
            .frame(width: buttonWidth)
            .frame(maxHeight: .infinity)
            // Fills the revealed area, with the label centred in it.
            .frame(width: max(0, -offset))
            .background(
                RoundedRectangle(cornerRadius: 6)
                    .fill(Color(hex: 0xC0533F))
            )
            .padding(.vertical, 7)
        }
        .buttonStyle(.flat)
        .opacity(offset < 0 ? 1 : 0)
        .accessibilityHidden(true)
    }

    private var drag: some Gesture {
        DragGesture(minimumDistance: 12)
            .onChanged { value in
                guard !deleting else { return }
                if horizontal == nil {
                    horizontal = abs(value.translation.width) > abs(value.translation.height)
                    startOffset = offset
                    if horizontal == true { openID = id }
                }
                guard horizontal == true else { return }
                lastSwipe = Date()
                // Stops at the reveal width, with a little give past it.
                let raw = startOffset + value.translation.width
                let over = -raw - revealWidth
                offset = over > 0 ? -revealWidth - min(14, over * 0.2) : min(0, raw)
            }
            .onEnded { value in
                defer { horizontal = nil }
                guard horizontal == true, !deleting else { return }
                lastSwipe = Date()
                let predicted = startOffset + value.predictedEndTranslation.width
                if -offset > revealWidth / 2 || -predicted > revealWidth {
                    withAnimation(.snappy(duration: 0.25)) { offset = -revealWidth }
                    openID = id
                } else {
                    close()
                }
            }
    }

    private func close() {
        withAnimation(.snappy(duration: 0.25)) { offset = 0 }
        if openID == id { openID = nil }
    }

    private func performDelete() {
        guard !deleting else { return }
        deleting = true
        withAnimation(.easeOut(duration: 0.18)) { offset = -rowWidth }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.18) {
            if openID == id { openID = nil }
            withAnimation(.easeOut(duration: 0.22)) { onDelete() }
        }
    }
}

extension Date {
    /// Whether a tap now is really the end of a swipe that ended at `lastSwipe`.
    static func isSwipeTap(after lastSwipe: Date) -> Bool {
        Date().timeIntervalSince(lastSwipe) < 0.4
    }
}

/// A quiet confirmation shown after an item is removed, with an Undo action.
struct UndoBanner: View {
    let itemName: String
    let onUndo: () -> Void

    var body: some View {
        HStack(spacing: 12) {
            Text("Removed \(itemName)")
                .dmSans(11, weight: 600, color: Color(hex: 0x3A443C))
                .lineLimit(1)
                .frame(maxWidth: .infinity, alignment: .leading)
            Button {
                withAnimation(.easeOut(duration: 0.22)) { onUndo() }
            } label: {
                Text("Undo").dmSans(11, weight: 700, color: Palette.forest)
                    .padding(.vertical, 4)
                    .padding(.leading, 8)
            }
            .buttonStyle(.flat)
        }
        .padding(.vertical, 10)
        .padding(.horizontal, 16)
        .card(radius: 7, fill: Color(hex: 0xFFFEFB), border: Palette.cardBorder)
        .boxShadow(Color.black.opacity(0.06), y: 4, blur: 14)
        .accessibilityElement(children: .combine)
        .accessibilityAction(named: "Undo") { onUndo() }
    }
}
