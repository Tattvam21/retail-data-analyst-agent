"""Test the web page with a pretend API."""

import httpx
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

REPLY = {"answer_id": "6f1f7f0e-0000-4000-8000-000000000001", "answer": "There are 60 orders.", "warning": "Please check.", "understood_as": "How many orders?",
         "columns": ["net_sales", "net_sales"], "rows": [[60.5, 60]], "more_rows": False,
         "sql_tries": [{"sql": "SELECT count(*) AS orders FROM sales", "error": None}],
         "rules": [{"title": "Gross sales", "text": "# Gross sales\n\nAll orders."}]}


@pytest.fixture(autouse=True)
def clean_start(monkeypatch):
    for name in ("PAGE_PASSWORD", "REQUIRE_ACCESS_KEY", "API_ACCESS_KEY"):
        monkeypatch.delenv(name, raising=False)
    st.cache_resource.clear()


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


def test_page_says_when_the_api_is_not_running(page, monkeypatch, capfd):
    def no_connection(*args, **kwargs):
        raise httpx.ConnectError("refused")
    monkeypatch.setattr(httpx, "post", no_connection)
    page.chat_input[0].set_value("How many orders?").run()
    assert "not running" in page.error[0].value
    assert "APP_ERROR" in capfd.readouterr().err


@pytest.mark.parametrize("response, message, rings", [
    (httpx.Response(503, html="<h1>503 Service Temporarily Unavailable</h1>"), "Something went wrong", True),
    (httpx.Response(503, json={"detail": "Add your Gemini key"}), "Gemini key", True),
    (httpx.Response(500, text="Internal Server Error"), "Something went wrong", True),
    (httpx.Response(429, json={"detail": "Please wait a minute."}), "wait a minute", False),
])
def test_page_explains_problems_and_reports_only_real_errors(page, monkeypatch, capfd, response, message, rings):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: response)
    page.chat_input[0].set_value("How many orders?").run()
    assert not page.exception
    assert message in page.error[0].value
    assert ("APP_ERROR" in capfd.readouterr().err) == rings


def test_thumb_is_sent_with_the_number_of_the_answer(page, monkeypatch):
    sent = []

    def pretend_api(url, json, **kwargs):
        sent.append((url.rsplit("/", 1)[1], json))
        return httpx.Response(200, json=REPLY, request=httpx.Request("POST", url))
    monkeypatch.setattr(httpx, "post", pretend_api)
    page.chat_input[0].set_value("How many orders?").run()
    assert [name for name, _ in sent] == ["ask"]  # Showing the thumbs sends nothing.
    page.feedback[0].set_value(0).run()
    assert sent[1:] == [("feedback", {"answer_id": REPLY["answer_id"], "liked": False})]
    assert page.toast[0].value == "Thank you for your feedback."
    assert "There are 60 orders." in [text.value for text in page.markdown]  # The answer stays on the page.


def test_page_says_when_the_thumb_was_not_saved(page, monkeypatch, capfd):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(200, json=REPLY))
    page.chat_input[0].set_value("How many orders?").run()
    monkeypatch.setattr(httpx, "post", lambda url, **k: httpx.Response(500, request=httpx.Request("POST", url)))
    page.feedback[0].set_value(1).run()
    assert not page.exception
    assert "could not be saved" in page.toast[0].value
    assert "APP_ERROR feedback not saved" in capfd.readouterr().err


def test_page_links_to_the_code(page):
    assert "github.com/Tattvam21/retail-data-analyst-agent" in " ".join(text.value for text in page.caption)


def test_new_chat_clears_the_page(page, monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(200, json=REPLY))
    page.chat_input[0].set_value("How many orders?").run()
    old_chat = page.session_state.chat_id
    page.sidebar.button[0].click().run()
    assert len(page.chat_message) == 0
    assert page.session_state.chat_id != old_chat


@pytest.fixture
def locked_page(monkeypatch):
    monkeypatch.setenv("PAGE_PASSWORD", "open-sesame")
    return AppTest.from_file("../ui/app.py", default_timeout=20).run()


def type_password(page, password):
    page.text_input[0].set_value(password)
    return page.button[0].click().run()


def test_page_needs_the_password(locked_page):
    assert len(locked_page.chat_input) == 0
    type_password(locked_page, "wrong")
    assert locked_page.error[0].value == "Wrong password."
    assert len(locked_page.chat_input) == 0
    type_password(locked_page, "open-sesame")
    assert len(locked_page.chat_input) == 1


def test_page_stops_password_guessing(locked_page):
    for _ in range(10):
        type_password(locked_page, "wrong")
    type_password(locked_page, "open-sesame")  # Even the right one must wait now.
    assert "Too many wrong passwords" in locked_page.error[0].value


def test_page_stays_closed_when_the_password_was_forgotten(monkeypatch):
    monkeypatch.setenv("REQUIRE_ACCESS_KEY", "1")
    page = AppTest.from_file("../ui/app.py", default_timeout=20).run()
    assert "stays closed" in page.error[0].value
    assert len(page.chat_input) == 0
