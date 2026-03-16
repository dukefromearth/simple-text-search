import XCTest
@testable import SnippetPicker

private struct StubFailure: LocalizedError {
    let message: String

    var errorDescription: String? {
        message
    }
}

private actor StubSnippetClient: SnippetToolClientProtocol {
    var resolveTextsByID: [String: String]
    var resolveDelayMillisByID: [String: UInt64]
    var resolveFailuresByID: [String: Error]
    var healthy = true
    var compatible = true

    init(
        resolveTextsByID: [String: String] = [:],
        resolveDelayMillisByID: [String: UInt64] = [:],
        resolveFailuresByID: [String: Error] = [:]
    ) {
        self.resolveTextsByID = resolveTextsByID
        self.resolveDelayMillisByID = resolveDelayMillisByID
        self.resolveFailuresByID = resolveFailuresByID
    }

    func suggest(query: String, limit: Int) async throws -> [SearchCandidate] {
        []
    }

    func resolve(id: String) async throws -> String {
        if let delay = resolveDelayMillisByID[id] {
            try await Task.sleep(for: .milliseconds(delay))
        }
        if let error = resolveFailuresByID[id] {
            throw error
        }
        if let text = resolveTextsByID[id] {
            return text
        }
        throw StubFailure(message: "missing stubbed resolve for '\(id)'")
    }

    func add(text: String, name: String?) async throws -> AddResponse {
        AddResponse(id: "stub-add-id", text: text)
    }

    func delete(id: String) async throws {}

    func isHealthy() async -> Bool {
        healthy
    }

    func isCompatible() async -> Bool {
        compatible
    }
}

@MainActor
final class PickerViewModelTests: XCTestCase {
    func testSpaceTogglesInNavigatingModeAndRenumbersChain() async {
        let client = StubSnippetClient()
        var clipboardWrites: [String] = []
        var didTerminate = false
        let viewModel = PickerViewModel(
            client: client,
            clipboardWriter: { clipboardWrites.append($0) },
            terminateApp: { didTerminate = true }
        )

        let one = SearchCandidate(id: "one", display: "number one", subtitle: nil, preview: nil)
        let two = SearchCandidate(id: "two", display: "number two", subtitle: nil, preview: nil)
        viewModel.results = [one, two]

        viewModel.selectCandidate(one)
        XCTAssertTrue(viewModel.shouldConsumeSpaceKey())
        viewModel.selectCandidate(two)
        XCTAssertTrue(viewModel.shouldConsumeSpaceKey())

        XCTAssertEqual(viewModel.chain.map(\.id), ["one", "two"])
        XCTAssertEqual(viewModel.chainOrdinal(for: "one"), 1)
        XCTAssertEqual(viewModel.chainOrdinal(for: "two"), 2)

        viewModel.selectCandidate(one)
        XCTAssertTrue(viewModel.shouldConsumeSpaceKey())
        XCTAssertEqual(viewModel.chain.map(\.id), ["two"])
        XCTAssertNil(viewModel.chainOrdinal(for: "one"))
        XCTAssertEqual(viewModel.chainOrdinal(for: "two"), 1)
        XCTAssertTrue(clipboardWrites.isEmpty)
        XCTAssertFalse(didTerminate)
    }

    func testSpaceTypesNormallyInTypingMode() async {
        let client = StubSnippetClient()
        let viewModel = PickerViewModel(client: client, terminateApp: {})
        let one = SearchCandidate(id: "one", display: "number one", subtitle: nil, preview: nil)
        viewModel.results = [one]

        viewModel.selectCandidate(one)
        XCTAssertTrue(viewModel.shouldConsumeSpaceKey())
        XCTAssertEqual(viewModel.chain.count, 1)

        viewModel.handleQueryChanged()
        XCTAssertFalse(viewModel.shouldConsumeSpaceKey())
        XCTAssertEqual(viewModel.chain.count, 1)
    }

    func testMoveSelectionFromNoSelectionSelectsFirstOnDown() async {
        let client = StubSnippetClient()
        let viewModel = PickerViewModel(client: client, terminateApp: {})
        viewModel.results = [
            SearchCandidate(id: "one", display: "number one", subtitle: nil, preview: nil),
            SearchCandidate(id: "two", display: "number two", subtitle: nil, preview: nil),
        ]
        viewModel.selectedID = nil

        viewModel.moveSelection(step: 1)

        XCTAssertEqual(viewModel.selectedID, "one")
    }

    func testEnterCopiesChainInSelectionOrder() async {
        let client = StubSnippetClient(
            resolveTextsByID: [
                "one": "number one",
                "two": "number two",
                "three": "something",
            ],
            resolveDelayMillisByID: [
                "one": 30,
                "two": 5,
                "three": 15,
            ]
        )
        var clipboardWrites: [String] = []
        var didTerminate = false
        let viewModel = PickerViewModel(
            client: client,
            clipboardWriter: { clipboardWrites.append($0) },
            terminateApp: { didTerminate = true }
        )
        viewModel.isReady = true

        let one = SearchCandidate(id: "one", display: "number one", subtitle: nil, preview: nil)
        let two = SearchCandidate(id: "two", display: "number two", subtitle: nil, preview: nil)
        let three = SearchCandidate(id: "three", display: "something", subtitle: nil, preview: nil)
        viewModel.results = [one, two]
        viewModel.selectCandidate(one)
        XCTAssertTrue(viewModel.shouldConsumeSpaceKey())
        viewModel.selectCandidate(two)
        XCTAssertTrue(viewModel.shouldConsumeSpaceKey())

        viewModel.results = [three]
        viewModel.selectCandidate(three)
        XCTAssertTrue(viewModel.shouldConsumeSpaceKey())

        await viewModel.copySelectedOrChain(terminateAfterCopy: true)

        XCTAssertEqual(clipboardWrites, ["number one\n\nnumber two\n\nsomething"])
        XCTAssertTrue(didTerminate)
        XCTAssertEqual(viewModel.status, "Copied to clipboard")
    }

    func testChainedCopyFailureDoesNotWriteClipboardOrTerminate() async {
        let client = StubSnippetClient(
            resolveTextsByID: ["one": "number one"],
            resolveFailuresByID: ["two": StubFailure(message: "boom")]
        )
        var clipboardWrites: [String] = []
        var didTerminate = false
        let viewModel = PickerViewModel(
            client: client,
            clipboardWriter: { clipboardWrites.append($0) },
            terminateApp: { didTerminate = true }
        )
        viewModel.isReady = true

        let one = SearchCandidate(id: "one", display: "number one", subtitle: nil, preview: nil)
        let two = SearchCandidate(id: "two", display: "number two", subtitle: nil, preview: nil)
        viewModel.results = [one, two]
        viewModel.selectCandidate(one)
        XCTAssertTrue(viewModel.shouldConsumeSpaceKey())
        viewModel.selectCandidate(two)
        XCTAssertTrue(viewModel.shouldConsumeSpaceKey())

        await viewModel.copySelectedOrChain(terminateAfterCopy: true)

        XCTAssertTrue(clipboardWrites.isEmpty)
        XCTAssertFalse(didTerminate)
        XCTAssertEqual(viewModel.status, "Resolve failed")
        XCTAssertNotNil(viewModel.errorMessage)
    }

    func testEnterWithNoChainKeepsSingleSelectionBehavior() async {
        let client = StubSnippetClient(
            resolveTextsByID: [
                "one": "number one",
                "two": "number two",
            ]
        )
        var clipboardWrites: [String] = []
        var didTerminate = false
        let viewModel = PickerViewModel(
            client: client,
            clipboardWriter: { clipboardWrites.append($0) },
            terminateApp: { didTerminate = true }
        )
        viewModel.isReady = true

        let one = SearchCandidate(id: "one", display: "number one", subtitle: nil, preview: nil)
        let two = SearchCandidate(id: "two", display: "number two", subtitle: nil, preview: nil)
        viewModel.results = [one, two]
        viewModel.selectedID = two.id

        await viewModel.copySelectedOrChain(terminateAfterCopy: false)

        XCTAssertEqual(clipboardWrites, ["number two"])
        XCTAssertFalse(didTerminate)
    }
}
