"""Test the web page with a pretend API."""

import httpx
import pytest
from streamlit.testing.v1 import AppTest

REPLY = {"answer": "There are 60 orders.", "warning": "Please check.", "understood_as": "How many orders?",
         "columns": ["net_sales", "net_sales"], "rows": [[60.5, 60]], "more_rows": False,
         "sql_tries": [{"sql": "SELECT count(*) AS orders FROM sales", "error": None}],
         "rules": [{"title": "Gross sales", "text": "# Gross sales\n\nAll orders."}]}


@pytest.fixture
def page():
    return AppTest.from_file("../ui/app.py", default_timeout=20).run()


def test_page_shows_answer_table_sql_and_warning(page, monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(200, json=REPLY))
    page.chat_input[0].set_value("How many orders?").run()
    assert not page.exception
    assert "There are 60 orders." in [text.value for text in page.markdown]
    assert page.dataframe[0].value.to_dict("list") == {"Net sales": [60.5], "Net sales (2)": [60]}
    assert "SELECT" in page.code[0].value
    assert page.warning[0].value == "Please check."


def test_page_says_when_the_api_is_not_running(page, monkeypatch):
    def no_connection(*args, **kwargs):
        raise httpx.ConnectError("refused")
    monkeypatch.setattr(httpx, "post", no_connection)
    page.chat_input[0].set_value("How many orders?").run()
    assert "not running" in page.error[0].value


def test_new_chat_clears_the_page(page, monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(200, json=REPLY))
    page.chat_input[0].set_value("How many orders?").run()
    old_chat = page.session_state.chat_id
    page.sidebar.button[0].click().run()
    assert len(page.chat_message) == 0
    assert page.session_state.chat_id != old_chat
