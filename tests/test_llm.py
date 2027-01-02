"""Test what happens when an AI model is busy, without calling a real one."""

import socket

import httpx2
import pytest

from src.agents import llm
from src.agents.llm import AIServiceError, ask_ai


@pytest.fixture
def pretend_service(monkeypatch):
    """Set which models fail. Returns the list of models that were called."""
    monkeypatch.setenv("GOOGLE_API_KEY", "pretend-key")
    monkeypatch.setenv("GEMINI_MODEL", "main")
    monkeypatch.setenv("GEMINI_BACKUP_MODEL", "backup")
    monkeypatch.setattr(llm, "resting_until", {})
    monkeypatch.setattr(llm.time, "sleep", lambda seconds: None)
    calls = []

    def set_up(works):
        def ask_one_model(name, *_):
            calls.append(name)
            if not works(name, len(calls)):
                raise ValueError("busy")
            return "hello"
        monkeypatch.setattr(llm, "ask_one_model", ask_one_model)
        return calls
    return set_up


def test_backup_answers_when_main_is_busy(pretend_service):
    calls = pretend_service(lambda name, _: name == "backup")
    assert ask_ai("", "hi") == ("hello", "backup")
    assert ask_ai("", "hi") == ("hello", "backup")
    assert calls == ["main", "backup", "backup"]  # Main is skipped the second time.


def test_tries_again_when_both_are_busy(pretend_service):
    pretend_service(lambda _, call_number: call_number == 4)
    assert ask_ai("", "hi")[0] == "hello"


def test_gives_up_after_3_rounds(pretend_service):
    calls = pretend_service(lambda *_: False)
    with pytest.raises(AIServiceError):
        ask_ai("", "hi")
    assert len(calls) == 6


@pytest.fixture
def silent_server():
    """A server that accepts a connection but never replies, like a phone that nobody picks up."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        yield f"http://127.0.0.1:{server.getsockname()[1]}"


def test_backup_answers_when_main_is_too_slow(monkeypatch, pretend_service, silent_server):
    """Uses Google's real library, so the test fails if its errors change."""
    ask_one_model, real_model = llm.ask_one_model, llm.ChatGoogleGenerativeAI
    monkeypatch.setattr(llm, "ChatGoogleGenerativeAI",
                        lambda **options: real_model(**options | {"timeout": 1, "base_url": silent_server}))
    pretend_service(lambda *_: True)
    monkeypatch.setattr(llm, "ask_one_model",
                        lambda name, *rest: "hello" if name == "backup" else ask_one_model(name, *rest))
    assert ask_ai("", "hi") == ("hello", "backup")
    assert "main" in llm.resting_until  # The slow model is skipped for a minute.


def test_says_busy_when_the_internet_is_down(monkeypatch, pretend_service):
    pretend_service(lambda *_: True)

    def no_internet(*_):
        raise httpx2.ConnectError("no connection")
    monkeypatch.setattr(llm, "ask_one_model", no_internet)
    with pytest.raises(AIServiceError):
        ask_ai("", "hi")
