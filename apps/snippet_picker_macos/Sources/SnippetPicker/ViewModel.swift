import AppKit
import Foundation
import SwiftUI

@MainActor
final class PickerViewModel: ObservableObject {
    enum InputMode {
        case typing
        case navigating
    }

    @Published var query = ""
    @Published var results: [SearchCandidate] = []
    @Published var selectedID: String?
    @Published private(set) var chain: [ChainedSnippet] = []
    @Published private(set) var inputMode: InputMode = .typing
    @Published var status = "Starting services..."
    @Published var isBusy = false
    @Published var isReady = false
    @Published var isAddSheetPresented = false
    @Published var addText = ""
    @Published var addName = ""
    @Published var errorMessage: String?

    private var searchTask: Task<Void, Never>?
    private let client: SnippetToolClientProtocol
    private let clipboardWriter: @MainActor @Sendable (String) -> Void
    private let terminateApp: @MainActor @Sendable () -> Void

    init(
        client: SnippetToolClientProtocol = SnippetToolClient(),
        clipboardWriter: @escaping @MainActor @Sendable (String) -> Void = PickerViewModel.defaultClipboardWriter,
        terminateApp: @escaping @MainActor @Sendable () -> Void = { NSApplication.shared.terminate(nil) }
    ) {
        self.client = client
        self.clipboardWriter = clipboardWriter
        self.terminateApp = terminateApp
    }

    func start() {
        Task {
            await startServices()
        }
    }

    func retryConnection() {
        Task {
            await startServices()
        }
    }

    func handleQueryChanged() {
        inputMode = .typing
        scheduleSearch()
    }

    func scheduleSearch() {
        guard isReady else { return }
        let trimmed = query.trimmingCharacters(in: .whitespacesAndNewlines)

        searchTask?.cancel()

        if trimmed.isEmpty {
            results = []
            selectedID = nil
            status = "Type to search snippets"
            return
        }

        searchTask = Task {
            try? await Task.sleep(for: .milliseconds(65))
            guard !Task.isCancelled else { return }
            await performSearch(query: trimmed)
        }
    }

    func copySelectedOrFirstAndClose() {
        Task {
            await copySelectedOrChain(terminateAfterCopy: true)
        }
    }

    func copyCandidate(_ candidate: SearchCandidate, terminateAfterCopy: Bool = true) {
        Task {
            await copyByID(candidate.id, terminateAfterCopy: terminateAfterCopy)
        }
    }

    func openAddSheet() {
        addText = query
        addName = ""
        isAddSheetPresented = true
    }

    func selectCandidate(_ candidate: SearchCandidate) {
        selectedID = candidate.id
        inputMode = .navigating
    }

    func moveSelection(step: Int) {
        guard !results.isEmpty else { return }
        guard step != 0 else { return }

        inputMode = .navigating

        let baseIndex: Int
        if let selectedID, let idx = results.firstIndex(where: { $0.id == selectedID }) {
            baseIndex = idx
        } else if step > 0 {
            baseIndex = -1
        } else {
            baseIndex = results.count
        }

        let maxIndex = results.count - 1
        let nextIndex = max(0, min(maxIndex, baseIndex + step))
        selectedID = results[nextIndex].id
    }

    func shouldConsumeSpaceKey() -> Bool {
        guard inputMode == .navigating else { return false }
        guard let candidate = currentlySelectedCandidate() else { return false }
        toggleCandidateInChain(candidate)
        return true
    }

    func removeFromChain(id: String) {
        withChainMutation {
            $0.removeAll { $0.id == id }
        }
    }

    func chainOrdinal(for id: String) -> Int? {
        guard let index = chain.firstIndex(where: { $0.id == id }) else { return nil }
        return index + 1
    }

    func saveAddSheet() {
        Task {
            await saveNewSnippet()
        }
    }

    func softDeleteCandidate(_ candidate: SearchCandidate) {
        Task {
            await softDeleteByID(candidate.id)
        }
    }

    func copySelectedOrChain(terminateAfterCopy: Bool) async {
        guard isReady else {
            status = "Service is not ready"
            return
        }

        if !chain.isEmpty {
            await copyChainAndMaybeClose(terminateAfterCopy: terminateAfterCopy)
            return
        }

        let targetID = selectedID ?? results.first?.id
        guard let targetID else {
            status = "No snippet selected"
            return
        }

        await copyByID(targetID, terminateAfterCopy: terminateAfterCopy)
    }

    private func startServices() async {
        isBusy = true
        status = "Connecting..."
        errorMessage = nil

        let healthy = await client.isHealthy()
        let compatibleMarker = await client.isCompatible()
        let compatible = healthy && compatibleMarker

        isBusy = false
        if compatible {
            isReady = true
            status = "Type to search snippets"
            return
        }

        isReady = false
        results = []
        selectedID = nil
        status = "Snippet API unavailable"
        errorMessage = "Start services with 'make up-if-down'."
    }

    private func performSearch(query: String) async {
        status = "Searching..."

        do {
            let candidates = try await client.suggest(query: query, limit: searchLimit)

            if Task.isCancelled { return }

            results = candidates
            if let selectedID, candidates.contains(where: { $0.id == selectedID }) {
                self.selectedID = selectedID
            } else {
                selectedID = candidates.first?.id
            }
            status = candidates.isEmpty ? "No matches" : "\(candidates.count) result(s)"
        } catch {
            results = []
            selectedID = nil
            status = "Search failed"
            errorMessage = error.localizedDescription
        }
    }

    private func copyByID(_ id: String, terminateAfterCopy: Bool) async {
        isBusy = true
        status = "Resolving snippet..."

        do {
            let text = try await client.resolve(id: id)
            clipboardWriter(text)
            status = "Copied to clipboard"
            isBusy = false

            if terminateAfterCopy {
                terminateApp()
            }
        } catch {
            isBusy = false
            status = "Resolve failed"
            errorMessage = error.localizedDescription
        }
    }

    private func copyChainAndMaybeClose(terminateAfterCopy: Bool) async {
        isBusy = true
        status = "Resolving \(chain.count) snippets..."

        do {
            let chainIDs = chain.map(\.id)
            let resolvedTexts = try await resolveTexts(ids: chainIDs)
            let finalText = resolvedTexts.joined(separator: "\n\n")
            clipboardWriter(finalText)
            status = "Copied to clipboard"
            isBusy = false

            if terminateAfterCopy {
                terminateApp()
            }
        } catch {
            isBusy = false
            status = "Resolve failed"
            errorMessage = error.localizedDescription
        }
    }

    private func resolveTexts(ids: [String]) async throws -> [String] {
        guard !ids.isEmpty else { return [] }
        let client = self.client
        var byIndex = Array<String?>(repeating: nil, count: ids.count)

        try await withThrowingTaskGroup(of: (Int, String).self) { group in
            for (index, id) in ids.enumerated() {
                group.addTask {
                    let text = try await client.resolve(id: id)
                    return (index, text)
                }
            }

            for try await (index, text) in group {
                byIndex[index] = text
            }
        }

        var ordered: [String] = []
        ordered.reserveCapacity(ids.count)
        for (index, maybeText) in byIndex.enumerated() {
            guard let text = maybeText else {
                throw SnippetToolClientError.protocolError("resolve missing result at index \(index)")
            }
            ordered.append(text)
        }
        return ordered
    }

    private func saveNewSnippet() async {
        let text = addText.trimmingCharacters(in: .whitespacesAndNewlines)
        let name = addName.trimmingCharacters(in: .whitespacesAndNewlines)

        guard !text.isEmpty else {
            status = "Snippet text is required"
            return
        }

        isBusy = true
        status = "Saving snippet..."

        do {
            let added = try await client.add(text: text, name: name.isEmpty ? nil : name)

            clipboardWriter(added.text)
            status = "Saved and copied to clipboard"
            isAddSheetPresented = false
            addText = ""
            addName = ""

            query = name.isEmpty ? text : name
            await performSearch(query: query)
        } catch {
            status = "Add failed"
            errorMessage = error.localizedDescription
        }

        isBusy = false
    }

    private func softDeleteByID(_ id: String) async {
        guard isReady else {
            status = "Service is not ready"
            return
        }

        isBusy = true
        status = "Archiving snippet..."

        do {
            try await client.delete(id: id)

            removeFromChain(id: id)
            results.removeAll { $0.id == id }
            if selectedID == id {
                selectedID = results.first?.id
            }

            let trimmedQuery = query.trimmingCharacters(in: .whitespacesAndNewlines)
            if trimmedQuery.isEmpty {
                status = "Snippet archived"
            } else {
                await performSearch(query: trimmedQuery)
                status = results.isEmpty ? "Snippet archived" : "\(results.count) result(s)"
            }
        } catch {
            status = "Delete failed"
            errorMessage = error.localizedDescription
        }

        isBusy = false
    }

    private func currentlySelectedCandidate() -> SearchCandidate? {
        if let selectedID, let selected = results.first(where: { $0.id == selectedID }) {
            return selected
        }
        return results.first
    }

    private func toggleCandidateInChain(_ candidate: SearchCandidate) {
        withChainMutation {
            if let existingIndex = $0.firstIndex(where: { $0.id == candidate.id }) {
                $0.remove(at: existingIndex)
                return
            }
            $0.append(candidate.toChainedSnippet())
        }
    }

    private func withChainMutation(_ mutate: (inout [ChainedSnippet]) -> Void) {
        var updated = chain
        mutate(&updated)
        chain = updated
    }

    private static func defaultClipboardWriter(_ text: String) {
        let pasteboard = NSPasteboard.general
        pasteboard.clearContents()
        _ = pasteboard.setString(text, forType: .string)
    }
}
