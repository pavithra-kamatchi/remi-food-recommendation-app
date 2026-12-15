import SwiftUI

/// "Smart import": choose a scan source, then review the (mock) results.
struct ScanSheet: View {
    @EnvironmentObject private var state: AppState

    var body: some View {
        if let scanType = state.scanType {
            review(scanType)
        } else {
            chooser
        }
    }

    @ViewBuilder
    private var chooser: some View {
        SheetHeader(
            label: "SMART IMPORT",
            title: "Scan your groceries",
            intro: "Choose a source. You’ll review every ingredient before it’s added."
        )
        VStack(spacing: 9) {
            choice(icon: .camera, title: "Scan a receipt", subtitle: "Best after a grocery shop") { state.scanType = .receipt }
            choice(icon: .kitchen, title: "Scan your fridge", subtitle: "Photograph shelves or drawers") { state.scanType = .fridge }
        }
        HStack(spacing: 6) {
            Icon(.check, size: 14)
            Text("Images are processed securely.").dmSans(9)
        }
        .foregroundStyle(Color(hex: 0x8D958E))
        .frame(maxWidth: .infinity)
        .padding(.top, 18)
    }

    private func choice(icon: IconName, title: String, subtitle: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 0) {
                Icon(icon)
                    .foregroundStyle(Color(hex: 0x48654F))
                    .frame(width: 45, height: 45)
                    .background(RoundedRectangle(cornerRadius: 13).fill(Palette.mintFill))
                VStack(alignment: .leading, spacing: 0) {
                    Text(title).dmSans(12, weight: 700)
                    Text(subtitle)
                        .dmSans(9, color: Color(hex: 0x8A928B))
                        .padding(.top, 3)
                }
                .padding(.leading, 12)
                .frame(maxWidth: .infinity, alignment: .leading)
                Icon(.chevron, size: 18).foregroundStyle(Color(hex: 0x9BA19B))
            }
            .padding(13)
            .card(radius: 17, fill: .white, border: Palette.cardBorder)
        }
        .buttonStyle(.flat)
    }

    @ViewBuilder
    private func review(_ scanType: ScanType) -> some View {
        let results = MockData.scanResults(for: scanType)
        SheetHeader(
            label: "REVIEW SCAN",
            title: "\(results.count) items found",
            intro: "Check these mock results before adding them to your kitchen."
        )
        VStack(spacing: 0) {
            ForEach(results, id: \.self) { result in
                let isLast = result == results.last
                VStack(spacing: 0) {
                    HStack(spacing: 0) {
                        VStack(alignment: .leading, spacing: 0) {
                            Text(result.name).dmSans(11, weight: 700)
                            Text("\(result.quantity) · \(result.location.rawValue)")
                                .dmSans(9, color: Color(hex: 0x8B928B))
                                .padding(.top, 3)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        Icon(.check, size: 14)
                            .foregroundStyle(.white)
                            .frame(width: 25, height: 25)
                            .background(Circle().fill(Color(hex: 0x477052)))
                    }
                    .frame(minHeight: isLast ? 58 : 57)
                    if !isLast {
                        Rectangle().fill(Color(hex: 0xECEAE4)).frame(height: 1)
                    }
                }
            }
        }
        .padding(.vertical, 4)
        .padding(.horizontal, 16)
        .card(radius: 17, fill: .white, border: Palette.cardBorder)
        .padding(.bottom, 14)

        SheetPrimaryButton(title: "Add to kitchen", action: state.importScan)
        SheetSecondaryButton(title: "Scan again") { state.scanType = nil }
    }
}
