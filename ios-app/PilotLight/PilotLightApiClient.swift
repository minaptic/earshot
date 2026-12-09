import Foundation

final class PilotLightApiClient {
    private let session: URLSession

    init(session: URLSession = .shared) {
        self.session = session
    }

    func getStatus(baseUrl: String) async throws -> PilotLightStatus {
        let data = try await request(baseUrl: baseUrl, path: "/api/status", method: "GET")
        return try JSONDecoder().decode(PilotLightStatus.self, from: data)
    }

    func getConfig(baseUrl: String) async throws -> PilotLightConfig {
        let data = try await request(baseUrl: baseUrl, path: "/api/config", method: "GET")
        return try JSONDecoder().decode(PilotLightConfig.self, from: data)
    }

    func updateConfig(baseUrl: String, cfg: PilotLightConfig) async throws -> PilotLightConfig {
        let body = try JSONEncoder().encode(cfg)
        let data = try await request(baseUrl: baseUrl, path: "/api/config", method: "POST", body: body)
        return try JSONDecoder().decode(PilotLightConfig.self, from: data)
    }

    func setLightMode(baseUrl: String, mode: Int) async throws {
        let body = try JSONSerialization.data(withJSONObject: ["light_mode": mode])
        _ = try await request(baseUrl: baseUrl, path: "/api/control", method: "POST", body: body)
    }

    func setFlashlight(baseUrl: String, on: Bool? = nil, level: Int? = nil) async throws {
        var dict: [String: Any] = [:]
        if let on { dict["torch_on"] = on }
        if let level { dict["torch_level"] = level }
        let body = try JSONSerialization.data(withJSONObject: dict)
        _ = try await request(baseUrl: baseUrl, path: "/api/control", method: "POST", body: body)
    }

    func setManualRgb(baseUrl: String, r: Int, g: Int, b: Int, torchOn: Bool? = nil) async throws {
        var dict: [String: Any] = ["r": r, "g": g, "b": b]
        if let torchOn { dict["torch_on"] = torchOn }
        let body = try JSONSerialization.data(withJSONObject: dict)
        _ = try await request(baseUrl: baseUrl, path: "/api/control", method: "POST", body: body)
    }

    func setGlow(
        baseUrl: String,
        on: Bool? = nil,
        level: Int? = nil,
        r: Int? = nil,
        g: Int? = nil,
        b: Int? = nil
    ) async throws {
        var dict: [String: Any] = [:]
        if let on { dict["rgb_on"] = on }
        if let level { dict["rgb_level"] = level }
        if let r, let g, let b {
            dict["r"] = r
            dict["g"] = g
            dict["b"] = b
        }
        let body = try JSONSerialization.data(withJSONObject: dict)
        _ = try await request(baseUrl: baseUrl, path: "/api/control", method: "POST", body: body)
    }

    func saveWifi(baseUrl: String, ssid: String, password: String) async throws {
        let body = try JSONSerialization.data(withJSONObject: ["ssid": ssid, "password": password])
        _ = try await request(baseUrl: baseUrl, path: "/api/wifi", method: "POST", body: body)
    }

    func switchRadioMode(baseUrl: String, mode: String) async throws {
        let body = try JSONSerialization.data(withJSONObject: ["radio_mode": mode])
        _ = try await request(baseUrl: baseUrl, path: "/api/mode", method: "POST", body: body)
    }

    func rebootToRecovery(baseUrl: String) async throws {
        _ = try await request(baseUrl: baseUrl, path: "/api/recovery", method: "POST", body: Data("{}".utf8))
    }

    private func request(baseUrl: String, path: String, method: String, body: Data? = nil) async throws -> Data {
        let cleanBase = baseUrl.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        guard let url = URL(string: "\(cleanBase)\(path)") else {
            throw URLError(.badURL)
        }
        var req = URLRequest(url: url)
        req.httpMethod = method
        req.timeoutInterval = 4.0
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        if let body {
            req.httpBody = body
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        let (data, resp) = try await session.data(for: req)
        if let http = resp as? HTTPURLResponse, !(200...299).contains(http.statusCode) {
            let msg = String(data: data, encoding: .utf8) ?? ""
            throw NSError(domain: "PilotLightAPI", code: http.statusCode, userInfo: [
                NSLocalizedDescriptionKey: "HTTP \(http.statusCode): \(msg)"
            ])
        }
        return data
    }
}
