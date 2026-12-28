// Loupe : fenêtre Mac qui affiche l'interface locale (http://127.0.0.1:8766/) et démarre le serveur au besoin.
import Cocoa
import WebKit

let ADRESSE = URL(string: "http://127.0.0.1:8766/")!
let DISQUE = "/Volumes/DAVID PHOTOS"
let LANCEUR = DISQUE + "/_Outils_tri/lancer.sh"

final class Delegue: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate {
    var fenetre: NSWindow!
    var web: WKWebView!
    var essais = 0
    var ejection = false  // le disque est en train d'être éjecté : on ne relance rien

    func applicationDidFinishLaunching(_ n: Notification) {
        construireMenus()
        let conf = WKWebViewConfiguration()
        conf.preferences.setValue(true, forKey: "developerExtrasEnabled")
        web = WKWebView(frame: .zero, configuration: conf)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.setValue(false, forKey: "drawsBackground")
        fenetre = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1400, height: 880),
                           styleMask: [.titled, .closable, .miniaturizable, .resizable],
                           backing: .buffered, defer: false)
        fenetre.title = "Loupe"
        fenetre.minSize = NSSize(width: 520, height: 420)
        fenetre.contentView = web
        fenetre.center()
        fenetre.setFrameAutosaveName("Loupe")
        fenetre.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        afficherAttente("Ouverture de Loupe…")
        let nc = NSWorkspace.shared.notificationCenter
        nc.addObserver(self, selector: #selector(avantEjection(_:)), name: NSWorkspace.willUnmountNotification, object: nil)
        nc.addObserver(self, selector: #selector(disqueBranche(_:)), name: NSWorkspace.didMountNotification, object: nil)
        demarrerServeur()
    }

    // Loupe se ferme : on arrête aussi le serveur et ses analyses, sinon le disque reste « utilisé » et ne s'éjecte pas.
    func applicationWillTerminate(_ n: Notification) { arreterServeur() }

    func arreterServeur() {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/bash")
        p.arguments = ["-c", """
            lsof -ti tcp:8766 -sTCP:LISTEN | xargs kill 2>/dev/null
            pkill -f "DAVID PHOTOS/_Outils_tri/" ; pkill -f "rclip --json" ; pkill -f "rclip -t"
            sleep 0.3
            lsof -ti tcp:8766 -sTCP:LISTEN | xargs kill -9 2>/dev/null
            true
            """]
        try? p.run()
        p.waitUntilExit()
    }

    // Éjection demandée dans le Finder : on libère le disque tout de suite.
    @objc func avantEjection(_ n: Notification) {
        guard let v = n.userInfo?[NSWorkspace.volumeURLUserInfoKey] as? URL, v.path == DISQUE else { return }
        ejection = true
        arreterServeur()
        afficherAttente("Disque <b>DAVID PHOTOS</b> éjecté.<br>Rebranche-le : Loupe reprendra toute seule.")
    }

    @objc func disqueBranche(_ n: Notification) {
        guard let v = n.userInfo?[NSWorkspace.volumeURLUserInfoKey] as? URL, v.path == DISQUE, ejection else { return }
        ejection = false
        essais = 0
        afficherAttente("Ouverture de Loupe…")
        demarrerServeur()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ s: NSApplication) -> Bool { true }

    // Démarre (ou met à jour) le serveur grâce au lanceur du disque, puis charge l'interface.
    func demarrerServeur() {
        if ejection { return }
        guard FileManager.default.fileExists(atPath: LANCEUR) else {
            afficherAttente("Branche le disque <b>DAVID PHOTOS</b> : Loupe s'ouvrira toute seule.")
            DispatchQueue.main.asyncAfter(deadline: .now() + 3) { self.demarrerServeur() }
            return
        }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/bash")
        p.arguments = [LANCEUR, "serveur"]
        p.terminationHandler = { _ in DispatchQueue.main.async { self.attendre() } }
        do { try p.run() } catch { attendre() }
    }

    func attendre() {
        ping { ok in
            if ok { self.web.load(URLRequest(url: ADRESSE)); return }
            self.essais += 1
            if self.essais > 120 {
                self.afficherAttente("Loupe ne démarre pas. Vérifie que le disque <b>DAVID PHOTOS</b> est branché, puis relance l'app.")
                return
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { self.attendre() }
        }
    }

    func ping(_ fin: @escaping (Bool) -> Void) {
        var r = URLRequest(url: ADRESSE.appendingPathComponent("ping"))
        r.timeoutInterval = 1
        URLSession.shared.dataTask(with: r) { d, rep, _ in
            let ok = (rep as? HTTPURLResponse)?.statusCode == 200 && d != nil
            DispatchQueue.main.async { fin(ok) }
        }.resume()
    }

    func afficherAttente(_ texte: String) {
        let page = """
        <html><head><meta charset="utf-8"><style>
        :root{color-scheme:light dark} body{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;
        font:15px -apple-system,system-ui;color:#888;background:Canvas;text-align:center}
        b{color:CanvasText} .l{font-size:56px;margin-bottom:14px}
        </style></head><body><div><div class="l">🔍</div>\(texte)</div></body></html>
        """
        web.loadHTMLString(page, baseURL: nil)
    }

    // Le serveur s'est arrêté (après plusieurs heures sans utilisation, ou disque débranché) : on le relance.
    func webView(_ w: WKWebView, didFail n: WKNavigation!, withError e: Error) { relancer(e) }
    func webView(_ w: WKWebView, didFailProvisionalNavigation n: WKNavigation!, withError e: Error) { relancer(e) }
    func relancer(_ e: Error) {
        let code = (e as NSError).code
        if code == NSURLErrorCancelled || code == 102 || ejection { return }  // navigation annulée, ou disque éjecté
        essais = 0
        afficherAttente("Reconnexion…")
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) { self.demarrerServeur() }
    }

    // Les liens vers l'extérieur s'ouvrent dans le navigateur habituel.
    func webView(_ w: WKWebView, decidePolicyFor a: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if let u = a.request.url, let h = u.host, h != "127.0.0.1", a.navigationType == .linkActivated {
            NSWorkspace.shared.open(u)
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }

    func construireMenus() {
        let principal = NSMenu()
        let app = NSMenuItem(); principal.addItem(app)
        let mApp = NSMenu()
        mApp.addItem(withTitle: "À propos de Loupe", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        mApp.addItem(.separator())
        mApp.addItem(withTitle: "Masquer Loupe", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        mApp.addItem(withTitle: "Quitter Loupe", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        app.submenu = mApp

        let edit = NSMenuItem(); principal.addItem(edit)
        let mEdit = NSMenu(title: "Édition")
        mEdit.addItem(withTitle: "Annuler", action: Selector(("undo:")), keyEquivalent: "z")
        mEdit.addItem(.separator())
        mEdit.addItem(withTitle: "Couper", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        mEdit.addItem(withTitle: "Copier", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        mEdit.addItem(withTitle: "Coller", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        mEdit.addItem(withTitle: "Tout sélectionner", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        edit.submenu = mEdit

        let pres = NSMenuItem(); principal.addItem(pres)
        let mPres = NSMenu(title: "Présentation")
        mPres.addItem(withTitle: "Recharger", action: #selector(recharger), keyEquivalent: "r")
        mPres.addItem(withTitle: "Plein écran", action: #selector(NSWindow.toggleFullScreen(_:)), keyEquivalent: "f").keyEquivalentModifierMask = [.command, .control]
        pres.submenu = mPres

        let fen = NSMenuItem(); principal.addItem(fen)
        let mFen = NSMenu(title: "Fenêtre")
        mFen.addItem(withTitle: "Réduire", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        mFen.addItem(withTitle: "Fermer", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        fen.submenu = mFen
        NSApp.windowsMenu = mFen
        NSApp.mainMenu = principal
    }

    @objc func recharger() { web.reload() }
}

let app = NSApplication.shared
let delegue = Delegue()
app.delegate = delegue
app.setActivationPolicy(.regular)
app.run()
