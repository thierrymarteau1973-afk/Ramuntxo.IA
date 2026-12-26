# Architecture et Guide d'Installation — Ramuntxo

## 1. Principe fondamental : 100 % autonome par appareil

Ramuntxo fonctionne **indépendamment en local** sur chacun de vos trois types d'appareils :

- **PC Windows** (`desktop/`) : OpenJarvis + Ollama local (`qwen2.5:7b`) + Whisper local + edge-tts / Piper hors-ligne + MCP Chrome CDP + MCP Windows UI Automation.
- **Téléphone & Tablette** (`pwa/`) : PWA installée localement sur l'écran d'accueil, utilisant la reconnaissance et la synthèse vocales natives du système (Web Speech API) et un cache hors-ligne (`service-worker.js`).
- **Aucun réseau inter-appareils** : pas de Tailscale, pas de VPN, pas de serveur personnel à laisser allumé.
- **Synchronisation naturelle** : votre **compte Google** (Chrome Sync pour les mots de passe/sessions, Gmail, Google Drive, Google Agenda).

---

## 2. Installation et utilisation sur PC Windows (déjà prête)

Tout a déjà été installé et configuré dans `c:\Users\thier\Desktop\Ramuntxo.IA` :

1. **Ollama existant réutilisé** : aucune réinstallation, utilisation directe de `http://127.0.0.1:11434` avec le modèle local `qwen2.5:7b` (configuré aussi dans `%USERPROFILE%\.openjarvis\config.toml`).
2. **Raccourci Bureau `Ramuntxo`** : icône officielle `.ico` — lance l'interface graphique sombre haut contraste sans fenêtre console.
3. **Démarrage automatique Windows** : un raccourci est placé dans le dossier Démarrage de Windows (`Startup`). Dès que tout est prêt au démarrage du PC, Ramuntxo annonce clairement à voix haute : **« Ramuntxo prêt »**.
4. **Raccourci Bureau `Chrome Ramuntxo`** : lance Google Chrome avec le port de débogage distant **CDP 9222** et un profil dédié (`%LOCALAPPDATA%\Google\Chrome\RamuntxoProfile`) afin d'éviter tout verrouillage avec Chrome classique.
   - *Première ouverture uniquement* : connectez-vous une fois à votre compte Google dans **Chrome Ramuntxo** pour retrouver automatiquement vos favoris, Gmail, Google Drive et le gestionnaire de mots de passe Chrome.
5. **Gestion audio intelligente** :
   - Priorité 1 : **casque filaire (Jack ou USB)** dès qu'il est branché.
   - Priorité 2 : **casque ou oreillette Bluetooth** connecté.
   - Repli automatique : **haut-parleurs et microphone du PC**.
   - Reconnexion automatique sans plantage en cas de débranchement ou de coupure Bluetooth.
6. **Voix française naturelle** :
   - Priorité : `edge-tts` en arrière-plan (`fr-FR-RemyMultilingualNeural`, choix possible dans l'interface avec `Henri` et `Vivienne`).
   - Secours 100 % hors-ligne : **Piper TTS** avec la voix neuronale française locale `fr_FR-siwis-medium` (déjà téléchargée dans `desktop/models_cache/piper`).

### Rappel des serveurs MCP configurés

- `desktop/mcp_servers/chrome_cdp_mcp.py` : navigation Playwright sur Chrome CDP 9222, lecture épurée, refus automatique des cookies, inspection DOM réelle des formulaires, masquage des mots de passe, confirmation obligatoire avant validation finale, mise en pause devant tout CAPTCHA.
- `desktop/mcp_servers/windows_uia_mcp.py` : pilotage des fenêtres, boutons, champs et dossiers Windows hors navigateur via Windows UI Automation.

---

## 3. Installer la PWA sur votre Téléphone et votre Tablette (en 1 étape)

La reconnaissance vocale sur Android et iOS nécessite une adresse sécurisée **HTTPS**. La méthode la plus simple et gratuite à vie est **GitHub Pages** :

### Option A — Via GitHub Pages (recommandée, automatisée par GitHub Actions)

1. Le dépôt inclut déjà le workflow automatique `.github/workflows/deploy-pwa.yml` qui publie directement le dossier `pwa/` sur **GitHub Pages** à chaque mise à jour de `main`.
2. Vous obtenez une adresse HTTPS permanente du type : `https://<votre-identifiant>.github.io/Ramuntxo.IA/`
3. **Sur votre téléphone / tablette Android (Google Chrome)** :
   - Ouvrez cette adresse dans Chrome.
   - Appuyez sur le bouton doré **« Installer sur l'écran d'accueil »** (ou menu `⋮` → **Ajouter à l'écran d'accueil**).
4. **Sur votre iPhone / iPad (Safari)** :
   - Ouvrez cette adresse dans Safari.
   - Appuyez sur le bouton **Partager** (carré avec flèche vers le haut) → **Sur l'écran d'accueil** → **Ajouter**.

Une fois installée, l'icône **Ramuntxo** apparaît sur votre écran d'accueil, fonctionne hors-ligne grâce au Service Worker et utilise la meilleure voix française de votre appareil !

### Option B — Test immédiat en local sur le PC

Double-cliquez sur `pwa\serve_local.bat` : la PWA s'ouvre immédiatement dans le navigateur sur `http://127.0.0.1:8787`.

---

## 4. Sécurité : Règles absolues intégrées

1. **Boucle de confirmation obligatoire** (`skills/confirmation-obligatoire/SKILL.md` + `desktop/safety_guard.py`) :
   - Ramuntxo remplit d'abord les champs dictés.
   - Il a l'**interdiction technique** de cliquer automatiquement sur *Envoyer*, *Valider*, *Confirmer*, *Payer* ou *Supprimer*.
   - Il relit intégralement ce qu'il a rempli à voix haute et attend votre accord explicite : **« Oui, valide »**.
2. **Mots de passe** :
   - Ramuntxo ne vous demande jamais de dicter un mot de passe et ne le lit jamais à voix haute.
   - Les champs `password` sont masqués automatiquement ; l'authentification s'appuie sur le **gestionnaire de mots de passe intégré de Google Chrome**.
3. **Gestion sécurisée des CAPTCHAs** :
   - Si un CAPTCHA (*« Je ne suis pas un robot »*, reCAPTCHA, hCaptcha, Cloudflare) apparaît, Ramuntxo **s'arrête immédiatement** sans boucler ni tenter de le contourner, et vous prévient à voix haute pour que vous gardiez la main (vous pouvez utiliser l'option d'accessibilité audio du navigateur directement, puis dire *« Continue »*).
