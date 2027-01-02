"""The backend. It gives the team of agents a web address."""

import sys
from decimal import Decimal
from functools import lru_cache
from typing import Annotated, Any
from uuid import UUID

import sqlglot
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from src.agents.audit_log import save_log
from src.agents.llm import MissingKeyError
from src.agents.team import State, Team
from src.api.limits import KEY_REQUIRED, check_access_key, check_question_limit
from src.model.return_points import UnknownFactError, load_points, return_chance

# The documentation pages are only for the laptop, not for the public address.
pages = {"docs_url": None, "redoc_url": None, "openapi_url": None} if KEY_REQUIRED else {}
app = FastAPI(title="Retail Data Analyst Agent", **pages)


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    chat_id: UUID  # Questions with the same id belong to the same chat.


class RuleUsed(BaseModel):
    title: str
    text: str


class SqlTry(BaseModel):
    sql: str
    error: str | None


class Reply(BaseModel):
    answer_id: UUID
    answer: str
    warning: str
    understood_as: str
    columns: list[str]
    rows: list[list[Any]]
    more_rows: bool
    sql_tries: list[SqlTry]
    rules: list[RuleUsed]


class Feedback(BaseModel):
    answer_id: UUID
    liked: bool | None  # None means that the user took the thumb back.


class Order(BaseModel):
    """The facts that are known when an order is placed."""
    product: str = Field(max_length=100)
    region: str = Field(max_length=100)
    segment: str = Field(max_length=100)
    unit_price: float = Field(gt=0, allow_inf_nan=False)
    quantity: int = Field(ge=1)


class ReturnRisk(BaseModel):
    chance: float  # From 0 to 1, that this order will be returned.
    usual_chance: float  # The same for an average order, to compare.


@lru_cache
def get_team() -> Team:
    """One team for the whole app, so it can remember every chat."""
    return Team()


def make_reply(state: State) -> Reply:
    result = state["result"]
    rows = result.rows if result else []
    return Reply(
        answer_id=state["answer_id"],
        answer=state["answer"],
        warning=state["warning"],
        understood_as=state["full_question"],
        columns=result.columns if result else [],
        # JSON has no Decimal type, so money is sent as a normal number.
        rows=[[float(v) if isinstance(v, Decimal) else v for v in row] for row in rows],
        more_rows=result.more_rows if result else False,
        sql_tries=[SqlTry(sql=tidy(t["sql"]), error=t["error"]) for t in state["tries"]],
        rules=[RuleUsed(title=rule.title, text=rule.text) for rule in state["rules"]],
    )


def tidy(sql: str) -> str:
    """Put the SQL on several lines, so it is easier to read."""
    try:
        return sqlglot.parse_one(sql, dialect="duckdb").sql(dialect="duckdb", pretty=True)
    except sqlglot.errors.SqlglotError:
        return sql


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


# The key is checked first, so strangers cannot use up the question limit.
@app.post("/ask", dependencies=[Depends(check_access_key), Depends(check_question_limit)])
def ask(body: Question, team: Annotated[Team, Depends(get_team)]) -> Reply:
    try:
        return make_reply(team.answer(body.question, chat_id=str(body.chat_id)))
    except MissingKeyError as error:
        print(f"APP_ERROR {error}", file=sys.stderr, flush=True)
        raise HTTPException(status_code=503, detail=str(error)) from error


# Each click is a new line in the audit log. Old lines are never changed, and the newest thumb counts.
@app.post("/feedback", status_code=204, dependencies=[Depends(check_access_key)])
def give_feedback(feedback: Feedback, team: Annotated[Team, Depends(get_team)]) -> None:
    save_log({"feedback_on": str(feedback.answer_id), "liked": feedback.liked}, team.log_file)


# This uses no AI calls, so it needs the key but does not use up the question limit.
@app.post("/predict/return-risk", dependencies=[Depends(check_access_key)])
def predict_return_risk(order: Order) -> ReturnRisk:
    try:
        chance = return_chance(order.model_dump())
    except UnknownFactError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return ReturnRisk(chance=round(chance, 4), usual_chance=round(load_points()["usual_chance"], 4))
