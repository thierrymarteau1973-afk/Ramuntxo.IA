# Ramuntxo — Assistant Vocal Personnel

Assistant vocal personnel **100 % local, autonome et accessible** (conçu pour un usage malvoyant et voyant), déployable indépendamment sur :

1. **PC Windows (`desktop/`)** : application complète basée sur **OpenJarvis** + votre installation locale **Ollama** (`qwen2.5:7b`), reconnaissance vocale locale **Whisper**, synthèse vocale française neuronale (**edge-tts** + secours 100 % hors-ligne **Piper**), pilotage **Google Chrome (Playwright + CDP 9222)** et **Windows UI Automation** via MCP.
2. **Téléphone & Tablette (`pwa/`)** : application web progressive (**PWA**) autonome, installable en un clic sur l'écran d'accueil avec le logo Ramuntxo, fonctionnant localement sur l'appareil (Web Speech API + cache hors-ligne).

> **Règle d'architecture essentielle :** aucun lien réseau direct, aucun VPN, aucun Tailscale et aucune obligation de laisser le PC allumé pour utiliser le téléphone ou la tablette. Chaque appareil est indépendant ; le seul point de synchronisation est votre **écosystème Google** (Chrome, Gmail, Drive).

## Structure du dépôt

```text
Ramuntxo.IA/
├── assets/                          # Logo officiel (JPG, PNG, .ico Windows)
├── desktop/                         # Application PC Windows complète
│   ├── main.py                      # Point d'entrée desktop + signal vocal "Ramuntxo prêt"
│   ├── gui.py                       # Interface sombre haut contraste + raccourci Ctrl+Espace
│   ├── brain.py                     # Cerveau local OpenJarvis / Ollama (qwen2.5:7b)
│   ├── audio_manager.py             # Priorité Filaire -> Bluetooth -> PC (anti-plantage)
│   ├── tts_engine.py                # edge-tts (Rémy/Henri/Vivienne) + Piper hors-ligne
│   ├── stt_engine.py                # faster-whisper local + VAD tolérant aux pauses
│   ├── wake_commands.py             # Mot de réveil basque + commandes prioritaires
│   ├── echo_feedback.py             # Mode écho sonore permanent (zéro silence radio)
│   ├── safety_guard.py              # Boucle de confirmation obligatoire & mots de passe
│   ├── chrome_controller.py         # Pilotage Chrome Playwright + CDP 9222
│   ├── windows_controller.py        # Pilotage Windows UI Automation
│   ├── mcp_servers/                 # Serveurs MCP stdio (chrome_cdp_mcp.py, windows_uia_mcp.py)
│   └── scripts/                     # Génération icônes, raccourcis Windows, test E2E
├── pwa/                             # PWA autonome téléphone & tablette (hors-ligne)
│   ├── index.html
│   ├── manifest.json
│   ├── service-worker.js
│   ├── styles.css
│   ├── app.js
│   └── icons/                       # Icônes 192x192, 512x512, 180x180
├── skills/
│   └── confirmation-obligatoire/    # Skill absolue de confirmation & sécurité
├── ARCHITECTURE.md                  # Guide d'installation PC et installation PWA en 1 étape
└── README.md
```

## Commandes vocales prioritaires (PC, Téléphone & Tablette)

- **Réveil** : `Ramuntxo` (prononcé *Ramountcho* — accepte `Ramuntxo`, `Ramuncho`, `Ramountcho`, `Ramoncho`, `Ramontcho`) → bip sonore clair.
- **Mise en veille** : `Dodo Ramuntxo` (mêmes variantes) → son distinct de fermeture.
- **Raccourci secours PC** : `Ctrl + Espace` (fonctionne depuis n'importe quelle fenêtre).
- `Stop` : coupe immédiatement la voix ou l'action en cours.
- `Annule` : annule la dernière saisie ou confirmation.
- `Répète` : relit la dernière phrase ou le dernier état vocal.
- `Où suis-je ?` (ou `État`) : résume l'application active, la page, le formulaire et les actions possibles.
- `Plus vite` / `Moins vite` : ajuste la vitesse de parole.
- `Épelle` : épelle lettre par lettre / chiffre par chiffre la dernière adresse e-mail, code ou numéro.
- `Détails` : lit la version approfondie après un premier résumé court.

## Documentation complète

Consultez [ARCHITECTURE.md](ARCHITECTURE.md) pour le détail complet de l'architecture, du démarrage automatique Windows et de l'installation en une étape sur téléphone et tablette.
