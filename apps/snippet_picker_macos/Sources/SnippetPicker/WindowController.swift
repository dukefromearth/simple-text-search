import AppKit
import Foundation

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    private weak var mainWindow: NSWindow?
    private var resizeObserver: NSObjectProtocol?
    private var moveObserver: NSObjectProtocol?
    private var lastKnownFrame: NSRect?
    private var isAdjustingFrame = false
    private var keyMonitor: Any?

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApplication.shared.setActivationPolicy(.regular)
        NSRunningApplication.current.activate(options: [.activateIgnoringOtherApps, .activateAllWindows])
        NSApplication.shared.activate(ignoringOtherApps: true)
        DispatchQueue.main.async {
            self.configureMainWindow()
        }
    }

    func applicationDidBecomeActive(_ notification: Notification) {
        configureMainWindow()
    }

    func applicationDidResignActive(_ notification: Notification) {
        NSApplication.shared.terminate(nil)
    }

    func applicationWillTerminate(_ notification: Notification) {
        if let resizeObserver {
            NotificationCenter.default.removeObserver(resizeObserver)
            self.resizeObserver = nil
        }
        if let moveObserver {
            NotificationCenter.default.removeObserver(moveObserver)
            self.moveObserver = nil
        }
        if let keyMonitor {
            NSEvent.removeMonitor(keyMonitor)
            self.keyMonitor = nil
        }
    }

    private func configureMainWindow() {
        guard let window = NSApplication.shared.windows.first else { return }
        installObserversIfNeeded(for: window)
        installKeyMonitorIfNeeded()
        window.styleMask.remove(.titled)
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.styleMask.insert(.fullSizeContentView)
        window.isOpaque = false
        window.backgroundColor = .clear
        window.isMovableByWindowBackground = true
        window.level = .normal

        window.standardWindowButton(.closeButton)?.isHidden = true
        window.standardWindowButton(.miniaturizeButton)?.isHidden = true
        window.standardWindowButton(.zoomButton)?.isHidden = true
    }

    private func installObserversIfNeeded(for window: NSWindow) {
        if mainWindow !== window {
            if let resizeObserver {
                NotificationCenter.default.removeObserver(resizeObserver)
            }
            if let moveObserver {
                NotificationCenter.default.removeObserver(moveObserver)
            }

            mainWindow = window
            lastKnownFrame = window.frame

            resizeObserver = NotificationCenter.default.addObserver(
                forName: NSWindow.didResizeNotification,
                object: window,
                queue: .main
            ) { [weak self, weak window] _ in
                Task { @MainActor [weak self, weak window] in
                    guard let self, let window else { return }
                    self.handleWindowDidResize(window)
                }
            }

            moveObserver = NotificationCenter.default.addObserver(
                forName: NSWindow.didMoveNotification,
                object: window,
                queue: .main
            ) { [weak self] _ in
                Task { @MainActor [weak self, weak window] in
                    guard let self, let window else { return }
                    self.lastKnownFrame = window.frame
                }
            }
        } else if lastKnownFrame == nil {
            lastKnownFrame = window.frame
        }
    }

    private func handleWindowDidResize(_ window: NSWindow) {
        guard window == mainWindow else { return }
        guard !isAdjustingFrame else {
            lastKnownFrame = window.frame
            return
        }

        guard let previousFrame = lastKnownFrame else {
            lastKnownFrame = window.frame
            return
        }

        let currentFrame = window.frame
        let deltaHeight = currentFrame.height - previousFrame.height
        lastKnownFrame = currentFrame

        guard abs(deltaHeight) > 0.5 else { return }

        // GOTCHA: SwiftUI content-size window resizing shifts both top/bottom edges by
        // default. Repositioning preserves the top edge so the search bar appears fixed.
        isAdjustingFrame = true
        var anchoredFrame = currentFrame
        anchoredFrame.origin.y -= deltaHeight
        window.setFrame(anchoredFrame, display: false, animate: false)
        isAdjustingFrame = false
        lastKnownFrame = anchoredFrame
    }

    private func installKeyMonitorIfNeeded() {
        guard keyMonitor == nil else { return }
        keyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
            if event.keyCode == 53 { // Escape
                NSApplication.shared.terminate(nil)
                return nil
            }
            return event
        }
    }
}
