/* Ramuntxo — Assistant Vocal Personnel (PWA autonome v2 avec Paramètres complets) */
(() => {
  "use strict";

  const WAKE_VARIANTS = [
    "ramuntxo", "ramuncho", "ramountcho", "ramoncho", "ramontcho",
    "ramountxo", "ramuntcho", "ramonxo", "ramouncho", "ramuntxu", "ramon txo"
  ];

  const STORAGE = {
    rate: "ramuntxo_speech_rate_v2",
    voice: "ramuntxo_voice_uri_v2",
    theme: "ramuntxo_theme_v2",
    font: "ramuntxo_font_v2",
    announce: "ramuntxo_announce_v2"
  };

  const state = {
    awake: false,
    recognizing: false,
    speechRate: parseFloat(localStorage.getItem(STORAGE.rate) || "1.05"),
    selectedVoiceURI: localStorage.getItem(STORAGE.voice) || "",
    theme: localStorage.getItem(STORAGE.theme) || "navy",
    font: localStorage.getItem(STORAGE.font) || "large",
    announceButtons: localStorage.getItem(STORAGE.announce) !== "false",
    lastSpoken: "Bonjour, je suis Ramuntxo, prêt à vous aider.",
    lastDetails: "Commandes vocales mobiles : Dicter un e-mail, Cherche sur Google, Ouvre Gmail, Ouvre Drive, Ouvre Agenda, Où suis-je, Répète, Épelle, Plus vite, Moins vite, Paramètres, Stop et Dodo Ramuntxo.",
    lastSpellable: "",
    pendingConfirmation: null,
    draftEmail: null,
    voices: [],
    audioCtx: null,
    recognition: null,
    deferredInstallPrompt: null
  };

  const el = {
    statusBadge: document.getElementById("statusBadge"),
    statusText: document.getElementById("statusText"),
    btnListen: document.getElementById("btnListen"),
    btnStop: document.getElementById("btnStop"),
    btnOpenSettings: document.getElementById("btnOpenSettings"),
    btnCloseSettings: document.getElementById("btnCloseSettings"),
    btnSaveSettings: document.getElementById("btnSaveSettings"),
    btnTestVoice: document.getElementById("btnTestVoice"),
    settingsModal: document.getElementById("settingsModal"),
    voiceSelect: document.getElementById("voiceSelect"),
    rateRange: document.getElementById("rateRange"),
    rateValueLabel: document.getElementById("rateValueLabel"),
    themeSelect: document.getElementById("themeSelect"),
    fontSelect: document.getElementById("fontSelect"),
    chkAnnounceButtons: document.getElementById("chkAnnounceButtons"),
    liveTranscript: document.getElementById("liveTranscript"),
    assistantReply: document.getElementById("assistantReply"),
    confirmPanel: document.getElementById("confirmPanel"),
    confirmSummary: document.getElementById("confirmSummary"),
    btnConfirmYes: document.getElementById("btnConfirmYes"),
    btnConfirmCancel: document.getElementById("btnConfirmCancel"),
    btnComposeGmail: document.getElementById("btnComposeGmail"),
    textForm: document.getElementById("textForm"),
    textInput: document.getElementById("textInput"),
    installBtn: document.getElementById("installBtn")
  };

  function normalize(str) {
    return (str || "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[^a-z0-9@._+\-\s]/g, " ").replace(/\s+/g, " ").trim();
  }

  function containsWakeWord(raw) {
    const norm = normalize(raw);
    return WAKE_VARIANTS.some((v) => norm.includes(v));
  }

  function containsSleepWord(raw) {
    const norm = normalize(raw);
    return norm.includes("dodo") && (WAKE_VARIANTS.some((v) => norm.includes(v)) || norm === "dodo");
  }

  function stripWakeWord(raw) {
    let out = raw;
    for (const v of WAKE_VARIANTS) out = out.replace(new RegExp(v, "ig"), "");
    return out.replace(/^[,.:;\-\s]+/, "").trim();
  }

  function extractSpellable(text) {
    if (!text) return "";
    const m = text.match(/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/) || text.match(/(?:\+33|0)[1-9](?:[\s.-]?\d{2}){4}/) || text.match(/\b\d{4,}\b/);
    return m ? m[0] : "";
  }

  function spellOutFrench(token) {
    const map = { "@": "arobase", ".": "point", "-": "tiret", "_": "tiret bas", "+": "plus", " ": "espace" };
    return Array.from(token).map((c) => map[c] || c.toUpperCase()).join(", ");
  }

  function playTone(freqs, duration = 0.10, volume = 0.2) {
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      if (!state.audioCtx) state.audioCtx = new AC();
      if (state.audioCtx.state === "suspended") state.audioCtx.resume().catch(() => {});
      let t = state.audioCtx.currentTime;
      freqs.forEach((f) => {
        const osc = state.audioCtx.createOscillator();
        const gain = state.audioCtx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(f, t);
        gain.gain.setValueAtTime(0.001, t);
        gain.gain.exponentialRampToValueAtTime(volume, t + 0.015);
        gain.gain.exponentialRampToValueAtTime(0.001, t + duration);
        osc.connect(gain);
        gain.connect(state.audioCtx.destination);
        osc.start(t);
        osc.stop(t + duration + 0.02);
        t += duration + 0.035;
      });
    } catch (_) {}
  }

  const playWakeBeep = () => playTone([660, 880], 0.10, 0.22);
  const playSleepBeep = () => playTone([660, 440], 0.13, 0.20);
  const playConfirmChime = () => playTone([587, 740, 880], 0.09, 0.18);

  function loadVoices() {
    if (!("speechSynthesis" in window)) return;
    const all = window.speechSynthesis.getVoices() || [];
    const fr = all.filter((v) => (v.lang || "").toLowerCase().startsWith("fr"));
    const preferred = ["vivienne", "remy", "denise", "henri", "thomas", "amelie", "audrey", "google français", "google french", "siri"];
    fr.sort((a, b) => {
      const score = (v) => {
        const n = (v.name || "").toLowerCase();
        const i = preferred.findIndex((p) => n.includes(p));
        return i === -1 ? 99 : i;
      };
      return score(a) - score(b);
    });
    state.voices = fr.length ? fr : all;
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
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
  }

  function speak(text, { remember = true, details = null, rateOverride = null, voiceOverride = null } = {}) {
    if (!text) return;
    el.assistantReply.textContent = text;
    if (remember) {
      state.lastSpoken = text;
      const tok = extractSpellable(text);
      if (tok) state.lastSpellable = tok;
    }
    if (details) state.lastDetails = details;
    if (!("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = "fr-FR";
    utter.rate = Math.min(1.8, Math.max(0.7, rateOverride || state.speechRate));
    const uri = voiceOverride || state.selectedVoiceURI;
    const chosen = state.voices.find((v) => v.voiceURI === uri) || state.voices[0];
    if (chosen) utter.voice = chosen;
    window.speechSynthesis.speak(utter);
  }

  function setStatus(mode, label) {
    el.statusBadge.dataset.state = mode;
    const map = { veille: "En veille", ecoute: "À l'écoute", encours: "En cours", validation: "Confirmation" };
    el.statusText.textContent = label || map[mode] || mode;
    el.btnListen.classList.toggle("active", state.awake);
    el.btnListen.setAttribute("aria-pressed", String(state.awake));
    el.btnListen.textContent = state.awake ? "🎙 À L'ÉCOUTE (appuyer pour veille)" : "🎙 PARLER / ÉCOUTER";
  }

  function applyAppearance() {
    document.body.dataset.theme = state.theme;
    document.body.dataset.font = state.font;
    el.themeSelect.value = state.theme;
    el.fontSelect.value = state.font;
    el.rateRange.value = String(Math.round(state.speechRate * 100));
    el.rateValueLabel.textContent = `${Math.round(state.speechRate * 100)} %`;
    el.chkAnnounceButtons.checked = state.announceButtons;
  }

  function openSettings() {
    applyAppearance();
    el.settingsModal.hidden = false;
    el.voiceSelect.focus();
    speak("Paramètres ouverts.", { remember: false });
  }

  function closeSettings() {
    el.settingsModal.hidden = true;
  }

  function saveSettings() {
    state.selectedVoiceURI = el.voiceSelect.value;
    state.speechRate = +(parseFloat(el.rateRange.value) / 100).toFixed(2);
    state.theme = el.themeSelect.value;
    state.font = el.fontSelect.value;
    state.announceButtons = el.chkAnnounceButtons.checked;
    localStorage.setItem(STORAGE.voice, state.selectedVoiceURI);
    localStorage.setItem(STORAGE.rate, String(state.speechRate));
    localStorage.setItem(STORAGE.theme, state.theme);
    localStorage.setItem(STORAGE.font, state.font);
    localStorage.setItem(STORAGE.announce, String(state.announceButtons));
    applyAppearance();
    closeSettings();
    speak("Paramètres enregistrés.", { remember: false });
  }

  function requestConfirmation(summary, executeFn) {
    state.pendingConfirmation = { summary, executeFn };
    el.confirmSummary.textContent = summary;
    el.confirmPanel.classList.add("visible");
    setStatus("validation", "Confirmation");
    playConfirmChime();
    speak(`${summary} Voulez-vous que je valide ? Dites « Oui, valide » ou « Annule ».`);
  }

  function clearConfirmation() {
    state.pendingConfirmation = null;
    el.confirmPanel.classList.remove("visible");
    setStatus(state.awake ? "ecoute" : "veille");
  }

  function executePendingConfirmation() {
    if (!state.pendingConfirmation) return;
    const action = state.pendingConfirmation;
    clearConfirmation();
    speak("C'est validé.");
    action.executeFn();
  }

  function startEmailDictation() {
    state.awake = true;
    setStatus("ecoute", "Dictée e-mail");
    state.draftEmail = { step: "to", to: "", subject: "", body: "" };
    speak("Préparons un e-mail Gmail. À quelle adresse souhaitez-vous écrire ?");
  }

  function handleEmailStep(text) {
    const d = state.draftEmail;
    if (d.step === "to") {
      d.to = text.replace(/\s+arobase\s+/gi, "@").replace(/\s+point\s+/gi, ".").replace(/\s+/g, "");
      state.lastSpellable = d.to;
      d.step = "subject";
      speak(`Destinataire : ${d.to}. Quel est l'objet ?`);
      return;
    }
    if (d.step === "subject") {
      d.subject = text;
      d.step = "body";
      speak(`Objet noté. Dictez maintenant le message.`);
      return;
    }
    d.body = text;
    const draft = { ...d };
    state.draftEmail = null;
    const summary = `E-mail Gmail prêt. Destinataire : ${draft.to}. Objet : ${draft.subject}. Message : ${draft.body}.`;
    requestConfirmation(summary, () => {
      const url = `https://mail.google.com/mail/?view=cm&fs=1&to=${encodeURIComponent(draft.to)}&su=${encodeURIComponent(draft.subject)}&body=${encodeURIComponent(draft.body)}`;
      window.open(url, "_blank", "noopener");
    });
  }

  function handleCommand(rawText, { fromButton = false } = {}) {
    const text = (rawText || "").trim();
    if (!text) return;
    el.liveTranscript.textContent = `Vous avez dit : « ${text} »`;
    const norm = normalize(text);

    if (norm === "stop" || norm === "arrete" || norm === "tais toi") {
      stopSpeaking();
      setStatus(state.awake ? "ecoute" : "veille");
      return;
    }

    if (containsSleepWord(text)) {
      stopSpeaking();
      state.awake = false;
      state.draftEmail = null;
      clearConfirmation();
      playSleepBeep();
      setStatus("veille");
      speak("Je passe en veille.", { remember: false });
      return;
    }

    if (!fromButton && containsWakeWord(text)) {
      state.awake = true;
      playWakeBeep();
      setStatus("ecoute");
      const rem = stripWakeWord(text);
      if (!rem) { speak("Oui, je vous écoute."); return; }
      return handleCommand(rem, { fromButton: true });
    }

    if (!state.awake && !fromButton) return;

    if (norm.includes("mot de passe") || norm.includes("password")) {
      speak("Pour votre sécurité, je ne dicte et ne lis jamais de mot de passe. Utilisez le gestionnaire intégré de Google Chrome.");
      return;
    }

    if (state.pendingConfirmation) {
      if (norm.includes("oui valide") || norm === "valide") { executePendingConfirmation(); return; }
      if (norm === "annule" || norm === "non") { clearConfirmation(); speak("Annulé."); return; }
      speak("Dites « Oui, valide » pour confirmer, ou « Annule » pour annuler.");
      return;
    }

    if (norm.includes("parametre") || norm.includes("reglage")) { openSettings(); return; }
    if (norm === "annule") { state.draftEmail = null; speak("Annulé."); return; }
    if (norm === "repete") { speak(state.lastSpoken, { remember: false }); return; }
    if (norm === "details") { speak(state.lastDetails, { remember: false }); return; }
    if (norm === "aide" || norm === "commandes") { speak(state.lastDetails); return; }

    if (norm.includes("ou suis je") || norm === "etat") {
      const etat = state.draftEmail ? `dictée d'e-mail, étape ${state.draftEmail.step}` : "prêt pour vos commandes vocales";
      speak(`Vous êtes sur Ramuntxo mobile, ${etat}. Dites Dicter un e-mail, Cherche sur Google, Ouvre Drive, ou Paramètres.`);
      return;
    }

    if (norm.includes("plus vite")) {
      state.speechRate = Math.min(1.8, +(state.speechRate + 0.15).toFixed(2));
      localStorage.setItem(STORAGE.rate, String(state.speechRate));
      speak(`Vitesse portée à ${Math.round(state.speechRate * 100)} pour cent.`);
      return;
    }
    if (norm.includes("moins vite")) {
      state.speechRate = Math.max(0.7, +(state.speechRate - 0.15).toFixed(2));
      localStorage.setItem(STORAGE.rate, String(state.speechRate));
      speak(`Vitesse réduite à ${Math.round(state.speechRate * 100)} pour cent.`);
      return;
    }

    if (norm === "epelle" || norm.startsWith("epelle ")) {
      const explicit = text.replace(/^[eé]pelle\s*/i, "").trim();
      const target = explicit || state.lastSpellable || extractSpellable(state.lastSpoken);
      if (!target) { speak("Aucun e-mail, code ou numéro récent à épeler."); return; }
      speak(`J'épelle ${target} : ${spellOutFrench(target)}.`, { remember: false, rateOverride: Math.max(0.75, state.speechRate - 0.2) });
      return;
    }

    if (state.draftEmail) { handleEmailStep(text); return; }

    if (norm.includes("mail") || norm.includes("email") || norm.includes("message")) {
      if (norm.includes("ouvre") && !norm.includes("dicte") && !norm.includes("ecris")) {
        speak("J'ouvre Gmail.");
        window.open("https://mail.google.com/", "_blank", "noopener");
        return;
      }
      startEmailDictation();
      return;
    }

    if (norm.includes("drive")) { speak("J'ouvre Google Drive."); window.open("https://drive.google.com/", "_blank", "noopener"); return; }
    if (norm.includes("agenda")) { speak("J'ouvre Google Agenda."); window.open("https://calendar.google.com/", "_blank", "noopener"); return; }

    if (norm.startsWith("cherche ") || norm.startsWith("recherche ")) {
      const q = text.replace(/^(re)?cherche\s+(sur google\s+)?/i, "").trim();
      speak(`Je cherche ${q} sur Google.`);
      window.open(`https://www.google.fr/search?q=${encodeURIComponent(q)}`, "_blank", "noopener");
      return;
    }

    if (norm.includes("quelle heure")) {
      const d = new Date();
      speak(`Il est ${d.getHours()} heures ${String(d.getMinutes()).padStart(2, "0")}.`);
      return;
    }

    speak(`J'ai entendu : ${text}. Dites Aide pour la liste des commandes.`);
  }

  function initRecognition() {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) return;
    const rec = new SR();
    rec.lang = "fr-FR";
    rec.continuous = true;
    rec.interimResults = true;
    rec.onstart = () => { state.recognizing = true; };
    rec.onresult = (ev) => {
      let interim = "", finalTxt = "";
      for (let i = ev.resultIndex; i < ev.results.length; i++) {
        if (ev.results[i].isFinal) finalTxt += ev.results[i][0].transcript + " ";
        else interim += ev.results[i][0].transcript;
      }
      if (interim) el.liveTranscript.textContent = `… ${interim}`;
      if (finalTxt.trim()) handleCommand(finalTxt.trim(), { fromButton: false });
    };
    rec.onend = () => {
      state.recognizing = false;
      if (state.awake) setTimeout(() => { try { rec.start(); } catch (_) {} }, 200);
    };
    state.recognition = rec;
  }

  function toggleListening() {
    if (!state.awake) {
      state.awake = true;
      playWakeBeep();
      setStatus("ecoute");
      if (state.recognition && !state.recognizing) { try { state.recognition.start(); } catch (_) {} }
      speak("Oui, je vous écoute.", { remember: false });
    } else {
      state.awake = false;
      stopSpeaking();
      playSleepBeep();
      if (state.recognition && state.recognizing) { try { state.recognition.stop(); } catch (_) {} }
      setStatus("veille");
    }
  }

  function init() {
    applyAppearance();
    loadVoices();
    if ("speechSynthesis" in window) window.speechSynthesis.onvoiceschanged = loadVoices;
    initRecognition();

    el.btnListen.addEventListener("click", toggleListening);
    el.btnStop.addEventListener("click", () => handleCommand("stop", { fromButton: true }));
    el.btnOpenSettings.addEventListener("click", openSettings);
    el.btnCloseSettings.addEventListener("click", closeSettings);
    el.btnSaveSettings.addEventListener("click", saveSettings);
    el.rateRange.addEventListener("input", () => { el.rateValueLabel.textContent = `${el.rateRange.value} %`; });
    el.btnTestVoice.addEventListener("click", () => {
      speak("Bonjour Thierry, voici un aperçu de cette voix française.", {
        remember: false,
        rateOverride: parseFloat(el.rateRange.value) / 100,
        voiceOverride: el.voiceSelect.value
      });
    });

    el.btnConfirmYes.addEventListener("click", executePendingConfirmation);
    el.btnConfirmCancel.addEventListener("click", () => handleCommand("annule", { fromButton: true }));
    el.btnComposeGmail.addEventListener("click", startEmailDictation);

    document.querySelectorAll("[data-cmd]").forEach((btn) => {
      btn.addEventListener("click", () => handleCommand(btn.dataset.cmd, { fromButton: true }));
    });

    // Annonce vocale au focus clavier / accessibilité
    document.querySelectorAll("button, a").forEach((node) => {
      node.addEventListener("focus", () => {
        if (state.announceButtons && !window.speechSynthesis.speaking) {
          const txt = (node.textContent || "").replace(/[^\p{L}\p{N}\s?!]/gu, "").trim();
          if (txt) speak(txt, { remember: false });
        }
      });
    });

    el.textForm.addEventListener("submit", (e) => {
      e.preventDefault();
      const val = el.textInput.value.trim();
      if (!val) return;
      el.textInput.value = "";
      state.awake = true;
      setStatus("ecoute");
      handleCommand(val, { fromButton: true });
    });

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

    if ("serviceWorker" in navigator) navigator.serviceWorker.register("./service-worker.js").catch(() => {});
  }

  document.addEventListener("DOMContentLoaded", init);
})();
