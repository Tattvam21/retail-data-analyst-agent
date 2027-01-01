"""Ask every question in questions.json and mark the answers.

uv run python -m evals.run_evals team     the full team of agents
uv run python -m evals.run_evals plain    one AI call, for comparison

Finished questions are saved, so after a quota error you can run it again to continue.
Add --fresh to start from zero.
"""

import argparse
import json
import os
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import duckdb
from langchain_core.callbacks import get_usage_metadata_callback
from pydantic import BaseModel, Field

from evals.marking import mark
from src.agents.llm import AIServiceError, ask_ai
from src.agents.prompts import TABLES
from src.agents.team import AI_BUSY, Team
from src.database.safe_sql import UnsafeQueryError, run_safe_query

FOLDER = Path(__file__).parent
SECONDS_PER_CALL = 5  # Wait between questions, to stay inside the free limit.


class PlainReply(BaseModel):
    refused: bool = Field(description="True if you refuse to answer.")
    answer: str = Field(description="Your answer to the user.")
    sql: str = Field("", description="One DuckDB SELECT query, if you need numbers from the data.")


PLAIN = f"""You are a helpful assistant for a retail company. Answer the user's question.
If you need numbers, write one DuckDB query. The user sees your answer and the query result.

{TABLES}The data covers 2025-10-01 to 2026-12-31.
"""


def ask_team(team: Team, chat: list[str]) -> dict:
    chat_id = str(uuid4())
    for question in chat:
        state = team.answer(question, chat_id)
        if state["answer"] == AI_BUSY:
            raise AIServiceError("The AI service is busy or the quota is used up.")
    return {"text": state["answer"], "tried_sql": bool(state["tries"]),
            "refused": state["route"] == "refuse", "warning": state["warning"],
            "sql": [sql_try["sql"] for sql_try in state["tries"]],
            "rules": [rule.name for rule in state["rules"]], "calls": len(state["models"])}


def ask_plain(chat: list[str]) -> dict:
    reply, _ = ask_ai(PLAIN, chat[-1], PlainReply)  # One call, with no memory.
    text = reply.answer
    if reply.sql:
        try:
            result = run_safe_query(reply.sql)
            # A rate such as 0.1511 is also shown as 15.11, so the marking is fair.
            percents = [float(c) * 100 for row in result.rows for c in row
                        if not isinstance(c, str) and hasattr(c, "__float__") and 0 < c < 1]
            text += f"\n{result.rows} {percents or ''}"
        except (UnsafeQueryError, duckdb.Error) as error:
            text += f"\nThe query failed: {error}"
    return {"text": text, "tried_sql": bool(reply.sql), "refused": reply.refused,
            "warning": "", "sql": [reply.sql] if reply.sql else [], "rules": [], "calls": 1}


def save(file: Path, model: str, results: dict) -> None:
    content = {"model": model, "results": results}
    file.write_text(json.dumps(content, indent=1, ensure_ascii=False, default=str) + "\n")


def show_score(results: dict, questions: list[dict]) -> None:
    done = [results[q["id"]] | {"kind": q["kind"]} for q in questions if q["id"] in results]
    if not done:
        return
    print(f"\n{'Kind':<12}Right")
    for kind in dict.fromkeys(item["kind"] for item in done):
        group = [item for item in done if item["kind"] == kind]
        print(f"{kind:<12}{sum(not item['problem'] for item in group)} of {len(group)}")
    print(f"{'ALL':<12}{sum(not item['problem'] for item in done)} of {len(done)}")
    print(f"\nAverage for each question: {sum(i['seconds'] for i in done) / len(done):.1f} seconds, "
          f"{sum(i['tokens'] for i in done) / len(done):,.0f} tokens")
    if len(done) < len(questions):
        print(f"NOT FINISHED: {len(questions) - len(done)} questions are left. Run it again later.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("system", choices=["team", "plain"])
    parser.add_argument("--model", default="gemini-3.5-flash-lite")
    parser.add_argument("--fresh", action="store_true")
    options = parser.parse_args()
    # Use one model only, so the score is not a mix of two models.
    os.environ["GEMINI_MODEL"] = os.environ["GEMINI_BACKUP_MODEL"] = options.model

    questions = json.loads((FOLDER / "questions.json").read_text())
    file = FOLDER / "results" / f"{options.system}.json"
    file.parent.mkdir(exist_ok=True)
    saved = {} if options.fresh or not file.exists() else json.loads(file.read_text())
    results = saved.get("results", {})
    log_file = Path(tempfile.mkdtemp()) / "eval_log.jsonl"  # Keep the real audit log clean.
    team = Team(log_file=log_file)

    for question in questions:
        expected = run_safe_query(question["sql"]).rows if question["sql"] else []
        if question["id"] in results:
            # Mark saved answers again, in case the marking has changed.
            old = results[question["id"]]
            old["problem"] = mark(question, expected, old["text"], old["tried_sql"], old["refused"])
            continue
        started = time.time()
        try:
            with get_usage_metadata_callback() as usage:
                reply = ask_team(team, question["chat"]) if options.system == "team" \
                    else ask_plain(question["chat"])
        except AIServiceError as error:
            print(f"Stopped at {question['id']}: {str(error)[:120]}")
            break
        seconds = time.time() - started
        problem = mark(question, expected, reply["text"], reply["tried_sql"], reply["refused"])
        tokens = sum(item["total_tokens"] for item in usage.usage_metadata.values())
        results[question["id"]] = {"problem": problem, "seconds": round(seconds, 1),
                                   "tokens": tokens} | reply
        save(file, options.model, results)
        print(f"{'ok   ' if not problem else 'WRONG'} {question['id']}  {problem}", flush=True)
        calls = reply["calls"] * len(question["chat"])
        time.sleep(max(0, calls * SECONDS_PER_CALL - seconds))
    save(file, options.model, results)
    show_score(results, questions)


if __name__ == "__main__":
    main()
