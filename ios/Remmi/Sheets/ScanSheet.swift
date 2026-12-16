import SwiftUI

/// "Smart import": choose a scan source, capture with camera or photo library, read it (receipts: the Remmi
/// OCR server; experimental: Apple Vision on the device), then review and correct the results before adding
/// them to the kitchen.
struct ScanSheet: View {
    @EnvironmentObject private var state: AppState
    @StateObject private var scanner = ScannerService()
    @State private var showingCamera = false
    @State private var showingPhotoLibrary = false
    @State private var editableItems: [EditableScanItem] = []
    /// The Remmi server's address, kept between launches.
    @AppStorage("remmiServerURL") private var serverURL = ReceiptScanAPI.defaultServerURL
    /// Receipts only: read with the experimental Apple Vision baseline instead of the server.
    @State private var useVisionBaseline = false
    /// Where the items on the review screen came from.
    @State private var reviewSource: ReviewSource = .remmiServer

    enum ReviewSource {
        case remmiServer, appleVision, demo

        var label: String {
            switch self {
            case .remmiServer: "REVIEW SCAN \u{00B7} REMMI OCR"
            case .appleVision: "REVIEW SCAN \u{00B7} APPLE VISION (EXPERIMENTAL)"
            case .demo: "REVIEW SCAN \u{00B7} DEMO DATA"
            }
        }
    }

    var body: some View {
        Group {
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
        // Watched here, on a view that is always shown: the capture view is replaced by the processing view
        // while a scan runs, so a watcher inside it would miss the results arriving.
        .onChange(of: scanner.extractedItems) {
            if !scanner.extractedItems.isEmpty {
                // Lines the parser marks uncertain may not be purchases: they start unchecked.
                editableItems = scanner.extractedItems.map {
                    EditableScanItem(result: $0, included: !($0.receiptLine?.uncertain ?? false))
                }
                reviewSource = scanner.engine == .remmiServer ? .remmiServer : .appleVision
            }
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
            Text("Receipts are read by the Remmi OCR server. Fridge photos use Apple Vision on this device.").dmSans(9)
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

    /// Receipts are read by the Remmi OCR server unless the user picks the experimental Apple Vision baseline.
    /// The fridge scan always uses Apple Vision (the server reads receipts only).
    private func usesServer(_ scanType: ScanType) -> Bool {
        scanType == .receipt && !useVisionBaseline
    }

    private func process(_ image: UIImage, _ scanType: ScanType) {
        if usesServer(scanType) {
            scanner.scanReceiptOnServer(image, serverURL: serverURL)
        } else {
            scanner.processImage(image)
        }
    }

    @ViewBuilder
    private func captureView(_ scanType: ScanType) -> some View {
        SheetHeader(
            label: scanType == .receipt ? "RECEIPT SCAN" : "FRIDGE SCAN",
            title: scanType == .receipt ? "Scan your receipt" : "Scan your fridge",
            intro: scanType == .receipt
                ? (usesServer(scanType)
                    ? "Take a photo of your grocery receipt. The Remmi OCR server reads it, and you check every item before it's added."
                    : "Experimental: Apple Vision reads the receipt on this device with simple line rules, not the Remmi OCR pipeline.")
                : "Experimental: Apple Vision reads any text in the photo on this device. It does not recognise food itself."
        )

        if let error = scanner.errorMessage {
            HStack(alignment: .top, spacing: 8) {
                Icon(.close, size: 14)
                    .foregroundStyle(Color(hex: 0x9A594B))
                    .padding(.top, 1)
                Text(error)
                    .dmSans(10, lineHeight: 1.45, color: Color(hex: 0x7E4A3F))
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(12)
            .card(radius: 14, fill: Color(hex: 0xFBEFEA), border: Color(hex: 0xEBCFC5))
            .padding(.bottom, 12)
        }

        if usesServer(scanType) {
            VStack(alignment: .leading, spacing: 6) {
                Text("REMMI SERVER").dmSans(8, weight: 700, tracking: 0.1, color: Color(hex: 0x758078))
                StyledTextField(placeholder: "http://192.168.1.20:8000", text: $serverURL, style: .form)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .keyboardType(.URL)
                Text("Start it on your Mac with python -m api. On an iPhone, use your Mac's Wi-Fi address.")
                    .dmSans(9, color: Color(hex: 0x8D958E))
            }
            .padding(.bottom, 14)
        }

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

            if scanType == .receipt {
                Button {
                    useVisionBaseline.toggle()
                    scanner.errorMessage = nil
                } label: {
                    Text(useVisionBaseline ? "Use the Remmi OCR server instead"
                                           : "Try the experimental on-device reader (Apple Vision)")
                        .dmSans(10, weight: 600, color: Color(hex: 0x6A746C))
                        .frame(maxWidth: .infinity)
                        .frame(height: 36)
                }
                .buttonStyle(.flat)
            }

            SheetSecondaryButton(title: "Use demo data instead") {
                useMockData(scanType)
            }
        }
        .sheet(isPresented: $showingCamera) {
            CameraView(
                onCapture: { image in
                    showingCamera = false
                    process(image, scanType)
                },
                onCancel: { showingCamera = false }
            )
            .ignoresSafeArea()
        }
        .sheet(isPresented: $showingPhotoLibrary) {
            PhotoPickerView(
                onCapture: { image in
                    showingPhotoLibrary = false
                    process(image, scanType)
                },
                onCancel: { showingPhotoLibrary = false }
            )
            .ignoresSafeArea()
        }
    }

    // MARK: - Processing

    private var processingView: some View {
        VStack(spacing: 16) {
            SheetHeader(
                label: "PROCESSING",
                title: scanner.engine == .remmiServer ? "Reading your receipt..." : "Analyzing image...",
                intro: scanner.engine == .remmiServer
                    ? "Uploading the photo to the Remmi OCR server and reading every line. This usually takes 5 to 30 seconds."
                    : "Running Apple Vision text recognition on this device (experimental)."
            )
            ProgressView()
                .progressViewStyle(.circular)
                .scaleEffect(1.2)
                .padding(.vertical, 20)
        }
    }

    // MARK: - Review Results

    @ViewBuilder
    private var reviewResults: some View {
        let included = editableItems.filter(\.included)
        SheetHeader(
            label: reviewSource.label,
            title: "\(included.count) items found",
            intro: "Check each item: fix its name or quantity, untick it to leave it out, or remove it. Nothing is added until you confirm."
        )

        if reviewSource == .remmiServer, let outcome = scanner.receiptOutcome, outcome.receiptNeedsReview {
            Text("Check this receipt carefully: " + outcome.receiptReviewReasons.joined(separator: ", ") + ".")
                .dmSans(10, lineHeight: 1.45, color: Color(hex: 0x8A5A1F))
                .fixedSize(horizontal: false, vertical: true)
                .padding(12)
                .frame(maxWidth: .infinity, alignment: .leading)
                .card(radius: 14, fill: Color(hex: 0xFFF6E8), border: Color(hex: 0xEED9B6))
                .padding(.bottom, 12)
        }

        // The list scrolls once it is taller than about half the screen, so long receipts are never squashed.
        ViewThatFits(in: .vertical) {
            itemsCard
            ScrollView(showsIndicators: true) { itemsCard }
        }
        .frame(maxHeight: maxListHeight)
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

    private var maxListHeight: CGFloat {
        let scene = UIApplication.shared.connectedScenes.first { $0 is UIWindowScene } as? UIWindowScene
        return (scene?.screen.bounds.height ?? 800) * 0.45
    }

    @ViewBuilder
    private var itemsCard: some View {
        VStack(spacing: 0) {
            ForEach($editableItems) { $item in
                let isLast = item.id == editableItems.last?.id
                VStack(spacing: 0) {
                    HStack(alignment: .top, spacing: 0) {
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
                        .padding(.top, 2)
                        .accessibilityLabel(item.included ? "Included" : "Left out")

                        VStack(alignment: .leading, spacing: 0) {
                            TextField("Item name", text: $item.result.name)
                                .dmSans(11, weight: 700)
                                .autocorrectionDisabled()
                            HStack(spacing: 4) {
                                TextField("Quantity", text: $item.result.quantity)
                                    .dmSans(9, color: Color(hex: 0x5F6961))
                                    .fixedSize()
                                Text("\u{00B7} \(item.result.location.rawValue) \u{00B7} ~\(item.result.daysLeft) days")
                                    .dmSans(9, color: Color(hex: 0x8B928B))
                            }
                            .padding(.top, 3)
                            if let line = item.result.receiptLine {
                                receiptDetail(line)
                            }
                        }
                        .padding(.leading, 11)
                        .frame(maxWidth: .infinity, alignment: .leading)

                        Button {
                            let id = item.id
                            editableItems.removeAll { $0.id == id }
                        } label: {
                            Icon(.trash, size: 16)
                                .foregroundStyle(Color(hex: 0x9AA29B))
                                .frame(width: 32, height: 32)
                        }
                        .buttonStyle(.flat)
                        .accessibilityLabel("Remove \(item.result.name)")
                    }
                    .padding(.vertical, 10)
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
    }

    /// What the receipt said for this line, how it was read, and why it needs checking.
    @ViewBuilder
    private func receiptDetail(_ line: ReceiptLine) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            let price = line.lineTotal.map { String(format: " \u{00B7} $%.2f", $0) } ?? ""
            Text("Receipt: \(line.descriptionRaw)\(price)")
                .dmSans(9, color: Color(hex: 0x8B928B))
                .lineLimit(2)
            if let size = line.packageSize {
                Text("Package size: \(size)").dmSans(9, color: Color(hex: 0x8B928B))
            }
            if line.inventoryAssumed, line.inventoryBasis == "assumed_one_package" {
                Text("Quantity not printed: assumed one package").dmSans(9, color: Color(hex: 0x8B928B))
            }
            if !line.corrections.isEmpty {
                Text("Corrected: " + line.corrections.joined(separator: "; "))
                    .dmSans(9, color: Color(hex: 0x8B928B))
                    .lineLimit(2)
            }
            if line.uncertain {
                Text("Possibly not a purchase: left out unless you tick it")
                    .dmSans(9, weight: 700, color: Color(hex: 0xB57A2D))
            }
            if line.reviewRequired, !line.reviewReasons.isEmpty {
                Text("Check: " + line.reviewReasons.joined(separator: ", "))
                    .dmSans(9, weight: 700, color: Color(hex: 0xB57A2D))
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.top, 4)
    }

    // MARK: - Helpers

    private func useMockData(_ scanType: ScanType) {
        let results = MockData.scanResults(for: scanType)
        reviewSource = .demo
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
