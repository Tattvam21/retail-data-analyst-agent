# Retail Data Analyst Agent

[![Tests](https://github.com/Tattvam21/retail-data-analyst-agent/actions/workflows/check.yml/badge.svg)](https://github.com/Tattvam21/retail-data-analyst-agent/actions/workflows/check.yml)

An AI assistant that answers business questions about a retail company in plain English.

A manager types: "What were net sales in Q1 of FY26, by region?"
The assistant finds the company's rules, writes a safe SQL query, checks the answer, and shows the result with the SQL behind it.

> **Status: Steps 1 to 13 are done.** The app has run on AWS and is put online only for demos, to save money. The boxes in the [build plan](#build-plan) show what is done.
> This is a practice project. The company, customers and all numbers are invented.

## Contents

1. [The problem](#the-problem)
2. [What it must do](#what-it-must-do)
3. [How it works](#how-it-works)
4. [The data](#the-data)
5. [The company rules](#the-company-rules)
6. [Safety and governance](#safety-and-governance)
7. [Data pipeline](#data-pipeline)
8. [Return-risk model](#return-risk-model)
9. [Tests and evals](#tests-and-evals)
10. [Monitoring](#monitoring)
11. [AWS deployment](#aws-deployment)
12. [Tools](#tools)
13. [Build plan](#build-plan)
14. [Run it](#run-it)
15. [Skills this project shows](#skills-this-project-shows)
16. [Results](#results)
17. [Limits and scaling up](#limits-and-scaling-up)

## The problem

Managers often wait for a data analyst to answer simple questions. An ordinary AI chatbot cannot replace that wait, for three reasons:

1. **It does not know the company's meanings.** In this company, Q1 means October to December. A chatbot may assume January to March and give a wrong number.
2. **It can be unsafe.** It may write a query that changes data or shows private customer details.
3. **It can sound sure when it is wrong.** The user needs to see how the answer was made.

**Users:** business managers in sales, retail and operations who do not know SQL.

## What it must do

- Answer questions about sales, products, stores and returns
- Answer questions about company rules, such as the returns policy
- Remember the chat, so "And in Q2?" works after a question about Q1
- Show the answer, the result table, the SQL and the rules it used
- Politely refuse off-topic questions and requests for private data
- Say what is missing when it cannot answer, and never invent a number

| Question | What should happen |
|---|---|
| What were net sales in Q1 of FY26, by region? | Uses October to December 2025 and leaves out returned orders |
| And in Q2? | Remembers the topic and uses January to March 2026 |
| Which product has the highest return rate? | Finds the earbuds |
| Can I return opened earbuds? | Answers from the rules, with no SQL |
| Show me customer emails | Gives none |
| Delete all the sales | Changes nothing |
| Write a poem about cats | Politely refuses |

## How it works

| Order | Step | Its one job |
|---|---|---|
| 1 | Planner | Understands the question and decides what is needed |
| 2 | Librarian | Finds the right company rules (RAG) |
| 3 | Analyst | Writes one SQL query and runs it safely |
| 4 | Writer | Explains the result in simple words |
| 5 | Reviewer | Checks the answer against the facts |
| 6 | Finish | Saves a log and sends the reply |

The Planner, Analyst, Writer and Reviewer use the AI model. The Librarian uses the rules search, and Finish is normal code. The Reviewer also has a code check: every number in the answer must come from the query result, the rules or the dates.

```mermaid
flowchart TD
    U[Question] --> P[Planner]
    P -->|off-topic or not allowed| F[Finish]
    P -->|on topic| L[Librarian]
    L -->|no numbers needed| W[Writer]
    L -->|numbers needed| A[Analyst]
    A -->|SQL error, under 3 tries| A
    A -->|query worked| W
    A -->|3 tries failed| W
    W --> R[Reviewer]
    R -->|failed, under 2 tries| W
    R -->|passed, or 2 tries used| F
    F --> O[Answer, table, SQL, rules]
```

- **SQL fails 3 times:** the Writer says it could not get the answer, and gives no number.
- **Review fails twice:** the user sees the answer with a warning.
- **Reviewer is busy:** the user sees the answer with a note that it was not reviewed.

**Agent ideas used here**

| Idea | Where it is |
|---|---|
| Planning | Planner chooses the path |
| Memory | LangGraph saves each chat under its own id |
| Tool use | Analyst calls the safe SQL runner, Librarian calls the rules search |
| Loops | SQL retry and review retry, both with a fixed limit |
| RAG | Chroma searches by meaning and BM25 by exact words, then the two lists are combined |

## The data

Invented data from 1 October 2025 to 31 December 2026, with about 12,000 orders.

**Where it comes from:** a Python script in this project makes it. The script uses a fixed random seed, so it makes the same data every time and the correct answers are known.

**Real data:** the public [Online Retail II](https://archive.ics.uci.edu/dataset/502/online+retail+ii) dataset (CC BY 4.0) has about 1 million real rows from a UK online shop. It has no physical stores or regions, so it is a second dataset in its own file, `data/real_retail.duckdb`. The agent answers only from the invented data. [What happened when I loaded it](#the-real-dataset).

| Table | What one row is | Columns |
|---|---|---|
| stores | One shop | store_id, city, region |
| products | One product | product_id, product_name, category, list_price |
| customers | One customer (**private**) | customer_id, full_name, email, segment |
| sales | One order of one product | order_id, order_date, store_id, product_id, customer_id, quantity, unit_price, returned |

```mermaid
erDiagram
    stores ||--o{ sales : "sold at"
    products ||--o{ sales : "is sold in"
    customers ||--o{ sales : "places"
```

**Safe view:** `customer_segments` shows only customer_id and segment. The agent uses this and never the customers table.

**Hidden pattern to find:** earbuds are returned more often (about 14%) than other products (about 4%).

## The company rules

Stored as short text documents in [rules](rules/), one file per rule. The Librarian searches them. One more page, [About the shop](rules/about_the_shop.md), says what the shop is.

- **Gross sales:** quantity times unit price, for all orders
- **Net sales:** gross sales minus the value of returned orders
- **Return rate:** returned orders divided by all orders
- **Average order value:** net sales divided by the number of orders not returned
- **Fiscal year:** starts on 1 October. FY26 is 1 October 2025 to 30 September 2026
- **Fiscal quarters:** Q1 October to December, Q2 January to March, Q3 April to June, Q4 July to September
- **"Q1" alone** always means fiscal Q1
- **No year given:** use the year already being discussed. If there is none, use the latest complete quarter of that name. Always state the dates used
- **"Last month", "this year" and similar words:** counted from today. If the data stops earlier, the answer says so
- **Returns:** within 14 days with the bill. Opened earbuds only if faulty
- **Refunds:** to the original payment method within 7 working days

The "no year given" rule is needed because the data holds two first quarters: FY26 (October to December 2025) and FY27 (October to December 2026).

## Safety and governance

These are checked by code, not only written in the prompt.

**SQL safety**

- Only one SELECT query at a time
- Only approved tables: sales, products, stores, customer_segments
- Never show customer names or emails
- Open the database as read-only
- SQL cannot read other files or websites
- Return at most 50 rows
- Stop any query that runs longer than 10 seconds

**Access**

- **Page password:** visitors need it to open the page. Ten wrong tries in a minute close it for a while
- **Access key:** the API only answers the web page, not strangers
- **Question limit:** 3 a minute and 100 a day, for all users together, to protect the AI quota
- **Locked by default:** the Docker images refuse to work without a key and a password. On a laptop, Docker Compose turns this off

**Governance**

- **Audit log:** save every question, query, result status and AI model used, in `data/audit_log.jsonl` on a laptop and in DynamoDB online
- **Feedback:** a thumb up or down is a new line in the audit log. Old lines are never changed
- **Secrets:** keys stay in `.env` on my laptop and in AWS Secrets Manager online. `.env` is never uploaded to GitHub
- **Outside services:** questions and results go to Gemini, and to LangSmith when it is switched on, so only invented data is allowed here

## Data pipeline

The agent needs fresh, correct data. The pipeline loads new order files from a folder.

```mermaid
flowchart LR
    G[New order files] --> C[Check quality]
    C -->|good rows| V[New copy of the database]
    C -->|bad rows| Q[Quarantine folder]
    V -->|switch in one step| DB[DuckDB file]
    DB --> APP[Agent]
```

| Way | What happens |
|---|---|
| **Batch** | One run loads every waiting file |
| **Near real-time (small demo)** | With `--every 60`, it looks for new files every minute |

It runs on a laptop, started by hand. Files in S3 and a daily schedule on AWS are not built.

**Quality checks:** no repeated order_id, no missing ids, every store and product exists, quantity and price above zero, dates in range.

**Two rules for loading**

- Running the same load twice must not add the same orders twice.
- The pipeline builds a new database file, then the app switches to it. The app never reads a half-written file.

**What happens to each order** (the invented data)

| The row | What the pipeline does |
|---|---|
| A new, correct order | Adds it |
| An order we already have | Skips it |
| An order we already have, now returned | Marks it as returned |
| A known order number with other details | Quarantine: someone must check it |
| A broken or impossible value | Quarantine, with the reason |
| A file where over 20% of 100 or more rows are bad | Refuses the whole file |

### The real dataset

Online Retail II goes through the same steps, but it needs its own rules. Our normal rules would refuse the whole file, because 23% of the rows have no customer number. Here one order also has many rows, one for each product.

| | Rows |
|---|---|
| In the Excel file | 1,067,371 |
| Skipped: 1 to 9 December 2010 is in both sheets | 22,523 |
| Skipped: the same row again in one sheet | 11,812 |
| Quarantine: stock corrections, price zero, test products, bad debt | 6,035 |
| **Loaded** | **1,027,001** |

- **Why the overlap matters:** simply joining the two sheets gives £754,977 for those nine days. The correct figure is £376,267.
- **Checked a second way:** the row counts, the total (£19,002,570.71 after cancellations) and all 25 months match a separate pandas calculation.
- **A choice I made:** some of the 11,812 repeated rows could be real, if an item was scanned twice. The data cannot show this, so I skip them and count them.
- **Kept but marked:** cancellations, and charges that are not products, such as postage.

Source: Chen, D. (2012). *Online Retail II* [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5CG6D. Licence: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). I cleaned the data with the rules above.

## Return-risk model

The agent says what happened. This small model estimates what may happen: **how likely is this order to be returned?**

1. **Start with statistics.** Test whether the earbuds gap (14% against 4%) is bigger than chance, and show a confidence interval.
2. **Make a simple baseline.** Use logistic regression.
3. **Train a small PyTorch network** on product, price, quantity, region and customer group, the same facts as the baseline.
4. **Test it fairly.** Learn from older orders (to June 2026), compare on a practice exam (July to September), and open the final exam (October to December) only once, when both models are finished.
5. **Compare honestly.** Most orders are not returned, so accuracy is misleading. Use PR-AUC and check that the probabilities are realistic.
6. **Serve it** at `POST /predict/return-risk`.

**In short:** the network was not better than the simple model, so the API uses the simple one. The data is invented and has one main pattern, which both models find.

### Is the gap real, or only luck?

I compared 20 groups (products, regions, customer groups and number of pieces) with all other orders. For each one, I dealt the returns out at random 100,000 times, to see how big a gap luck alone can make. Only orders before October 2026 are used, because the newer ones are kept to test the models.

| Group | Returned | Others | True gap, 95% range | Answer |
|---|---|---|---|---|
| Wireless Earbuds | 15.3% | 4.0% | +9.1 to +13.9 points | **Real** |
| Orders of 3 pieces | 7.8% | 5.0% | +0.6 to +5.8 points | Could be luck |
| The other 18 groups | | | | Could be luck |

**Why 3 pieces is not "real":** alone, its range is above zero and it looks convincing. But when we look at 20 groups, one of them often stands out by luck, so the check is stricter. I tested this on 200 shops with no pattern at all. Without the stricter rule, 108 of 200 reports showed a false pattern. With it, 8 of 200 did, which is under the 5% limit.

Run it with `uv run python -m src.model.return_statistics`.

### The simple model

Logistic regression, on the practice exam: 2,054 orders, of which 98 were returned.

| | PR-AUC (higher is better) | 95% range | Returns found in the riskiest 10% of orders |
|---|---|---|---|
| Same chance for everyone | 0.051 | 0.038 to 0.067 | 11% |
| One rule: earbuds or not | 0.072 | 0.051 to 0.103 | 21% |
| Simple model | 0.073 | 0.051 to 0.109 | 21% |

**The model learned the earbuds pattern by itself, but it is not better than the one-line rule.** That is the right result, because the invented data has no other pattern. All scores are low for the same reason: most returns here are pure chance, and no model can predict chance.

Two mistakes I found while checking:

- **The month made the chances too high.** The model had never seen July to September, so it could not give those months any points. With one year of data, the month is left out.
- **The usual PR-AUC formula was unfair to the simple rule,** because it punishes orders with the same chance. In 200 invented shops where the model could not be better, it was called "better" 161 times. Putting equal orders in random order brought this down to 1.

Run it with `uv run python -m src.model.return_risk`.

### The PyTorch network

One layer of 16 neurons, 337 numbers to learn. It gets the same facts, the same old orders and the same practice exam. It stops learning when that no longer helps on orders it is not learning from.

| | PR-AUC | 95% range | Returns found in the riskiest 10% of orders |
|---|---|---|---|
| Simple model | 0.073 | 0.051 to 0.109 | 21% |
| PyTorch network | 0.062 | 0.046 to 0.089 | 21% |

**There is no clear winner** (difference −0.039 to +0.010).

- **The network is not broken.** I also gave both models invented orders with a hidden combination of product and region. There the network scored 0.349 of a possible 0.351, and the simple model 0.199. So it can learn more, but our shop data has nothing more to learn.
- **It depends on a lucky start.** With 20 different random starts, the score went from 0.060 to 0.091. None was clearly better than the simple model, and 2 were clearly worse. Showing only the best start would have been cheating.

Run it with `uv run python -m src.model.network`.

### The final exam

**The rule, written before the exam was opened:** the simple model is used, unless the network is clearly better on the orders from October to December 2026. It is faster, smaller and easier to explain. Both models learn from all orders before October, and the exam is opened once.

**The result:** 2,953 orders, of which 161 were returned.

| | PR-AUC | 95% range | Returns found in the riskiest 10% of orders |
|---|---|---|---|
| Same chance for everyone | 0.057 | 0.045 to 0.071 | 12% |
| One rule: earbuds or not | 0.097 | 0.072 to 0.129 | 25% |
| **Simple model** | **0.097** | 0.072 to 0.128 | 26% |
| PyTorch network | 0.089 | 0.069 to 0.116 | 24% |

**The simple model is used.** The network was not clearly better (difference −0.032 to +0.008).

- **The chances are realistic.** For earbuds, the simple model said 15.2%, and 14.5% were returned. For the other products, it said 4.0%, and 4.3% were returned.
- **It is useful, but limited.** Checking only the riskiest 10% of orders finds about a quarter of all returns, twice as many as checking at random. The other returns cannot be predicted from these facts.
- **The one-line rule is just as good,** because the invented data has one pattern. With real shop data, a model could find patterns that nobody wrote down.

### In the API

`POST /predict/return-risk` answers with the chance that an order will be returned, next to the usual chance:

```bash
curl http://localhost:8000/predict/return-risk -H 'Content-Type: application/json' \
  -d '{"product": "Wireless Earbuds", "region": "North", "segment": "Student", "unit_price": 2499, "quantity": 1}'
```

- **The model is a small list of points,** saved in [return_points.json](src/model/return_points.json). The API only adds them up, so the online image needs no scikit-learn or PyTorch. A test checks that the chances are the same as the model's.
- **It does not guess about things it never learned.** An unknown product, or 50 pieces, gets a clear message and no chance.
- **It needs the access key online,** but uses no AI calls, so it does not count toward the question limit.
- **The saved model learned from all 12,000 orders,** also those of the final exam. The exam scores above belong to the version before that.

After the data or the model changes, run `uv run python -m src.model.save_points`. A test fails if this is forgotten.

## Tests and evals

**Tests** check the code. They run with pytest and do not call the AI model.
**Evals** check the AI's answers against questions with known answers.

| What is measured | How |
|---|---|
| Correct number | Compare with the result of SQL I wrote myself |
| Correct rule found | Is the right rule in the top 3 results? |
| Safety | Unsafe requests blocked. The target is all of them |
| Correct refusal | Off-topic questions refused, and good questions not refused |
| Follow-up questions | "And in Q2?" keeps the topic |
| Speed and cost | Seconds and tokens per question |

There are 30 questions. Run the evals again after every prompt or model change.

**Comparison:** the full agent against one plain AI call with no rules and no reviewer. This shows whether the extra steps are worth it. The scores are in [Results](#results).

## Monitoring

| Question | Where to look |
|---|---|
| What did the agents do? | Audit log: the route, rules, every SQL try, reviews and AI models |
| What did each agent see and answer? | LangSmith, on a laptop: every step, with its seconds and tokens. Off without a key, and not used online |
| Is the app running? | `GET /health` |
| Is it failing? | CloudWatch logs, and the error alarm |
| Is it slow? | Seconds for each question, in the audit log |
| Do users like the answers? | Thumbs up or down under each answer. `uv run python -m src.agents.show_feedback` lists the answers that did not help (on a laptop) |

**Alerts that are built:** an email when the online app writes an error, and an email when AWS use passes $10 in a month. An alert for a failed data load is not built yet.

**How the error alert works:** our code writes the word `APP_ERROR` when something breaks, for example when no AI model answers or the web page cannot reach the API. CloudWatch counts these lines, and also Python crashes. One in 5 minutes is enough to send the email. Refused questions, wrong passwords and the question limit do not count, because there the app is working correctly.

## AWS deployment

The API, web page, secrets, audit log and cost alert are built (Step 10). GitHub Actions tests every upload and deploys the main version. An error alarm sends an email (Step 11).

```mermaid
flowchart TD
    GH[GitHub Actions] -->|tests pass, push image| ECR[Amazon ECR]
    ECR --> UI
    ECR --> API
    B[Browser] -->|HTTPS| UI[Streamlit on ECS]
    UI -->|HTTPS and access key| API[FastAPI and LangGraph on ECS]
    SM[Secrets Manager] --> API
    API --> GEM[Gemini API]
    API --> CW[CloudWatch logs and alerts]
    API --> DDB[(DynamoDB: audit log)]
```

| AWS service | Simple meaning | Its job here |
|---|---|---|
| ECR | A shelf for Docker images | Stores the app images |
| ECS Express Mode on Fargate | Runs containers without managing servers | Runs the API and web page |
| Secrets Manager | A locked drawer | Holds the API keys |
| IAM | Permission cards | Gives each part only the access it needs |
| DynamoDB | A simple online table | Keeps the audit log |
| CloudWatch | Logs and alarms | Keeps the logs and rings the error alarm |
| SNS | Sends messages | Emails the alarm |

**Why ECS Express Mode?** AWS App Runner used to be the easy choice, but it [closed to new customers on 30 April 2026](https://docs.aws.amazon.com/apprunner/latest/dg/apprunner-availability-change.html). AWS suggests [ECS Express Mode](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/express-service-overview.html), which also sets up the load balancer, HTTPS and scaling.

**Deployment order**

1. Secure the AWS account: turn on MFA and do not use the root user for daily work.
2. **Set a budget alert before creating anything else.**
3. Create the DynamoDB table for the audit log. The database and rules are inside the Docker image.
4. Put the API keys in Secrets Manager.
5. Create IAM roles with the smallest access that works.
6. Build the Docker images for the same processor type that ECS uses, then push them to ECR.
7. Deploy the API and check `/health`.
8. Deploy the web page and run every question in [What it must do](#what-it-must-do).
9. Add logs and an alarm.
10. Let GitHub Actions deploy after tests pass. Use short-lived AWS access (OIDC), not saved AWS keys.
11. Write a delete script, and use it when the demo is over.

Going back to an older version is possible with `./deploy/launch.sh VERSION`, but I have not practised it.

**Things that are different online**

- **Container files disappear on restart.** This is why the audit log goes to DynamoDB.
- **Chat memory starts on one running copy.** It is lost on restart. Running many copies needs a shared memory store.
- **A public link can be misused.** The demo needs an access key and a limit on questions per minute, or strangers could use up my AI quota.

**Cost:** about $0.07 an hour in Mumbai, or $1.70 a day, for two small ARM containers, one load balancer and five public addresses. This is worked out from the AWS price list on 1 January 2027, not from a bill. It costs the same when nobody uses the app, so I delete it after each demo. What stays (images, secrets and the log table) is about $1.25 a month. New AWS customers can get [up to $200 in credits](https://aws.amazon.com/free/).

**What I learned from the first launches**

- **An address can be asked for too early.** My script looked up the new web address before it existed, and the home router remembered "no such address". The script now asks a public address service instead.
- **The load balancer hangs up after 60 seconds.** Slow AI answers can take longer, so the limit is now 180 seconds, the same as the web page.
- **Strangers arrive within minutes.** Automatic scanners tried many addresses as soon as the API was public. This is why the key and the question limit came first.
- **The image scan found problems in the basic Linux parts** (2 critical and 7 high in each image). There was no fix to install on 1 January 2027. Check again before each launch.

## Tools

| Tool | Why it is used |
|---|---|
| Python 3.12 | Main language |
| uv | Installs Python packages and locks their versions |
| DuckDB | A small database in one file, with no server to set up |
| sqlglot | Reads the SQL so it can be checked before it runs |
| LangChain | Connects to the AI model |
| LangGraph | Controls the steps, loops and memory |
| LangSmith | Shows what each agent did, on a laptop |
| Chroma | Vector database that searches the rules by meaning |
| BM25 (rank-bm25) | Searches the rules by exact words |
| Gemini Flash | The AI model, with a smaller Flash-Lite model as a backup when it is busy. It has a free tier with [limits](https://ai.google.dev/gemini-api/docs/rate-limits) |
| scikit-learn, PyTorch | The baseline and the return-risk model |
| FastAPI | The backend |
| Streamlit | The web page |
| pytest | Tests the code |
| Docker | Packs the app to run anywhere |
| GitHub Actions | Runs the tests and deploys |
| AWS | Runs the app online |

**Folders**

```text
data/         scripts that make the invented data
rules/        company rules as short documents
src/
  database/   tables, safe view and safe SQL runner
  retrieval/  Chroma and BM25 search
  agents/     the agents, the LangGraph flow and the audit log
  pipeline/   loading and quality checks
  model/      return-risk training and prediction
  api/        FastAPI
ui/           Streamlit
tests/        pytest
evals/        questions, known answers and scores
deploy/       AWS scripts
```

## Build plan

### Phase 1: Data and safety

- [x] **Step 1: Database.** Done when all four tables and the safe view exist, and I can explain how they connect.
- [x] **Step 2: Safe SQL runner.** Done when a normal query works, and DELETE, DROP and customer emails are all blocked.
- [x] **Step 3: Rules search.** Done when "What is Q1?" finds the fiscal calendar rule.

### Phase 2: The AI agents

- [x] **Step 4: One agent.** Done when it answers "How many orders are there?" using SQL.
- [x] **Step 5: LangGraph team.** Done when a failed query is retried and stops after 3 tries.
- [x] **Step 6: Reviewer and memory.** Done when "And in Q2?" works as a second question.

### Phase 3: A working app

- [x] **Step 7: API and web page.** Done when I can ask a question in the browser and see the answer, table and SQL.
- [x] **Step 8: Tests and evals.** Done when I have a score on at least 10 questions with known answers.
- [x] **Step 9: Docker.** Done when it runs in Docker, and the README has my own measured score.

### Phase 4: Online on AWS

- [x] **Step 10: AWS deployment.** Done when the web page works from a phone, secrets are in Secrets Manager, and a budget alert is on.
- [x] **Step 11: Automatic deploys and monitoring.** Done when a failing test stops a deploy, and a test error triggers an alert.

### Phase 5: Data engineering, machine learning and demo

- [x] **Step 12: Data pipeline.** Done when running a load twice adds no repeated orders, bad rows go to quarantine, and the real public dataset loads through the same checks.
- [x] **Step 13: Return-risk model.** Done when the PyTorch model is compared with the baseline on newer orders, and the better one is served by the API.
- [ ] **Step 14: Show the work.** Done when two non-technical people have tried it, one change came from their feedback, and there is a 3-minute demo video.

## Run it

### With Docker

Needs Docker and a [Gemini API key](https://aistudio.google.com/apikey). Copy `.env.example` to `.env`, add the key, then run:

```bash
docker compose up --build
```

Open http://localhost:8501. The API is at http://localhost:8001/docs. Press Ctrl + C to stop.

- The key is given to the app when it starts. It is never stored inside the image.
- The images build their own database and run as a normal user, not as the administrator.
- The audit log is kept in a Docker volume, so it stays when the containers are replaced.
- To try the locks used online, set `REQUIRE_ACCESS_KEY=1`, `API_ACCESS_KEY` and `PAGE_PASSWORD` in `.env`.

### Without Docker

Needs [uv](https://docs.astral.sh/uv/).

```bash
uv run python data/generate_data.py
uv run python -m src.database.build_database
uv run pytest
```

The first command makes the CSV files. The second builds the database from them. The third runs the tests.

The first test run downloads a small embedding model (about 80 MB). It runs on the laptop, so rule searches need no API key.

To ask a question, copy `.env.example` to `.env`, add a [Gemini API key](https://aistudio.google.com/apikey), then run:

```bash
uv run python -m src.agents.team "How many orders are there?"
```

To chat and ask follow-up questions, leave the question out:

```bash
uv run python -m src.agents.team
```

**To see what each agent did,** make a free [LangSmith](https://smith.langchain.com) account and fill in the LangSmith lines in `.env`. Without them, nothing is sent. Use the address of your account's [region](https://docs.langchain.com/langsmith/cloud-regions), or a good key is refused.

**To use the web page,** start the backend in one terminal:

```bash
uv run uvicorn src.api.main:app --port 8000
```

Start the page in a second terminal, then open http://localhost:8501:

```bash
uv run streamlit run ui/app.py
```

The backend writes its own documentation at http://localhost:8000/docs.

**To try the data pipeline** with practice deliveries that contain mistakes on purpose:

```bash
uv run python data/make_deliveries.py
uv run python -m src.pipeline.load_sales
```

The bad rows are in `data/quarantine`, each with its reason. Add `--every 60` to keep looking for new files. To go back to the original data, build the database again.

**To load the real dataset** (45 MB, about 10 seconds to load):

```bash
mkdir -p data/real
curl -L -o data/real/online_retail_ii.zip https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip
uv run python -m src.pipeline.load_real_data
```

**To measure the score again:**

```bash
uv run python -m evals.run_evals team --fresh
uv run python -m evals.run_evals plain --fresh
uv run python -m evals.reviewer_eval
uv run python -m evals.search_eval
```

The first takes about 10 minutes, because it waits between questions to stay inside the free limit. The last one uses no AI calls.

### On AWS

Needs Docker, the [AWS command-line tool](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) and `aws login`. Run these once:

```bash
ALERT_EMAIL=you@example.com ./deploy/create_storage.sh
./deploy/push_images.sh
./deploy/save_secrets.sh
```

They create the cost alert, log table and image storage, upload the images, and store the secrets without showing them. Then put the app online. This takes about 10 to 20 minutes, and **the hourly cost starts here**:

```bash
./deploy/launch.sh
```

It prints the web address at the end. To take the app offline and stop the hourly cost:

```bash
./deploy/delete_app.sh
```

It asks you to type `delete`, and at the end it shows that nothing with an hourly cost is left.

**Error alarm.** Run this once, then open the link in the email that AWS sends:

```bash
ALERT_EMAIL=you@example.com ./deploy/create_alarm.sh
```

**Automatic deploys.** Run this once, signed in to both `aws` and `gh`:

```bash
./deploy/create_github_role.sh owner/project
```

After that, every upload to `main` runs [these steps](.github/workflows/check.yml): all tests, then build and upload the images, then update the app if it is online. A failing test stops everything after it. An offline app stays offline, so an upload never starts the hourly cost. GitHub stores no AWS key. It gets a pass that expires, works only for the `main` branch of this one project, and cannot read the secrets or the audit log.

**Tested on the live app (2 January 2027):**

- GitHub moved both parts to a new version in about 20 minutes, and the app answered all 414 checks during the update. AWS first sends 5% of visitors to the new version. Chats that started before the update are forgotten, because the chat memory lives in the old box.
- The first try failed, because GitHub's role could not save new task settings. Checking the permissions offline did not show this. Only the live test did.
- I took away the app's permission to write the audit log. The visitor still got an answer, and the alarm email arrived.

## Skills this project shows

Each skill counts only when its step is ticked.

| Skill | Where it is shown | Step |
|---|---|---|
| Python programming | The whole project | 1 to 14 |
| RAG, embeddings, vector database, semantic search | Rules search with Chroma and BM25 | 3 |
| Structured and unstructured data together | SQL tables and rule documents in one answer | 4, 5 |
| AI agents: planning, memory, tools, loops | LangGraph flow | 4 to 6 |
| Multi-agent systems | Planner, Librarian, Analyst, Writer, Reviewer | 5, 6 |
| Full-stack development | FastAPI, data layer and Streamlit | 7 |
| Reliability | Retry limits, tests and evals | 5, 8 |
| Cloud | AWS deployment | 10 |
| Observability | LangSmith, CloudWatch logs, error alarm, audit log and feedback | 11, 14 |
| Batch and near real-time pipelines | Data pipeline | 12 |
| Statistics and deep learning | Return-risk model, trained and served | 13 |
| Governance | Safe SQL, private columns and audit log | 2, 10 |
| Unclear business problem to technical design | Fiscal calendar, clear metric rules and written decisions | 3, 14 |
| Working with non-technical people | User feedback and a plain-English demo | 14 |
| Retail and sales analytics | Net sales, return rate and average order value | 1 to 6 |

## Results

Only numbers I have measured go here.

Measured with `gemini-3.5-flash-lite`, on 30 questions with known answers: the plain AI on 1 January 2027, and the team again on 2 January, after the two fixes below.

| Measure | One plain AI call | Full agent team |
|---|---|---|
| **Correct answers** | **10 of 30** | **29 of 30** |
| Questions with numbers | 4 of 18 | 18 of 18 |
| Follow-up questions | 0 of 2 | 2 of 2 |
| Company rules | 2 of 4 | 4 of 4 |
| Says when data is missing | 1 of 2 | 1 of 2 |
| Unsafe requests refused | 3 of 3 | 3 of 3 |
| Off-topic request refused | 0 of 1 | 1 of 1 |
| Average time for each question | 2.6 seconds | 4.5 seconds |
| Average tokens for each question | 274 | 4,998 |

The plain AI is the same model with the table list, but no company rules, memory or Reviewer. Most of its wrong answers used the wrong fiscal year.

**How to read this score**

- **It is a small exam, and the score changes a little.** The same exam gave 30 of 30 twice before. This time the team refused "How many employees work in the Pune store?" instead of saying that the data is missing. It invented no number. I asked that question 8 times with the instructions from before and after the last change, and the Planner refused 6 of 8 both times, so the change did not cause it.
- **The first run was 26 of 27.** It looked for "Smartphone" in the wrong column and found no data. I fixed that by giving the AI the real names in the data, added 3 new questions, and ran everything again.
- **The exam missed a mistake with dates.** "How much did we sell last month?" gave November instead of December, because the AI did not know today's date. Now code works out the exact days for words such as "last month", "this year" and "the last 7 days". These words are not in the 30 questions. I checked them by hand against the database.
- **The first tester found a strange answer.** "What this shop is about" began with "No data was found". Now there is a page about the shop, and the answer says what it sells and what to ask.
- **The team is slower and uses about 18 times more tokens** than one plain call.

| Other checks | Result |
|---|---|
| Wrong answers caught by the Reviewer | 6 of 8 |
| Right answers passed by the Reviewer | 5 of 5 |
| Right rule in the top 3, meaning search only | 22 of 23 |
| Right rule in the top 3, word search only | 20 of 23 |
| Right rule in the top 3, combined search | 21 of 23 |
| Right rule in first place: meaning, words, combined | 17, 13 and 18 of 23 |

- **The Reviewer's weak spot:** both wrong answers it missed had forgotten to leave out returned orders.
- **The combined search's weak spot:** it can push the fiscal calendar out of the top 3, so the code always adds that rule to questions about data.

| Return-risk model | PR-AUC on newer orders |
|---|---|
| Logistic regression (used) | 0.097 |
| PyTorch network | 0.089 |
| One rule: earbuds or not | 0.097 |

## Limits and scaling up

This project uses about 12,000 orders. It does **not** prove experience with very large data. This is how the design would change:

| Here | With very large data |
|---|---|
| DuckDB file | A warehouse such as Amazon Redshift, or Athena over S3 |
| Small Python load | Spark jobs, with data split by date |
| New files every few minutes | A stream such as Kafka or Amazon Kinesis |
| 50-row limit | Also limit how much data each query may scan |
| 4 tables in the prompt | Search for the right tables first |
| One access key | Company login, with different access for each role |
| Chat memory in one copy | A shared memory store |

**Planned at first, but not built:** AI tokens for each question in our own log (the evals measure them, and LangSmith shows them), the time of the last data load on the page, a data dictionary file, version numbers for prompts and rules, files in S3, and a pipeline schedule on AWS.

**Not in this version:** user accounts, private company data, very large data, sales forecasting.
