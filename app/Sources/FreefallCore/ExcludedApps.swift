import Foundation

/// Apps that are never captured: password managers, crypto wallets, banking.
/// Mirrors src/freefall/excludes.py (same defaults, same file, same matching):
/// the list is `~/Library/Application Support/Freefall/excluded_apps.json`,
/// `{"version": 1, "apps": [...]}`, created with the defaults on first run and
/// editable by hand or in Settings > Privacy. An entry is a case-insensitive
/// glob (`*`, `?`) matched against an app's bundle id OR its display name.
/// Keep `defaults` in sync with DEFAULT_EXCLUDES in excludes.py.
public enum ExcludedApps {
    public static let defaults: [String] = [
        // Password managers
        "com.1password.*", "com.agilebits.onepassword*", "1Password*",
        "com.apple.keychainaccess", "Keychain Access",
        "com.apple.Passwords*", "Passwords",
        "com.bitwarden.*", "Bitwarden",
        "com.dashlane.*", "Dashlane",
        "com.lastpass.*", "LastPass",
        "org.keepassxc.*", "KeePassXC",
        // Crypto wallets (desktop apps; browser extensions are not apps)
        "Exodus", "com.exodus.*", "Ledger Live", "com.ledger.*", "Trezor Suite", "io.trezor.*",
        "Coinbase*", "com.coinbase.*", "Electrum*", "org.electrum.*", "Atomic Wallet", "Trust Wallet",
        "Phantom*", "app.phantom.*", "Binance*", "com.binance.*",
        // Banking and payments, by name
        "Chase", "Bank of America", "Wells Fargo", "Capital One", "Citi*", "Revolut", "PayPal", "Venmo",
    ]

    /// FREEFALL_EXCLUDES_FILE, else ~/Library/Application Support/Freefall/excluded_apps.json.
    public static func fileURL(env: [String: String] = ProcessInfo.processInfo.environment,
                               home: URL = FileManager.default.homeDirectoryForCurrentUser) -> URL {
        if let f = env["FREEFALL_EXCLUDES_FILE"], !f.isEmpty { return URL(fileURLWithPath: f) }
        return home.appendingPathComponent("Library/Application Support/Freefall/excluded_apps.json")
    }

    /// Entries from file contents. Unreadable or malformed means the defaults
    /// (fail closed: a typo never turns the protection off).
    public static func parse(_ data: Data?) -> [String] {
        guard let data else { return defaults }
        struct File: Decodable { var apps: [String] }
        let apps = (try? JSONDecoder().decode(File.self, from: data))?.apps
            ?? (try? JSONDecoder().decode([String].self, from: data))
        guard let apps else { return defaults }
        return apps.map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
    }

    public static func encode(_ apps: [String]) -> Data {
        struct File: Encodable { var version = 1; var apps: [String] }
        let enc = JSONEncoder()
        enc.outputFormatting = [.prettyPrinted, .withoutEscapingSlashes]
        return (try? enc.encode(File(apps: apps))) ?? Data()
    }

    /// The saved list; writes the defaults first when there is no file yet.
    public static func load(url: URL = fileURL()) -> [String] {
        if !FileManager.default.fileExists(atPath: url.path) { _ = save(defaults, to: url) }
        return parse(try? Data(contentsOf: url))
    }

    @discardableResult
    public static func save(_ apps: [String], to url: URL = fileURL()) -> Bool {
        do {
            try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
            try encode(apps).write(to: url, options: .atomic)
            return true
        } catch { return false }
    }

    /// Case-insensitive glob: `*` any run, `?` one character, the rest literal.
    public static func glob(_ pattern: String, _ text: String) -> Bool {
        let p = Array(pattern.lowercased()), t = Array(text.lowercased())
        var pi = 0, ti = 0, star = -1, mark = 0
        while ti < t.count {
            if pi < p.count, p[pi] == "*" { star = pi; mark = ti; pi += 1 }
            else if pi < p.count, p[pi] == "?" || p[pi] == t[ti] { pi += 1; ti += 1 }
            else if star >= 0 { pi = star + 1; mark += 1; ti = mark }
            else { return false }
        }
        while pi < p.count, p[pi] == "*" { pi += 1 }
        return pi == p.count
    }

    public static func matches(_ entry: String, bundleID: String?, name: String?) -> Bool {
        let e = entry.trimmingCharacters(in: .whitespaces)
        guard !e.isEmpty else { return false }
        return [bundleID, name].compactMap { $0 }.filter { !$0.isEmpty }.contains { glob(e, $0) }
    }

    public static func isExcluded(_ entries: [String], bundleID: String?, name: String?) -> Bool {
        entries.contains { matches($0, bundleID: bundleID, name: name) }
    }
}
