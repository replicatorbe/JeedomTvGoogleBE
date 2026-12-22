"""Centre d'info d'une TV : montrer au bon moment, allumer si c'est permis, rendre à la veille sans déranger."""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.template import Template
from homeassistant.util import dt as dt_util

from . import infos as rules
from . import status as bars
from .presence import PresenceConfig, capable, golden_rule, parse_presence, sleep_route

if TYPE_CHECKING:
    from .television import Television

_LOGGER = logging.getLogger(__name__)

# Temps laissé à une TV allumée par l'appareil associé pour démarrer et signaler son écran.
CLAIM_SECONDS = 120
# Allumages par l'appareil associé sans que l'application réponde : au-delà, on attend que la TV revienne d'elle-même.
MAX_POWER_TRIES = 3


class Home:
    def __init__(self, hass: HomeAssistant, tv: Television) -> None:
        self._hass = hass
        self._tv = tv
        self._config = PresenceConfig()
        self._wake_if: Template | None = None
        self.presence: dict[str, Any] = {}
        self.infos = rules.Infos()
        # Instant où la maison a allumé l'écran pour une info ; None : elle n'a rien à rendre à la veille.
        self.woke_at: float | None = None
        self._sleep_order: tuple[int, bool] | None = None
        self._power_tries = 0

    def restore(self, stored: dict[str, Any]) -> None:
        self.infos = rules.Infos(stored.get("infos"))
        self.woke_at = stored.get("woke_at")

    def dump(self) -> dict[str, Any]:
        return {"infos": self.infos.items, "woke_at": self.woke_at}

    @callback
    def configure(self, config: PresenceConfig, wake_if: Template | None) -> None:
        self._config = config
        self._wake_if = wake_if

    # --- état reçu ------------------------------------------------------------

    @callback
    def apply_state(self, body: dict[str, Any], screen: bool | None) -> bool:
        """Champs de présence d'un état ; `screen` : écran signalé dans ce même état. Rend vrai si l'un a changé."""
        values, ignored = parse_presence(body)
        if ignored:
            _LOGGER.warning("%s : champs de présence illisibles, ignorés : %s", self._tv.name, ", ".join(ignored))
        last_sleep = values.pop("lastSleep", None)
        changed = any(self.presence.get(name, self) != value for name, value in values.items())
        self.presence.update(values)
        if last_sleep:
            self._sleep_result(last_sleep)
        if screen is False:
            # Pas pendant l'allumage : l'application qui démarre peut d'abord signaler un écran éteint.
            if self.woke_at is not None and time.time() - self.woke_at > CLAIM_SECONDS:
                self.woke_at = None
                self._tv.save()
        elif screen:
            self._power_tries = 0
            claim = self.woke_at is not None and time.time() - self.woke_at <= CLAIM_SECONDS
            for info in self.infos.waiting():
                self._present(info, claim)
        return changed

    def _sleep_result(self, last: dict[str, Any]) -> None:
        if self._sleep_order is None or self._sleep_order[0] != last["id"]:
            return
        forced = self._sleep_order[1]
        self._sleep_order = None
        _LOGGER.info("%s : mise en veille : %s", self._tv.name, last["result"])
        # La TV avait vérifié la règle d'or, mais une personne a pu prendre la main pendant l'essai.
        still_free = forced or golden_rule(self.presence, self._tv.questions.pending(self._tv.id))
        if last["result"] == "failed" and self._config.power and still_free:
            self._power_later("turn_off")

    # --- infos ----------------------------------------------------------------

    @callback
    def add(self, info: dict[str, Any]) -> None:
        # Une info échue depuis moins d'une minute est encore là : elle passerait pour déjà montrée.
        self._expire()
        show, old = self.infos.put(info)
        if old and old["shown"] and old["page"] is None and info["page"] is not None:
            self._withdraw(old)
        if show:
            self._power_tries = 0
            self._present(self.infos.items[info["key"]])
        elif info["page"] is None:
            self._set_indicator(info)
        self._tv.save()

    @callback
    def remove(self, key: str) -> None:
        info = self.infos.items.pop(rules.clean_key(key), None)
        if info is None:
            return
        if info["page"] is None:
            self._withdraw(info)
        elif info["shown"] and self._on_screen(info["page"]) and self.presence.get("humanTookOver") is not True:
            self._tv.push({"type": "exit"})
        self._sleep_if_idle()
        self._tv.save()

    @callback
    def tick(self) -> None:
        """Chaque minute : retire les infos échues, retente celles qui attendent (fin des heures calmes, condition)."""
        self._expire()
        self._retry_lost()
        self._sleep_if_idle()
        for info in self.infos.waiting():
            self._present(info)

    def _retry_lost(self) -> None:
        """Une info dont l'ordre n'a jamais été pris par la TV (veille profonde, coupure) n'a pas été montrée."""
        for info in self.infos.items.values():
            if info["shown"] and self._tv.lost(info.get("order", 0)):
                info["shown"] = False
                # L'allumage demandé dans cet ordre n'a pas eu lieu non plus : un autre chemin reste possible.
                self.woke_at = None

    def _expire(self) -> None:
        gone = self.infos.expire(time.time())
        for info in gone:
            if info["page"] is None:
                self._withdraw(info)
        if gone:
            self._tv.save()

    def _present(self, info: dict[str, Any], claim: bool = False) -> None:
        """`claim` : la maison vient d'allumer l'écran autrement ; l'ordre le dit à la TV, qui saura se rendormir."""
        now = time.time()
        local = dt_util.now()
        how = rules.plan(
            info["priority"],
            screen_on=self._screen(),
            app_wake=self._tv.online and capable(self.presence, "wake"),
            has_power=self._config.power is not None,
            allowed=self._allowed(),
            quiet=self._config.is_quiet(local.hour * 60 + local.minute),
        )
        if how is None:
            return
        if how == "power":
            # L'info reste en attente : elle partira quand la TV signalera son écran allumé.
            if self._power_tries < MAX_POWER_TRIES and (self.woke_at is None or now - self.woke_at > CLAIM_SECONDS):
                self._power_tries += 1
                self.woke_at = now
                self._power_later("turn_on")
                self._tv.save()
            return
        if how == "app":
            self.woke_at = now
        info["shown"] = True
        # Une page retirée du fichier depuis : l'info se montre en notification.
        page = self._tv.config.page(info["page"]) if info["page"] else None
        info["order"] = self._tv.push(rules.info_order(info, page.id if page else None, how == "app" or claim, now))
        if page is None:
            self._set_indicator(info)
        self._tv.save()

    def _set_indicator(self, info: dict[str, Any]) -> None:
        values = {"icon": rules.ICONS[info["priority"]], "text": info["title"] or info["message"]}
        key = rules.tag(info["key"])
        self._tv.set_indicator(key, bars.item(key, values), info["until"])

    def _withdraw(self, info: dict[str, Any]) -> None:
        key = rules.tag(info["key"])
        if info["shown"]:
            self._tv.push({"type": "dismiss", "target": key})
        self._tv.remove_indicator(key)

    def _on_screen(self, page_id: str) -> bool:
        reported = self._tv.reported
        return self._screen() is True and reported.get("visible") is True and reported.get("pageId") == page_id

    def _screen(self) -> bool | None:
        """Écran allumé ? Une TV hors ligne compte comme éteinte ; None : en ligne, mais elle ne l'a pas encore dit."""
        return self._tv.reported.get("screenOn") if self._tv.online else False

    def _allowed(self) -> bool:
        if self._wake_if is None:
            return True
        try:
            return bars.truthy(self._wake_if.async_render())
        except HomeAssistantError as err:
            _LOGGER.warning("%s : condition de réveil illisible, traitée comme fausse : %s", self._tv.name, err)
            return False

    # --- écran ----------------------------------------------------------------

    def _sleep_if_idle(self) -> None:
        # Une question affichée garde la TV allumée ; on réessaie la minute suivante.
        if self.infos.items or self.woke_at is None or self._tv.questions.pending(self._tv.id):
            return
        self.woke_at = None
        self._tv.save()
        route = self._sleep_route(False)
        if route == "app":
            self._order_sleep(False)
        elif route == "power":
            self._power_later("turn_off")

    def _sleep_route(self, force: bool) -> str:
        pending = self._tv.questions.pending(self._tv.id)
        return sleep_route(self.presence, self._tv.online, self._config.power is not None, force, pending)

    def _order_sleep(self, force: bool) -> None:
        order: dict[str, Any] = {"type": "sleep", "force": True} if force else {"type": "sleep"}
        self._sleep_order = (self._tv.push(order), force)

    async def async_wake(self) -> None:
        if self._screen():
            return
        if not (self._tv.online and capable(self.presence, "wake")):
            if self._config.power is None:
                raise HomeAssistantError(
                    f"{self._tv.name} ne peut pas allumer son écran, et aucun appareil n'est associé (presence: power)"
                )
            await self._power("turn_on")
        self._tv.push({"type": "wake"})

    async def async_sleep(self, force: bool) -> None:
        """Veille. Sans `force`, ne fait rien si une personne se sert de la TV, ou dans le doute."""
        route = self._sleep_route(force)
        if route == "app":
            self._order_sleep(force)
        elif route == "power":
            await self._power("turn_off")
        elif force:
            raise HomeAssistantError(
                f"{self._tv.name} ne peut pas se mettre en veille, et aucun appareil n'est associé (presence: power)"
            )
        else:
            _LOGGER.info("%s : pas de mise en veille (TV utilisée, ou état inconnu)", self._tv.name)

    async def _power(self, service: str) -> None:
        entity = self._config.power
        assert entity is not None
        _LOGGER.info("%s : %s par %s", self._tv.name, service, entity)
        await self._hass.services.async_call(entity.split(".")[0], service, {"entity_id": entity}, blocking=True)

    def _power_later(self, service: str) -> None:
        async def run() -> None:
            try:
                await self._power(service)
            except HomeAssistantError as err:
                _LOGGER.warning("%s : %s impossible : %s", self._tv.name, service, err)

        self._hass.async_create_task(run(), f"tv_maison {service}")
