import Darwin
import Foundation

/// The brain's per-run access token. `freefall serve` makes a fresh random
/// token on every start and writes it to a file only this user can read
/// (mode 0600, in a 0700 directory), then deletes it on exit. The app reads
/// that file and sends the token as `Authorization: Bearer <token>` on the
/// WebSocket upgrade; without it the brain answers 401 before any command.
/// The Python side is src/freefall/auth.py; the protocol is in SECURITY.md.
public enum BrainToken {
    /// Same lookup as auth.token_path("brain", port): FREEFALL_TOKEN_FILE,
    /// else <state dir>/brain-<port>.token, where the state dir is
    /// FREEFALL_STATE_DIR or ~/Library/Application Support/Freefall/run.
    public static func fileURL(port: Int, env: [String: String] = ProcessInfo.processInfo.environment,
                               home: URL = FileManager.default.homeDirectoryForCurrentUser) -> URL {
        if let f = env["FREEFALL_TOKEN_FILE"], !f.isEmpty { return URL(fileURLWithPath: f) }
        let dir = env["FREEFALL_STATE_DIR"].flatMap { $0.isEmpty ? nil : URL(fileURLWithPath: $0) }
            ?? home.appendingPathComponent("Library/Application Support/Freefall/run")
        return dir.appendingPathComponent("brain-\(port).token")
    }

    /// Accept a token file only when it is a regular file we own with no
    /// group/other permission bits (so nobody else could have written it).
    public static func acceptable(mode: UInt16, owner: UInt32, me: UInt32, isRegular: Bool) -> Bool {
        isRegular && owner == me && (mode & 0o077) == 0
    }

    /// The trimmed token, or nil when the file is missing, unsafe or empty.
    public static func parse(_ contents: String) -> String? {
        let t = contents.trimmingCharacters(in: .whitespacesAndNewlines)
        return t.isEmpty ? nil : t
    }

    /// Read the token for the brain on `port`. Nil: no brain published one.
    public static func read(port: Int, env: [String: String] = ProcessInfo.processInfo.environment) -> String? {
        read(url: fileURL(port: port, env: env))
    }

    public static func read(url: URL) -> String? {
        var st = stat()
        guard lstat(url.path, &st) == 0,
              acceptable(mode: UInt16(st.st_mode & 0o7777), owner: st.st_uid, me: getuid(),
                         isRegular: (st.st_mode & 0o170000) == 0o100000),
              let s = try? String(contentsOf: url, encoding: .utf8) else { return nil }
        return parse(s)
    }

    /// Value for the `Authorization` header.
    public static func header(_ token: String) -> String { "Bearer \(token)" }
}
