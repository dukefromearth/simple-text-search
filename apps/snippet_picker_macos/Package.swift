// swift-tools-version: 6.1
import PackageDescription

let package = Package(
    name: "snippet-picker",
    platforms: [
        .macOS(.v13),
    ],
    products: [
        .executable(name: "snippet-picker", targets: ["SnippetPicker"]),
    ],
    targets: [
        .executableTarget(
            name: "SnippetPicker",
            path: "Sources/SnippetPicker"
        ),
        .testTarget(
            name: "SnippetPickerTests",
            dependencies: ["SnippetPicker"],
            path: "Tests/SnippetPickerTests"
        ),
    ]
)
