import Foundation

enum SnippetToolClientError: LocalizedError {
    case protocolError(String)
    case commandFailed(String)

    var errorDescription: String? {
        switch self {
        case .protocolError(let message):
            return message
        case .commandFailed(let message):
            return message
        }
    }
}

protocol SnippetToolClientProtocol: Sendable {
    func suggest(query: String, limit: Int) async throws -> [SearchCandidate]
    func resolve(id: String) async throws -> String
    func add(text: String, name: String?) async throws -> AddResponse
    func delete(id: String) async throws
    func isHealthy() async -> Bool
    func isCompatible() async -> Bool
}

actor SnippetToolClient: SnippetToolClientProtocol {
    private static let requestTimeoutSeconds: TimeInterval = 30
    private static let probeTimeoutSeconds: TimeInterval = 8

    private let apiBaseURL: URL

    init(
        apiBaseURLString: String = ProcessInfo.processInfo.environment["STS_API_BASE_URL"] ?? defaultApiBaseURL
    ) {
        self.apiBaseURL = URL(string: apiBaseURLString) ?? URL(string: defaultApiBaseURL)!
    }

    func suggest(query: String, limit: Int = searchLimit) async throws -> [SearchCandidate] {
        let body = try JSONSerialization.data(
            withJSONObject: ["query": query, "limit": limit],
            options: []
        )
        let payload: SearchResponse = try await request(path: "/suggest", method: "POST", body: body)
        return payload.candidates
    }

    func resolve(id: String) async throws -> String {
        let body = try JSONSerialization.data(withJSONObject: ["id": id], options: [])
        let payload: ResolveResponse = try await request(path: "/resolve", method: "POST", body: body)
        let text = payload.text
        if text.isEmpty {
            throw SnippetToolClientError.protocolError("resolve returned empty text")
        }
        return text
    }

    func add(text: String, name: String?) async throws -> AddResponse {
        var payload: [String: String] = ["text": text]
        if let name, !name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            payload["name"] = name
        }

        let body = try JSONSerialization.data(withJSONObject: payload, options: [])
        return try await request(path: "/add", method: "POST", body: body)
    }

    func delete(id: String) async throws {
        let body = try JSONSerialization.data(withJSONObject: ["id": id], options: [])
        let _: BulkDeleteResponse = try await request(path: "/delete", method: "POST", body: body)
    }

    func isHealthy() async -> Bool {
        do {
            let payload: HealthResponse = try await request(path: "/health", method: "GET", timeout: Self.probeTimeoutSeconds)
            return payload.ok
        } catch {
            return false
        }
    }

    func isCompatible() async -> Bool {
        do {
            let payload: CompatibilityResponse = try await request(
                path: "/compat",
                method: "GET",
                timeout: Self.probeTimeoutSeconds
            )
            return payload.compatibility == apiCompatibilityMarker
        } catch {
            return false
        }
    }

    private func request<T: Decodable>(
        path: String,
        method: String,
        body: Data? = nil,
        timeout: TimeInterval? = nil
    ) async throws -> T {
        let data = try await requestData(path: path, method: method, body: body, timeout: timeout)
        do {
            return try JSONDecoder().decode(T.self, from: data)
        } catch {
            throw SnippetToolClientError.protocolError("failed to decode API response: \(error.localizedDescription)")
        }
    }

    private func requestData(
        path: String,
        method: String,
        body: Data?,
        timeout: TimeInterval?
    ) async throws -> Data {
        let targetURL = apiBaseURL.appendingPathComponent(path.trimmingCharacters(in: CharacterSet(charactersIn: "/")))
        var request = URLRequest(url: targetURL)
        request.httpMethod = method
        request.httpBody = body
        request.timeoutInterval = timeout ?? Self.requestTimeoutSeconds
        if body != nil {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }

        let responseData: Data
        let responseObject: URLResponse
        do {
            (responseData, responseObject) = try await URLSession.shared.data(for: request)
        } catch {
            let urlError = error as? URLError
            if urlError?.code == .timedOut {
                throw SnippetToolClientError.commandFailed("API request timed out: \(method) \(targetURL.absoluteString)")
            }
            throw SnippetToolClientError.commandFailed("API request failed: \(error.localizedDescription)")
        }

        guard let httpResponse = responseObject as? HTTPURLResponse else {
            throw SnippetToolClientError.commandFailed("API did not return an HTTP response.")
        }

        if (200..<300).contains(httpResponse.statusCode) {
            return responseData
        }

        if let payload = try? JSONDecoder().decode(ErrorEnvelope.self, from: responseData) {
            throw SnippetToolClientError.commandFailed("\(payload.error.code): \(payload.error.message)")
        }

        let rawBody = String(data: responseData, encoding: .utf8)?
            .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        if rawBody.isEmpty {
            throw SnippetToolClientError.commandFailed("API returned HTTP \(httpResponse.statusCode).")
        }
        throw SnippetToolClientError.commandFailed("API returned HTTP \(httpResponse.statusCode): \(rawBody)")
    }
}
