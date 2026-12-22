"""Questions posées à une ou plusieurs TV : la première réponse valable gagne. Aucune dépendance à Home Assistant."""

from __future__ import annotations

import hmac
import secrets
from collections.abc import Callable, Iterable
from typing import Any

from .layout import ActionError
from .orders import OrderError, wall_clock

MAX_ANSWERS = 20


def clean_answers(raw: Iterable[Any]) -> list[str]:
    """Réponses proposées : textes non vides, sans doublon, dans l'ordre."""
    answers: list[str] = []
    for item in raw:
        if isinstance(item, bool):
            raise OrderError("Mettez les réponses comme on, off, yes ou no entre guillemets")
        text = str(item).strip()
        if text and text not in answers:
            answers.append(text)
    if not 1 <= len(answers) <= MAX_ANSWERS:
        raise OrderError(f"Une question demande 1 à {MAX_ANSWERS} réponses")
    return answers


class Question:
    """Une question. `on_end` est appelée une seule fois, avec l'issue."""

    def __init__(
        self, answers: list[str], targets: dict[int, str], deadline: float, on_end: Callable[[dict[str, Any]], None]
    ) -> None:
        self.token = secrets.token_hex(16)
        self.answers = answers
        self.targets = dict(targets)
        self.shared = len(targets) > 1
        self.deadline = deadline
        self.answered_by: str | None = None
        self.ended = False
        self._on_end = on_end

    def end(self, result: str, answer: str | None = None, by: str | None = None) -> None:
        if not self.ended:
            self.ended = True
            self.answered_by = by
            self._on_end({"result": result, "answer": answer, "tv": by})


class Questions:
    """Questions en cours pour toutes les TV. Une TV n'en porte qu'une : la nouvelle remplace l'ancienne."""

    def __init__(self, now: Callable[[], float] = wall_clock) -> None:
        self._now = now
        self._by_tv: dict[int, Question] = {}

    def open(self, question: Question) -> None:
        for tv_id in question.targets:
            self.drop(tv_id)
            self._by_tv[tv_id] = question

    def drop(self, tv_id: int) -> None:
        """La TV ne porte plus sa question ; celle-ci finit si aucune autre TV ne la porte."""
        previous = self._by_tv.pop(tv_id, None)
        if previous:
            previous.targets.pop(tv_id, None)
            if not previous.targets:
                previous.end("replaced")

    def pending(self, tv_id: int) -> bool:
        """Une question attend une réponse sur cette TV."""
        question = self._by_tv.get(tv_id)
        return question is not None and not question.ended and self._now() < question.deadline

    def answer(self, tv_id: int, token: Any, answer: Any) -> tuple[Question, str]:
        """Réponse venue d'une TV. Lève ActionError avec le code du contrat."""
        if (
            not isinstance(token, str)
            or not token
            or isinstance(answer, bool)
            or not isinstance(answer, str | int | float)
        ):
            raise ActionError(400, "Paramètres « ask » et « answer » attendus")
        question = self._by_tv.get(tv_id)
        if question is None or not hmac.compare_digest(question.token.encode(), token.encode(errors="replace")):
            raise ActionError(404, "Question inconnue, expirée ou déjà répondue")
        if self._now() >= question.deadline:
            raise ActionError(404, "Question expirée")
        if question.ended:
            if question.answered_by and question.shared:
                raise ActionError(409, f"Déjà répondu sur {question.answered_by}")
            raise ActionError(404, "Question expirée ou déjà répondue")
        if str(answer) not in question.answers:
            raise ActionError(422, "Réponse non proposée")
        question.end("answered", str(answer), question.targets[tv_id])
        return question, str(answer)
