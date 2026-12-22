"""File d'ordres, notifications et images."""

import pytest

from custom_components.tv_maison import orders as o

JPEG = b"\xff\xd8\xff\xe0" + b"x" * 20


class Now:
    def __init__(self, at=1000.0):
        self.at = at

    def __call__(self):
        return self.at


def test_numeros_croissants_apres_redemarrage():
    now = Now()
    queue = o.OrderQueue(now)
    first, second = queue.push({"type": "exit", "id": 3})["id"], queue.push({"type": "exit"})["id"]
    now.at += 5
    assert first < second < o.OrderQueue(now).push({"type": "exit"})["id"]


def test_livraison_unique_et_abandon():
    now = Now()
    queue = o.OrderQueue(now)
    queue.push({"type": "exit"})
    assert [order["type"] for order in queue.take()] == ["exit"]
    assert queue.take() == []
    queue.push({"type": "exit"})
    now.at += 60
    assert not queue and queue.take() == []


def test_question_en_retard():
    now = Now()
    queue = o.OrderQueue(now)
    queue.push({"type": "ask", "timeout": 45}, until=1045)
    now.at += 15
    assert queue.take()[0]["timeout"] == 30
    queue.push({"type": "ask", "timeout": 5}, until=now.at + 5)
    now.at += 5
    assert queue.take() == []


def test_notification():
    assert o.notify_order({"title": " A "}, None, None) == {"type": "notify", "title": "A", "message": ""}
    full = {"message": "M", "tag": 12, "duration": 500, "corner": "top_start", "icon": "bell", "icon_color": "#fa0"}
    assert o.notify_order(full, "img", "rtsp://a/b") == {
        "type": "notify",
        "title": "",
        "message": "M",
        "tag": "12",
        "duration": 120,
        "corner": "top_start",
        "icon": "mdi:bell",
        "iconColor": "#FFAA00",
        "image": "img",
        "video": "rtsp://a/b",
    }


def test_images():
    now = Now()
    store = o.Pictures(now)
    key = store.add(o.picture(JPEG))
    assert store.get(key).mime == "image/jpeg" and store.get("x") is None
    now.at += 300
    assert store.get(key) is None
    keys = [store.add(o.picture(JPEG)) for _ in range(21)]
    assert store.get(keys[0]) is None and store.get(keys[20])
    assert o.picture(b"\x89PNG\r\n\x1a\n").mime == "image/png"
    for bad in (b"GIF89a", b"", JPEG + b"x" * o.IMAGE_MAX_BYTES):
        with pytest.raises(o.OrderError):
            o.picture(bad)
