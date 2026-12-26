/* Ramuntxo — Assistant Vocal Personnel (PWA 100 % locale pour téléphone et tablette) */
(() => {
  "use strict";

  const WAKE_VARIANTS = [
    "ramuntxo", "ramuncho", "ramountcho", "ramoncho", "ramontcho",
    "ramountxo", "ramuntcho", "ramonxo", "ramouncho", "ramuntxu", "ramon txo"
  ];

  const STORAGE_KEYS = {
    rate: "ramuntxo_speech_rate",
    voice: "ramuntxo_voice_uri",
    history: "ramuntxo_history_v1"
  };

  const state = {
    mode: "veille", // veille | ecoute | encours | validation
    awake: false,
    recognizing: false,
    speechRate: parseFloat(localStorage.getItem(STORAGE_KEYS.rate) || "1.0"),
    selectedVoiceURI: localStorage.getItem(STORAGE_KEYS.voice) || "",
    lastSpoken: "Bonjour. Je suis Ramuntxo, prêt à vous aider.",
    lastDetails: "Vous êtes sur l'application mobile locale Ramuntxo. Commandes disponibles : Stop, Annule, Répète, Où suis-je, Plus vite, Moins vite, Épelle, Détails, Dicter un e-mail, Chercher sur Google, Ouvrir Gmail, Ouvrir Drive, et Dodo Ramuntxo.",
    lastSpellable: "",
    lastActionSummary: "Aucune action récente",
    pendingConfirmation: null, // { type, summary, details, executeFn }
    draftEmail: null, // { step: 'to'|'subject'|'body', to, subject, body }
    history: [],
    voices: [],
    audioCtx: null,
    recognition: null,
    echoTimer: null,
    deferredInstallPrompt: null
  };

  // DOM elements
  const el = {
    statusBadge: document.getElementById("statusBadge"),
    statusText: document.getElementById("statusText"),
    btnListen: document.getElementById("btnListen"),
    btnStop: document.getElementById("btnStop"),
    liveTranscript: document.getElementById("liveTranscript"),
    assistantReply: document.getElementById("assistantReply"),
    rateDisplay: document.getElementById("rateDisplay"),
    voiceSelect: document.getElementById("voiceSelect"),
    historyList: document.getElementById("historyList"),
    btnClearHistory: document.getElementById("btnClearHistory"),
    confirmPanel: document.getElementById("confirmPanel"),
    confirmSummary: document.getElementById("confirmSummary"),
    btnConfirmYes: document.getElementById("btnConfirmYes"),
    btnConfirmCancel: document.getElementById("btnConfirmCancel"),
    btnComposeGmail: document.getElementById("btnComposeGmail"),
    textForm: document.getElementById("textForm"),
    textInput: document.getElementById("textInput"),
    installBtn: document.getElementById("installBtn")
  };

  /* -------------------- Utilitaires texte & phonétique -------------------- */
  function normalize(str) {
    return (str || "")
      .toLowerCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/[^a-z0-9@._+\-\s]/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  }

  function containsWakeWord(raw) {
    const norm = normalize(raw);
    return WAKE_VARIANTS.some((v) => norm.includes(v));
  }

  function containsSleepWord(raw) {
    const norm = normalize(raw);
    if (!norm.includes("dodo")) return false;
    return WAKE_VARIANTS.some((v) => norm.includes(v)) || norm === "dodo";
  }

  function stripWakeWord(raw) {
    let out = raw;
    for (const v of WAKE_VARIANTS) {
      const re = new RegExp(v, "ig");
      out = out.replace(re, "");
    }
    return out.replace(/^[,.:;\-\s]+/, "").trim();
  }

  function extractSpellable(text) {
    if (!text) return "";
    const email = text.match(/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/);
    if (email) return email[0];
    const code = text.match(/\b[A-Z0-9]{4,}(?:-[A-Z0-9]+)*\b/);
    if (code) return code[0];
    const phone = text.match(/(?:\+33|0)[1-9](?:[\s.-]?\d{2}){4}/);
    if (phone) return phone[0];
    const num = text.match(/\b\d{3,}\b/);
    if (num) return num[0];
    return "";
  }

  function spellOutFrench(token) {
    const map = {
      "@": "arobase",
      ".": "point",
      "-": "tiret",
      "_": "tiret bas",
      "+": "plus",
      " ": "espace",
      "/": "barre oblique"
    };
    return Array.from(token)
      .map((ch) => map[ch] || ch.toUpperCase())
      .join(", ");
  }

  /* -------------------- Retour sonore (Web Audio API) -------------------- */
  function getAudioContext() {
    if (!state.audioCtx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (AC) state.audioCtx = new AC();
    }
    if (state.audioCtx && state.audioCtx.state === "suspended") {
      state.audioCtx.resume().catch(() => {});
    }
    return state.audioCtx;
  }

  function playTone(freqs, duration = 0.11, volume = 0.18) {
    try {
      const ctx = getAudioContext();
      if (!ctx) return;
      let t = ctx.currentTime;
      freqs.forEach((f) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(f, t);
        gain.gain.setValueAtTime(0.001, t);
        gain.gain.exponentialRampToValueAtTime(volume, t + 0.015);
        gain.gain.exponentialRampToValueAtTime(0.001, t + duration);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(t);
        osc.stop(t + duration + 0.02);
        t += duration + 0.04;
      });
    } catch (_) {}
  }

  const playWakeBeep = () => playTone([660, 880], 0.11, 0.22);
  const playSleepBeep = () => playTone([660, 440], 0.14, 0.20);
  const playEchoTick = () => playTone([520], 0.05, 0.07);
  const playConfirmChime = () => playTone([587, 740, 880], 0.09, 0.16);

  function startEchoFeedback(message) {
    stopEchoFeedback();
    if (message) setStatus("encours", message);
    state.echoTimer = setInterval(() => playEchoTick(), 2200);
  }

  function stopEchoFeedback() {
    if (state.echoTimer) {
      clearInterval(state.echoTimer);
      state.echoTimer = null;
    }
  }

  /* -------------------- Synthèse vocale française naturelle -------------------- */
  function loadVoices() {
    if (!("speechSynthesis" in window)) return;
    const all = window.speechSynthesis.getVoices() || [];
    const frVoices = all.filter((v) => (v.lang || "").toLowerCase().startsWith("fr"));
    const preferredOrder = [
      "remy", "vivienne", "henri", "denise", "thomas", "amelie", "audrey", "google français", "google french", "siri"
    ];
    frVoices.sort((a, b) => {
      const score = (v) => {
        const n = (v.name || "").toLowerCase();
        const idx = preferredOrder.findIndex((p) => n.includes(p));
        return idx === -1 ? 99 : idx;
      };
      return score(a) - score(b);
    });

    state.voices = frVoices.length ? frVoices : all;
    el.voiceSelect.innerHTML = "";
    state.voices.forEach((v) => {
      const opt = document.createElement("option");
      opt.value = v.voiceURI;
      opt.textContent = `${v.name} (${v.lang})`;
      el.voiceSelect.appendChild(opt);
    });

    if (state.selectedVoiceURI && state.voices.some((v) => v.voiceURI === state.selectedVoiceURI)) {
      el.voiceSelect.value = state.selectedVoiceURI;
    } else if (state.voices.length) {
      state.selectedVoiceURI = state.voices[0].voiceURI;
      el.voiceSelect.value = state.selectedVoiceURI;
    }
  }

  function stopSpeaking() {
    stopEchoFeedback();
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
  }

  function speak(text, { remember = true, details = null } = {}) {
    if (!text) return;
    el.assistantReply.textContent = text;
    if (remember) {
      state.lastSpoken = text;
      const found = extractSpellable(text);
      if (found) state.lastSpellable = found;
    }
    if (details) {
      state.lastDetails = details;
    }

    if (!("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = "fr-FR";
    utter.rate = Math.min(1.8, Math.max(0.7, state.speechRate));
    utter.pitch = 1.0;

    const chosen = state.voices.find((v) => v.voiceURI === state.selectedVoiceURI) || state.voices[0];
    if (chosen) utter.voice = chosen;

    window.speechSynthesis.speak(utter);
  }

  /* -------------------- État & Historique -------------------- */
  function setStatus(mode, customLabel) {
    state.mode = mode;
    el.statusBadge.dataset.state = mode;
    const labels = {
      veille: "En veille",
      ecoute: "À l'écoute",
      encours: "En cours",
      validation: "Confirmation requise"
    };
    el.statusText.textContent = customLabel || labels[mode] || mode;
    el.btnListen.classList.toggle("active", state.awake);
    el.btnListen.setAttribute("aria-pressed", String(state.awake));
    el.btnListen.textContent = state.awake
      ? "Ramuntxo est à l'écoute (cliquer pour mettre en veille)"
      : "Activer l'écoute (« Ramuntxo »)";
  }

  function addHistory(role, text) {
    const time = new Date().toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    state.history.unshift({ time, role, text });
    state.history = state.history.slice(0, 40);
    state.lastActionSummary = `${role} : ${text}`;
    localStorage.setItem(STORAGE_KEYS.history, JSON.stringify(state.history));
    renderHistory();
  }

  function renderHistory() {
    el.historyList.innerHTML = "";
    if (!state.history.length) {
      const li = document.createElement("li");
      li.className = "history-item";
      li.textContent = "Aucune action enregistrée pour le moment.";
      el.historyList.appendChild(li);
      return;
    }
    state.history.forEach((item) => {
      const li = document.createElement("li");
      li.className = "history-item";
      const t = document.createElement("div");
      t.className = "history-time";
      t.textContent = `${item.time} — ${item.role}`;
      const body = document.createElement("div");
      body.className = "history-text";
      body.textContent = item.text;
      li.appendChild(t);
      li.appendChild(body);
      el.historyList.appendChild(li);
    });
  }

  function updateRateDisplay() {
    el.rateDisplay.textContent = `Vitesse : ${Math.round(state.speechRate * 100)} %`;
    localStorage.setItem(STORAGE_KEYS.rate, String(state.speechRate));
  }

  /* -------------------- Boucle de confirmation obligatoire -------------------- */
  function requestConfirmation(summaryText, executeFn, detailsText = null) {
    state.pendingConfirmation = { summary: summaryText, executeFn, details: detailsText };
    el.confirmSummary.textContent = summaryText;
    el.confirmPanel.classList.add("visible");
    setStatus("validation", "Confirmation requise");
    playConfirmChime();
    const prompt = `${summaryText} Voulez-vous que je valide ? Dites « Oui, valide » pour confirmer, ou « Annule » pour annuler.`;
    addHistory("Confirmation", summaryText);
    speak(prompt, { details: detailsText || summaryText });
  }

  function clearConfirmation() {
    state.pendingConfirmation = null;
    el.confirmPanel.classList.remove("visible");
    el.confirmSummary.textContent = "";
    setStatus(state.awake ? "ecoute" : "veille");
  }

  function executePendingConfirmation() {
    if (!state.pendingConfirmation) return;
    const action = state.pendingConfirmation;
    clearConfirmation();
    addHistory("Validé", action.summary);
    speak("C'est validé, j'exécute.");
    try {
      action.executeFn();
    } catch (err) {
      speak("Je n'ai pas pu finaliser l'action sur cet appareil.");
    }
  }

  /* -------------------- Commandes vocales prioritaires & actions -------------------- */
  function handleCommand(rawText, { fromButton = false } = {}) {
    const text = (rawText || "").trim();
    if (!text) return;
    el.liveTranscript.textContent = text;
    const norm = normalize(text);

    // 1. STOP prioritaire absolu
    if (norm === "stop" || norm === "arrete" || norm === "tais toi") {
      stopSpeaking();
      addHistory("Commande", "Stop");
      setStatus(state.awake ? "ecoute" : "veille");
      return;
    }

    // 2. Mise en veille : Dodo Ramuntxo
    if (containsSleepWord(text)) {
      stopSpeaking();
      state.awake = false;
      state.draftEmail = null;
      clearConfirmation();
      playSleepBeep();
      setStatus("veille", "En veille");
      addHistory("Veille", "Dodo Ramuntxo");
      speak("Je passe en veille. Appelez-moi quand vous aurez besoin.", { remember: false });
      return;
    }

    // 3. Mot de réveil : Ramuntxo (et variantes phonétiques)
    if (!fromButton && containsWakeWord(text)) {
      state.awake = true;
      playWakeBeep();
      setStatus("ecoute", "À l'écoute");
      const remainder = stripWakeWord(text);
      if (!remainder) {
        addHistory("Réveil", "Ramuntxo activé");
        speak("Oui, je vous écoute.");
        return;
      }
      // Continue avec la commande qui suit le mot de réveil
      return handleCommand(remainder, { fromButton: true });
    }

    // Si en veille et pas appelé par bouton ni mot de réveil -> ignorer
    if (!state.awake && !fromButton) {
      return;
    }

    // 4. Sécurité mots de passe
    if (norm.includes("mot de passe") || norm.includes("password")) {
      addHistory("Sécurité", "Protection mot de passe déclenchée");
      speak("Pour votre sécurité, je ne dicte et ne lis jamais de mot de passe. Utilisez le remplissage automatique de Google Chrome.");
      return;
    }

    // 5. Confirmation en attente
    if (state.pendingConfirmation) {
      if (norm.includes("oui valide") || norm === "valide" || norm === "oui je valide") {
        executePendingConfirmation();
        return;
      }
      if (norm === "annule" || norm === "non" || norm.includes("annuler")) {
        clearConfirmation();
        state.draftEmail = null;
        addHistory("Annulé", "Action annulée avant validation");
        speak("D'accord, j'ai tout annulé.");
        return;
      }
      speak("J'attends votre confirmation. Dites « Oui, valide » pour confirmer, ou « Annule » pour annuler.");
      return;
    }

    // 6. Commandes prioritaires universelles
    if (norm === "annule" || norm === "annuler") {
      if (state.draftEmail) {
        state.draftEmail = null;
        addHistory("Annulé", "Brouillon d'e-mail annulé");
        speak("J'ai annulé le brouillon en cours.");
      } else {
        addHistory("Commande", "Annule");
        speak("Rien n'est en cours de saisie à annuler.");
      }
      return;
    }

    if (norm === "repete" || norm === "repeter") {
      addHistory("Commande", "Répète");
      speak(state.lastSpoken, { remember: false });
      return;
    }

    if (norm.includes("ou suis je") || norm === "etat" || norm === "statut") {
      const etat = state.pendingConfirmation
        ? "une confirmation est en attente"
        : state.draftEmail
          ? `brouillon Gmail en cours, étape ${state.draftEmail.step}`
          : "prêt pour une commande ou un accès rapide Google";
      const msg = `Vous êtes sur Ramuntxo mobile, état ${el.statusText.textContent}, ${etat}. Vous pouvez dicter un e-mail, faire une recherche Google, ou dire Détails.`;
      addHistory("Où suis-je", msg);
      speak(msg, {
        details: `${msg} Vitesse vocale actuelle : ${Math.round(state.speechRate * 100)} pour cent. Dernière action : ${state.lastActionSummary}.`
      });
      return;
    }

    if (norm.includes("plus vite")) {
      state.speechRate = Math.min(1.8, +(state.speechRate + 0.15).toFixed(2));
      updateRateDisplay();
      addHistory("Vitesse", `Vitesse portée à ${Math.round(state.speechRate * 100)} %`);
      speak(`C'est noté, je parle un peu plus vite, à ${Math.round(state.speechRate * 100)} pour cent.`);
      return;
    }

    if (norm.includes("moins vite") || norm.includes("plus lentement")) {
      state.speechRate = Math.max(0.7, +(state.speechRate - 0.15).toFixed(2));
      updateRateDisplay();
      addHistory("Vitesse", `Vitesse portée à ${Math.round(state.speechRate * 100)} %`);
      speak(`D'accord, je ralentis à ${Math.round(state.speechRate * 100)} pour cent.`);
      return;
    }

    if (norm === "epelle" || norm.startsWith("epelle ")) {
      const explicit = text.replace(/^épelle\s*/i, "").replace(/^epelle\s*/i, "").trim();
      const target = explicit || state.lastSpellable || extractSpellable(state.lastSpoken);
      if (!target) {
        speak("Je n'ai pas d'adresse e-mail, de code ou de numéro récent à épeler.");
        return;
      }
      const spelled = spellOutFrench(target);
      addHistory("Épelle", `${target} → ${spelled}`);
      const prevRate = state.speechRate;
      state.speechRate = Math.max(0.72, prevRate - 0.2);
      speak(`J'épelle ${target} : ${spelled}.`, { remember: false });
      state.speechRate = prevRate;
      return;
    }

    if (norm === "details" || norm === "plus de details") {
      addHistory("Détails", "Lecture approfondie demandée");
      speak(state.lastDetails, { remember: false });
      return;
    }

    // 7. Dictée guidée d'e-mail Gmail (avec confirmation obligatoire avant ouverture)
    if (state.draftEmail) {
      handleEmailDictationStep(text);
      return;
    }

    if (norm.includes("mail") || norm.includes("e mail") || norm.includes("email") || norm.includes("message")) {
      if (norm.includes("ouvre") && !norm.includes("ecris") && !norm.includes("dicte")) {
        addHistory("Google", "Ouverture de Gmail");
        speak("J'ouvre Gmail.");
        window.open("https://mail.google.com/", "_blank", "noopener");
        return;
      }
      startEmailDictation();
      return;
    }

    // 8. Accès rapides écosystème Google
    if (norm.includes("drive")) {
      addHistory("Google", "Ouverture de Google Drive");
      speak("J'ouvre votre Google Drive.");
      window.open("https://drive.google.com/", "_blank", "noopener");
      return;
    }

    if (norm.includes("agenda") || norm.includes("calendrier")) {
      addHistory("Google", "Ouverture de Google Agenda");
      speak("J'ouvre votre Google Agenda.");
      window.open("https://calendar.google.com/", "_blank", "noopener");
      return;
    }

    if (norm.startsWith("cherche ") || norm.startsWith("recherche ")) {
      const query = text.replace(/^(re)?cherche\s+(sur google\s+)?/i, "").trim();
      if (!query) {
        speak("Que souhaitez-vous rechercher sur Google ?");
        return;
      }
      startEchoFeedback("Je prépare la recherche Google...");
      setTimeout(() => {
        stopEchoFeedback();
        addHistory("Recherche Google", query);
        speak(`J'ouvre la recherche Google pour : ${query}.`);
        window.open(`https://www.google.com/search?q=${encodeURIComponent(query)}`, "_blank", "noopener");
        setStatus("ecoute", "À l'écoute");
      }, 450);
      return;
    }

    // 9. Heure / Date locale hors-ligne
    if (norm.includes("quelle heure")) {
      const now = new Date();
      const msg = `Il est ${now.getHours()} heures ${String(now.getMinutes()).padStart(2, "0")}.`;
      addHistory("Heure", msg);
      speak(msg);
      return;
    }

    if (norm.includes("quel jour") || norm.includes("quelle date")) {
      const now = new Date();
      const dateStr = now.toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
      const msg = `Nous sommes le ${dateStr}.`;
      addHistory("Date", msg);
      speak(msg);
      return;
    }

    // Réponse générique courtoise et concise
    addHistory("Dictée", text);
    const extracted = extractSpellable(text);
    if (extracted) state.lastSpellable = extracted;
    speak(`J'ai bien entendu : « ${text} ». Vous pouvez dire « Dicter un e-mail », « Cherche... », « Ouvrir Drive », ou « Où suis-je ».`);
  }

  /* -------------------- Workflow dictée Gmail sécurisée -------------------- */
  function startEmailDictation() {
    state.awake = true;
    setStatus("ecoute", "Dictée e-mail");
    state.draftEmail = { step: "to", to: "", subject: "", body: "" };
    addHistory("E-mail", "Début de dictée d'un brouillon Gmail");
    speak("D'accord, préparons un e-mail Gmail. À quelle adresse ou quel destinataire souhaitez-vous écrire ?");
  }

  function handleEmailDictationStep(text) {
    const d = state.draftEmail;
    if (d.step === "to") {
      d.to = text.replace(/\s+arobase\s+/gi, "@").replace(/\s+point\s+/gi, ".").replace(/\s+/g, "");
      state.lastSpellable = d.to;
      d.step = "subject";
      addHistory("Destinataire", d.to);
      speak(`Destinataire noté : ${d.to}. Quel est l'objet du message ?`);
      return;
    }
    if (d.step === "subject") {
      d.subject = text;
      d.step = "body";
      addHistory("Objet", d.subject);
      speak(`Objet noté : ${d.subject}. Dictez maintenant le contenu du message.`);
      return;
    }
    if (d.step === "body") {
      d.body = text;
      const draft = { ...d };
      state.draftEmail = null;
      const summary = `Brouillon Gmail prêt.\nDestinataire : ${draft.to}\nObjet : ${draft.subject}\nMessage : ${draft.body}`;
      requestConfirmation(
        summary,
        () => {
          const url = `https://mail.google.com/mail/?view=cm&fs=1&to=${encodeURIComponent(draft.to)}&su=${encodeURIComponent(draft.subject)}&body=${encodeURIComponent(draft.body)}`;
          window.open(url, "_blank", "noopener");
        },
        `${summary}\nNote : Gmail s'ouvrira avec le brouillon pré-rempli, rien n'est envoyé à votre insu.`
      );
    }
  }

  /* -------------------- Reconnaissance vocale Web Speech API -------------------- */
  function initSpeechRecognition() {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) {
      el.liveTranscript.textContent = "Reconnaissance vocale navigateur indisponible sur ce navigateur. Utilisez Chrome/Safari ou le champ texte ci-dessous.";
      return;
    }
    const rec = new SR();
    rec.lang = "fr-FR";
    rec.continuous = true;
    rec.interimResults = true;

    rec.onstart = () => {
      state.recognizing = true;
    };

    rec.onresult = (event) => {
      let interim = "";
      let finalChunk = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const res = event.results[i];
        if (res.isFinal) {
          finalChunk += res[0].transcript + " ";
        } else {
          interim += res[0].transcript;
        }
      }
      if (interim) {
        el.liveTranscript.textContent = `… ${interim}`;
      }
      if (finalChunk.trim()) {
        handleCommand(finalChunk.trim(), { fromButton: false });
      }
    };

    rec.onerror = (e) => {
      if (e.error === "not-allowed") {
        state.awake = false;
        setStatus("veille", "Micro non autorisé");
        speak("L'accès au microphone est bloqué. Autorisez le micro dans votre navigateur pour utiliser Ramuntxo à la voix.");
      }
    };

    rec.onend = () => {
      state.recognizing = false;
      if (state.awake) {
        setTimeout(() => {
          try { rec.start(); } catch (_) {}
        }, 250);
      }
    };

    state.recognition = rec;
  }

  function toggleListening() {
    if (!state.awake) {
      state.awake = true;
      playWakeBeep();
      setStatus("ecoute", "À l'écoute");
      if (state.recognition && !state.recognizing) {
        try { state.recognition.start(); } catch (_) {}
      }
      addHistory("Écoute", "Micro activé");
      speak("Oui, je vous écoute.");
    } else {
      state.awake = false;
      stopSpeaking();
      playSleepBeep();
      if (state.recognition && state.recognizing) {
        try { state.recognition.stop(); } catch (_) {}
      }
      setStatus("veille", "En veille");
      addHistory("Veille", "Micro mis en veille");
    }
  }

  /* -------------------- Initialisation & PWA Install -------------------- */
  function init() {
    // Historique
    try {
      const saved = JSON.parse(localStorage.getItem(STORAGE_KEYS.history) || "[]");
      if (Array.isArray(saved)) state.history = saved;
    } catch (_) {}
    renderHistory();
    updateRateDisplay();

    // Voix
    loadVoices();
    if ("speechSynthesis" in window) {
      window.speechSynthesis.onvoiceschanged = loadVoices;
    }
    el.voiceSelect.addEventListener("change", () => {
      state.selectedVoiceURI = el.voiceSelect.value;
      localStorage.setItem(STORAGE_KEYS.voice, state.selectedVoiceURI);
      speak("Voici ma nouvelle voix française.");
    });

    // Reconnaissance vocale
    initSpeechRecognition();

    // Boutons
    el.btnListen.addEventListener("click", toggleListening);
    el.btnStop.addEventListener("click", () => handleCommand("stop", { fromButton: true }));
    el.btnConfirmYes.addEventListener("click", executePendingConfirmation);
    el.btnConfirmCancel.addEventListener("click", () => handleCommand("annule", { fromButton: true }));
    el.btnComposeGmail.addEventListener("click", startEmailDictation);
    el.btnClearHistory.addEventListener("click", () => {
      state.history = [];
      localStorage.removeItem(STORAGE_KEYS.history);
      renderHistory();
      speak("Historique effacé.");
    });

    document.querySelectorAll("[data-cmd]").forEach((btn) => {
      btn.addEventListener("click", () => handleCommand(btn.dataset.cmd, { fromButton: true }));
    });

    el.textForm.addEventListener("submit", (e) => {
      e.preventDefault();
      const val = el.textInput.value.trim();
      if (!val) return;
      el.textInput.value = "";
      state.awake = true;
      setStatus("ecoute", "À l'écoute");
      handleCommand(val, { fromButton: true });
    });

    // PWA Install Prompt
    window.addEventListener("beforeinstallprompt", (e) => {
      e.preventDefault();
      state.deferredInstallPrompt = e;
      el.installBtn.classList.add("visible");
    });

    el.installBtn.addEventListener("click", async () => {
      if (!state.deferredInstallPrompt) return;
      state.deferredInstallPrompt.prompt();
      await state.deferredInstallPrompt.userChoice;
      state.deferredInstallPrompt = null;
      el.installBtn.classList.remove("visible");
    });

    // Service Worker hors-ligne
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("./service-worker.js").catch(() => {});
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
