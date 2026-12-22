"""Questions à une ou plusieurs TV."""

import pytest

from custom_components.tv_maison.layout import ActionError
from custom_components.tv_maison.orders import OrderError
from custom_components.tv_maison.questions import Question, Questions, clean_answers


@pytest.fixture
def setup():
    class Box:
        now = 100.0
        ends = []

    box = Box()
    box.ends = []
    box.questions = Questions(lambda: box.now)

    def ask(targets):
        question = Question(["Oui", "Non"], targets, box.now + 30, box.ends.append)
        box.questions.open(question)
        return question

    box.ask = ask
    return box


def refused(box, code, *args):
    with pytest.raises(ActionError) as err:
        box.questions.answer(*args)
    assert err.value.code == code
    return err.value.message


def test_reponse_simple(setup):
    q = setup.ask({1: "Salon"})
    refused(setup, 400, 1, None, "Oui")
    refused(setup, 400, 1, q.token, True)
    refused(setup, 404, 1, "é", "Oui")
    refused(setup, 404, 2, q.token, "Oui")
    refused(setup, 422, 1, q.token, "Peut-être")
    assert setup.ends == []
    setup.questions.answer(1, q.token, "Oui")
    refused(setup, 404, 1, q.token, "Non")
    assert setup.ends == [{"result": "answered", "answer": "Oui", "tv": "Salon"}]


def test_plusieurs_tv(setup):
    q = setup.ask({1: "Salon", 2: "Chambre"})
    setup.questions.answer(2, q.token, "Non")
    assert "Chambre" in refused(setup, 409, 1, q.token, "Oui")
    assert setup.ends == [{"result": "answered", "answer": "Non", "tv": "Chambre"}]


def test_expiration_et_annulation(setup):
    q = setup.ask({1: "Salon", 2: "Chambre"})
    q.end("timeout")
    refused(setup, 404, 1, q.token, "Oui")
    q = setup.ask({1: "Salon"})
    setup.now += 30
    refused(setup, 404, 1, q.token, "Oui")


def test_remplacement(setup):
    old = setup.ask({1: "Salon", 2: "Chambre"})
    new = setup.ask({1: "Salon"})
    assert not old.ended
    refused(setup, 404, 1, old.token, "Oui")
    setup.questions.answer(2, old.token, "Oui")
    assert not new.ended
    setup.ask({1: "Salon"})
    assert setup.ends[-1] == {"result": "replaced", "answer": None, "tv": None}


def test_reponses_proposees():
    assert clean_answers([" Oui ", "Non", "Oui", ""]) == ["Oui", "Non"]
    for bad in ([], [""], [True], range(21)):
        with pytest.raises(OrderError):
            clean_answers(bad)
