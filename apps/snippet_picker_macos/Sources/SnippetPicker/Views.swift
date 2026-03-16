import AppKit
import SwiftUI

private let maxVisibleResults = 7
private let rowSpacing: CGFloat = 8
private let resultRowHeight: CGFloat = 56
private let chainRowHeight: CGFloat = 44
private let plateCornerRadius: CGFloat = 14
private let plateBorderColor = Color.primary.opacity(0.10)
private let searchPlateColor = Color(nsColor: .windowBackgroundColor).opacity(0.97)
private let rowPlateColor = Color(nsColor: .controlBackgroundColor).opacity(0.97)
private let selectedRowPlateColor = Color(nsColor: .selectedContentBackgroundColor).opacity(0.90)

struct ContentView: View {
    @StateObject private var model = PickerViewModel()
    @State private var searchFocused = false

    var body: some View {
        let normalizedQuery = model.query.trimmingCharacters(in: .whitespacesAndNewlines)
        let showResults = !normalizedQuery.isEmpty
        let showChain = !model.chain.isEmpty
        let panelHeight = resultsHeight(for: model.results.count, showResults: showResults)
        let chainHeight = showChain ? chainRowHeight : 0

        VStack(alignment: .leading, spacing: rowSpacing) {
            searchBar

            chainStrip
                .frame(height: chainHeight)
                .opacity(showChain ? 1 : 0)
                .allowsHitTesting(showChain)

            resultsList
                .frame(height: panelHeight)
                .opacity(showResults ? 1 : 0)
                .allowsHitTesting(showResults)
        }
        .padding(.horizontal, 16)
        .padding(.top, 14)
        .padding(.bottom, 16)
        .background(Color.clear)
        .frame(minWidth: 700, idealWidth: 760)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .animation(.snappy(duration: 0.16), value: panelHeight)
        .animation(.snappy(duration: 0.16), value: chainHeight)
        .onExitCommand {
            NSApplication.shared.terminate(nil)
        }
        .onAppear {
            model.start()
            searchFocused = true
        }
        .sheet(isPresented: $model.isAddSheetPresented) {
            AddSnippetSheet(model: model)
        }
        .alert("Snippet Tool Error", isPresented: Binding(
            get: { model.errorMessage != nil },
            set: { isVisible in
                if !isVisible {
                    model.errorMessage = nil
                }
            }
        )) {
            Button("OK", role: .cancel) {}
        } message: {
            Text(model.errorMessage ?? "")
        }
    }

    private var searchBar: some View {
        HStack(spacing: 10) {
            Image(systemName: "magnifyingglass")
                .foregroundStyle(.secondary)

            SearchField(
                text: $model.query,
                isFocused: $searchFocused,
                placeholder: "Search snippets",
                isEnabled: model.isReady,
                onMoveUp: { model.moveSelection(step: -1) },
                onMoveDown: { model.moveSelection(step: 1) },
                onSubmit: { model.copySelectedOrFirstAndClose() },
                onCancel: { NSApplication.shared.terminate(nil) },
                onSpaceKeyDown: { model.shouldConsumeSpaceKey() }
            )
            .disabled(!model.isReady)
            .onChange(of: model.query) { _ in
                model.handleQueryChanged()
            }

            if model.isReady {
                Button {
                    model.openAddSheet()
                } label: {
                    Image(systemName: "plus")
                        .font(.system(size: 13, weight: .semibold))
                }
                .buttonStyle(.plain)
                .keyboardShortcut("n", modifiers: [.command])
                .help("Add snippet (⌘N)")
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 12)
        .background(
            RoundedRectangle(cornerRadius: plateCornerRadius, style: .continuous)
                .fill(searchPlateColor)
                .overlay(
                    RoundedRectangle(cornerRadius: plateCornerRadius, style: .continuous)
                        .stroke(plateBorderColor, lineWidth: 1)
                )
        )
    }

    private var chainStrip: some View {
        ScrollView(.horizontal) {
            HStack(spacing: 8) {
                ForEach(Array(model.chain.enumerated()), id: \.element.id) { index, snippet in
                    ChainChip(
                        ordinal: index + 1,
                        display: snippet.display,
                        onRemove: { model.removeFromChain(id: snippet.id) }
                    )
                }
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 6)
        }
        .scrollIndicators(.hidden)
        .background(
            RoundedRectangle(cornerRadius: plateCornerRadius, style: .continuous)
                .fill(rowPlateColor)
                .overlay(
                    RoundedRectangle(cornerRadius: plateCornerRadius, style: .continuous)
                        .stroke(plateBorderColor, lineWidth: 1)
                )
        )
    }

    private var resultsList: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(spacing: rowSpacing) {
                    if !model.isReady {
                        StateRow(
                            icon: "exclamationmark.triangle",
                            text: "Snippet API unavailable. Run make up-if-down."
                        )
                    } else if model.results.isEmpty {
                        StateRow(
                            icon: "text.magnifyingglass",
                            text: "No matches"
                        )
                    } else {
                        ForEach(model.results) { candidate in
                            CandidateRow(
                                candidate: candidate,
                                isSelected: model.selectedID == candidate.id,
                                chainOrdinal: model.chainOrdinal(for: candidate.id),
                                onSoftDelete: {
                                    model.softDeleteCandidate(candidate)
                                }
                            )
                            .id(candidate.id)
                            .contentShape(Rectangle())
                            .onTapGesture {
                                model.selectCandidate(candidate)
                            }
                            .simultaneousGesture(
                                TapGesture(count: 2).onEnded {
                                    model.copyCandidate(candidate)
                                }
                            )
                        }
                    }
                }
                .padding(.vertical, 1)
            }
            .scrollIndicators(.hidden)
            .onChange(of: model.selectedID) { id in
                guard let id else { return }
                withAnimation(.easeOut(duration: 0.12)) {
                    proxy.scrollTo(id, anchor: .center)
                }
            }
        }
    }

    private func resultsHeight(for resultCount: Int, showResults: Bool) -> CGFloat {
        if !showResults {
            return 0
        }
        if resultCount <= 0 {
            return resultRowHeight
        }
        let visibleRows = min(resultCount, maxVisibleResults)
        let rowsHeight = CGFloat(visibleRows) * resultRowHeight
        let gapsHeight = CGFloat(max(0, visibleRows - 1)) * rowSpacing
        return rowsHeight + gapsHeight
    }
}

struct StateRow: View {
    let icon: String
    let text: String

    var body: some View {
        HStack(spacing: 10) {
            Image(systemName: icon)
                .foregroundStyle(.secondary)
            Text(text)
                .font(.subheadline)
                .foregroundStyle(.secondary)
            Spacer()
        }
        .frame(height: resultRowHeight)
        .padding(.horizontal, 14)
        .background(
            RoundedRectangle(cornerRadius: plateCornerRadius, style: .continuous)
                .fill(rowPlateColor)
                .overlay(
                    RoundedRectangle(cornerRadius: plateCornerRadius, style: .continuous)
                        .stroke(plateBorderColor, lineWidth: 1)
                )
        )
    }
}

struct ChainChip: View {
    let ordinal: Int
    let display: String
    let onRemove: () -> Void

    var body: some View {
        HStack(spacing: 8) {
            ChainOrdinalBadge(ordinal: ordinal)
            Text(display)
                .font(.caption)
                .lineLimit(1)

            Button {
                onRemove()
            } label: {
                Image(systemName: "xmark.circle.fill")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(.tertiary)
            }
            .buttonStyle(.plain)
            .help("Remove from chain")
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 7)
        .background(
            Capsule(style: .continuous)
                .fill(Color.primary.opacity(0.06))
                .overlay(
                    Capsule(style: .continuous)
                        .stroke(plateBorderColor, lineWidth: 1)
                )
        )
    }
}

struct CandidateRow: View {
    let candidate: SearchCandidate
    let isSelected: Bool
    let chainOrdinal: Int?
    let onSoftDelete: () -> Void
    @State private var isHovered = false

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Group {
                if let chainOrdinal {
                    ChainOrdinalBadge(ordinal: chainOrdinal)
                } else {
                    Image(systemName: isSelected ? "smallcircle.fill.circle.fill" : "circle")
                        .font(.system(size: 8, weight: .semibold))
                        .foregroundStyle(isSelected ? Color.accentColor : Color.secondary)
                        .padding(.top, 6)
                }
            }

            VStack(alignment: .leading, spacing: 3) {
                Text(candidate.display)
                    .font(.system(size: 14, weight: isSelected ? .semibold : .regular))
                    .lineLimit(1)

                if let subtitle = candidate.subtitle, !subtitle.isEmpty {
                    Text(subtitle)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                } else if let preview = candidate.preview, !preview.isEmpty {
                    Text(preview)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }
            }

            Spacer(minLength: 8)

            HStack(spacing: 8) {
                if isSelected {
                    Image(systemName: "return")
                        .font(.caption)
                        .foregroundStyle(.tertiary)
                        .padding(.top, 2)
                }

                if isSelected || isHovered {
                    Button {
                        onSoftDelete()
                    } label: {
                        Image(systemName: "xmark.circle.fill")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(.tertiary)
                    }
                    .buttonStyle(.plain)
                    .help("Archive snippet")
                }
            }
        }
        .frame(height: resultRowHeight)
        .padding(.horizontal, 14)
        .background(
            RoundedRectangle(cornerRadius: plateCornerRadius, style: .continuous)
                .fill(isSelected ? selectedRowPlateColor : rowPlateColor)
                .overlay(
                    RoundedRectangle(cornerRadius: plateCornerRadius, style: .continuous)
                        .stroke(isSelected ? Color.accentColor.opacity(0.45) : plateBorderColor, lineWidth: 1)
                )
        )
        .onHover { hovering in
            isHovered = hovering
        }
    }
}

struct ChainOrdinalBadge: View {
    let ordinal: Int

    var body: some View {
        Text("\(ordinal)")
            .font(.system(size: 10, weight: .bold, design: .rounded))
            .foregroundStyle(.white)
            .frame(width: 16, height: 16)
            .background(Circle().fill(Color.accentColor))
            .padding(.top, 2)
    }
}

struct AddSnippetSheet: View {
    @ObservedObject var model: PickerViewModel
    @FocusState private var textFocused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Add Snippet")
                .font(.headline)

            TextField("Name (optional)", text: $model.addName)
                .textFieldStyle(.roundedBorder)

            TextEditor(text: $model.addText)
                .font(.body)
                .frame(minHeight: 180)
                .overlay {
                    RoundedRectangle(cornerRadius: 6)
                        .stroke(.quaternary)
                }
                .focused($textFocused)

            HStack {
                Spacer()
                Button("Cancel") {
                    model.isAddSheetPresented = false
                }
                Button("Save") {
                    model.saveAddSheet()
                }
                .keyboardShortcut(.defaultAction)
            }
        }
        .padding(14)
        .frame(minWidth: 520, minHeight: 300)
        .onAppear {
            textFocused = true
        }
    }
}
