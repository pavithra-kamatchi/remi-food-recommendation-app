import SwiftUI

/// `.section-label`: 9pt uppercase eyebrow text with wide tracking.
struct SectionLabel: View {
    let text: String
    var bottomSpacing: CGFloat = 6

    init(_ text: String, bottomSpacing: CGFloat = 6) {
        self.text = text
        self.bottomSpacing = bottomSpacing
    }

    var body: some View {
        Text(text)
            .dmSans(9, weight: 700, tracking: 0.17, color: Palette.sectionLabel)
            .padding(.bottom, bottomSpacing)
    }
}

/// `.simple-header`: eyebrow, large title and optional subtitle.
struct SimpleHeader: View {
    let label: String
    let title: String
    var subtitle: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            SectionLabel(label)
            Text(title).heading(30, lineHeight: 1.14)
            if let subtitle {
                Text(subtitle)
                    .dmSans(12, color: Palette.subtitle)
                    .padding(.top, 7)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// `.section-title`: eyebrow + heading on the left, optional count on the right.
struct SectionTitle: View {
    let label: String
    var title: String?
    var count: String?
    var titleSize: CGFloat = 19
    var bottomSpacing: CGFloat = 12

    var body: some View {
        HStack(alignment: .bottom, spacing: 0) {
            VStack(alignment: .leading, spacing: 0) {
                SectionLabel(label)
                if let title {
                    Text(title).heading(titleSize)
                }
            }
            Spacer(minLength: 0)
            if let count {
                Text(count).dmSans(10, color: Color(hex: 0x8A928A))
            }
        }
        .padding(.bottom, bottomSpacing)
    }
}
