import SwiftUI

/// "Smart import": choose a scan source, capture with camera or photo library,
/// run OCR via Vision framework, then review results before adding to kitchen.
struct ScanSheet: View {
    @EnvironmentObject private var state: AppState
    @StateObject private var scanner = ScannerService()
    @State private var showingCamera = false
    @State private var showingPhotoLibrary = false
    @State private var editableItems: [EditableScanItem] = []

    var body: some View {
        if !editableItems.isEmpty {
            reviewResults
        } else if scanner.isProcessing {
            processingView
        } else if let scanType = state.scanType {
            captureView(scanType)
        } else {
            chooser
        }
    }

    // MARK: - Source Chooser

    @ViewBuilder
    private var chooser: some View {
        SheetHeader(
            label: "SMART IMPORT",
            title: "Scan your groceries",
            intro: "Choose a source. You'll review every ingredient before it's added."
        )
        VStack(spacing: 9) {
            choice(icon: .camera, title: "Scan a receipt", subtitle: "Best after a grocery shop") { state.scanType = .receipt }
            choice(icon: .kitchen, title: "Scan your fridge", subtitle: "Photograph shelves or drawers") { state.scanType = .fridge }
        }
        HStack(spacing: 6) {
            Icon(.check, size: 14)
            Text("Images are processed on-device using Apple Vision.").dmSans(9)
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

    // MARK: - Capture

    @ViewBuilder
    private func captureView(_ scanType: ScanType) -> some View {
        SheetHeader(
            label: scanType == .receipt ? "RECEIPT SCAN" : "FRIDGE SCAN",
            title: scanType == .receipt ? "Scan your receipt" : "Scan your fridge",
            intro: scanType == .receipt
                ? "Take a photo of your grocery receipt and we'll extract the items using OCR."
                : "Take a photo of your fridge shelves and we'll identify the items."
        )

        VStack(spacing: 12) {
            #if targetEnvironment(simulator)
            SheetPrimaryButton(title: "Choose from photo library") {
                showingPhotoLibrary = true
            }
            Text("Camera is not available on the simulator.")
                .dmSans(9, color: Color(hex: 0x8D958E))
                .frame(maxWidth: .infinity)
                .padding(.top, 4)
            #else
            SheetPrimaryButton(title: "Open camera") {
                showingCamera = true
            }
            Button {
                showingPhotoLibrary = true
            } label: {
                Text("Or choose from photo library")
                    .dmSans(11, weight: 700, color: Color(hex: 0x4F6254))
                    .frame(maxWidth: .infinity)
                    .frame(height: 49)
            }
            .buttonStyle(.flat)
            #endif

            SheetSecondaryButton(title: "Use demo data instead") {
                useMockData(scanType)
            }
        }
        .sheet(isPresented: $showingCamera) {
            CameraView(
                onCapture: { image in
                    showingCamera = false
                    scanner.processImage(image)
                },
                onCancel: { showingCamera = false }
            )
            .ignoresSafeArea()
        }
        .sheet(isPresented: $showingPhotoLibrary) {
            PhotoPickerView(
                onCapture: { image in
                    showingPhotoLibrary = false
                    scanner.processImage(image)
                },
                onCancel: { showingPhotoLibrary = false }
            )
            .ignoresSafeArea()
        }
        .onChange(of: scanner.extractedItems) {
            if !scanner.extractedItems.isEmpty {
                editableItems = scanner.extractedItems.map { EditableScanItem(result: $0, included: true) }
            }
        }
    }

    // MARK: - Processing

    private var processingView: some View {
        VStack(spacing: 16) {
            SheetHeader(
                label: "PROCESSING",
                title: "Analyzing image...",
                intro: "Running OCR text recognition on your image."
            )
            ProgressView()
                .progressViewStyle(.circular)
                .scaleEffect(1.2)
                .padding(.vertical, 20)

            if let error = scanner.errorMessage {
                Text(error)
                    .dmSans(10, color: Color(hex: 0x9A594B))
                    .padding(.top, 8)

                SheetSecondaryButton(title: "Try again") {
                    scanner.reset()
                    state.scanType = nil
                }
            }
        }
    }

    // MARK: - Review Results

    @ViewBuilder
    private var reviewResults: some View {
        let included = editableItems.filter(\.included)
        SheetHeader(
            label: "REVIEW SCAN",
            title: "\(included.count) items found",
            intro: "Uncheck items you don't want to add. Tap an item to edit its details."
        )
        VStack(spacing: 0) {
            ForEach($editableItems) { $item in
                let isLast = item.id == editableItems.last?.id
                VStack(spacing: 0) {
                    HStack(spacing: 0) {
                        Button {
                            item.included.toggle()
                        } label: {
                            ZStack {
                                Circle().fill(item.included ? Color(hex: 0x477052) : .clear)
                                Circle().strokeBorder(item.included ? Color(hex: 0x477052) : Color(hex: 0x9EAAA0), lineWidth: 1.5)
                                if item.included {
                                    Icon(.check, size: 14).foregroundStyle(.white)
                                }
                            }
                            .frame(width: 23, height: 23)
                        }
                        .buttonStyle(.flat)

                        VStack(alignment: .leading, spacing: 0) {
                            Text(item.result.name).dmSans(11, weight: 700)
                            Text("\(item.result.quantity) \u{00B7} \(item.result.location.rawValue) \u{00B7} ~\(item.result.daysLeft) days")
                                .dmSans(9, color: Color(hex: 0x8B928B))
                                .padding(.top, 3)
                        }
                        .padding(.leading, 11)
                        .frame(maxWidth: .infinity, alignment: .leading)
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

        SheetPrimaryButton(title: "Add \(included.count) items to kitchen", isEnabled: !included.isEmpty) {
            importEditableItems()
        }
        SheetSecondaryButton(title: "Scan again") {
            editableItems = []
            scanner.reset()
            state.scanType = nil
        }
    }

    // MARK: - Helpers

    private func useMockData(_ scanType: ScanType) {
        let results = MockData.scanResults(for: scanType)
        editableItems = results.map { EditableScanItem(result: $0, included: true) }
    }

    private func importEditableItems() {
        let included = editableItems.filter(\.included).map(\.result)
        state.importScanResults(included)
    }
}

/// A scan result that can be toggled on/off and edited before import.
struct EditableScanItem: Identifiable {
    let id = UUID()
    var result: ScanResult
    var included: Bool
}
