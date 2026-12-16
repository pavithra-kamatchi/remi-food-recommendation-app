import Foundation
import UIKit

/// Client for the Remmi backend's receipt endpoint (`backend/api`, `POST /v1/receipts/scan`).
///
/// The server runs the Python OCR pipeline (EasyOCR, row reconstruction, contextual parser) and returns its
/// `receipt-items/1` result. This file decodes the parts the app uses and maps each purchased line onto the
/// review screen's `ScanResult`, keeping what the OCR read (description, quantities, weights, package size,
/// corrections and review flags) in `ScanResult.receiptLine`.
enum ReceiptScanAPI {

    /// Where the simulator finds a server started on the same Mac. A physical iPhone needs the Mac's
    /// address on the local network instead (entered in the scan screen), e.g. `http://192.168.1.20:8000`.
    static var defaultServerURL: String {
        #if targetEnvironment(simulator)
        return "http://127.0.0.1:8000"
        #else
        return ""
        #endif
    }

    /// The upload's longest side. Receipt text stays legible and the upload stays small.
    static let maxPixelSide: CGFloat = 3000

    /// OCR on a CPU can take tens of seconds for a large photo.
    static let timeout: TimeInterval = 120

    // MARK: - Scanning

    struct Outcome {
        let results: [ScanResult]
        /// Receipt-level review: `review_required` and its reasons, in plain words.
        let receiptNeedsReview: Bool
        let receiptReviewReasons: [String]
        let storeName: String?
        let total: Double?
        let seconds: Double?
    }

    /// Uploads `image` as JPEG and maps the server's result. Throws `ReceiptScanError` with a message for the user.
    static func scan(_ image: UIImage, serverURL: String) async throws -> Outcome {
        let endpoint = try endpointURL(serverURL)
        guard let jpeg = jpegData(for: image) else { throw ReceiptScanError.imageEncodingFailed }

        let boundary = "remmi-\(UUID().uuidString)"
        var request = URLRequest(url: endpoint, timeoutInterval: timeout)
        request.httpMethod = "POST"
        request.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.httpBody = multipartBody(jpeg: jpeg, boundary: boundary)

        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await URLSession.shared.data(for: request)
        } catch let error as URLError {
            throw ReceiptScanError.network(error, server: endpoint.host.map { "\($0):\(endpoint.port ?? 80)" } ?? serverURL)
        }
        guard let http = response as? HTTPURLResponse else { throw ReceiptScanError.badResponse("no HTTP response") }
        guard (200..<300).contains(http.statusCode) else {
            let detail = (try? JSONDecoder().decode(ServerErrorBody.self, from: data))?.error
            throw ReceiptScanError.server(status: http.statusCode, code: detail?.code, message: detail?.message)
        }

        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let body: ScanResponse
        do {
            body = try decoder.decode(ScanResponse.self, from: data)
        } catch {
            throw ReceiptScanError.badResponse("the server's reply could not be read (\(error.localizedDescription))")
        }
        guard body.receipt.schema == "receipt-items/1" else {
            throw ReceiptScanError.badResponse("unexpected result format \(body.receipt.schema)")
        }

        return Outcome(
            results: body.receipt.items.map(scanResult(for:)),
            receiptNeedsReview: body.receipt.reviewRequired,
            receiptReviewReasons: body.receipt.reviewReasons.map(plainReason),
            storeName: body.receipt.storeName,
            total: body.receipt.total,
            seconds: body.seconds?["request"] ?? body.seconds?["total"]
        )
    }

    /// The server address as typed, normalised, plus `path` (the receipt endpoint unless another is given;
    /// the fridge scan uses the same address).
    static func endpointURL(_ serverURL: String, path: String = "/v1/receipts/scan") throws -> URL {
        var text = serverURL.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { throw ReceiptScanError.noServerAddress }
        if !text.contains("://") { text = "http://" + text }
        while text.hasSuffix("/") { text.removeLast() }
        guard let url = URL(string: text + path), url.host != nil else {
            throw ReceiptScanError.invalidServerAddress(serverURL)
        }
        return url
    }

    // MARK: - Photo to JPEG

    /// Redraws the photo upright (so no EXIF orientation is needed), at most `maxPixelSide` on its longest
    /// side, and encodes it as JPEG. iPhone photos are often HEIC, which the server does not accept.
    ///
    /// Quality is the maximum on purpose: on a small receipt image, Apple's encoder at 0.9 or 0.95 changed how
    /// EasyOCR read a weight line (a 0.442 kg weight became a separate unreadable line), while 1.0 reproduced
    /// the uncompressed result exactly. The upload stays a few MB at most.
    static func jpegData(for image: UIImage, quality: CGFloat = 1.0) -> Data? {
        let pixelSize = CGSize(width: image.size.width * image.scale, height: image.size.height * image.scale)
        guard pixelSize.width > 0, pixelSize.height > 0 else { return nil }
        let factor = min(1, maxPixelSide / max(pixelSize.width, pixelSize.height))
        let target = CGSize(width: (pixelSize.width * factor).rounded(), height: (pixelSize.height * factor).rounded())
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        format.opaque = true
        let upright = UIGraphicsImageRenderer(size: target, format: format).image { _ in
            image.draw(in: CGRect(origin: .zero, size: target))
        }
        return upright.jpegData(compressionQuality: quality)
    }

    private static func multipartBody(jpeg: Data, boundary: String) -> Data {
        var body = Data()
        body.append(Data("--\(boundary)\r\n".utf8))
        body.append(Data("Content-Disposition: form-data; name=\"image\"; filename=\"receipt.jpg\"\r\n".utf8))
        body.append(Data("Content-Type: image/jpeg\r\n\r\n".utf8))
        body.append(jpeg)
        body.append(Data("\r\n--\(boundary)--\r\n".utf8))
        return body
    }

    // MARK: - Mapping to the review screen

    static func scanResult(for item: ReceiptItem) -> ScanResult {
        let rawName = (item.nameRaw?.isEmpty == false ? item.nameRaw : item.descriptionRaw) ?? "Unreadable line"
        let name = rawName.capitalized
        let line = receiptLine(for: item)
        return ScanResult(
            name: name,
            quantity: inventoryText(item),
            location: ScannerService.guessLocation(for: name),
            daysLeft: ScannerService.estimateExpiration(for: name),
            receiptLine: line
        )
    }

    static func receiptLine(for item: ReceiptItem) -> ReceiptLine {
        var corrections: [String] = []
        if let c = item.quantity?.corrections, !c.isEmpty { corrections.append("quantity: " + c.joined(separator: ", ")) }
        if let c = item.packageSize?.corrections, !c.isEmpty { corrections.append("size: " + c.joined(separator: ", ")) }
        if let c = item.lineTotal?.corrections, !c.isEmpty { corrections.append("price: " + c.joined(separator: ", ")) }
        if let c = item.unitPrice?.corrections, !c.isEmpty { corrections.append("unit price: " + c.joined(separator: ", ")) }

        var quantityText: String?
        if let q = item.quantity, q.observed == true, let v = q.value {
            quantityText = "\(format(v)) \(q.unit ?? "")".trimmingCharacters(in: .whitespaces)
        }

        return ReceiptLine(
            descriptionRaw: item.descriptionRaw ?? item.nameRaw ?? "",
            nameRaw: item.nameRaw ?? "",
            quantityText: quantityText,
            quantityKind: item.quantity?.observed == true ? item.quantity?.kind : nil,
            packageSize: packageSizeText(item.packageSize),
            inventoryBasis: item.inventoryQuantity?.basis,
            inventoryAssumed: item.inventoryQuantity?.assumed ?? true,
            lineTotal: item.lineTotal?.value,
            priceProvenance: item.lineTotal?.provenance,
            uncertain: item.status != "item",
            reviewRequired: item.reviewRequired ?? false,
            reviewReasons: (item.reviewReasons ?? []).map(plainReason),
            corrections: corrections
        )
    }

    /// What goes in the kitchen's quantity field, from `inventory_quantity` (the handoff's rules: weighed amounts
    /// as bought; otherwise the count, or one package when the receipt prints no quantity).
    static func inventoryText(_ item: ReceiptItem) -> String {
        guard let inv = item.inventoryQuantity, let value = inv.value else { return "1 item" }
        switch inv.basis {
        case "purchased_weight":
            return "\(format(value)) \(inv.unit ?? "")".trimmingCharacters(in: .whitespaces)
        case "purchased_count":
            return value == 1 ? "1 item" : "\(format(value)) items"
        default:
            if let size = packageSizeText(item.packageSize), item.packageSize?.value != nil {
                return "\(format(value)) \u{00D7} \(size)"
            }
            return value == 1 ? "1 item" : "\(format(value)) items"
        }
    }

    static func packageSizeText(_ size: PackageSize?) -> String? {
        guard let size else { return nil }
        let unit = size.unit ?? ""
        let base = size.value.map { "\(format($0)) \(unit)" } ?? unit
        guard !base.trimmingCharacters(in: .whitespaces).isEmpty else { return nil }
        switch size.status {
        case "observed", nil: return base
        case "corrected": return base + " (corrected)"
        case "candidate": return base + " (possible)"
        default: return base
        }
    }

    private static func format(_ value: Double) -> String {
        value == value.rounded() ? String(Int(value)) : String(format: "%g", value)
    }

    /// Review reason codes from the parser, in words a shopper understands.
    static func plainReason(_ code: String) -> String {
        // The codes `ocr/parsing/parser.py` emits (item and receipt level).
        let words: [String: String] = [
            "uncertain_item": "may not be a purchase",
            "no_price_found": "price not found",
            "zero_price": "price reads as zero",
            "no_readable_name": "name unreadable",
            "low_ocr_confidence": "hard to read",
            "generic_description": "product not named on the receipt",
            "name_possible_misread": "name may be misread",
            "name_low_ocr_confidence": "name hard to read",
            "price_low_ocr_confidence": "price hard to read",
            "ambiguous_row_geometry": "line layout unclear",
            "price_ambiguous": "price unclear",
            "price_read_with_ocr_correction": "price read with a correction",
            "price_corrected_by_arithmetic": "price corrected from the receipt's totals",
            "price_corrected_unverified": "price corrected but not confirmed",
            "quantity_price_total_mismatch": "quantity and price don't add up",
            "quantity_attachment_unverified": "quantity may belong to another line",
            "explains_receipt_mismatch": "may explain the receipt's totals not adding up",
            "ambiguous_amounts": "totals unclear",
            "discount_semantics_undetermined": "discount unclear",
            "most_items_need_review": "most items need checking",
            "receipt_totals_inconsistent": "totals don't add up",
            "no_items_found": "no items found",
        ]
        return words[code] ?? code.replacingOccurrences(of: "_", with: " ")
    }
}

// MARK: - Errors

enum ReceiptScanError: LocalizedError {
    case noServerAddress
    case invalidServerAddress(String)
    case imageEncodingFailed
    case network(URLError, server: String)
    case server(status: Int, code: String?, message: String?)
    case badResponse(String)

    var errorDescription: String? {
        switch self {
        case .noServerAddress:
            return "Enter the Remmi server address first: long-press the \"Scan your receipt\" title to show the field (your Mac's address, e.g. http://192.168.1.20:8000)."
        case .invalidServerAddress(let text):
            return "\"\(text)\" is not a valid server address. Use the form http://192.168.1.20:8000."
        case .imageEncodingFailed:
            return "The photo could not be converted to JPEG. Try another photo."
        case .network(let error, let server):
            switch error.code {
            case .timedOut:
                return "The Remmi server at \(server) took too long to answer. Large photos can take a while on a laptop CPU; try again."
            case .cannotConnectToHost, .cannotFindHost, .networkConnectionLost, .dnsLookupFailed:
                return "Couldn't reach the Remmi server at \(server). Check it is running (python -m api) and that this device is on the same network. Long-press the title to change the address."
            case .notConnectedToInternet:
                return "This device is offline, so the receipt could not be sent to the Remmi server at \(server)."
            case .appTransportSecurityRequiresSecureConnection:
                return "iOS blocked the connection to \(server). Use the Mac's local address (http://192.168.x.x:8000)."
            default:
                return "Couldn't reach the Remmi server at \(server): \(error.localizedDescription)"
            }
        case .server(let status, let code, let message):
            if let message, !message.isEmpty { return "The server couldn't read this receipt: \(message)" }
            return "The server returned an error (HTTP \(status)\(code.map { ", \($0)" } ?? ""))."
        case .badResponse(let detail):
            return "The Remmi server sent an unexpected reply: \(detail)."
        }
    }
}

// MARK: - Response types (decoded with convertFromSnakeCase; optional fields stay optional)

struct ScanResponse: Decodable {
    let schema: String
    let receipt: ReceiptResult
    let seconds: [String: Double]?
}

struct ReceiptResult: Decodable {
    let schema: String
    let items: [ReceiptItem]
    let reviewRequired: Bool
    let reviewReasons: [String]
    let storeName: String?
    let total: Double?

    private enum CodingKeys: String, CodingKey {
        case schema, items, reviewRequired, reviewReasons, metadata
    }

    private struct Metadata: Decodable {
        let storeName: Valued<String>?
        let total: Valued<Double>?
    }

    /// `{"value": ...}`; anything else decodes as nil rather than failing the whole result.
    private struct Valued<T: Decodable>: Decodable {
        let value: T?
        init(from decoder: Decoder) throws {
            let c = try? decoder.container(keyedBy: Key.self)
            value = try? c?.decodeIfPresent(T.self, forKey: .value)
        }
        private enum Key: String, CodingKey { case value }
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        schema = try c.decode(String.self, forKey: .schema)
        items = try c.decode([ReceiptItem].self, forKey: .items)
        reviewRequired = (try? c.decode(Bool.self, forKey: .reviewRequired)) ?? false
        reviewReasons = (try? c.decode([String].self, forKey: .reviewReasons)) ?? []
        let metadata = try? c.decode(Metadata.self, forKey: .metadata)
        storeName = metadata?.storeName?.value ?? nil
        total = metadata?.total?.value ?? nil
    }
}

struct ReceiptItem: Decodable {
    let status: String?
    let nameRaw: String?
    let descriptionRaw: String?
    let textRaw: String?
    let quantity: QuantityField?
    let packageSize: PackageSize?
    let inventoryQuantity: InventoryQuantity?
    let lineTotal: PriceField?
    let unitPrice: PriceField?
    let reviewRequired: Bool?
    let reviewReasons: [String]?
}

struct QuantityField: Decodable {
    let observed: Bool?
    let value: Double?
    let unit: String?
    let kind: String?
    let text: String?
    let corrections: [String]?
}

struct PackageSize: Decodable {
    let value: Double?
    let unit: String?
    let text: String?
    let status: String?
    let corrections: [String]?
}

struct InventoryQuantity: Decodable {
    let value: Double?
    let unit: String?
    let assumed: Bool?
    let basis: String?
}

struct PriceField: Decodable {
    let value: Double?
    let provenance: String?
    let corrections: [String]?
}

private struct ServerErrorBody: Decodable {
    struct Detail: Decodable { let code: String?; let message: String? }
    let error: Detail?
}
