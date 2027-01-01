"""Find the company rules that match a question, by meaning and by exact words."""

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import chromadb
from chromadb.config import Settings
from rank_bm25 import BM25Okapi

RULES_FOLDER = Path(__file__).parents[2] / "rules"
# Filler words say nothing about the topic, so the word search skips them.
FILLER_WORDS = set("""
a about after all an and any are as at be been before but by can could did do does
for from had has have how i if in into is it its many me more most much my no not of
on only or our should so than that the their them then there these they this those to
up was we were what when where which who why will with would you your
""".split())


@dataclass(frozen=True)
class Rule:
    name: str  # The file name, for example "fiscal_calendar".
    title: str
    text: str


def load_rules(folder: Path = RULES_FOLDER) -> list[Rule]:
    rules = []
    for file in sorted(folder.glob("*.md")):
        text = file.read_text(encoding="utf-8").strip()
        title = text.splitlines()[0].removeprefix("# ")
        rules.append(Rule(file.stem, title, text))
    return rules


def split_words(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [word for word in words if word not in FILLER_WORDS]


def combine_rankings(*rankings: list[str]) -> list[str]:
    """Reciprocal rank fusion: a high place in either list earns more points."""
    points: dict[str, float] = {}
    for ranking in rankings:
        for place, name in enumerate(ranking, start=1):
            points[name] = points.get(name, 0) + 1 / (60 + place)
    return sorted(points, key=points.get, reverse=True)


class RulesSearch:
    def __init__(self, rules: list[Rule]):
        self.rules = {rule.name: rule for rule in rules}
        self.names = list(self.rules)
        texts = [rule.text for rule in rules]

        self.bm25 = BM25Okapi([split_words(text) for text in texts])

        # Kept in memory and rebuilt at each start, so it always matches the files.
        client = chromadb.EphemeralClient(Settings(anonymized_telemetry=False))
        self.collection = client.get_or_create_collection("rules")
        self.collection.upsert(ids=self.names, documents=texts)

    def by_meaning(self, question: str) -> list[str]:
        found = self.collection.query(query_texts=[question], n_results=len(self.names))
        return found["ids"][0]

    def by_words(self, question: str) -> list[str]:
        scores = dict(zip(self.names, self.bm25.get_scores(split_words(question))))
        matches = [name for name in self.names if scores[name] > 0]
        return sorted(matches, key=scores.get, reverse=True)

    def search(self, question: str, top: int = 3) -> list[Rule]:
        ranking = combine_rankings(self.by_meaning(question), self.by_words(question))
        return [self.rules[name] for name in ranking[:top]]


@lru_cache
def get_rules_search() -> RulesSearch:
    """Build the search once, then reuse it."""
    return RulesSearch(load_rules())


def search_rules(question: str, top: int = 3) -> list[Rule]:
    return get_rules_search().search(question, top)
