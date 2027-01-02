"""The web page. It sends questions to the API and shows the replies."""

import hmac
import os
import sys
import time
from uuid import uuid4

import httpx
import pandas as pd
import streamlit as st

API_URL = os.getenv("API_URL", "http://localhost:8000")
ACCESS_KEY = os.getenv("API_ACCESS_KEY", "")
PASSWORD = os.getenv("PAGE_PASSWORD", "")
# The Docker images set this to 1, so the page never opens online without a password by accident.
PASSWORD_REQUIRED = os.getenv("REQUIRE_ACCESS_KEY", "0") == "1"
MAX_WRONG_PASSWORDS = 10  # In one minute, from all visitors together.
EXAMPLES = [
    "What were net sales in Q1 of FY26, by region?",
    "Which product has the highest return rate?",
    "Can I return opened earbuds?",
]


def report(problem: str) -> None:
    """Write the problem in the log. Online, the word APP_ERROR rings the alarm."""
    print(f"APP_ERROR {problem}", file=sys.stderr, flush=True)


def ask_api(question: str) -> dict:
    """Return the reply, or a dict with an error message that is safe to show."""
    body = {"question": question, "chat_id": st.session_state.chat_id}
    try:
        response = httpx.post(f"{API_URL}/ask", json=body, headers={"X-API-Key": ACCESS_KEY}, timeout=180)
    except httpx.ConnectError:
        report("cannot reach the backend")
        return {"error": "The backend is not running. Start the API, then ask again."}
    except httpx.HTTPError as error:
        report(f"no answer from the backend: {type(error).__name__}")
        return {"error": "The backend took too long to answer. Please ask again."}
    if response.status_code == 422:
        return {"error": "Please ask a question of up to 500 characters."}
    if response.status_code >= 500:
        report(f"the backend answered with {response.status_code}")
    # Only our own backend answers in JSON. AWS can also answer for it, with a page that visitors should not see.
    if response.status_code in (429, 503) and "json" in response.headers.get("content-type", ""):
        return {"error": response.json()["detail"]}
    if response.is_error:
        return {"error": "Something went wrong in the backend. Please ask again."}
    return response.json()


def send_feedback(answer_id: str) -> None:
    """Called when a thumb is clicked. The thumb is 1 for up, 0 for down and None when it was taken back."""
    thumb = st.session_state[f"thumb-{answer_id}"]
    body = {"answer_id": answer_id, "liked": None if thumb is None else bool(thumb)}
    try:
        httpx.post(f"{API_URL}/feedback", json=body, headers={"X-API-Key": ACCESS_KEY}, timeout=10).raise_for_status()
    except httpx.HTTPError as error:
        report(f"feedback not saved: {type(error).__name__}")
        st.toast("Sorry, your feedback could not be saved.")
    else:
        st.toast("Thank you for your feedback." if thumb is not None else "Your feedback was taken back.")


@st.cache_resource
def wrong_password_times() -> list[float]:
    """Shared by all visitors, so opening a new window does not give more guesses."""
    return []


def ask_for_password() -> None:
    """Stop the page here until the right password is typed."""
    if st.session_state.get("logged_in"):
        return
    if not PASSWORD:
        if PASSWORD_REQUIRED:
            st.error("This page has no password set, so it stays closed.")
            st.stop()
        return  # On a laptop, no password is needed.
    with st.form("login"):
        typed = st.text_input("Password", type="password")
        sent = st.form_submit_button("Open")
    if sent:
        wrong = wrong_password_times()
        wrong[:] = [moment for moment in wrong if moment > time.time() - 60]
        if len(wrong) >= MAX_WRONG_PASSWORDS:
            st.error("Too many wrong passwords. Please wait a minute.")
        elif hmac.compare_digest(typed.encode(), PASSWORD.encode()):
            st.session_state.logged_in = True
            st.rerun()
        else:
            wrong.append(time.time())
            st.error("Wrong password.")
    st.stop()


def show_table(columns: list[str], rows: list[list]) -> None:
    names = []
    for column in columns:
        name = column.replace("_", " ").capitalize()
        # Streamlit needs every column name to be different.
        names.append(f"{name} ({len(names) + 1})" if name in names else name)
    table = pd.DataFrame(rows, columns=names)
    # Commas for money and rates only, so that a year is not shown as 2,026.
    with_commas = st.column_config.NumberColumn(format="localized")
    settings = {name: with_commas for name in table.select_dtypes("float").columns}
    st.dataframe(table, hide_index=True, column_config=settings)


def show_reply(question: str, reply: dict) -> None:
    if "error" in reply:
        st.error(reply["error"])
        return
    if reply["understood_as"] != question:
        st.caption(f"Understood as: {reply['understood_as']}")
    st.markdown(reply["answer"])
    if reply["warning"]:
        st.warning(reply["warning"])
    if reply["rows"]:
        show_table(reply["columns"], reply["rows"])
        if reply["more_rows"]:
            st.caption("Only the first 50 rows are shown.")
    if reply["sql_tries"]:
        with st.expander("SQL used"):
            for sql_try in reply["sql_tries"]:
                if sql_try["error"]:
                    st.caption(f"This try failed: {sql_try['error']}")
                st.code(sql_try["sql"], language="sql")
    if reply["rules"]:
        with st.expander("Company rules found"):
            for rule in reply["rules"]:
                st.markdown(rule["text"].replace("# ", "#### ", 1))
    st.caption("Was this answer helpful?")
    st.feedback("thumbs", key=f"thumb-{reply['answer_id']}", on_change=send_feedback, args=(reply["answer_id"],))


def start_new_chat() -> None:
    st.session_state.chat_id = str(uuid4())
    st.session_state.messages = []  # Pairs of (question, reply).


st.set_page_config(page_title="Retail Data Analyst", page_icon=":material/storefront:")
st.title("Retail Data Analyst")
ask_for_password()
if "chat_id" not in st.session_state:
    start_new_chat()

st.write("Ask about sales, products, stores, returns or company rules.")
st.caption("Practice project. The company and all numbers are invented. "
           "[See the code on GitHub](https://github.com/Tattvam21/retail-data-analyst-agent)")

with st.sidebar:
    st.button("New chat", on_click=start_new_chat, width="stretch")
    st.subheader("Try asking")
    clicked = [example for example in EXAMPLES if st.button(example, width="stretch")]

for old_question, old_reply in st.session_state.messages:
    st.chat_message("user").write(old_question)
    with st.chat_message("assistant"):
        show_reply(old_question, old_reply)

typed = st.chat_input("Ask a question", max_chars=500)
question = typed or (clicked[0] if clicked else None)
if question:
    st.chat_message("user").write(question)
    with st.chat_message("assistant"):
        with st.spinner("The team is working on it. This can take up to a minute."):
            reply = ask_api(question)
        show_reply(question, reply)
    st.session_state.messages.append((question, reply))
