"""The team of agents, connected with LangGraph.

Planner -> Librarian -> Analyst (up to 3 tries) -> Writer -> Reviewer -> Finish
The Reviewer can send the answer back to the Writer once.
"""

import json
import sys
import time
from pathlib import Path
from typing import TypedDict
from uuid import uuid4

import duckdb
from dotenv import load_dotenv
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph

from src.agents import prompts
from src.agents.audit_log import LOG_FILE, save_log
from src.agents.data_values import describe_values
from src.agents.fiscal_dates import describe_dates
from src.agents.llm import ENV_FILE, AIServiceError, MissingKeyError, ask_ai
from src.agents.number_check import unknown_numbers
from src.database.safe_sql import DB_FILE, QueryResult, UnsafeQueryError, run_safe_query
from src.retrieval.rules_search import Rule, load_rules, search_rules

MAX_SQL_TRIES = 3
MAX_WRITER_TRIES = 2
REMEMBERED_QUESTIONS = 5
CALENDAR = "fiscal_calendar"
NO_ANSWER = "I could not get this answer from the data, so I will not guess a number."
AI_BUSY = "The AI service is busy. Please try again in a minute."
NOT_CHECKED = "This answer could not be reviewed, so please check the SQL and dates."


class State(TypedDict, total=False):
    """The shared notebook. Each agent reads it and adds its own part."""
    question: str              # What the user typed.
    full_question: str         # The same question, but it makes sense alone.
    history: list[dict]        # Earlier questions and answers in this chat.
    started: float
    answer_id: str             # Like a receipt number, so a thumb can name the answer it is about.
    route: str                 # data, rules or refuse
    rules: list[Rule]
    tries: list[dict]          # Each SQL try, with its error if it failed.
    result: QueryResult | None
    missing: str
    answer: str
    reviews: list[str]         # One for each review: the problem, or empty if it passed.
    warning: str               # Shown to the user when the review did not pass.
    models: list[str]          # Which AI model each agent used.


class Team:
    """ask, db_file and log_file can be replaced, so tests need no AI or real data."""

    def __init__(self, ask=ask_ai, db_file: Path = DB_FILE, log_file: Path = LOG_FILE):
        load_dotenv(ENV_FILE)  # LangSmith must know its settings before the first question.
        self.ask, self.db_file, self.log_file = ask, db_file, log_file
        self.graph = self.build_graph()

    def planner(self, state: State) -> State:
        instructions, message = prompts.PLANNER, state["question"]
        if state.get("history"):
            instructions += prompts.PLANNER_MEMORY
            message = (f"# Earlier chat\n{json.dumps(state['history'], ensure_ascii=False)}\n\n"
                       f"# New question\n{state['question']}")
        plan, model = self.ask(instructions, message, prompts.Plan)
        # Without an earlier chat, there is nothing to fill in.
        rewritten = plan.full_question if state.get("history") else ""
        full_question = rewritten or state["question"]
        update = {"route": plan.route, "full_question": full_question, "models": [model]}
        if plan.route == "refuse":
            update["answer"] = plan.refusal or "Sorry, I can only help with this company's sales data."
        return update

    def librarian(self, state: State) -> State:
        rules = search_rules(state["full_question"])
        if state["route"] == "data" and CALENDAR not in [rule.name for rule in rules]:
            # Most data questions have dates, so never leave this rule to the search.
            rules = rules + [rule for rule in load_rules() if rule.name == CALENDAR]
        return {"rules": rules}

    def analyst(self, state: State) -> State:
        tries = state.get("tries", [])
        message = self.facts(state)
        if tries:
            message += f"\n\n# Earlier tries that failed\n{json.dumps(tries)}"
        draft, model = self.ask(prompts.ANALYST, message, prompts.SqlDraft)
        update = {"models": state["models"] + [model]}
        if not draft.sql.strip():
            return update | {"missing": draft.missing or "The data cannot answer this question."}
        try:
            result = run_safe_query(draft.sql, self.db_file)
        except (UnsafeQueryError, duckdb.Error) as error:
            return update | {"tries": tries + [{"sql": draft.sql, "error": str(error)}]}
        return update | {"tries": tries + [{"sql": result.sql, "error": None}], "result": result}

    def writer(self, state: State) -> State:
        result = state.get("result")
        if state["route"] == "data" and not result and not state.get("missing"):
            return {"answer": NO_ANSWER}  # Every try failed, so do not let the AI guess.
        message = self.facts(state)
        if state.get("reviews"):
            message += (f"\n\n# Your last answer\n{state['answer']}"
                        f"\n\n# Problem found by the reviewer\n{state['reviews'][-1]}")
        answer, model = self.ask(prompts.WRITER, message)
        return {"answer": answer, "models": state["models"] + [model]}

    def reviewer(self, state: State) -> State:
        facts, models, warning = self.facts(state), state["models"], ""
        result = state.get("result")
        unknown = unknown_numbers(state["answer"], facts, len(result.rows) if result else 0)
        if unknown:
            problem = f"These numbers are not in the facts: {', '.join(unknown)}"
        else:
            try:
                message = f"{facts}\n\n# Answer to check\n{state['answer']}"
                review, model = self.ask(prompts.REVIEWER, message, prompts.Review)
            except AIServiceError:
                return {"warning": NOT_CHECKED}
            problem = "" if review.ok else review.problem or "The answer does not match the facts."
            models = models + [model]
        reviews = state.get("reviews", []) + [problem]
        if problem and len(reviews) >= MAX_WRITER_TRIES:
            warning = f"This answer may be wrong. {problem}"
        return {"reviews": reviews, "warning": warning, "models": models}

    def finish(self, state: State) -> State:
        result = state.get("result")
        save_log({
            "answer_id": state["answer_id"],
            "question": state["question"],
            "full_question": state.get("full_question"),
            "route": state.get("route"),
            "rules": [rule.name for rule in state.get("rules", [])],
            "sql_tries": state.get("tries", []),
            "rows": len(result.rows) if result else None,
            "answer": state["answer"],
            "reviews": state.get("reviews", []),
            "warning": state.get("warning", ""),
            "models": state.get("models", []),
            "seconds": round(time.time() - state["started"], 1),
        }, self.log_file)
        if state.get("route") == "refuse" or state["answer"] in (NO_ANSWER, AI_BUSY):
            return {}
        remembered = {"question": state["full_question"], "answer": state["answer"]}
        return {"history": (state.get("history", []) + [remembered])[-REMEMBERED_QUESTIONS:]}

    def facts(self, state: State) -> str:
        """Everything known so far. The Analyst, Writer and Reviewer all read this."""
        rules = "\n\n".join(rule.text for rule in state["rules"])
        text = (f"# Question\n{state['full_question']}\n\n# Company rules\n{rules}\n\n"
                f"# Dates in the data\n{describe_dates(self.db_file)}\n\n"
                f"# Names in the data\n{describe_values(self.db_file)}")
        result = state.get("result")
        if result:
            table = {"columns": result.columns, "rows": result.rows, "more_rows": result.more_rows}
            text += f"\n\n# SQL used\n{result.sql}\n\n# Query result\n{json.dumps(table, default=str)}"
        if state.get("missing"):
            text += f"\n\n# What is missing\n{state['missing']}"
        return text

    def build_graph(self):
        graph = StateGraph(State)
        for step in (self.planner, self.librarian, self.analyst, self.writer,
                     self.reviewer, self.finish):
            graph.add_node(step.__name__, step)
        graph.add_edge(START, "planner")
        graph.add_conditional_edges("planner", after_planner, ["librarian", "finish"])
        graph.add_conditional_edges("librarian", after_librarian, ["analyst", "writer"])
        graph.add_conditional_edges("analyst", after_analyst, ["analyst", "writer"])
        graph.add_conditional_edges("writer", after_writer, ["reviewer", "finish"])
        graph.add_conditional_edges("reviewer", after_reviewer, ["writer", "finish"])
        graph.add_edge("finish", END)
        # The chat memory. It may only save and load our own two data types.
        our_types = [(kind.__module__, kind.__name__) for kind in (Rule, QueryResult)]
        memory = InMemorySaver(serde=JsonPlusSerializer(allowed_msgpack_modules=our_types))
        return graph.compile(checkpointer=memory)

    def answer(self, question: str, chat_id: str = "default") -> State:
        # Everything except the history starts empty for each new question.
        start = {"question": question, "full_question": question, "started": time.time(),
                 "answer_id": str(uuid4()),
                 "route": "", "rules": [], "tries": [], "result": None, "missing": "",
                 "answer": "", "reviews": [], "warning": "", "models": []}
        chat = {"configurable": {"thread_id": chat_id}}
        state = start
        try:
            for state in self.graph.stream(start, chat, stream_mode="values"):
                pass  # Keeps the newest notebook, even if the AI stops working halfway.
        except AIServiceError as error:
            state = state | {"answer": AI_BUSY}
            self.finish(state)
            print(f"APP_ERROR AI service problem: {error}", file=sys.stderr, flush=True)  # Online, this word rings the alarm.
        return state


# The arrows of the flowchart: each one returns the name of the next step.

def after_planner(state: State) -> str:
    return "finish" if state["route"] == "refuse" else "librarian"


def after_librarian(state: State) -> str:
    return "analyst" if state["route"] == "data" else "writer"


def after_analyst(state: State) -> str:
    finished = state.get("result") or state.get("missing")
    if finished or len(state["tries"]) >= MAX_SQL_TRIES:
        return "writer"
    return "analyst"


def after_writer(state: State) -> str:
    return "finish" if state["answer"] == NO_ANSWER else "reviewer"


def after_reviewer(state: State) -> str:
    failed = state["reviews"] and state["reviews"][-1]
    return "writer" if failed and not state["warning"] else "finish"


def show(state: State) -> None:
    print(f"\nAnswer: {state['answer']}")
    if state["warning"]:
        print(f"\nWARNING: {state['warning']}")
    if state["full_question"] != state["question"]:
        print(f"\nUnderstood as: {state['full_question']}")
    for number, sql_try in enumerate(state["tries"], start=1):
        print(f"\nSQL try {number}: {sql_try['sql']}")
        print(f"  {'Failed: ' + sql_try['error'] if sql_try['error'] else 'Worked'}")
    print(f"\nRoute: {state['route']}")
    print(f"Rules found: {', '.join(rule.title for rule in state['rules']) or 'none'}")
    print(f"Reviews: {', '.join(problem or 'passed' for problem in state['reviews']) or 'none'}")
    print(f"AI models: {', '.join(state['models'])}\n")


def main():
    """Ask one question, or start a chat when no question is given."""
    team = Team()
    try:
        if len(sys.argv) > 1:
            show(team.answer(" ".join(sys.argv[1:])))
            return
        print("Ask a question, or press Enter to stop.")
        while question := input("\nYou: ").strip():
            show(team.answer(question))
    except MissingKeyError as error:
        sys.exit(str(error))
    except (EOFError, KeyboardInterrupt):
        print()


if __name__ == "__main__":
    main()
