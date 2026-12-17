import SwiftUI

/// `.overlay` + `.sheet`: a dimmed backdrop with a panel that rises from the bottom.
/// Tapping the backdrop calls `onDismiss`.
struct BottomSheet<Content: View>: View {
    var showsCloseButton = true
    /// `max-height` of the panel (the filter sheet caps itself and scrolls).
    var maxHeight: CGFloat?
    let onDismiss: () -> Void
    @ViewBuilder let content: Content

    private let topPadding: CGFloat = 34
    private let bottomPadding: CGFloat = 27
    /// Room left above the panel when it is as tall as it can get, so it never
    /// runs up under the status bar.
    private let topGap: CGFloat = 24

    /// The height of the sheet's content, measured inside the scroll view.
    @State private var contentHeight: CGFloat = 0

    var body: some View {
        ZStack(alignment: .bottom) {
            Color(red: 25 / 255, green: 34 / 255, blue: 28 / 255, opacity: 0.42)
                .ignoresSafeArea()
                .contentShape(Rectangle())
                .onTapGesture(perform: onDismiss)
                .fadeInAnimation()

            panel
                // Room left above the panel when it is as tall as it can get. Outside the panel, so the
                // panel's own measurement never takes it off a second time.
                .padding(.top, topGap)
                .sheetUpAnimation()
        }
        // Always fill the screen with the panel on the bottom edge, whatever
        // size the parent offers.
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottom)
    }

    private var panel: some View {
        sizedContent
            .padding(.top, topPadding)
            .padding(.horizontal, 22)
            .padding(.bottom, bottomPadding)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(alignment: .top) {
                UnevenRoundedRectangle(topLeadingRadius: 14, topTrailingRadius: 14)
                    .fill(Palette.page)
                    .boxShadow(Color(red: 31 / 255, green: 42 / 255, blue: 33 / 255, opacity: 0.14), y: -18, blur: 50)
                    .ignoresSafeArea(edges: .bottom)
            }
            .overlay(alignment: .top) {
                Capsule()
                    .fill(Color(hex: 0xD6D6CF))
                    .frame(width: 38, height: 4)
                    .padding(.top, 10)
            }
            .overlay(alignment: .topTrailing) {
                if showsCloseButton {
                    Button(action: onDismiss) {
                        Icon(.close, size: 19)
                            .foregroundStyle(Color(hex: 0x69736B))
                            .frame(width: 34, height: 34)
                            .background(Circle().fill(Color(hex: 0xECECE6)))
                    }
                    .buttonStyle(.flat)
                    .accessibilityLabel("Close")
                    .padding(.top, 22)
                    .padding(.trailing, 20)
                }
            }
            .contentShape(Rectangle())
    }

    /// The content in a scroll view that hugs it: a short sheet is exactly as
    /// tall as its content, a long one stops short of the top of the screen and
    /// scrolls. The space offered shrinks while the keyboard is up, so the sheet
    /// sits above it and every field can be scrolled to. It is always the same
    /// scroll view (never swapped for a plain stack), so a text field keeps its
    /// focus when the keyboard comes and goes.
    private var sizedContent: some View {
        let cap = (maxHeight ?? .infinity) - topPadding - bottomPadding
        return MaxHeightLayout(maxHeight: cap) {
            ScrollView(showsIndicators: false) {
                VStack(alignment: .leading, spacing: 0) { content }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { contentHeight = $0 }
            }
            .scrollBounceBehavior(.basedOnSize)
            // Dragging the form down lowers the keyboard.
            .scrollDismissesKeyboard(.interactively)
            .frame(maxHeight: contentHeight > 0 ? contentHeight : nil)
        }
    }
}

/// CSS `max-height`: caps the height offered to its child but otherwise hugs it
/// (`.frame(maxHeight:)` would instead grow to the cap).
private struct MaxHeightLayout: Layout {
    let maxHeight: CGFloat
    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        guard let child = subviews.first else { return .zero }
        let offered = proposal.height ?? maxHeight
        let height = min(offered, maxHeight)
        return child.sizeThatFits(ProposedViewSize(width: proposal.width, height: height))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        subviews.first?.place(
            at: bounds.origin,
            proposal: ProposedViewSize(width: bounds.width, height: bounds.height)
        )
    }
}

/// Heading block shared by every sheet: title and optional intro copy.
struct SheetHeader: View {
    let title: String
    var intro: String?
    var titleBottomSpacing: CGFloat = 0

    var body: some View {
        Text(title)
            .heading(24)
            .padding(.trailing, 42)
            .padding(.bottom, titleBottomSpacing)
        if let intro {
            Text(intro)
                .dmSans(11, lineHeight: 1.55, color: Color(hex: 0x7F8880))
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 8)
                .padding(.trailing, 30)
                .padding(.bottom, 21)
        }
    }
}
