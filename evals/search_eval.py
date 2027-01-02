"""Measure how often each kind of rules search finds the right rule. Uses no AI calls.

uv run python -m evals.search_eval
"""

from src.retrieval.rules_search import get_rules_search

CASES = [
    ("I lost my bill, can I still bring it back?", "returns_policy"),
    ("My earbuds stopped working after I opened them", "returns_policy"),
    ("How many days do I have to change my mind about a purchase?", "returns_policy"),
    ("I bought headphones three weeks ago. Can I still return them?", "returns_policy"),
    ("Will the money go back on my card?", "refunds"),
    ("How long does a refund take?", "refunds"),
    ("Which months are in the third quarter?", "fiscal_calendar"),
    ("When does our business year begin?", "fiscal_calendar"),
    ("Compare Q3 and Q4", "fiscal_calendar"),
    ("Which city had the highest net sales in FY26?", "fiscal_calendar"),
    ("What are our top 3 products by net sales in FY26?", "fiscal_calendar"),
    ("What share of orders come back?", "return_rate"),
    ("Percentage of smartphones sent back", "return_rate"),
    ("Which product has the highest return rate?", "return_rate"),
    ("How do we work out sales after returns?", "net_sales"),
    ("What were net sales in December 2025?", "net_sales"),
    ("Total sales including returned orders", "gross_sales"),
    ("Sales before taking off anything that came back", "gross_sales"),
    ("What is our AOV in Pune?", "average_order_value"),
    ("Average spend per order", "average_order_value"),
    ("What is this shop about?", "about_the_shop"),
    ("What does this company do?", "about_the_shop"),
    ("What can you help me with?", "about_the_shop"),
]


def main():
    search = get_rules_search()
    ways = {"meaning only": search.by_meaning, "words only": search.by_words,
            "combined": lambda question: [rule.name for rule in search.search(question, len(search.names))]}
    print(f"{'Search':<15}First place   Top 3   (out of {len(CASES)})")
    for name, way in ways.items():
        rankings = [(way(question), rule) for question, rule in CASES]
        first = sum(ranking[:1] == [rule] for ranking, rule in rankings)
        top_3 = sum(rule in ranking[:3] for ranking, rule in rankings)
        print(f"{name:<15}{first:<14}{top_3}")


if __name__ == "__main__":
    main()
