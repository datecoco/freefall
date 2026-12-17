import Foundation
import Testing
@testable import FreefallCore

@Suite struct ExcludedAppsTests {
    @Test func defaultsCoverPasswordManagersWalletsAndBanks() {
        let d = ExcludedApps.defaults
        for (bundle, name) in [
            ("com.1password.1password", "1Password"), ("com.agilebits.onepassword7", "1Password 7"),
            (nil, "1Password mini"), ("com.apple.keychainaccess", "Keychain Access"),
            ("com.apple.Passwords", "Passwords"), ("com.bitwarden.desktop", "Bitwarden"),
            (nil, "Dashlane"), (nil, "LastPass"), ("org.keepassxc.keepassxc", "KeePassXC"),
            (nil, "Exodus"), (nil, "Ledger Live"), (nil, "Trezor Suite"), (nil, "Coinbase Wallet"),
            (nil, "Electrum"), (nil, "Atomic Wallet"), (nil, "Trust Wallet"), (nil, "Phantom"), (nil, "Binance"),
            (nil, "Chase"),
        ] as [(String?, String)] {
            #expect(ExcludedApps.isExcluded(d, bundleID: bundle, name: name), "\(bundle ?? "") \(name)")
        }
        #expect(!ExcludedApps.isExcluded(d, bundleID: "com.apple.finder", name: "Finder"))
        #expect(!ExcludedApps.isExcluded(d, bundleID: "com.apple.Safari", name: "Safari"))
    }

    @Test func globIsCaseInsensitiveAndAnchored() {
        #expect(ExcludedApps.glob("1password*", "1PASSWORD mini"))
        #expect(!ExcludedApps.glob("Chase", "Purchase"))
        #expect(ExcludedApps.glob("a?c", "abc"))
        #expect(ExcludedApps.glob("*", "anything"))
    }

    @Test func badFileFallsBackToDefaultsNotToNothing() {
        #expect(ExcludedApps.parse(nil) == ExcludedApps.defaults)
        #expect(ExcludedApps.parse(Data("{nope".utf8)) == ExcludedApps.defaults)
        #expect(ExcludedApps.parse(Data(#"{"version":1,"apps":["a.b"," "]}"#.utf8)) == ["a.b"])
    }

    @Test func firstRunWritesDefaultsAndNeverOverwrites() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("ff-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: dir) }
        let url = dir.appendingPathComponent("excluded_apps.json")
        #expect(ExcludedApps.load(url: url) == ExcludedApps.defaults)
        #expect(ExcludedApps.save(["com.mine.*"], to: url))
        #expect(ExcludedApps.load(url: url) == ["com.mine.*"])
    }

    @Test func fileLocation() {
        let home = URL(fileURLWithPath: "/Users/me")
        #expect(ExcludedApps.fileURL(env: [:], home: home).path == "/Users/me/Library/Application Support/Freefall/excluded_apps.json")
        #expect(ExcludedApps.fileURL(env: ["FREEFALL_EXCLUDES_FILE": "/tmp/x.json"], home: home).path == "/tmp/x.json")
    }
}
