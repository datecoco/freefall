import AppKit

// WHY Cmd+V DID NOT WORK IN THE API KEY FIELDS (root cause)
//
// Freefall is a menu-bar app: Info.plist sets LSUIElement and main.swift calls
// setActivationPolicy(.accessory), and it is driven by an AppDelegate instead
// of a SwiftUI `App` with Commands. Nothing ever creates NSApp.mainMenu.
// AppKit does not hard-wire Cmd+V/C/X/A/Z into text fields: those shortcuts
// are key equivalents of *menu items* in the main menu (Edit > Paste sends
// `paste:` down the responder chain to the field editor). An accessory app
// shows no menu bar, but it still needs the menu to exist, because it is the
// thing that turns the keystroke into the action. With no Edit menu the
// keystroke reached the text field as a plain "v" with Command held and was
// dropped (the field's own performKeyEquivalent only handles keys it finds in
// the menu). The same applied to the SecureField in Onboarding and Settings.
//
// Fix, two layers:
//  1. StandardMenu.install() builds a main menu with an Edit submenu (undo,
//     redo, cut, copy, paste, select all) using the standard responder-chain
//     selectors, so every text field in every window gets the shortcuts.
//  2. ShortcutWindow handles the same shortcuts itself in performKeyEquivalent
//     if nothing in the menu or the responder chain consumed them (for example
//     when the app is not yet "active" in the menu sense, or a panel swallows
//     the event). It sends the same selectors to the first responder.
//
// Known limit, by design in AppKit: NSSecureTextField refuses copy and cut
// (so a pasted key cannot be copied back out of the field). Paste, select all
// and undo work.

enum StandardMenu {
    static func install() {
        let main = NSMenu()

        let appItem = NSMenuItem()
        main.addItem(appItem)
        let app = NSMenu()
        let name = ProcessInfo.processInfo.processName
        app.addItem(withTitle: "Hide \(name)", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        app.addItem(.separator())
        app.addItem(withTitle: "Quit \(name)", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = app

        let editItem = NSMenuItem()
        main.addItem(editItem)
        let edit = NSMenu(title: "Edit")
        edit.addItem(withTitle: "Undo", action: Selector(("undo:")), keyEquivalent: "z")
        let redo = edit.addItem(withTitle: "Redo", action: Selector(("redo:")), keyEquivalent: "z")
        redo.keyEquivalentModifierMask = [.command, .shift]
        edit.addItem(.separator())
        edit.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = edit

        let windowItem = NSMenuItem()
        main.addItem(windowItem)
        let window = NSMenu(title: "Window")
        window.addItem(withTitle: "Close", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        window.addItem(withTitle: "Minimize", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windowItem.submenu = window

        NSApp.mainMenu = main
        NSApp.windowsMenu = window
    }
}

/// The editing action for a Command shortcut, or nil. Pure, so it can be tested.
enum EditShortcut {
    static func action(characters: String?, shift: Bool, option: Bool, control: Bool) -> Selector? {
        guard !option, !control, let ch = characters?.lowercased() else { return nil }
        switch (ch, shift) {
        case ("z", false): return Selector(("undo:"))
        case ("z", true): return Selector(("redo:"))
        case ("x", false): return #selector(NSText.cut(_:))
        case ("c", false): return #selector(NSText.copy(_:))
        case ("v", false): return #selector(NSText.paste(_:))
        case ("a", false): return #selector(NSText.selectAll(_:))
        default: return nil
        }
    }
}

/// Window for onboarding, settings and history. Falls back to sending the
/// editing shortcuts down the responder chain itself (layer 2 above).
final class ShortcutWindow: NSWindow {
    override func performKeyEquivalent(with event: NSEvent) -> Bool {
        if super.performKeyEquivalent(with: event) { return true }
        guard event.type == .keyDown else { return false }
        let f = event.modifierFlags.intersection(.deviceIndependentFlagsMask)
        guard f.contains(.command),
              let sel = EditShortcut.action(characters: event.charactersIgnoringModifiers, shift: f.contains(.shift),
                                            option: f.contains(.option), control: f.contains(.control))
        else { return false }
        return NSApp.sendAction(sel, to: nil, from: self)  // nil target = first responder, then up the chain
    }
}
