"""Actions et ordres de bout en bout : ce que fait une automatisation, ce que reçoit la TV."""

import asyncio
import logging
from unittest.mock import patch

import pytest
import voluptuous as vol
from homeassistant.components.camera import Image
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.tv_maison import media
from custom_components.tv_maison.const import DOMAIN

from .conftest import Api

JPEG = b"\xff\xd8\xff\xe0" + b"x" * 50
OTHER = "b" * 32


def call(hass, name, **data):
    return hass.services.async_call(DOMAIN, name, data, blocking=True)


def ask(hass, **data):
    data = {"message": "On sonne", "answers": ["Ouvrir", "Ignorer"], **data}
    return asyncio.create_task(hass.services.async_call(DOMAIN, "ask", data, blocking=True, return_response=True))


async def orders(api, **kw):
    return (await api.get("changes", **kw))[1]["commands"]


@pytest.fixture
async def tv(api):
    await api.post("state", json={"screenOn": True})
    return api


@pytest.fixture
async def second(hass, api, pages):
    """Deuxième TV, allumée, sur le même port."""
    (pages.parent / "chambre.yaml").write_text("pages: []", encoding="utf-8")
    entry = MockConfigEntry(domain=DOMAIN, title="Chambre", data={"name": "Chambre", "token": OTHER, "port": 8124})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)

    class Other(Api):
        async def get(self, action, **kw):
            return await super().get(action, key=OTHER, **kw)

        async def post(self, action, **kw):
            from custom_components.tv_maison.const import API_PATH, KEY_HEADER

            reply = await self.client.post(API_PATH, params={"action": action}, headers={KEY_HEADER: OTHER}, **kw)
            return reply.status, await reply.json()

    other = Other(api.client)
    await other.post("state", json={"screenOn": True})
    return other


async def test_page(hass, api):
    await call(hass, "show_page", tv="TV test", page="MAISON")
    await call(hass, "show_page", tv="tv test", page="Cachee", duration=0)
    await call(hass, "exit", tv="TV test")
    got = await orders(api)
    assert [{k: v for k, v in order.items() if k != "id"} for order in got] == [
        {"type": "show", "page": "maison", "duration": 30},
        {"type": "show", "page": "cachee", "duration": 0},
        {"type": "exit"},
    ]
    assert got[0]["id"] < got[1]["id"] < got[2]["id"]
    assert await orders(api) == []
    with pytest.raises(ServiceValidationError, match="Page"):
        await call(hass, "show_page", tv="TV test", page="zzz")
    with pytest.raises(ServiceValidationError, match="TV"):
        await call(hass, "exit", tv="zzz")
    with pytest.raises(vol.Invalid):
        await call(hass, "exit")


async def test_appareil(hass, api, entry):
    from homeassistant.helpers import device_registry as dr

    device = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)[0]
    await call(hass, "exit", tv=[device.id, "TV test"])
    assert len(await orders(api)) == 1


async def test_notification_reveille_l_attente(hass, tv):
    since = (await tv.get("changes"))[1]["since"]
    waiting = asyncio.create_task(tv.get("changes", since=since))
    await asyncio.sleep(0.05)
    await call(hass, "notify", title="Lave-linge", message="Terminé", tag="linge", icon="mdi:bell")
    order = (await asyncio.wait_for(waiting, 1))[1]["commands"][0]
    assert (order["type"], order["tag"], order["icon"]) == ("notify", "linge", "mdi:bell")
    await call(hass, "dismiss", tag="linge")
    assert (await orders(tv, since=since))[0]["target"] == "linge"


async def test_notification_refusee(hass, tv):
    for data in ({}, {"title": ""}):
        with pytest.raises(ServiceValidationError):
            await call(hass, "notify", **data)
    for data in ({"icon": "http://x"}, {"icon_color": "rouge"}, {"corner": "x"}, {"duration": 500}, {"tag": "x" * 65}):
        with pytest.raises(vol.Invalid):
            await call(hass, "notify", message="M", **data)


async def test_diffusion(hass, api, pages):
    await api.get("ping")
    await call(hass, "notify", message="écran éteint")
    assert await orders(api) == []
    await api.post("state", json={"screenOn": True})
    pages.write_text("broadcast: false\npages: []", encoding="utf-8")
    await call(hass, "reload")
    await call(hass, "notify", message="diffusion")
    assert await orders(api) == []
    await call(hass, "notify", tv="TV test", message="nommée")
    assert len(await orders(api)) == 1


async def test_image_de_camera(hass, tv, second):
    with patch.object(media.camera, "async_get_image", return_value=Image("image/jpeg", JPEG)):
        await call(hass, "notify", tv="TV test", message="M", image="camera.entree")
    key = (await orders(tv))[0]["image"]
    from custom_components.tv_maison.const import API_PATH, KEY_HEADER

    from .conftest import TOKEN

    reply = await tv.client.get(API_PATH, params={"action": "image", "id": key}, headers={KEY_HEADER: TOKEN})
    assert reply.status == 200 and reply.content_type == "image/jpeg" and await reply.read() == JPEG
    assert (await second.get("image", id=key))[0] == 404
    assert (await tv.get("image", id="x"))[0] == 404


async def test_media_en_panne(hass, tv, caplog):
    boom = HomeAssistantError("caméra muette")
    with (
        patch.object(media.camera, "async_get_image", side_effect=boom),
        patch.object(media.camera, "async_get_stream_source", side_effect=RuntimeError("rtsp://u:motdepasse@x/")),
    ):
        await call(hass, "notify", message="M", image="camera.entree", video="camera.entree")
        order = (await orders(tv))[0]
        assert "image" not in order and "video" not in order
        await call(hass, "notify", image="camera.entree")
        assert await orders(tv) == []
    assert "caméra muette" in caplog.text and "motdepasse" not in caplog.text


async def test_fichier_et_adresse(hass, tmp_path, caplog):
    hass.config.config_dir = str(tmp_path)
    (tmp_path / "www").mkdir()
    (tmp_path / "www" / "a.jpg").write_bytes(JPEG)
    (tmp_path / "secret.jpg").write_bytes(JPEG)
    hass.config.allowlist_external_dirs = {str(tmp_path / "www")}
    assert (await media.async_picture(hass, "/local/a.jpg")).content == JPEG
    assert await media.async_picture(hass, "/local/../secret.jpg") is None
    assert await media.async_picture(hass, str(tmp_path / "secret.jpg")) is None
    assert await media.async_picture(hass, "relatif.jpg") is None
    public = [(2, 1, 6, "", ("8.8.8.8", 0))]
    with patch.object(hass.loop, "getaddrinfo", return_value=public):
        assert await media.async_picture(hass, "http://u:motdepasse@exemple.org/a.jpg?token=abc") is None
    assert "hors du réseau local" in caplog.text
    assert "motdepasse" not in caplog.text and "abc" not in caplog.text


async def test_adresse_locale(hass, aioclient_mock):
    aioclient_mock.get("http://127.0.0.1/a.jpg", content=JPEG)
    aioclient_mock.get("http://127.0.0.1/b.jpg", status=302, headers={"Location": "http://exemple.org"})
    local = [(2, 1, 6, "", ("127.0.0.1", 0))]
    with patch.object(hass.loop, "getaddrinfo", return_value=local):
        assert (await media.async_picture(hass, "http://127.0.0.1/a.jpg")).content == JPEG
        assert await media.async_picture(hass, "http://127.0.0.1/b.jpg") is None


async def test_video(hass, pages, caplog):
    (pages.parent.parent / "secrets.yaml").write_text("flux: rtsp://u:motdepasse@10.0.0.1/1", encoding="utf-8")
    (pages.parent / "_videos.yaml").write_text("Entrée: !secret flux\nfaux: ftp://x/y", encoding="utf-8")
    assert await media.async_video(hass, "entree") == "rtsp://u:motdepasse@10.0.0.1/1"
    assert await media.async_video(hass, "http://10.0.0.1/x.m3u8") == "http://10.0.0.1/x.m3u8"
    for bad in ("faux", "inconnu", "file:///etc/passwd", "rtsp://u:motdepasse@"):
        assert await media.async_video(hass, bad) is None
    with patch.object(media.camera, "async_get_stream_source", return_value="rtsp://10.0.0.1/2"):
        assert await media.async_video(hass, "camera.entree") == "rtsp://10.0.0.1/2"
    assert "motdepasse" not in caplog.text


async def test_question(hass, tv, caplog):
    caplog.set_level(logging.DEBUG)
    waiting = ask(hass, video="rtsp://u:motdepasse@10.0.0.1/1", timeout=45)
    await asyncio.sleep(0.05)
    order = (await orders(tv))[0]
    assert order["answers"] == ["Ouvrir", "Ignorer"] and 43 <= order["timeout"] <= 45
    assert (await tv.post("answer", json={"ask": order["ask"], "answer": "Autre"}))[0] == 422
    assert (await tv.post("answer", json={"ask": "x", "answer": "Ouvrir"}))[0] == 404
    assert (await tv.post("answer", json={}))[0] == 400
    assert not waiting.done()
    assert await tv.post("answer", json={"ask": order["ask"], "answer": "Ouvrir"}) == (200, {"ok": True})
    assert await waiting == {"result": "answered", "answer": "Ouvrir", "tv": "TV test"}
    assert (await tv.post("answer", json={"ask": order["ask"], "answer": "Ouvrir"}))[0] == 404
    ours = [m.getMessage() for m in caplog.records if m.name.startswith("custom_components")]
    assert not any("motdepasse" in m or order["ask"] in m for m in ours)


async def test_question_a_plusieurs_tv(hass, tv, second):
    waiting = ask(hass)
    await asyncio.sleep(0.05)
    first, other = (await orders(tv))[0], (await orders(second))[0]
    assert first["ask"] == other["ask"]
    assert (await second.post("answer", json={"ask": other["ask"], "answer": "Ignorer"}))[0] == 200
    assert (await waiting)["tv"] == "Chambre"
    closing = (await orders(tv))[0]
    assert (closing["type"], closing["answer"], closing["by"]) == ("ask_close", "Ignorer", "Chambre")
    assert await orders(second) == []
    assert (await tv.post("answer", json={"ask": first["ask"], "answer": "Ouvrir"}))[0] == 409


async def test_question_sans_choix(hass, tv, monkeypatch):
    from custom_components.tv_maison import actions

    # Aucune de ces issues ne doit porter de choix.
    old = ask(hass)
    await asyncio.sleep(0.05)
    token = (await orders(tv))[0]["ask"]
    new = ask(hass)
    assert await old == {"result": "replaced", "answer": None, "tv": None}
    assert (await tv.post("answer", json={"ask": token, "answer": "Ouvrir"}))[0] == 404
    await orders(tv)

    new.cancel()
    with pytest.raises(asyncio.CancelledError):
        await new
    assert [order["type"] for order in await orders(tv)] == ["ask_close"]

    monkeypatch.setattr(actions, "ASK", vol.Schema({}, extra=vol.ALLOW_EXTRA))
    late = asyncio.create_task(
        actions._ask(
            hass,
            [e.runtime_data for e in hass.config_entries.async_loaded_entries(DOMAIN)],
            {"timeout": 0.1, "title": "", "message": "M"},
            ["Ouvrir"],
            None,
            None,
        )
    )
    await asyncio.sleep(0)
    assert await late == {"result": "timeout", "answer": None, "tv": None}


async def test_question_sans_tv(hass, api):
    assert (await ask(hass))["result"] == "no_tv"
    with pytest.raises(ServiceValidationError):
        await ask(hass, answers=[])


async def test_connexion_coupee(hass, tv, entry):
    television = entry.runtime_data
    await call(hass, "exit", tv="TV test")
    assert (await television.changes(1.0, lambda: False))["commands"] == []
    assert len((await television.changes(1.0))["commands"]) == 1


STATUS = """
pages: []
status:
  opacity: 60
  indicators:
    - {id: porte, icon: "mdi:lock-open", visible: "{{ is_state('lock.porte', 'unlocked') }}"}
    - {id: meteo, icon: "mdi:sun", text: "{{ states('sensor.dehors') }}°"}
    - {id: casse, text: "{{ 1 / 0 }}"}
"""


async def test_barre(hass, api, pages):
    assert "status" not in (await api.get("layout"))[1]
    since = (await api.get("changes"))[1]["since"]
    pages.write_text(STATUS, encoding="utf-8")
    await call(hass, "reload")
    layout = (await api.get("layout"))[1]
    assert layout["status"]["opacity"] == 60
    assert [(i["id"], i["text"]) for i in layout["status"]["items"]] == [("meteo", "7.5°")]
    since = (await api.get("changes", since=since))[1]["since"]

    hass.states.async_set("lock.porte", "unlocked")
    await hass.async_block_till_done()
    _, body = await api.get("changes", since=since)
    assert [i["id"] for i in body["status"]["items"]] == ["porte", "meteo"]
    assert body["revision"] == layout["revision"]

    # Un changement sans effet visible ne réveille pas la TV.
    waiting = asyncio.create_task(api.get("changes", since=body["since"]))
    hass.states.async_set("lock.porte", "unlocked", {"batterie": 50})
    await asyncio.sleep(0.1)
    assert not waiting.done()
    pages.write_text("pages: []", encoding="utf-8")
    await call(hass, "reload")
    _, body = await asyncio.wait_for(waiting, 1)
    assert "status" in body and body["status"] is None
    assert "status" not in (await api.get("layout"))[1]


async def test_barre_invalide(hass, api, pages):
    pages.write_text(STATUS.replace("1 / 0", "1 /"), encoding="utf-8")
    with pytest.raises(HomeAssistantError, match="modèle"):
        await call(hass, "reload")


async def test_indicateur_temporaire(hass, api, pages, entry, hass_storage, freezer):
    pages.write_text("pages: []\nstatus: {}", encoding="utf-8")
    await call(hass, "reload")

    async def items():
        return [i["id"] for i in (await api.get("layout"))[1]["status"]["items"]]

    await call(hass, "set_indicator", id="linge", icon="washing-machine", text="Fini", duration={"hours": 2})
    await call(hass, "set_indicator", id="fixe", icon_color="#fa0")
    assert await items() == ["linge", "fixe"]
    await call(hass, "remove_indicator", id="fixe")
    await call(hass, "remove_indicator", id="inconnu")

    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    freezer.tick(2)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert entry.state is ConfigEntryState.LOADED
    tv = entry.runtime_data
    assert [i["id"] for i in tv.layout()["status"]["items"]] == ["linge"]
    freezer.tick(7200)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert tv.layout()["status"]["items"] == []
