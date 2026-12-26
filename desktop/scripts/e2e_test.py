"""Suite de test de bout en bout (E2E) complète pour Ramuntxo — Assistant Vocal Personnel."""
from __future__ import annotations

import http.server
import json
import os
import socketserver
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from desktop.audio_manager import AudioManager, classify_device_priority
from desktop.brain import RamuntxoBrain
from desktop.chrome_controller import ChromeCDPController
from desktop.config import (
    LOGO_ICO,
    LOGO_PNG,
    OPENJARVIS_CONFIG,
    PWA_DIR,
    RamuntxoConfig,
    ensure_openjarvis_config,
)
from desktop.safety_guard import SafetyGuard
from desktop.tts_engine import TTSEngine
from desktop.wake_commands import extract_spellable_token, parse_voice_input, spell_out_french
from desktop.windows_controller import WindowsUIAController


TEST_FORM_HTML = """<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="UTF-8" />
  <title>Formulaire de Test Ramuntxo</title>
  <style>
    body { background: #0B1220; color: #FFFFFF; font-family: Segoe UI, sans-serif; padding: 30px; }
    .cookie-banner { background: #1E293B; border: 2px solid #F5B841; padding: 16px; margin-bottom: 20px; }
    label { display: block; margin-top: 14px; font-weight: bold; }
    input, textarea { width: 420px; padding: 10px; font-size: 16px; margin-top: 4px; }
    button { margin-top: 18px; padding: 12px 24px; font-size: 16px; font-weight: bold; }
  </style>
</head>
<body>
  <div id="cookieBanner" class="cookie-banner">
    <p>Ce site utilise des cookies pour mesurer l'audience.</p>
    <button type="button" onclick="document.getElementById('cookieBanner').remove()">Tout refuser</button>
    <button type="button">Tout accepter</button>
  </div>
  <main>
    <h1>Formulaire de démonstration Ramuntxo</h1>
    <p>Cette page sert à vérifier le remplissage vocal sécurisé, la relecture vocale et la confirmation obligatoire.</p>
    <form id="demoForm" onsubmit="event.preventDefault(); document.getElementById('resultMsg').textContent = 'SOUMIS:' + document.getElementById('email').value;">
      <label for="nom">Nom complet</label>
      <input id="nom" name="nom" type="text" placeholder="Votre nom" />

      <label for="email">Adresse e-mail</label>
      <input id="email" name="email" type="email" placeholder="prenom@exemple.fr" />

      <label for="message">Message</label>
      <textarea id="message" name="message" placeholder="Votre message"></textarea>

      <label for="secretPwd">Mot de passe</label>
      <input id="secretPwd" name="password" type="password" value="SuperSecret123!" />

      <br />
      <button type="submit" id="btnSend">Envoyer</button>
    </form>
    <p id="resultMsg">EN_ATTENTE</p>
  </main>
</body>
</html>
"""

TEST_CAPTCHA_HTML = """<!DOCTYPE html>
<html lang="fr">
<head><meta charset="UTF-8"><title>Test CAPTCHA Ramuntxo</title></head>
<body>
  <main>
    <h1>Vérification de sécurité</h1>
    <div class="g-recaptcha">Je ne suis pas un robot</div>
  </main>
</body>
</html>
"""


def _start_local_test_server():
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/form":
                body = TEST_FORM_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/captcha":
                body = TEST_CAPTCHA_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(body)
            else:
                # Servir les fichiers PWA pour vérifier manifest/sw/icons
                rel = "index.html" if self.path in ("/", "") else self.path.lstrip("/")
                fpath = (PWA_DIR / rel).resolve()
                if fpath.exists() and fpath.is_file() and str(fpath).startswith(str(PWA_DIR.resolve())):
                    mime = "application/octet-stream"
                    if fpath.suffix == ".html":
                        mime = "text/html; charset=utf-8"
                    elif fpath.suffix == ".js":
                        mime = "application/javascript; charset=utf-8"
                    elif fpath.suffix == ".css":
                        mime = "text/css; charset=utf-8"
                    elif fpath.suffix == ".json":
                        mime = "application/manifest+json; charset=utf-8"
                    elif fpath.suffix == ".png":
                        mime = "image/png"
                    self.send_response(200)
                    self.send_header("Content-Type", mime)
                    self.end_headers()
                    self.wfile.write(fpath.read_bytes())
                else:
                    self.send_response(404)
                    self.end_headers()

        def log_message(self, format, *args):
            pass

    httpd = socketserver.TCPServer(("127.0.0.1", 0), Handler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    return httpd, port


def run_all_tests() -> int:
    results = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        status = "PASS" if ok else "FAIL"
        results.append((name, ok, detail))
        print(f"[{status}] {name}" + (f" — {detail}" if detail else ""))

    # 1. Raccourcis Bureau, Démarrage Windows & Icônes
    desktop = Path.home() / "Desktop"
    startup = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    check("Icône Windows .ico générée", LOGO_ICO.exists() and LOGO_ICO.stat().st_size > 1000, str(LOGO_ICO))
    check("Logo PNG généré", LOGO_PNG.exists(), str(LOGO_PNG))
    check("Icônes PWA 192 & 512", (PWA_DIR / "icons" / "icon-192.png").exists() and (PWA_DIR / "icons" / "icon-512.png").exists())
    check("Raccourci Bureau Ramuntxo.lnk", (desktop / "Ramuntxo.lnk").exists())
    check("Raccourci Bureau Chrome Ramuntxo.lnk", (desktop / "Chrome Ramuntxo.lnk").exists())
    check("Démarrage automatique Startup\\Ramuntxo.lnk", (startup / "Ramuntxo.lnk").exists())

    # 2. Config OpenJarvis & Ollama existant
    cfg = RamuntxoConfig.load()
    oj_cfg = ensure_openjarvis_config(cfg)
    check("Config OpenJarvis générée", oj_cfg.exists() and "ollama" in oj_cfg.read_text(encoding="utf-8"), str(oj_cfg))

    # 3. PWA manifest & service worker
    manifest = json.loads((PWA_DIR / "manifest.json").read_text(encoding="utf-8"))
    check(
        "PWA manifest.json valide",
        manifest.get("name") == "Ramuntxo — Assistant Vocal Personnel" and len(manifest.get("icons", [])) >= 2,
        manifest.get("name", ""),
    )
    check("PWA service-worker.js présent", (PWA_DIR / "service-worker.js").exists())

    # 4. Audio Manager : détection réelle + logique de priorité (Filaire > Bluetooth > PC)
    audio = AudioManager()
    check(
        "Audio Manager détecte les périphériques Windows",
        audio.current_route.output_index is not None,
        f"Entrée={audio.current_route.input_priority} ({audio.current_route.input_name}) | Sortie={audio.current_route.output_priority} ({audio.current_route.output_name})",
    )
    p_wired = classify_device_priority("Périphérique audio USB")[0]
    p_bt = classify_device_priority("Casque Bluetooth Jabra Hands-Free")[0]
    p_pc = classify_device_priority("Haut-parleurs (Realtek High Definition Audio)")[0]
    check("Priorité audio stricte Filaire (1) < Bluetooth (2) < PC (3)", p_wired == 1 and p_bt == 2 and p_pc == 3, f"{p_wired} < {p_bt} < {p_pc}")

    # Jouer bips réveil/veille pour test audio physique
    audio.play_wake_beep()
    time.sleep(0.15)
    audio.play_sleep_beep()
    check("Bips sonores réveil et mise en veille joués", True)

    # 5. TTS : edge-tts (prioritaire) + Piper 100 % hors-ligne
    tts = TTSEngine(cfg, audio)
    try:
        pcm_edge, sr_edge = tts.synthesize_edge("Ramuntxo prêt. Test de la voix naturelle française.")
        check("TTS prioritaire edge-tts (Rémy) opérationnel", len(pcm_edge) > 1000, f"{len(pcm_edge)} échantillons @ {sr_edge} Hz")
        audio.play_pcm(pcm_edge, sr_edge, interruptible=False)
    except Exception as exc:
        check("TTS prioritaire edge-tts (Rémy) opérationnel", False, str(exc))

    try:
        pcm_piper, sr_piper = tts.synthesize_piper("Test du moteur de secours cent pour cent hors ligne.")
        check("TTS secours 100 % hors-ligne Piper (fr_FR-siwis-medium) opérationnel", len(pcm_piper) > 1000, f"{len(pcm_piper)} échantillons @ {sr_piper} Hz")
    except Exception as exc:
        check("TTS secours 100 % hors-ligne Piper (fr_FR-siwis-medium) opérationnel", False, str(exc))

    # 6. Mot de réveil basque + commandes vocales prioritaires + Dodo Ramuntxo
    wake_ok = all(parse_voice_input(v, is_awake=False).kind == "wake" for v in ["Ramuntxo", "Ramuncho", "Ramountcho", "Ramoncho", "Ramontcho"])
    check("Mot de réveil accepte toutes les variantes basques", wake_ok)
    sleep_ok = all(parse_voice_input(f"Dodo {v}", is_awake=True).kind == "sleep" for v in ["Ramuntxo", "Ramountcho", "Ramoncho", "Ramontcho"])
    check("Mise en veille 'Dodo Ramuntxo' + variantes", sleep_ok)
    cmds_ok = (
        parse_voice_input("Stop", is_awake=True).kind == "stop"
        and parse_voice_input("Annule", is_awake=True).kind == "cancel"
        and parse_voice_input("Répète", is_awake=True).kind == "repeat"
        and parse_voice_input("Où suis-je ?", is_awake=True).kind == "where"
        and parse_voice_input("État", is_awake=True).kind == "where"
        and parse_voice_input("Plus vite", is_awake=True).kind == "faster"
        and parse_voice_input("Moins vite", is_awake=True).kind == "slower"
        and parse_voice_input("Épelle", is_awake=True).kind == "spell"
        and parse_voice_input("Détails", is_awake=True).kind == "details"
        and parse_voice_input("Mon mot de passe est 1234", is_awake=True).kind == "password_block"
    )
    check("Toutes les commandes vocales prioritaires & protection mot de passe", cmds_ok)

    # Test Épelle sur adresse e-mail
    tok = extract_spellable_token("J'ai rempli l'adresse thierry.test@gmail.com")
    spelled = spell_out_french(tok)
    check("Commande Épelle (adresse e-mail)", tok == "thierry.test@gmail.com" and "arobase" in spelled and "point" in spelled, spelled[:70])

    # 7. Serveurs MCP importables & outils enregistrés
    import desktop.mcp_servers.chrome_cdp_mcp as mcp_chrome
    import desktop.mcp_servers.windows_uia_mcp as mcp_win

    check("Serveurs MCP Chrome CDP & Windows UIA prêts", mcp_chrome.mcp is not None and mcp_win.mcp is not None)

    # 8. Test bout en bout Chrome CDP + Playwright + Formulaire + Relecture + Confirmation + Où suis-je + CAPTCHA pause
    httpd, port = _start_local_test_server()
    safety = SafetyGuard()
    chrome = ChromeCDPController(cfg, safety)
    windows = WindowsUIAController(safety)
    brain = RamuntxoBrain(cfg, chrome, windows, safety)

    try:
        # 8a. Vérifier la PWA servie localement dans Chrome
        pwa_nav = chrome.navigate(f"http://127.0.0.1:{port}/")
        check("PWA mobile/tablette ouverte et vérifiée dans Chrome CDP", pwa_nav.get("ok", False) and "Ramuntxo" in pwa_nav.get("title", ""), pwa_nav.get("title", ""))

        # 8b. Ouvrir le formulaire de test, refus automatique bandeau cookies
        form_nav = chrome.navigate(f"http://127.0.0.1:{port}/form")
        check("Navigation Chrome CDP + refus automatique bandeau cookies", form_nav.get("ok", False) and form_nav.get("cookies_dismissed", False), f"Champs={form_nav.get('form_fields_count')}")

        # 8c. Inspection DOM réelle + masquage mot de passe
        form_struct = chrome.inspect_form()
        pwd_fields = [f for f in form_struct.get("fields", []) if f.get("is_password")]
        check(
            "Inspection DOM réelle & masquage strict champ mot de passe",
            len(pwd_fields) == 1 and pwd_fields[0].get("value") == "[PROTÉGÉ PAR CHROME]",
            f"{len(form_struct.get('fields', []))} champs lus",
        )

        # 8d. Blocage saisie vocale sur champ mot de passe
        pwd_blocked = False
        try:
            chrome.fill_field("Mot de passe", "Interdit123")
        except PermissionError:
            pwd_blocked = True
        check("Blocage strict dictée/saisie sur champ mot de passe", pwd_blocked)

        # 8e. Remplissage champs fictifs sans validation automatique
        r1 = chrome.fill_field("Nom complet", "Thierry Marteau")
        r2 = chrome.fill_field("Adresse e-mail", "thierry.test@gmail.com")
        r3 = chrome.fill_field("Message", "Bonjour, ceci est un test vocal Ramuntxo.")
        check("Remplissage champs texte fictifs (sans soumission)", r1.get("ok") and r2.get("ok") and r3.get("ok") and not r3.get("submitted"))

        # 8f. Test "Où suis-je ?" en direct
        where_summary, _ = brain.describe_where_am_i()
        check("Commande 'Où suis-je ?' résume fenêtre + page + formulaire", "Formulaire de Test Ramuntxo" in where_summary and "champ" in where_summary.lower(), where_summary)

        # 8g. Tentative de clic sur "Envoyer" -> DOIT ÊTRE BLOQUÉE avec relecture vocale
        click_attempt = chrome.click_safe("Envoyer")
        check(
            "Interdiction absolue de cliquer 'Envoyer' sans 'Oui, valide' + relecture vocale",
            click_attempt.get("requires_confirmation") is True
            and "Thierry Marteau" in click_attempt.get("readback", "")
            and "Oui, valide" in click_attempt.get("readback", ""),
            click_attempt.get("readback", "")[:110],
        )

        # Relecture vocale réelle de la confirmation
        tts.speak(click_attempt["readback"])

        # 8h. Accord vocal explicite "Oui, valide" -> exécution autorisée
        approved = safety.approve_pending()
        exec_res = approved.callback() if approved and approved.callback else {}
        check("Validation exécutée uniquement après accord explicite 'Oui, valide'", bool(exec_res.get("ok")), str(exec_res))

        # 8i. Détection CAPTCHA -> mise en pause immédiate sans contournement
        cap_nav = chrome.navigate(f"http://127.0.0.1:{port}/captcha")
        check("Détection CAPTCHA : mise en pause immédiate et alerte vocale", cap_nav.get("paused_for_captcha") is True, cap_nav.get("message", "")[:90])
    except Exception as exc:
        check("Test bout en bout Chrome CDP", False, str(exc))
    finally:
        httpd.shutdown()

    # 9. Test Ollama local (qwen2.5:7b) via RamuntxoBrain
    ollama_ans = brain.ask("Dis simplement bonjour en une phrase très courte comme un collègue.")
    reply_txt = ollama_ans.get("reply", "")
    ollama_ok = bool(reply_txt) and "n'arrive pas" not in reply_txt.lower() and "injoignable" not in reply_txt.lower()
    check("Inférence locale Ollama (qwen2.5:7b) fonctionnelle", ollama_ok, reply_txt)

    # 10. Test fenêtre graphique PC (Tkinter + logo .ico/.png + fermeture propre)
    gui_proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; sys.path.insert(0, r'c:\\Users\\thier\\Desktop\\Ramuntxo.IA'); "
            "from desktop.gui import RamuntxoDesktopApp; "
            "app = RamuntxoDesktopApp(headless_announce_ready=False, start_stt=False); "
            "app.root.after(1500, app.on_close); app.run(); print('GUI_OK')",
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    check("Interface visuelle PC (Tkinter sombre + logo .ico/.png)", gui_proc.returncode == 0 and "GUI_OK" in gui_proc.stdout, gui_proc.stderr.strip()[:120])

    # 11. Test Whisper local (chargement modèle)
    from desktop.stt_engine import STTEngine

    stt = STTEngine(cfg, audio)
    try:
        stt.ensure_model()
        check("Reconnaissance vocale locale Whisper chargée", True, f"Modèle={cfg.whisper_model}")
    except Exception as exc:
        check("Reconnaissance vocale locale Whisper chargée", False, str(exc))

    # Résumé final
    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print(f"\n=== RÉSUMÉ TEST E2E RAMUNTXO : {passed}/{total} réussis ===")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(run_all_tests())
