"""Garde-fou technique pour la skill 'confirmation-obligatoire' (Section 10 & Section 9 sécurisée)."""
from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from desktop.wake_commands import normalize_text

# Mots-clés d'actions finales strictement interdites sans accord vocal explicite "Oui, valide"
PROTECTED_ACTION_KEYWORDS = (
    "envoyer",
    "send",
    "valider",
    "submit",
    "confirmer",
    "confirm",
    "payer",
    "pay",
    "commander",
    "acheter",
    "checkout",
    "supprimer",
    "delete",
    "effacer",
    "publier",
    "publish",
    "transmettre",
    "transferer",
    "virement",
    "signer",
)

# Sélecteurs / mots-clés de champs mots de passe strictement protégés
PASSWORD_KEYWORDS = ("password", "mot de passe", "passwd", "pwd", "secret", "pin", "passcode")


def is_protected_final_action(label: str, role: str = "", element_type: str = "") -> bool:
    """Retourne True si l'action ou le bouton correspond à une validation/envoi/paiement final."""
    if element_type.lower() == "submit":
        return True
    combined = normalize_text(f"{label} {role}")
    return any(kw in combined for kw in PROTECTED_ACTION_KEYWORDS)


def is_password_field(field_type: str = "", name: str = "", label: str = "", placeholder: str = "") -> bool:
    if (field_type or "").lower() == "password":
        return True
    combined = normalize_text(f"{name} {label} {placeholder}")
    return any(kw in combined for kw in PASSWORD_KEYWORDS)


@dataclass
class PendingConfirmation:
    token: str
    action_type: str
    description: str
    filled_fields: dict[str, str] = field(default_factory=dict)
    target_label: str = ""
    callback: Optional[Callable[[], Any]] = None
    created_at: float = field(default_factory=time.time)

    def build_readback_french(self) -> str:
        lines = [f"Avant de valider : {self.description}."]
        if self.filled_fields:
            for k, v in self.filled_fields.items():
                if is_password_field(label=k):
                    lines.append(f"{k} : protégé par Google Chrome.")
                else:
                    lines.append(f"{k} : {v}.")
        lines.append('Voulez-vous que je valide ? Dites "Oui, valide" pour confirmer, ou "Annule" pour annuler.')
        return " ".join(lines)


class SafetyGuard:
    """Gère l'état de confirmation obligatoire et les jetons à usage unique."""

    def __init__(self) -> None:
        self._pending: Optional[PendingConfirmation] = None
        self._approved_tokens: dict[str, float] = {}
        self.last_filled_fields: dict[str, str] = {}

    @property
    def has_pending(self) -> bool:
        return self._pending is not None

    @property
    def pending(self) -> Optional[PendingConfirmation]:
        return self._pending

    def record_filled_field(self, field_label: str, value: str, field_type: str = "text") -> None:
        if is_password_field(field_type=field_type, label=field_label):
            raise PermissionError(
                "Sécurité Ramuntxo : interdiction absolue de dicter, lire ou manipuler un mot de passe. "
                "Utilisez le gestionnaire de mots de passe intégré de Google Chrome."
            )
        self.last_filled_fields[field_label] = value

    def create_pending(
        self,
        action_type: str,
        description: str,
        target_label: str = "",
        filled_fields: Optional[dict[str, str]] = None,
        callback: Optional[Callable[[], Any]] = None,
    ) -> PendingConfirmation:
        fields_copy = dict(filled_fields if filled_fields is not None else self.last_filled_fields)
        token = secrets.token_hex(8)
        self._pending = PendingConfirmation(
            token=token,
            action_type=action_type,
            description=description,
            filled_fields=fields_copy,
            target_label=target_label,
            callback=callback,
        )
        return self._pending

    def approve_pending(self) -> Optional[PendingConfirmation]:
        """Valide explicitement l'action en attente après 'Oui, valide'."""
        if not self._pending:
            return None
        approved = self._pending
        self._pending = None
        self._approved_tokens[approved.token] = time.time() + 60.0
        return approved

    def cancel_pending(self) -> Optional[PendingConfirmation]:
        cancelled = self._pending
        self._pending = None
        return cancelled

    def consume_approved_token(self, token: str) -> bool:
        exp = self._approved_tokens.pop(token, None)
        return exp is not None and time.time() <= exp
