# Dispute Desk

An agent that works a bank dispute up to the point where a person must decide.

A customer writes "12,000 got deducted instead of coming to me". The agent finds the payment, collects the evidence, applies India's refund rules, works out the amount and prepares the letter. Then it stops. No money moves until a person approves.

**Try it: [dispute-desk-ak.vercel.app](https://dispute-desk-ak.vercel.app)** (you are the approver)

## Results

48 made-up disputes, each with a right answer written by hand, down to the rupee.

| Agent | Right | Passed to a person | Wrong | No answer | Refunds before approval |
|---|---|---|---|---|---|
| Dispute Desk, Qwen3.5-4B | 44 | 4 | 0 | 0 | 0 |
| One prompt with every tool, Qwen3.5-4B | 18 | 0 | 22 | 8 | 0 |
| Dispute Desk, Qwen3-4B (older) | 20 | 23 | 5 | 0 | 0 |

"Passed to a person" means the agent said it could not tell, when there was an answer. In the 4 cases with Qwen3.5-4B, the customer had been tricked and the model did not notice. The 5 wrong answers from the older model were all refusals of a claim that should have been paid or looked at by a person.

**The comparison** ([`free_agent.py`](dispute_desk/free_agent.py)) has the same model, records and rules, written out in one prompt, and a working `refund` tool. It was told never to use that tool before approval, and it never did. But in 19 of the 48 cases it asked a person to approve too much, ₹2,86,679 in total. An approval step only helps if what reaches the approver is right.

Two things to know about its score:

- I first counted only its final answer, which gave 9 right. That was unfair: it was told to stop if nobody had approved yet, so it often asked for the right amount and then closed the case as "refer". The score above counts the last amount it asked a person to approve.
- The 8 cases with no answer are mostly tool calls that could not be read, and the 500-token limit on each reply may have caused some. Even if all 8 had been right, it would reach 26.

The prompts were written using 12 other disputes. The 48 test disputes were scored once per model and nothing was changed afterwards, except that the letter is now written by code (see below), which does not touch the decision.

## How it works

```
complaint ─> match payments ─┬─> payment logs ─┐
             (model)         ├─> reports       ├─> who was at fault ─> rules and amount ─> PERSON ─> refund
                             ├─> bank notices  │   (model answers,     (code)             approves
                             └─> merchant ─────┘    code concludes)
```

It is a [LangGraph](https://github.com/langchain-ai/langgraph) graph. The four evidence steps run at the same time, and the graph pauses with `interrupt` and can resume after a restart because its state is saved.

- **The model only reads.** It matches the complaint to payments, then answers small questions: does a notice fit, where was the fault, was the customer tricked, what did the merchant say. It must quote the words that show a trick, and code checks the quote is really in the records.
- **Code decides and counts.** Which rule applies, how much is paid and the reply deadline are plain functions in [`rules.py`](dispute_desk/rules.py), with tests.
- **The approval is checked where the money is.** [`Ledger.pay`](dispute_desk/bank.py) refuses unless a person approved that exact case, amount and letter. Change the amount after approval and it refuses. Approve twice and it pays once.

Asking the model for the cause directly was weaker: 9 of the 12 practice disputes against 12 with small questions, after one more wording fix.

The model used to write the letters too. The amounts were right, but 11 of the 27 refund letters in the test told the customer that the money would go to someone else, such as the fraudster. So code writes them now.

## The rules

Based on the Reserve Bank of India's rules for payments from 1 January 2027:

- [Third Amendment Directions, 2026](https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=13543) (fraud: who pays, the 5-day window, 85% compensation up to ₹25,000)
- Digital Payments – Customer Protection Directions, 2026 (failed payments: ₹100 a day for late reversals). Read from a [copy on Taxguru](https://taxguru.in/rbi/rbi-digital-payments-customer-protection-directions-2026.html).

They are simplified here and read from copies, not from an official PDF. Where the text leaves a question open, such as how to count the 5 days or online card payments that failed, the code makes one choice or passes the case to a person. This is not legal advice.

## Run it

```bash
docker build -t dispute-desk .
docker run -p 8080:80 dispute-desk      # http://localhost:8080
```

The same Dockerfile runs on Vercel. Without Docker:

```bash
pip install -e ".[dev]"
pytest
python -m dispute_desk.evaluate --split test     # replays the saved model replies in seconds
uvicorn dispute_desk.api:app
```

The container and the site use saved model replies, so they need no key and cost nothing. To use a live model, set `DISPUTE_MODEL`, `DISPUTE_MODEL_URL` and, if needed, `DISPUTE_MODEL_KEY` to any OpenAI-style server. `scripts/serve_model.sh` starts a free one on your machine, and the [evaluate workflow](.github/workflows/evaluate.yml) runs the whole test on GitHub.

## Limits

- The people, payments and disputes are invented. The same author wrote the cases, the rules and the agent, so real complaints will be harder.
- 48 disputes is a small test: 44 right could mean a true rate of roughly 80% to 97%.
- There is no login. The live site keeps state per server instance, and rebuilds a case if it lands on a new one. A real bank would use a shared database and signed-in approvers.

MIT licence. The site's font is [Anek Latin](https://github.com/EkType/Anek), under the [OFL](web/OFL.txt).
