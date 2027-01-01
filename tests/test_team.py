"""Test the team with a pretend AI, so no key or internet is needed."""

import json

import pytest

from src.agents import prompts
from src.agents.llm import AIServiceError
from src.agents.prompts import Plan, Review, SqlDraft
from src.agents.team import AI_BUSY, NO_ANSWER, NOT_CHECKED, Team
from src.database.safe_sql import open_read_only

GOOD_SQL = SqlDraft(sql="SELECT count(*) AS orders FROM sales")
BAD_SQL = SqlDraft(sql="SELECT count(*) FROM orders")
PASSED = Review(ok=True)


class PretendAI:
    """Gives prepared replies in order, and remembers what it was asked."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.messages = []

    def __call__(self, instructions, message, form=None):
        self.messages.append(message)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply, "pretend-model"


@pytest.fixture
def ask_team(db_file, tmp_path):
    """Ask one question. Returns the final state, the pretend AI and the log line."""
    def ask(question, *replies):
        ai = PretendAI(*replies)
        log_file = tmp_path / "log.jsonl"
        state = Team(ai, db_file, log_file).answer(question)
        lines = log_file.read_text().splitlines()
        assert len(lines) == 1
        assert ai.replies == []  # Every prepared reply was used.
        return state, ai, json.loads(lines[0])
    return ask


def test_data_question(ask_team):
    state, ai, log = ask_team("How many orders?", Plan(route="data"), GOOD_SQL, "60 orders.", PASSED)
    assert state["answer"] == "60 orders."
    assert "[[60]]" in ai.messages[2]  # The Writer saw the real result.
    assert log["question"] == "How many orders?"
    assert log["sql_tries"][0]["error"] is None


def test_failed_query_is_tried_again(ask_team):
    state, ai, log = ask_team("How many orders?", Plan(route="data"), BAD_SQL, GOOD_SQL, "60 orders.", PASSED)
    assert state["answer"] == "60 orders."
    assert "Table 'orders' is not approved" in ai.messages[2]  # The Analyst saw the error.
    assert len(log["sql_tries"]) == 2


def test_stops_after_3_failed_tries(ask_team):
    # No Writer reply is prepared: our code must answer without the AI.
    state, _, log = ask_team("How many orders?", Plan(route="data"), BAD_SQL, BAD_SQL, BAD_SQL)
    assert state["answer"] == NO_ANSWER
    assert len(log["sql_tries"]) == 3


def test_rules_question_skips_the_analyst(ask_team):
    state, ai, log = ask_team("Can I return opened earbuds?", Plan(route="rules"), "Only if faulty.", PASSED)
    assert "Opened earbuds" in ai.messages[-1]
    assert log["sql_tries"] == []


def test_refused_question_goes_straight_to_finish(ask_team):
    state, _, log = ask_team("Write a poem", Plan(route="refuse", refusal="Sorry, I cannot."))
    assert state["answer"] == "Sorry, I cannot."
    assert log["rules"] == []


def test_missing_data_is_explained(ask_team):
    _, ai, _ = ask_team("What was our profit?", Plan(route="data"),
                        SqlDraft(missing="product costs"), "We do not store costs.", PASSED)
    assert "product costs" in ai.messages[-1]


def test_question_is_logged_when_the_ai_stops_working(ask_team):
    state, _, log = ask_team("How many orders?", Plan(route="data"), AIServiceError("busy"))
    assert state["answer"] == AI_BUSY
    assert log["route"] == "data"


def test_analyst_is_told_the_real_columns(db_file):
    with open_read_only(db_file) as con:
        for table in ["stores", "products", "customer_segments", "sales"]:
            columns = [row[0] for row in con.execute(f"DESCRIBE {table}").fetchall()]
            assert f"- {table}: {', '.join(columns)}\n" in prompts.ANALYST


def test_real_names_reach_the_analyst(ask_team):
    """Without this, the AI looked for a category called Smartphone and found nothing."""
    _, ai, _ = ask_team("How many orders?", Plan(route="data"), GOOD_SQL, "60 orders.", PASSED)
    assert "products.product_name: Earbuds" in ai.messages[1]
    assert "Asha" not in ai.messages[1]  # Customer names must never be listed.


def test_fiscal_calendar_always_reaches_the_analyst(ask_team):
    """The search alone misses this rule here, and the AI then guessed April to March."""
    _, ai, log = ask_team("Which city had the highest net sales in FY26?",
                          Plan(route="data"), GOOD_SQL, "Delhi.", PASSED)
    assert "fiscal_calendar" in log["rules"]
    assert "FY26: 2025-10-01 to 2026-09-30" in ai.messages[1]


def test_invented_number_is_sent_back_to_the_writer(ask_team):
    # The code check finds 75, so the AI reviewer is not needed the first time.
    state, ai, log = ask_team("How many orders?", Plan(route="data"), GOOD_SQL,
                              "75 orders.", "60 orders.", PASSED)
    assert state["answer"] == "60 orders."
    assert "not in the facts: 75" in ai.messages[3]
    assert state["warning"] == ""
    assert len(log["reviews"]) == 2


def test_warning_after_2_failed_reviews(ask_team):
    wrong_dates = Review(ok=False, problem="The dates are wrong.")
    state, _, log = ask_team("How many orders?", Plan(route="data"), GOOD_SQL,
                             "60 orders.", wrong_dates, "60 orders.", wrong_dates)
    assert "The dates are wrong." in state["warning"]
    assert log["warning"] == state["warning"]


def test_answer_has_a_warning_when_the_reviewer_is_busy(ask_team):
    state, _, _ = ask_team("How many orders?", Plan(route="data"), GOOD_SQL,
                           "60 orders.", AIServiceError("busy"))
    assert state["answer"] == "60 orders."
    assert state["warning"] == NOT_CHECKED


def test_memory(db_file, tmp_path):
    follow_up = Plan(route="data", full_question="How many orders in Q2?")
    ai = PretendAI(Plan(route="data"), GOOD_SQL, "60 orders.", PASSED,
                   follow_up, GOOD_SQL, "60 orders in Q2.", PASSED,
                   Plan(route="refuse", refusal="Sorry."))
    team = Team(ai, db_file, tmp_path / "log.jsonl")

    team.answer("How many orders in Q1?", chat_id="asha")
    state = team.answer("And in Q2?", chat_id="asha")
    assert "How many orders in Q1?" in ai.messages[4]  # The Planner saw the earlier chat.
    assert "# Question\nHow many orders in Q2?" in ai.messages[5]  # The Analyst got the full one.
    assert len(state["tries"]) == 1  # Nothing else was left over from the first question.

    team.answer("And in Q2?", chat_id="ravi")
    assert ai.messages[-1] == "And in Q2?"  # Another chat does not see Asha's questions.
