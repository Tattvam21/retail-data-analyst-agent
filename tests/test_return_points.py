"""Test the saved model and its address in the API."""

import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from src.api import limits
from src.api.main import app
from src.model.final_exam import FIRST_ORDER, TEST_END
from src.model.return_points import load_points, return_chance
from src.model.return_risk import get_orders, make_simple_model
from src.model.save_points import to_points

ORDER = {"product": "Wireless Earbuds", "region": "North", "segment": "Student", "unit_price": 2499, "quantity": 1}


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(limits, "ACCESS_KEY", "")
    monkeypatch.setattr(limits, "KEY_REQUIRED", False)
    return TestClient(app)


def predict(api, headers=None, **changes):
    return api.post("/predict/return-risk", json=ORDER | changes, headers=headers)


def test_points_give_the_same_chances_as_the_model():
    orders = get_orders(FIRST_ORDER, TEST_END)
    chances = make_simple_model().fit(orders, orders["returned"]).predict_proba(orders)[:, 1]
    points = to_points(orders)
    some = orders.iloc[::10]
    assert [return_chance(order, points) for order in some.to_dict("records")] == pytest.approx(chances[::10])


def test_saved_file_is_up_to_date():
    """Fails when the data or the model changed, but save_points.py was not run again."""
    fresh, saved = to_points(get_orders(FIRST_ORDER, TEST_END)), load_points()
    assert saved["learned_from_orders"] == fresh["learned_from_orders"]
    assert return_chance(ORDER, saved) == pytest.approx(return_chance(ORDER, fresh), abs=1e-4)


def test_api_tells_risky_and_normal_orders_apart(api):
    earbuds, tablet = predict(api).json(), predict(api, product="Tablet", unit_price=19999).json()
    assert 0.12 < earbuds["chance"] < 0.18 and 0.02 < tablet["chance"] < 0.06
    assert earbuds["usual_chance"] == tablet["usual_chance"] == pytest.approx(0.052, abs=0.001)


@pytest.mark.parametrize("changes, hint", [
    ({"product": "Drone"}, "Wireless Earbuds"),  # The message lists what the model knows.
    ({"region": "Mars"}, "North"),
    ({"segment": "Alien"}, "Student"),
    ({"quantity": 50}, "from 1 to 3"),
    ({"unit_price": 9_000_000}, "unit_price from"),
])
def test_api_does_not_invent_a_chance(api, changes, hint):
    response = predict(api, **changes)
    assert response.status_code == 422 and hint in response.json()["detail"]


@pytest.mark.parametrize("changes", [{"quantity": 0}, {"quantity": 1.5}, {"unit_price": -5}, {"unit_price": "NaN"},
                                     {"product": None}, {"product": "x" * 101}])
def test_broken_orders_are_rejected(api, changes):
    assert predict(api, **changes).status_code == 422


def test_api_needs_the_key_but_no_question_limit(api, monkeypatch):
    monkeypatch.setattr(limits, "ACCESS_KEY", "right-key")
    monkeypatch.setattr(limits, "question_limit", limits.QuestionLimit(per_minute=0, per_day=0))
    assert predict(api).status_code == 401
    assert predict(api, {"X-API-Key": "right-key"}).status_code == 200


def test_app_does_not_need_machine_learning_tools():
    """They are not in the online image, so the API must start without them."""
    code = "import sys, src.api.main; print([m for m in ('sklearn', 'torch', 'pandas') if m in sys.modules])"
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip() == "[]"
