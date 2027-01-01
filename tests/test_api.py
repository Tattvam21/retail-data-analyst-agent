"""Test the API with a pretend AI."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from src.agents.llm import MissingKeyError
from src.agents.prompts import Plan, Review, SqlDraft
from src.agents.team import Team
from src.api.main import app, get_team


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


def ask(client, question):
    return client.post("/ask", json={"question": question, "chat_id": str(uuid4())})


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


def test_missing_key_is_explained(client):
    response = ask(client(MissingKeyError("Add your Gemini key")), "How many orders?")
    assert response.status_code == 503
    assert "Gemini key" in response.json()["detail"]
