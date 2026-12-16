import Foundation
import UIKit

/// Client for the Remmi backend's fridge endpoint (`backend/api`, `POST /v1/fridge/scan`): uploads a photo of
/// shelves, a fruit bowl or a counter and returns the detected foods for review. Uses the same server address
/// and photo encoding as receipt scanning.
enum FridgeScanAPI {

    /// Detection takes well under a second, but the first scan after starting the server also loads the model
    /// (and downloads it once).
    static let timeout: TimeInterval = 90

    struct Outcome {
        let results: [ScanResult]
        /// Every food the detector can recognise (for the empty-result message).
        let knownFoods: [String]
        let seconds: Double?
    }

    static func scan(_ image: UIImage, serverURL: String) async throws -> Outcome {
        let endpoint: URL
        do {
            endpoint = try ReceiptScanAPI.endpointURL(serverURL, path: "/v1/fridge/scan")
        } catch ReceiptScanError.noServerAddress {
            throw FridgeScanError.noServerAddress
        } catch {
            throw FridgeScanError.invalidServerAddress(serverURL)
        }
        guard let jpeg = ReceiptScanAPI.jpegData(for: image, quality: 0.9) else { throw FridgeScanError.imageEncodingFailed }

        let boundary = "remmi-\(UUID().uuidString)"
        var request = URLRequest(url: endpoint, timeoutInterval: timeout)
        request.httpMethod = "POST"
        request.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        var body = Data()
        body.append(Data("--\(boundary)\r\n".utf8))
        body.append(Data("Content-Disposition: form-data; name=\"image\"; filename=\"fridge.jpg\"\r\n".utf8))
        body.append(Data("Content-Type: image/jpeg\r\n\r\n".utf8))
        body.append(jpeg)
        body.append(Data("\r\n--\(boundary)--\r\n".utf8))
        request.httpBody = body

        let server = endpoint.host.map { "\($0):\(endpoint.port ?? 80)" } ?? serverURL
        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await URLSession.shared.data(for: request)
        } catch let error as URLError {
            throw FridgeScanError.network(error, server: server)
        }
        guard let http = response as? HTTPURLResponse else { throw FridgeScanError.badResponse("no HTTP response") }
        guard (200..<300).contains(http.statusCode) else {
            if http.statusCode == 404 { throw FridgeScanError.serverTooOld(server) }
            let detail = try? JSONDecoder().decode(FridgeErrorBody.self, from: data).error
            throw FridgeScanError.server(status: http.statusCode, code: detail?.code, message: detail?.message)
        }

        let decoded: FridgeScanResponse
        do {
            decoded = try FridgeScanResult.decode(data)
        } catch {
            throw FridgeScanError.badResponse("the server's reply could not be read (\(error.localizedDescription))")
        }
        return Outcome(results: FridgeScanResult.scanResults(decoded),
                       knownFoods: decoded.fridge.knownFoods,
                       seconds: decoded.seconds?["detect"] ?? nil)
    }
}

enum FridgeScanError: LocalizedError {
    case noServerAddress
    case invalidServerAddress(String)
    case imageEncodingFailed
    case network(URLError, server: String)
    case serverTooOld(String)
    case server(status: Int, code: String?, message: String?)
    case badResponse(String)

    var errorDescription: String? {
        switch self {
        case .noServerAddress:
            return "Enter the Remmi server address first: long-press the \"Scan your fridge\" title to show the field (your Mac's address, e.g. http://192.168.1.20:8000)."
        case .invalidServerAddress(let text):
            return "\"\(text)\" is not a valid server address. Use the form http://192.168.1.20:8000."
        case .imageEncodingFailed:
            return "The photo could not be converted to JPEG. Try another photo."
        case .network(let error, let server):
            switch error.code {
            case .timedOut:
                return "The Remmi server at \(server) took too long to answer. The first fridge scan loads the food detector; try again."
            case .cannotConnectToHost, .cannotFindHost, .networkConnectionLost, .dnsLookupFailed:
                return "Couldn't reach the Remmi server at \(server). Check it is running (python -m api --host 0.0.0.0) and that this device is on the same Wi-Fi. Long-press the title to change the address."
            case .notConnectedToInternet:
                return "This device is offline, so the photo could not be sent to the Remmi server at \(server)."
            case .appTransportSecurityRequiresSecureConnection:
                return "iOS blocked the connection to \(server). Use the Mac's local address (http://192.168.x.x:8000)."
            default:
                return "Couldn't reach the Remmi server at \(server): \(error.localizedDescription)"
            }
        case .serverTooOld(let server):
            return "The Remmi server at \(server) has no fridge scanner. Restart it from the feature/cv-integration branch."
        case .server(let status, let code, let message):
            if code == "detector_unavailable" {
                return "The server's food detector couldn't start\(message.map { ": \($0)" } ?? ""). The first fridge scan downloads the model, so the Mac needs internet once."
            }
            if let message, !message.isEmpty { return "The server couldn't read this photo: \(message)" }
            return "The server returned an error (HTTP \(status)\(code.map { ", \($0)" } ?? ""))."
        case .badResponse(let detail):
            return "The Remmi server sent an unexpected reply: \(detail)."
        }
    }
}

private struct FridgeErrorBody: Decodable {
    struct Detail: Decodable { let code: String?; let message: String? }
    let error: Detail
}
