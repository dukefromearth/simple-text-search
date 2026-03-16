import AppKit
import SwiftUI

struct SearchField: NSViewRepresentable {
    @Binding var text: String
    @Binding var isFocused: Bool

    let placeholder: String
    let isEnabled: Bool
    let onMoveUp: () -> Void
    let onMoveDown: () -> Void
    let onSubmit: () -> Void
    let onCancel: () -> Void
    let onSpaceKeyDown: () -> Bool

    func makeCoordinator() -> Coordinator {
        Coordinator(parent: self)
    }

    func makeNSView(context: Context) -> NSSearchField {
        let field = NSSearchField(frame: .zero)
        field.delegate = context.coordinator
        if let cell = field.cell as? NSSearchFieldCell {
            cell.searchButtonCell = nil
            cell.cancelButtonCell = nil
        }
        field.placeholderString = placeholder
        field.sendsSearchStringImmediately = true
        field.isBordered = false
        field.focusRingType = .none
        field.drawsBackground = false
        field.lineBreakMode = .byTruncatingTail
        return field
    }

    func updateNSView(_ nsView: NSSearchField, context: Context) {
        context.coordinator.parent = self
        if nsView.stringValue != text {
            nsView.stringValue = text
        }
        nsView.placeholderString = placeholder
        nsView.isEnabled = isEnabled

        guard isFocused else { return }

        // GOTCHA: makeFirstResponder can fail during early layout. Dispatching to the
        // next runloop keeps spotlight-style focus behavior consistent on launch.
        DispatchQueue.main.async {
            guard nsView.window != nil else { return }
            if nsView.currentEditor() == nil {
                nsView.window?.makeFirstResponder(nsView)
            }
        }
    }

    final class Coordinator: NSObject, NSSearchFieldDelegate {
        var parent: SearchField
        private var consumedSpaceInCurrentEditCycle = false

        init(parent: SearchField) {
            self.parent = parent
        }

        func controlTextDidChange(_ obj: Notification) {
            guard let field = obj.object as? NSSearchField else { return }

            let previous = parent.text
            let updated = field.stringValue

            if consumedSpaceInCurrentEditCycle {
                consumedSpaceInCurrentEditCycle = false
                if updated != previous {
                    field.stringValue = previous
                }
                return
            }

            // GOTCHA: In some editing paths, Space may bypass doCommandBy and still
            // mutate field text. Guard for keycode 49 and explicit appended-space
            // pattern to preserve deterministic "single press => single toggle".
            if let event = NSApp.currentEvent,
               event.type == .keyDown,
               event.keyCode == 49,
               updated == previous + " ",
               parent.onSpaceKeyDown() {
                field.stringValue = previous
                return
            }

            if parent.text != updated {
                parent.text = updated
            }
        }

        func control(_ control: NSControl, textView: NSTextView, doCommandBy commandSelector: Selector) -> Bool {
            switch commandSelector {
            case #selector(NSResponder.moveUp(_:)):
                parent.onMoveUp()
                return true
            case #selector(NSResponder.moveDown(_:)):
                parent.onMoveDown()
                return true
            case #selector(NSResponder.insertNewline(_:)):
                parent.onSubmit()
                return true
            case #selector(NSResponder.cancelOperation(_:)):
                parent.onCancel()
                return true
            case #selector(NSResponder.insertText(_:)):
                if let event = NSApp.currentEvent,
                   event.type == .keyDown,
                   event.keyCode == 49,
                   parent.onSpaceKeyDown() {
                    consumedSpaceInCurrentEditCycle = true
                    return true
                }
                return false
            default:
                return false
            }
        }
    }
}
