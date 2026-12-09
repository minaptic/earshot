import Foundation

final class EarShotApiClient {
    private let session: URLSession = {
        let cfg = URLSessionConfiguration.default
        cfg.timeoutIntervalForRequest = 4
        return URLSession(configuration: cfg)
    }()

    func getStatus(baseUrl: String) async throws -> EarShotStatus {
        let url = URL(string: "\(baseUrl)/api/status")!
        let (data, _) = try await session.data(from: url)
        return try JSONDecoder().decode(EarShotStatus.self, from: data)
    }

    func startLearn(baseUrl: String, slot: Int, name: String) async throws {
        try await post(url: "\(baseUrl)/api/learn", body: ["slot": slot, "name": name])
    }

    func cancelLearn(baseUrl: String) async throws {
        try await post(url: "\(baseUrl)/api/learn", body: ["cancel": true])
    }

    func deleteSlot(baseUrl: String, slot: Int) async throws {
        try await post(url: "\(baseUrl)/api/slots", body: ["slot": slot, "delete": true])
    }

    func clearAlarms(baseUrl: String) async throws {
        try await post(url: "\(baseUrl)/api/clear_alarms", body: [:])
    }

    func setSensitivity(baseUrl: String, sensitivity: Int) async throws {
        try await post(url: "\(baseUrl)/api/config", body: ["sensitivity": sensitivity])
    }

    private func post(url: String, body: [String: Any]) async throws {
        var req = URLRequest(url: URL(string: url)!)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONSerialization.data(withJSONObject: body)
        _ = try await session.data(for: req)
    }
}
