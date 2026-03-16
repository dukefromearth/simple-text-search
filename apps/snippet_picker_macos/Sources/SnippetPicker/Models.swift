import Foundation

struct SearchCandidate: Decodable, Identifiable, Hashable {
    let id: String
    let display: String
    let subtitle: String?
    let preview: String?
}

struct ChainedSnippet: Identifiable, Hashable {
    let id: String
    let display: String
    let subtitle: String?
    let preview: String?
}

extension SearchCandidate {
    func toChainedSnippet() -> ChainedSnippet {
        ChainedSnippet(
            id: id,
            display: display,
            subtitle: subtitle,
            preview: preview
        )
    }
}

struct SearchResponse: Decodable {
    let candidates: [SearchCandidate]
}

struct ResolveResponse: Decodable {
    let text: String
}

struct AddResponse: Decodable {
    let id: String
    let text: String
}

struct HealthResponse: Decodable {
    let ok: Bool
}

struct CompatibilityResponse: Decodable {
    let compatibility: String
}

struct BulkDeleteResponse: Decodable {
    let deleted: Int
}

struct ErrorEnvelope: Decodable {
    let error: ErrorDetail
}

struct ErrorDetail: Decodable {
    let code: String
    let message: String
}
