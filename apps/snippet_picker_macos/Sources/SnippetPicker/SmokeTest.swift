import AppKit
import Dispatch
import Darwin
import Foundation

func runSmokeTestIfRequested() {
    guard CommandLine.arguments.contains("--smoke-test") else { return }

    // GOTCHA: App init is synchronous. Keep smoke-test synchronous so the process
    // exits deterministically without launching the interactive picker window.
    let semaphore = DispatchSemaphore(value: 0)
    Task {
        await executeSmokeTestAndExit()
        semaphore.signal()
    }
    semaphore.wait()
}

private func executeSmokeTestAndExit() async {
    let client = SnippetToolClient()
    let token = "picker-smoke-\(UUID().uuidString.lowercased())"
    var snippetID: String?

    do {
        let healthy = await client.isHealthy()
        let compatible = await client.isCompatible()
        if !healthy || !compatible {
            throw SnippetToolClientError.commandFailed(
                "Snippet API is unavailable. Run 'make up-if-down' before smoke tests."
            )
        }

        let addResult = try await client.add(text: token, name: "picker-smoke")
        snippetID = addResult.id

        var found = false
        for _ in 0..<10 {
            let candidates = try await client.suggest(query: token, limit: 20)
            if candidates.contains(where: { $0.id == addResult.id }) {
                found = true
                break
            }
            try await Task.sleep(for: .milliseconds(200))
        }

        if !found {
            throw SnippetToolClientError.commandFailed("smoke test search did not return added snippet")
        }

        let resolved = try await client.resolve(id: addResult.id)
        if resolved != token {
            throw SnippetToolClientError.protocolError("resolved text mismatch")
        }

        let pasteboard = NSPasteboard.general
        pasteboard.clearContents()
        _ = pasteboard.setString(resolved, forType: .string)
        let pasted = pasteboard.string(forType: .string) ?? ""
        if pasted != token {
            throw SnippetToolClientError.commandFailed("clipboard round-trip failed")
        }

        if let snippetID {
            try? await client.delete(id: snippetID)
        }

        print("SMOKE_TEST_OK")
        Darwin.exit(0)
    } catch {
        if let snippetID {
            try? await client.delete(id: snippetID)
        }
        fputs("SMOKE_TEST_FAIL: \(error.localizedDescription)\n", stderr)
        Darwin.exit(1)
    }
}
