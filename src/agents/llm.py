"""Send one request to the AI model. To change the models, edit .env."""

import os
import time
from pathlib import Path

import httpx2
from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_google_genai.chat_models import ChatGoogleGenerativeAIError, GoogleAPIError

ENV_FILE = Path(__file__).parents[2] / ".env"
DEFAULT_MODEL = "gemini-3.8-flash"
DEFAULT_BACKUP_MODEL = "gemini-3.5-flash-lite"
REST_SECONDS = 60  # How long to skip a model after it fails.
WAITS = (0, 3, 8)  # Seconds to wait before each round of trying both models.

resting_until: dict[str, float] = {}


class MissingKeyError(Exception):
    """There is no Gemini API key."""


class AIServiceError(Exception):
    """No AI model gave a usable reply."""


def model_names() -> list[str]:
    """The main model, then the backup. A model that just failed goes last."""
    names = [os.getenv("GEMINI_MODEL") or DEFAULT_MODEL,
             os.getenv("GEMINI_BACKUP_MODEL") or DEFAULT_BACKUP_MODEL]
    return sorted(dict.fromkeys(names), key=lambda name: resting_until.get(name, 0) > time.time())


def ask_ai(instructions: str, message: str, form=None):
    """Return (reply, model name). With a form, the reply is that form filled in."""
    load_dotenv(ENV_FILE)
    if not os.getenv("GOOGLE_API_KEY"):
        raise MissingKeyError("Add your Gemini key to the .env file: GOOGLE_API_KEY=...")

    problem = "No reply"
    for wait in WAITS:
        time.sleep(wait)
        for name in model_names():
            try:
                reply = ask_one_model(name, instructions, message, form)
            # httpx2 is what Google's library uses for the internet. Its errors mean: too slow, or no connection.
            except (GoogleAPIError, ChatGoogleGenerativeAIError, httpx2.HTTPError, ValueError) as error:
                problem = f"{type(error).__name__}: {error}"[:200]
                resting_until[name] = time.time() + REST_SECONDS
                continue
            if reply:
                return reply, name
    raise AIServiceError(problem)


def ask_one_model(name: str, instructions: str, message: str, form):
    model = ChatGoogleGenerativeAI(model=name, timeout=20, max_retries=1)
    prompt = [("system", instructions), ("human", message)]
    if form:
        return model.with_structured_output(form).invoke(prompt)
    return str(model.invoke(prompt).text).strip()
