## Decision Log

There were many architectural decisions we had to make while building the product:

### Trustworthiness
- **Verification round:** We use a second AI call to check the rule against the planners words and if they dont match Agnes reads the message again once. If it still doesnt match, we ask the planner.
- **AI just fills in hard-coded functions:** The AI just gives input to our coded functions, it cant make up a number or a plan itself.

### Accuracy
- **Verification round:** see above
- **Quote must appear in the source:** We check if the document contains the exact sentence that made up a rule, if we dont find it in the document, the AI reads it again. Thus, it cant make up a rule without having it grounded in the actual document.

### Extensibility
- **Rules are data:** Each rule has a fixed format, made up of general parts. Thus, its easy to create new rules, they will use our building blocks to build this new rule.

### Agent Architecture
- **One agent:** Many agents would just add more complexity, costs & latency. Our tests worked fine with a single agent.
- **Choice of AI model:** We used GPT Sol 6.2 because latency is not that big of a problem as the solver takes the longest time anyways.

### Document Handling
- **Files preprocessed by code:** We decided to split up documents into small numbered pieces instead of sending them directly to the AI, raw. This was also important because it makes it easier to find a specific sentence that we need to verify the rule.

### Client
- **Agent can be run with Langfuse CLI or through UI:** The planner can use the UI to access our agent which makes it easy for humans. We can also run large scale tests & evals via the Langfuse CLI because we uploaded all our datasets into it.

### Robustness
- **We created own test datasets:** To test more rules & cases. We also kept a holdout dataset that we never used to tune the agent. Therefore, we had a robust eval at the end to ensure we didnt overfit our agent to the provided examples.

### Observability
- **Langfuse:** We used Langfuse to evaluate the agent and see where it fails and investigate so we could fix the problems. We also had all of our datasets uploaded there & used it to run our experiments.
