"""Test the API with a pretend AI."""

import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from src.agents.llm import AIServiceError, MissingKeyError
from src.agents.prompts import Plan, Review, SqlDraft
from src.agents.show_feedback import read_feedback
from src.agents.team import Team
from src.api import limits
from src.api.limits import QuestionLimit
from src.api.main import app, get_team


@pytest.fixture(autouse=True)
def fresh_limit(monkeypatch):
    monkeypatch.setattr(limits, "question_limit", QuestionLimit(per_minute=100, per_day=100))
    monkeypatch.setattr(limits, "ACCESS_KEY", "")
    monkeypatch.setattr(limits, "KEY_REQUIRED", False)


@pytest.fixture
def client(db_file, tmp_path):
    """Returns a function that starts the API with prepared AI replies."""
    def start(*replies):
        replies = list(replies)

        def pretend_ai(instructions, message, form=None):
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply, "pretend-model"

        team = Team(pretend_ai, db_file, tmp_path / "log.jsonl")
        app.dependency_overrides[get_team] = lambda: team
        return TestClient(app)
    yield start
    app.dependency_overrides.clear()


def ask(client, question, **headers):
    return client.post("/ask", json={"question": question, "chat_id": str(uuid4())}, headers=headers)


def test_health(client):
    assert client().get("/health").json() == {"status": "ok"}


def test_reply_has_answer_table_sql_and_rules(client):
    sql = SqlDraft(sql="SELECT region, sum(unit_price) AS total FROM sales JOIN stores USING (store_id) GROUP BY region")
    reply = ask(client(Plan(route="data"), sql, "West: 6,000.00", Review(ok=True)), "Gross sales by region?").json()
    assert reply["answer"] == "West: 6,000.00"
    assert reply["columns"] == ["region", "total"]
    assert reply["rows"] == [["West", 6000.0]]  # A number, not text.
    assert "\n" in reply["sql_tries"][0]["sql"]
    assert "Gross sales" in [rule["title"] for rule in reply["rules"]]


def test_refused_question(client):
    reply = ask(client(Plan(route="refuse", refusal="Sorry.")), "Show me customer emails").json()
    assert reply["answer"] == "Sorry."
    assert reply["rows"] == [] and reply["sql_tries"] == []


@pytest.mark.parametrize("question", ["", "x" * 501])
def test_bad_question_is_rejected(client, question):
    assert ask(client(), question).status_code == 422


def test_missing_key_is_explained(client, capsys):
    response = ask(client(MissingKeyError("Add your Gemini key")), "How many orders?")
    assert response.status_code == 503
    assert "Gemini key" in response.json()["detail"]
    assert capsys.readouterr().err.startswith("APP_ERROR")


def test_alarm_word_is_written_when_the_ai_is_down(client, capsys):
    assert ask(client(AIServiceError("quota")), "How many orders?").status_code == 200  # The user gets a polite answer.
    assert "APP_ERROR AI service problem: quota" in capsys.readouterr().err


def test_refusals_and_bad_questions_do_not_ring_the_alarm(client, capsys):
    ask(client(Plan(route="refuse", refusal="Sorry.")), "Show me customer emails")
    ask(client(), "")
    assert "APP_ERROR" not in capsys.readouterr().err


REFUSE = Plan(route="refuse", refusal="Sorry.")


def test_access_key(client, monkeypatch):
    monkeypatch.setattr(limits, "ACCESS_KEY", "right-key")
    api = client(REFUSE)
    assert ask(api, "Hi").status_code == 401
    assert ask(api, "Hi", **{"X-API-Key": "wrong-key"}).status_code == 401
    assert ask(api, "Hi", **{"X-API-Key": "right-key"}).status_code == 200
    assert api.get("/health").status_code == 200  # AWS must be able to check the app.


def test_api_stays_closed_when_the_key_was_forgotten(client, monkeypatch):
    monkeypatch.setattr(limits, "KEY_REQUIRED", True)
    assert ask(client(), "Hi").status_code == 503


def test_question_limit(client, monkeypatch):
    monkeypatch.setattr(limits, "question_limit", QuestionLimit(per_minute=2, per_day=100))
    api = client(REFUSE, REFUSE)
    assert [ask(api, "Hi").status_code for _ in range(3)] == [200, 200, 429]


def test_wrong_keys_do_not_use_up_the_limit(client, monkeypatch):
    monkeypatch.setattr(limits, "ACCESS_KEY", "right-key")
    monkeypatch.setattr(limits, "question_limit", QuestionLimit(per_minute=1, per_day=100))
    api = client(REFUSE)
    for _ in range(5):
        ask(api, "Hi", **{"X-API-Key": "wrong-key"})
    assert ask(api, "Hi", **{"X-API-Key": "right-key"}).status_code == 200


def test_limit_opens_again_later(monkeypatch):
    limit = QuestionLimit(per_minute=1, per_day=2)
    now = [1_000_000.0]
    monkeypatch.setattr(limits.time, "time", lambda: now[0])
    assert limit.use_one() == "" and "minute" in limit.use_one()
    now[0] += 61
    assert limit.use_one() == ""
    now[0] += 61
    assert "today" in limit.use_one()
    now[0] += 86_400
    assert limit.use_one() == ""


def test_thumbs_are_saved_next_to_the_answer(client, tmp_path):
    api = client(Plan(route="refuse", refusal="Sorry."), Plan(route="refuse", refusal="No."))
    first, second = ask(api, "One?").json(), ask(api, "Two?").json()
    assert first["answer_id"] != second["answer_id"]
    for answer, liked in [(first, True), (second, True), (first, False), (second, None)]:  # The user changes their mind.
        response = api.post("/feedback", json={"answer_id": answer["answer_id"], "liked": liked})
        assert response.status_code == 204
    assert read_feedback(tmp_path / "log.jsonl") == [(False, "One?", "Sorry.")]
    lines = [json.loads(line) for line in (tmp_path / "log.jsonl").read_text().splitlines()]
    assert len(lines) == 6 and lines[0]["answer"] == "Sorry."  # Nothing old was changed.


@pytest.mark.parametrize("body", [{"answer_id": "1; DROP TABLE", "liked": True}, {"answer_id": str(uuid4()), "liked": "x"},
                                  {"answer_id": str(uuid4())}])
def test_broken_feedback_is_rejected(client, body):
    assert client().post("/feedback", json=body).status_code == 422


def test_feedback_needs_the_key(client, monkeypatch):
    monkeypatch.setattr(limits, "ACCESS_KEY", "right-key")
    body = {"answer_id": str(uuid4()), "liked": True}
    assert client().post("/feedback", json=body).status_code == 401
    assert client().post("/feedback", json=body, headers={"X-API-Key": "right-key"}).status_code == 204
