"""Détection du mot de réveil (Ramuntxo / variantes basques), mise en veille et commandes vocales prioritaires."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Optional

from desktop.config import WAKE_VARIANTS


@dataclass
class VoiceCommand:
    kind: str  # stop | sleep | wake | cancel | repeat | where | faster | slower | spell | details | confirm_yes | password_block | utterance
    raw_text: str
    payload: str = ""
    matched_variant: str = ""


def normalize_text(text: str) -> str:
    if not text:
        return ""
    text = unicodedata.normalize("NFD", text.lower())
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    text = re.sub(r"[^a-z0-9@._+\-\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def phonetic_key_fr(word: str) -> str:
    """Simplification phonétique française/basque pour tolérer Ramountcho / Ramuntxo / Ramoncho."""
    w = normalize_text(word).replace(" ", "")
    w = w.replace("tx", "ch").replace("tch", "ch").replace("ou", "u").replace("on", "un").replace("om", "un")
    w = w.replace("x", "ch")
    return w


def _match_wake_token(norm_text: str, sensitivity: float = 0.78) -> Optional[str]:
    for variant in WAKE_VARIANTS:
        if variant in norm_text:
            return variant

    # Correspondance phonétique sur chaque mot et bigramme
    words = norm_text.split()
    candidates = list(words) + [f"{words[i]} {words[i+1]}" for i in range(len(words) - 1)]
    target_key = phonetic_key_fr("ramuntxo")  # "ramuncho"

    for cand in candidates:
        if len(cand) < 5:
            continue
        ckey = phonetic_key_fr(cand)
        if ckey == target_key:
            return cand
        ratio = SequenceMatcher(None, ckey, target_key).ratio()
        if ratio >= sensitivity:
            return cand
    return None


def strip_wake_prefix(raw_text: str, matched: str) -> str:
    if not matched:
        return raw_text.strip()
    pattern = re.compile(re.escape(matched), re.IGNORECASE)
    cleaned = pattern.sub("", raw_text, count=1)
    # Aussi retirer toute variante exacte
    for v in WAKE_VARIANTS:
        cleaned = re.sub(rf"\b{re.escape(v)}\b", "", cleaned, flags=re.IGNORECASE)
    return re.sub(r"^[\s,.:;\-!?]+", "", cleaned).strip()


def parse_voice_input(raw_text: str, is_awake: bool, awaiting_confirmation: bool = False, sensitivity: float = 0.78) -> VoiceCommand:
    text = (raw_text or "").strip()
    norm = normalize_text(text)
    if not norm:
        return VoiceCommand(kind="empty", raw_text=text)

    # 1. STOP prioritaire absolu (même en plein milieu d'une action ou confirmation)
    if norm in {"stop", "arrete", "arrete toi", "tais toi", "silence"} or norm.startswith("stop "):
        return VoiceCommand(kind="stop", raw_text=text)

    # 2. Mise en veille : "Dodo Ramuntxo" (avec toutes les variantes phonétiques)
    if "dodo" in norm:
        wake_match = _match_wake_token(norm, sensitivity=sensitivity)
        if wake_match or norm in {"dodo", "au dodo", "va faire dodo"}:
            return VoiceCommand(kind="sleep", raw_text=text, matched_variant=wake_match or "dodo")

    # 3. Mot de réveil : "Ramuntxo" + variantes basques
    wake_match = _match_wake_token(norm, sensitivity=sensitivity)
    if wake_match:
        remainder = strip_wake_prefix(text, wake_match)
        if not remainder:
            return VoiceCommand(kind="wake", raw_text=text, matched_variant=wake_match)
        # Si suivi immédiatement d'une commande, la parser en mode éveillé !
        sub = parse_voice_input(remainder, is_awake=True, awaiting_confirmation=awaiting_confirmation, sensitivity=sensitivity)
        if sub.kind != "empty":
            sub.matched_variant = wake_match
            return sub
        return VoiceCommand(kind="wake", raw_text=text, matched_variant=wake_match)

    # Si en veille et pas de mot de réveil -> ignorer
    if not is_awake:
        return VoiceCommand(kind="ignored_sleeping", raw_text=text)

    # 4. Protection absolue des mots de passe
    if any(k in norm for k in ("mot de passe", "mots de passe", "password", "code pin")):
        return VoiceCommand(kind="password_block", raw_text=text)

    # 5. Boucle de confirmation obligatoire
    if awaiting_confirmation:
        if norm in {"oui valide", "oui je valide", "valide", "oui confirmer", "oui confirme"} or "oui valide" in norm:
            return VoiceCommand(kind="confirm_yes", raw_text=text)
        if norm in {"annule", "annuler", "non", "non annule", "refuse"}:
            return VoiceCommand(kind="cancel", raw_text=text)

    # 6. Commandes prioritaires universelles
    if norm in {"annule", "annuler", "annule ca", "efface"}:
        return VoiceCommand(kind="cancel", raw_text=text)

    if norm in {"repete", "repeter", "repete s il te plait", "peux tu repeter", "redis"}:
        return VoiceCommand(kind="repeat", raw_text=text)

    if any(p in norm for p in ("ou suis je", "ou suis-je", "ou est ce que je suis")) or norm in {"etat", "statut", "situation"}:
        return VoiceCommand(kind="where", raw_text=text)

    if any(p in norm for p in ("plus vite", "accelere", "parle plus vite")):
        return VoiceCommand(kind="faster", raw_text=text)

    if any(p in norm for p in ("moins vite", "plus lentement", "ralentis", "ralenti", "parle moins vite")):
        return VoiceCommand(kind="slower", raw_text=text)

    if norm == "epelle" or norm.startswith("epelle "):
        explicit = re.sub(r"^[eé]pelle\s*", "", text, flags=re.IGNORECASE).strip()
        return VoiceCommand(kind="spell", raw_text=text, payload=explicit)

    if norm in {"details", "detail", "plus de details", "en detail", "lis tout", "approfondis"}:
        return VoiceCommand(kind="details", raw_text=text)

    return VoiceCommand(kind="utterance", raw_text=text, payload=text)


def extract_spellable_token(text: str) -> str:
    """Extrait la dernière adresse e-mail, code, numéro de téléphone ou référence numérique."""
    if not text:
        return ""
    patterns = [
        r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",  # E-mail
        r"(?:\+33|0)[1-9](?:[\s.-]?\d{2}){4}",             # Téléphone FR
        r"\b[A-Z]{1,4}[-]?[0-9]{3,}(?:-[A-Z0-9]+)*\b",     # Code alphanumérique
        r"\b\d{4,}\b",                                      # Code / numéro
    ]
    for pat in patterns:
        matches = re.findall(pat, text)
        if matches:
            return matches[-1]
    return ""


def spell_out_french(token: str) -> str:
    """Épelle clairement caractère par caractère en français."""
    symbols = {
        "@": "arobase",
        ".": "point",
        "-": "tiret",
        "_": "tiret bas",
        "+": "plus",
        "/": "barre oblique",
        " ": "espace",
        ":": "deux-points",
    }
    parts = []
    for ch in token:
        if ch in symbols:
            parts.append(symbols[ch])
        else:
            parts.append(ch.upper())
    return ", ".join(parts)
