# CSEE x Spherecast: Can Your AI Manage a Supply Chain with All Its Rules?

Every consumer goods company plans by its own set of complex rules. One brand keeps 45 days of safety stock for everything it sources from Thailand, but only 20 days for everything else. Another orders from its main supplier on a strict schedule every two weeks. When a product is about to run out, it reorders at once, because lost sales cost more than an extra order. A third must find new suppliers when a poor harvest limits what its main supplier can deliver.

These rules, which we call constraints, decide what is purchased, when and from which supplier. Yet they live in emails, PDFs, spreadsheets and people's heads, where planning software cannot use them. Planners correct the software's suggestions by hand, week after week.

This is where AI creates value: it can read a rule the way a planner would say it, turn it into something a planning system can execute, and show what it changes. But that is only useful if it can be trusted. A misunderstood rule buys the wrong goods with real money, so an honest "I cannot do this" is worth more than a confident mistake.

At Spherecast, we call this capability Agnes: an AI Supply Chain Manager that models a whole company and its operations, and learns how each company works. In this challenge, you build the part of Agnes that learns new business rules. Any planner should be able to teach Agnes a rule in plain language, and Agnes should apply it without a developer writing code for it.

There is no single correct architecture. There are, however, correct and incorrect plans, and the final test measures them.

## Target Group

- Students and engineers who want to build reliable AI systems
- People with knowledge of LLMs, agentic workflows, structured outputs, evaluation, software architecture, data modeling or optimization
- Teams that enjoy open-ended, real-world problems

No supply chain knowledge is required. The starter kit explains every term you need.

## Core Challenge

- **Understand** a business rule written in plain language or hidden in a document
- **Represent** it as data, built from general parts that combine in new ways
- **Check** it against the data and against all rules that are already active
- **Apply** it, so that the purchase plan obeys the rule at the lowest cost
- **Explain** what changed in the plan, and which rule caused it
- **Recognize limits:** ask when a rule is unclear or conflicts with another, and decline when it cannot be supported
- **Handle imperfect data:** notice when a rule depends on a missing or wrong value, and report it instead of guessing

## Example

A planner writes: *"Keep 45 days of safety stock for products from Thailand, and 20 days for all others."*

1. The system turns the sentence into a rule entry, for example:

   ```json
   {
     "type": "safety_stock",
     "scope": { "supplier.country": "Thailand" },
     "days": 45,
     "otherwise_days": 20
   }
   ```

2. The system checks the rule against the data and finds two problems. One product has a supplier in Thailand and another in Germany, so the system asks which value applies. One supplier has no country in the data, so the system reports the gap and does not guess.
3. The planner answers, adds the missing country and approves the rule.
4. The planning program calculates a new purchase plan.
5. The system explains the difference: which orders changed, by how much, at what cost and because of which rule.

The JSON is only an illustration. How you represent rules is the central design decision of this challenge.

## The Application to Be Built

An AI system that learns business rules from a planner and applies them to the purchase plan.

*(Diagram on the challenge page: "From a new rule to a new plan")*

## Levels of Difficulty

The rules have five levels. We do not expect any team to solve every case of level 5.

| Level | What makes it difficult | Example |
|---|---|---|
| 1. Simple | One rule for a group of products | Keep 30 days of safety stock for all drinks. |
| 2. Combined | Conditions, timing and exceptions | Order from Supplier A only every second week, starting in week 1, except for products with less than 10 days of stock. |
| 3. Documents | The rule is part of a long text | A long email thread or policy PDF in which one sentence matters. |
| 4. Difficult cases | Conflicting, unclear, impossible, or based on missing data | Never hold more than 14 days of stock, while a 45-day safety stock is active. |
| 5. New concept | Needs something the data does not contain | A poor coconut harvest limits Supplier C to 3,000 units of coconut products this quarter. Buy the rest elsewhere, even at a higher price. |

## Ground Rules

- **Rules are data.** The AI saves each rule as a data entry, such as JSON. Code that you wrote before the test reads the entry and applies it. The AI may not write and run new code for a rule, but it may look up data with read-only queries.
- **Rules stay active.** A later rule can conflict with, replace or remove an earlier one. It replaces an earlier rule only if the planner says so. If both cannot hold, the system asks.
- **Results are reproducible.** The same saved rules and the same data always give the same plan.
- **Nothing goes live without approval.** The system proposes a rule and waits until the planner approves it. In the final test, the test script plays the planner and approves each proposed rule.
- **No code changes during the final test.** This applies to you and to your AI.

## Imperfect Data

Like real company data, the dataset has gaps and errors. For example, a supplier has no country, or a lead time is missing. We do not list them: finding them is part of the challenge.

- When a rule depends on a missing or wrong value, the system must say so. It must not guess or silently skip the value.
- The system can ask the planner, or create an alert so that someone fixes the data.
- A gap that no active rule needs does not stop the plan.

## Bonus Tracks

The core challenge comes first. If you have time left, choose one bonus track. Both are optional.

### A. Find the Rules Nobody Wrote Down

Planners often do not state a rule. They only change or reject the software's suggestions, week after week. We supply a log of past suggestions and what planners did with them.

- Find patterns in these changes, for example "planners always cancel orders from Supplier A in August".
- Propose them as new rules, with the evidence, and let the planner approve or reject them.
- Never activate a rule that the system found by itself without approval.

### B. From an External Signal to a New Rule

Some rules start outside the company. For example, a news item reports a poor sugar harvest.

- The system notices the risk and warns the planner.
- It drafts inquiries to other suppliers.
- It reads their answers and finds their constraints, for example "at most 100 tonnes per month".
- It proposes these constraints as new rules, and the planner approves them.

We supply news items and one prepared reply from each supplier, so you do not depend on live sources. Your system writes inquiries as drafts and shows them to the planner. It must not send emails to real addresses. Instead of waiting for an answer, it reads the supplier's prepared reply.

## Data Provided

All data is invented for this challenge. You receive a starter kit with five parts.

- **Dataset:** one SQLite file with an ERD, including gaps and errors as in real data
- **Planning program:** a small Python program with the open-source solver CP-SAT. It calculates what to order, from which supplier, when and how much, at the lowest cost. It knows only the basic plan and no custom rules.
- **Example rules:** about 15 rules from all five levels, each with its expected result
- **Interface and test script:** the fixed input and output format of the final test, and a script that runs your system on the example rules
- **README:** the data model, how the basic plan works, and the definitions of the terms

For the bonus tracks, the kit also contains a log of past suggestions with the planners' changes, and a set of news items and supplier emails.

## Technology Setup

- The challenge is technologically agnostic: use any models, frameworks, orchestration patterns and hosting stack
- You may extend or rewrite the planning program, or replace its solver
- Coding agents are allowed, but every team member must understand and be able to explain the code
- The only fixed point is the interface of the final test
- External data is not needed for the core challenge. For bonus track B, you may use real sources in addition to ours.

## Final Test

We run your final code on rules that it has not seen. For each rule, your system returns a plan with an explanation, a question, or a decline. We check whether the plan obeys all active rules and how close its cost is to our reference. Different plans can be equally good, so we do not compare them line by line.

| Your system | Result |
|---|---|
| Applies the rule correctly | Full points |
| Asks about an unclear or conflicting rule, reports missing data, or declines an impossible rule | Full points |
| Asks or declines, although the rule is clear and possible | No points |
| Returns a wrong plan as if it were correct | Points deducted |

The bonus tracks are not part of the final test.

## Deliverables

- A working prototype that runs through the interface of the final test and has a simple way to talk to it, such as a chat
- Your own evaluation: how you tested your AI, the results per level, typical cost and response time per rule, and the failures you know about
- A one-page decision log: your main decisions, the alternatives you rejected, and why
- A presentation, which also shows your bonus track if you chose one

## Judging Emphasis

| Criterion | What we look for | Weight |
|---|---|---|
| Results on the unseen rules | Correct plans, questions and declines in the final test | 40% |
| Design and extensibility | General parts that combine, and little effort to support a new concept | 25% |
| Trustworthiness | Clear explanations, useful questions, honest declines, no invented results, data gaps reported | 20% |
| Demo | A convincing story with practical value for a planner | 15% |

A bonus track counts in design, trustworthiness and demo. A strong core solution without a bonus track can still win. UI polish is not a priority.
