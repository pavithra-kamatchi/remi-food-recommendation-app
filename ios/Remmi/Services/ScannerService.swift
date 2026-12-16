import AVFoundation
import SwiftUI
import Vision

/// Handles camera capture and OCR text extraction for receipt and fridge scanning.
///
/// Receipts go to the Remmi OCR server (`scanReceiptOnServer`, backend/api): the Python pipeline's
/// structured result. Apple Vision (`processImage`, VNRecognizeTextRequest plus simple line rules) is kept as
/// a separately identified experimental baseline. Fridge photos go to the server's food detector
/// (`scanFridgeOnServer`), with Apple Vision as the same experimental alternative.
final class ScannerService: NSObject, ObservableObject {

    /// Which reader produced `extractedItems`.
    enum Engine: Equatable {
        /// The Remmi OCR server (EasyOCR + row reconstruction + contextual parser).
        case remmiServer
        /// The Remmi server's food detector (Neha's YOLO baseline), for fridge photos.
        case remmiDetector
        /// On-device Apple Vision with simple line rules: the experimental baseline.
        case appleVision
    }

    @Published var engine: Engine = .remmiServer
    /// The server's receipt-level result (review flags, store, total) for the last server scan.
    @Published var receiptOutcome: ReceiptScanAPI.Outcome?
    /// Set when the last fridge scan worked but found no food: the foods the detector knows, for the message.
    @Published var fridgeFoundNothing: [String]?

    @Published var capturedImage: UIImage?
    @Published var recognizedText: String = ""
    @Published var extractedItems: [ScanResult] = []
    @Published var isProcessing = false
    @Published var errorMessage: String?

    // MARK: - OCR Processing

    // MARK: - Remmi OCR server (receipts)

    /// Sends a receipt photo to the Remmi OCR server and maps its result for review. On failure the error
    /// message is shown and nothing else is substituted: no demo data, no fallback to Apple Vision.
    func scanReceiptOnServer(_ image: UIImage, serverURL: String) {
        engine = .remmiServer
        isProcessing = true
        errorMessage = nil
        receiptOutcome = nil
        extractedItems = []
        Task { @MainActor in
            do {
                let outcome = try await ReceiptScanAPI.scan(image, serverURL: serverURL)
                self.receiptOutcome = outcome
                self.isProcessing = false
                if outcome.results.isEmpty {
                    self.errorMessage = "The server found no purchased items on this receipt. Try a sharper photo, "
                        + "taken flat and straight, with the whole receipt in view."
                } else {
                    self.extractedItems = outcome.results
                }
            } catch {
                self.isProcessing = false
                self.errorMessage = error.localizedDescription
            }
        }
    }

    // MARK: - Remmi food detector (fridge photos)

    /// Sends a fridge photo to the Remmi server's food detector and maps its result for review. Finding no food
    /// is reported as such (`fridgeFoundNothing`); a failure shows its message. Nothing is ever substituted.
    func scanFridgeOnServer(_ image: UIImage, serverURL: String) {
        engine = .remmiDetector
        isProcessing = true
        errorMessage = nil
        receiptOutcome = nil
        fridgeFoundNothing = nil
        extractedItems = []
        Task { @MainActor in
            do {
                let outcome = try await FridgeScanAPI.scan(image, serverURL: serverURL)
                self.isProcessing = false
                if outcome.results.isEmpty {
                    self.fridgeFoundNothing = outcome.knownFoods
                } else {
                    self.extractedItems = outcome.results
                }
            } catch {
                self.isProcessing = false
                self.errorMessage = error.localizedDescription
            }
        }
    }

    // MARK: - Apple Vision (experimental baseline)

    /// Performs OCR on the given image using VNRecognizeTextRequest. Experimental baseline: on-device text
    /// recognition plus the simple line rules below, not the Remmi OCR pipeline.
    func processImage(_ image: UIImage) {
        guard let cgImage = image.cgImage else {
            errorMessage = "Could not process image"
            return
        }

        engine = .appleVision
        receiptOutcome = nil
        fridgeFoundNothing = nil
        isProcessing = true
        errorMessage = nil

        let request = VNRecognizeTextRequest { [weak self] request, error in
            DispatchQueue.main.async {
                self?.isProcessing = false

                if let error {
                    self?.errorMessage = "Recognition failed: \(error.localizedDescription)"
                    return
                }

                guard let observations = request.results as? [VNRecognizedTextObservation] else {
                    self?.errorMessage = "No text found"
                    return
                }

                let lines = observations.compactMap { $0.topCandidates(1).first?.string }
                self?.recognizedText = lines.joined(separator: "\n")
                self?.parseOCRResults(lines: lines)
            }
        }

        // Configure for best accuracy
        request.recognitionLevel = .accurate
        request.usesLanguageCorrection = true

        let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
        DispatchQueue.global(qos: .userInitiated).async {
            do {
                try handler.perform([request])
            } catch {
                DispatchQueue.main.async { [weak self] in
                    self?.isProcessing = false
                    self?.errorMessage = "Failed to perform recognition: \(error.localizedDescription)"
                }
            }
        }
    }

    // MARK: - Receipt Parsing

    /// Parses OCR text lines to extract grocery items from a receipt.
    private func parseOCRResults(lines: [String]) {
        var items: [ScanResult] = []

        for line in lines {
            let cleaned = cleanOCRText(line)
            guard !cleaned.isEmpty else { continue }

            // Skip common receipt noise (prices, totals, store info)
            if isReceiptNoise(cleaned) { continue }

            // Try to parse as a grocery item
            if let item = parseGroceryLine(cleaned) {
                items.append(item)
            }
        }

        // De-duplicate by normalized name
        var seen: Set<String> = []
        extractedItems = items.filter { item in
            let normalized = IngredientNormalizer.normalize(item.name)
            if seen.contains(normalized) { return false }
            seen.insert(normalized)
            return true
        }
        if extractedItems.isEmpty {
            errorMessage = "Apple Vision found no grocery items in this photo."
        }
    }

    /// Cleans up garbled or abbreviated OCR text.
    private func cleanOCRText(_ text: String) -> String {
        var cleaned = text.trimmingCharacters(in: .whitespacesAndNewlines)

        // Remove price patterns ($X.XX)
        let pricePattern = try? NSRegularExpression(pattern: #"\$?\d+\.\d{2}"#)
        cleaned = pricePattern?.stringByReplacingMatches(
            in: cleaned, range: NSRange(cleaned.startIndex..., in: cleaned), withTemplate: ""
        ) ?? cleaned

        // Remove common receipt abbreviations
        cleaned = cleaned.replacingOccurrences(of: "ORG ", with: "Organic ")
        cleaned = cleaned.replacingOccurrences(of: "GRN ", with: "Green ")
        cleaned = cleaned.replacingOccurrences(of: "FRZ ", with: "Frozen ")
        cleaned = cleaned.replacingOccurrences(of: "FF ", with: "Free-range ")
        cleaned = cleaned.replacingOccurrences(of: "WHL ", with: "Whole ")
        cleaned = cleaned.replacingOccurrences(of: "LG ", with: "Large ")
        cleaned = cleaned.replacingOccurrences(of: "SM ", with: "Small ")
        cleaned = cleaned.replacingOccurrences(of: "BG ", with: "")
        cleaned = cleaned.replacingOccurrences(of: "PK ", with: "")

        // Remove quantity codes like "1 @" or "2x"
        let qtyPattern = try? NSRegularExpression(pattern: #"\d+\s*[@x]\s*"#)
        cleaned = qtyPattern?.stringByReplacingMatches(
            in: cleaned, range: NSRange(cleaned.startIndex..., in: cleaned), withTemplate: ""
        ) ?? cleaned

        return cleaned.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// Returns true if the line is receipt boilerplate, not a grocery item.
    private func isReceiptNoise(_ text: String) -> Bool {
        let lowered = text.lowercased()
        let noisePatterns = [
            "total", "subtotal", "tax", "change", "cash", "credit", "debit",
            "visa", "mastercard", "receipt", "thank you", "store", "address",
            "phone", "date", "time", "savings", "member", "coupon", "discount",
            "you saved", "balance", "refund", "return", "loyalty", "points",
            "welcome", "goodbye", "have a",
        ]
        return noisePatterns.contains { lowered.contains($0) }
    }

    /// Attempts to parse a cleaned OCR line as a grocery item.
    private func parseGroceryLine(_ text: String) -> ScanResult? {
        let parsed = IngredientNormalizer.parse(text)
        let name = parsed.name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard name.count >= 2 else { return nil }

        // Format quantity string
        let quantity: String
        if let q = parsed.quantity, let u = parsed.unit {
            quantity = "\(Int(q)) \(u)"
        } else if let q = parsed.quantity {
            quantity = "\(Int(q)) item\(q > 1 ? "s" : "")"
        } else {
            quantity = "1 item"
        }

        // Guess storage location based on item type
        let location = Self.guessLocation(for: name)

        // Estimate days until expiration based on item type
        let daysLeft = Self.estimateExpiration(for: name)

        return ScanResult(
            name: name.capitalized,
            quantity: quantity,
            location: location,
            daysLeft: daysLeft
        )
    }

    /// Guesses the appropriate storage location for an item.
    static func guessLocation(for name: String) -> StorageLocation {
        let lowered = name.lowercased()

        let fridgeItems = [
            "milk", "yogurt", "cheese", "egg", "butter", "cream", "juice",
            "lettuce", "spinach", "carrot", "tomato", "pepper", "cucumber",
            "avocado", "berry", "grape", "chicken", "beef", "fish", "tofu",
            "hummus", "salsa", "dressing",
        ]
        let freezerItems = [
            "ice cream", "frozen", "pizza", "fries", "popsicle",
        ]

        if fridgeItems.contains(where: { lowered.contains($0) }) { return .fridge }
        if freezerItems.contains(where: { lowered.contains($0) }) { return .freezer }
        return .pantry
    }

    /// Estimates expiration days based on common food shelf life.
    static func estimateExpiration(for name: String) -> Int {
        let lowered = name.lowercased()

        // Highly perishable (1–5 days)
        let veryFresh = ["spinach", "lettuce", "berry", "berries", "herbs", "basil", "cilantro", "parsley", "mushroom"]
        if veryFresh.contains(where: { lowered.contains($0) }) { return 3 }

        // Fresh (5–10 days)
        let fresh = ["milk", "yogurt", "chicken", "beef", "fish", "tomato", "avocado", "cucumber", "pepper", "grape"]
        if fresh.contains(where: { lowered.contains($0) }) { return 7 }

        // Moderate (2–4 weeks)
        let moderate = ["cheese", "egg", "butter", "carrot", "apple", "orange", "lemon", "lime", "onion", "bread"]
        if moderate.contains(where: { lowered.contains($0) }) { return 14 }

        // Long shelf life (months)
        let shelf = ["rice", "pasta", "can", "bean", "lentil", "oil", "sauce", "spice", "flour", "sugar", "salt"]
        if shelf.contains(where: { lowered.contains($0) }) { return 90 }

        return 10 // Default
    }

    /// Resets state for a new scan.
    func reset() {
        capturedImage = nil
        recognizedText = ""
        extractedItems = []
        isProcessing = false
        errorMessage = nil
        receiptOutcome = nil
        fridgeFoundNothing = nil
    }
}

// MARK: - Camera View

/// UIKit camera view controller wrapped for SwiftUI, used to capture photos
/// for receipt/fridge scanning.
struct CameraView: UIViewControllerRepresentable {
    let onCapture: (UIImage) -> Void
    let onCancel: () -> Void

    func makeUIViewController(context: Context) -> UIImagePickerController {
        let picker = UIImagePickerController()
        picker.sourceType = .camera
        picker.delegate = context.coordinator
        return picker
    }

    func updateUIViewController(_ uiViewController: UIImagePickerController, context: Context) {}

    func makeCoordinator() -> Coordinator {
        Coordinator(onCapture: onCapture, onCancel: onCancel)
    }

    class Coordinator: NSObject, UIImagePickerControllerDelegate, UINavigationControllerDelegate {
        let onCapture: (UIImage) -> Void
        let onCancel: () -> Void

        init(onCapture: @escaping (UIImage) -> Void, onCancel: @escaping () -> Void) {
            self.onCapture = onCapture
            self.onCancel = onCancel
        }

        func imagePickerController(_ picker: UIImagePickerController, didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey: Any]) {
            if let image = info[.originalImage] as? UIImage {
                onCapture(image)
            }
            picker.dismiss(animated: true)
        }

        func imagePickerControllerDidCancel(_ picker: UIImagePickerController) {
            onCancel()
            picker.dismiss(animated: true)
        }
    }
}

/// Photo library picker for when camera is unavailable (simulator).
struct PhotoPickerView: UIViewControllerRepresentable {
    let onCapture: (UIImage) -> Void
    let onCancel: () -> Void

    func makeUIViewController(context: Context) -> UIImagePickerController {
        let picker = UIImagePickerController()
        picker.sourceType = .photoLibrary
        picker.delegate = context.coordinator
        return picker
    }

    func updateUIViewController(_ uiViewController: UIImagePickerController, context: Context) {}

    func makeCoordinator() -> Coordinator {
        Coordinator(onCapture: onCapture, onCancel: onCancel)
    }

    class Coordinator: NSObject, UIImagePickerControllerDelegate, UINavigationControllerDelegate {
        let onCapture: (UIImage) -> Void
        let onCancel: () -> Void

        init(onCapture: @escaping (UIImage) -> Void, onCancel: @escaping () -> Void) {
            self.onCapture = onCapture
            self.onCancel = onCancel
        }

        func imagePickerController(_ picker: UIImagePickerController, didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey: Any]) {
            if let image = info[.originalImage] as? UIImage {
                onCapture(image)
            }
            picker.dismiss(animated: true)
        }

        func imagePickerControllerDidCancel(_ picker: UIImagePickerController) {
            onCancel()
            picker.dismiss(animated: true)
        }
    }
}
