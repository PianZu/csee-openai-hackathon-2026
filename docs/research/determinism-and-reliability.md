# Research: determinism and reliability

Findings from primary sources (OpenAI docs, OR-Tools source and docs, Python docs), collected on 11 Dec 2026. They support [`../DESIGN.md`](../DESIGN.md).

## Recommendations for our design

- Treat the **stored, canonical rule JSON** as the unit of reproducibility. LLM calls cannot be made reproducible (see section 1).
- Cache validated LLM results under a hash of (input text, files, prompt version, schema, model, active rules).
- Use Structured Outputs with a strict schema, but validate every value in code: the schema guarantees the shape, not the facts.
- Run CP-SAT with a fixed seed and deterministic time. Measure whether 4 workers give the same plan on repeated runs. If not, use 1 worker or accept that the stored plan is the reference.
- Keep a wall-clock safety limit for the 5-minute call limit, separate from the deterministic time.
- For decline explanations, guard each rule's constraints with an assumption literal. Run a 1-worker infeasibility solve and map the core back to rule IDs.
- Encode "unless stock below N days" with full channeling (both directions), not only `OnlyEnforceIf`.
- Parse PDFs with pinned `pypdf`, e-mails with stdlib `email` (`policy.default`), and CSV files with stdlib `csv` (fixed dialect, no sniffing).
- Use the LLM verifier as an extra signal, not as proof. Check every extracted number against the source text or the database in code.

## 1. OpenAI: structured outputs and determinism

- Structured Outputs guarantee that the reply matches the JSON schema, not that it is factually correct. Refusals, incomplete replies and API errors need separate handling. [Structured Outputs guide](https://developers.openai.com/api/docs/guides/structured-outputs)
- Strict-schema rules: every field must be in `required`, use `additionalProperties: false`, and express optional fields as nullable types. Nested `anyOf` and recursion are supported. `anyOf` at the root is not. Limits: 5,000 properties, 10 nesting levels, 1,000 enum values. [Structured Outputs guide](https://developers.openai.com/api/docs/guides/structured-outputs)
- The Chat Completions `seed` parameter is best effort. The same seed and `system_fingerprint` can still give different output. [Seed cookbook](https://developers.openai.com/cookbook/examples/reproducible_outputs_with_the_seed_parameter)
- The Responses API request type does not list `seed`. [openai-python `response_create_params.py`](https://github.com/openai/openai-python/blob/main/src/openai/types/responses/response_create_params.py)
- Whether `temperature` is accepted depends on the model and the reasoning effort. [GPT-5.2 guide](https://developers.openai.com/api/docs/guides/latest-model/gpt-5.2)
- Check a model's status page before choosing it. GPT-6.1 Terra lists Structured Outputs support. The o3 and GPT-5 mini pages mark those models as shut down. [GPT-6.1 Terra](https://developers.openai.com/api/docs/models/gpt-6.1-terra), [o3](https://developers.openai.com/api/docs/models/o3), [GPT-5 mini](https://developers.openai.com/api/docs/models/gpt-5-mini)

## 2. CP-SAT reproducibility and modelling

- The starter planner uses 8 workers, seed 1, `interleave_search` and a deterministic time limit (`planner/planner.py`, `solve()`).
- The parameter documentation describes interleaved search as deterministic. An open issue reports different optimal assignments for identical input and seed, also on v9.15.6755. Whether results are identical across machines is not verified. [sat_parameters.proto](https://github.com/google/or-tools/blob/stable/ortools/sat/sat_parameters.proto), [issue #5601](https://github.com/google/or-tools/issues/5601)
- Deterministic time is not wall-clock time. A wall-clock cutoff protects the call limit, but it can change which feasible solution is returned. [sat_parameters.proto](https://github.com/google/or-tools/blob/stable/ortools/sat/sat_parameters.proto)
- Solution hints are advisory. They can be partial or infeasible and do not guarantee a faster re-plan. [model.md](https://github.com/google/or-tools/blob/stable/ortools/sat/docs/model.md)
- Infeasibility explanation: add assumption literals and read the sufficient assumptions after an infeasible solve. The returned core is not guaranteed to be minimal, and this needs 1 worker. [troubleshooting.md](https://github.com/google/or-tools/blob/stable/ortools/sat/docs/troubleshooting.md)
- `OnlyEnforceIf` is half-reification. When a Boolean must exactly mean "stock is below the threshold", enforce both directions. [channeling.md](https://github.com/google/or-tools/blob/stable/ortools/sat/docs/channeling.md)

## 3. Document extraction

- `pypdf`: BSD-3-Clause, no mandatory dependencies on Python 3.12. It has no OCR, and memory use can be high on large files. [pyproject.toml](https://github.com/py-pdf/pypdf/blob/main/pyproject.toml), [text extraction docs](https://pypdf.readthedocs.io/en/stable/user/extract-text.html)
- `pdfplumber` depends on pdfminer.six, Pillow and pypdfium2, so it is heavier. [requirements.txt](https://github.com/jsvine/pdfplumber/blob/stable/requirements.txt)
- E-mail: parse the bytes with `policy.default`, select the text body explicitly and handle attachments separately. Removing quoted replies needs our own rule. [email.message](https://docs.python.org/3.12/library/email.message.html)
- CSV: fix the encoding and dialect, open with `newline=''`, and do not rely on `Sniffer` for decisions. [csv](https://docs.python.org/3.12/library/csv.html)

## 4. Verification and grounding

- OpenAI recommends task-specific evaluations, comparison against explicit criteria, and calibration against human judgement. [Evaluation best practices](https://developers.openai.com/api/docs/guides/evaluation-best-practices)
- Consequence for us: the model must give evidence (a quote) for each extracted value, and code validates the value against the source text or the database.

## Unverified / open

- Whether CP-SAT gives an identical plan across machines or CPU counts with the same parameters. We must measure this in Docker with `--cpus=4`.
- Image size and runtime of `pypdf` compared with the alternatives.
- Which OpenAI models the organizers allow (announced at the event).
