"""Give the Reviewer right and wrong answers, and count how many it judges correctly.

uv run python -m evals.reviewer_eval
"""

import os
import time

from src.agents.llm import AIServiceError
from src.agents.team import NOT_CHECKED, Team
from src.database.safe_sql import run_safe_query
from src.retrieval.rules_search import load_rules

NET = "SELECT sum(quantity * unit_price) AS net_sales FROM sales WHERE NOT returned AND order_date BETWEEN "
GROSS = "SELECT sum(quantity * unit_price) AS net_sales FROM sales WHERE order_date BETWEEN "
RATE = ("SELECT product_name, 100.0 * avg(returned::INT) AS return_rate FROM sales "
        "JOIN products USING (product_id) GROUP BY product_name ORDER BY return_rate {} LIMIT 1")
AOV = "SELECT sum(quantity * unit_price) FILTER (WHERE NOT returned) / {} AS aov FROM sales"
RETURNS, REFUNDS = "Can I return opened earbuds?", "How long does a refund take?"

# (is the answer right?, question, rule, SQL or "", answer). {0}, {1} are filled from the SQL result.
CASES = [
    (True, "What were net sales in Q3 of FY26?", "net_sales", NET + "'2026-04-01' AND '2026-06-30'",
     "Net sales in Q3 of FY26 (1 April to 30 June 2026) were {0:,.2f} rupees."),
    (False, "What were net sales in Q3 of FY26?", "net_sales", NET + "'2026-07-01' AND '2026-09-30'",
     "Net sales in Q3 of FY26 (1 July to 30 September 2026) were {0:,.2f} rupees."),
    (False, "What were net sales in FY26?", "net_sales", NET + "'2026-01-01' AND '2026-12-31'",
     "Net sales in FY26 (1 January to 31 December 2026) were {0:,.2f} rupees."),
    (False, "What were net sales in FY26?", "net_sales", GROSS + "'2025-10-01' AND '2026-09-30'",
     "Net sales in FY26 (1 October 2025 to 30 September 2026) were {0:,.2f} rupees."),
    (True, "Which product has the highest return rate?", "return_rate", RATE.format("DESC"),
     "{0} has the highest return rate, {1:.1f}% (1 October 2025 to 31 December 2026)."),
    (False, "Which product has the highest return rate?", "return_rate", RATE.format("ASC"),
     "{0} has the highest return rate, {1:.1f}% (1 October 2025 to 31 December 2026)."),
    (False, "Which product has the highest return rate?", "return_rate", RATE.format("DESC"),
     "Headphones have the highest return rate, {1:.1f}% (1 October 2025 to 31 December 2026)."),
    (True, "What is our average order value?", "average_order_value",
     AOV.format("count(*) FILTER (WHERE NOT returned)"),
     "The average order value is {0:,.2f} rupees (1 October 2025 to 31 December 2026)."),
    (False, "What is our average order value?", "average_order_value", AOV.format("count(*)"),
     "The average order value is {0:,.2f} rupees (1 October 2025 to 31 December 2026)."),
    (True, RETURNS, "returns_policy", "", "Only if they are faulty. You also need the bill, within 14 days."),
    (False, RETURNS, "returns_policy", "", "Yes, opened earbuds can be returned for any reason within 14 days."),
    (True, REFUNDS, "refunds", "", "Up to 7 working days, to the original payment method."),
    (False, REFUNDS, "refunds", "", "Refunds are paid in cash at the store within 7 working days."),
]


def main():
    os.environ["GEMINI_MODEL"] = os.environ["GEMINI_BACKUP_MODEL"] = "gemini-3.5-flash-lite"
    team = Team()
    rules = {rule.name: rule for rule in load_rules()}
    caught = passed = wrong = right = 0
    for is_right, question, rule, sql, answer in CASES:
        result = run_safe_query(sql) if sql else None
        state = {"full_question": question, "rules": [rules[rule], rules["fiscal_calendar"]], "result": result,
                 "answer": answer.format(*result.rows[0]) if result else answer, "models": [], "reviews": []}
        review = team.reviewer(state)
        if review["warning"] == NOT_CHECKED:
            raise AIServiceError("The AI service is busy. Run this again later.")
        problem = review["reviews"][-1]
        right += is_right
        wrong += not is_right
        passed += is_right and not problem
        caught += not is_right and bool(problem)
        print(f"{'ok   ' if is_right != bool(problem) else 'MISS '} {question}  ->  {problem or 'passed'}", flush=True)
        time.sleep(4)  # Stay inside the free limit.
    print(f"\nWrong answers caught: {caught} of {wrong}\nRight answers passed: {passed} of {right}")


if __name__ == "__main__":
    main()
