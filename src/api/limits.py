"""Protect the API: an access key, and a limit on how many questions it accepts."""

import hmac
import os
import threading
import time
from collections import deque
from typing import Annotated

from fastapi import Header, HTTPException

ACCESS_KEY = os.getenv("API_ACCESS_KEY", "")
# The Docker images set this to 1, so the app never runs online without a key by accident.
KEY_REQUIRED = os.getenv("REQUIRE_ACCESS_KEY", "0") == "1"


class QuestionLimit:
    """Counts questions from all users together, because they share one Gemini quota."""

    def __init__(self, per_minute: int, per_day: int):
        self.limits = [(60, per_minute, "Too many questions right now. Please wait a minute."),
                       (86_400, per_day, "The question limit for today is used up. Please come back tomorrow.")]
        self.times: deque[float] = deque()
        self.lock = threading.Lock()

    def use_one(self) -> str:
        """Count one question. Returns an empty string, or why it is not accepted."""
        now = time.time()
        with self.lock:
            while self.times and self.times[0] <= now - 86_400:
                self.times.popleft()
            for seconds, limit, message in self.limits:
                if sum(moment > now - seconds for moment in self.times) >= limit:
                    return message
            self.times.append(now)
        return ""


# One question can use 4 or more AI calls, so 3 a minute stays near the free Gemini limit.
question_limit = QuestionLimit(per_minute=int(os.getenv("QUESTIONS_PER_MINUTE", "3")),
                               per_day=int(os.getenv("QUESTIONS_PER_DAY", "100")))


def check_access_key(x_api_key: Annotated[str, Header()] = "") -> None:
    if not ACCESS_KEY:
        if KEY_REQUIRED:
            raise HTTPException(status_code=503, detail="The backend has no access key set.")
        return  # On a laptop, no key is needed.
    # compare_digest takes the same time for every wrong key, so timing gives no hints.
    if not hmac.compare_digest(x_api_key.encode(), ACCESS_KEY.encode()):
        raise HTTPException(status_code=401, detail="Wrong access key.")


def check_question_limit() -> None:
    problem = question_limit.use_one()
    if problem:
        raise HTTPException(status_code=429, detail=problem)
