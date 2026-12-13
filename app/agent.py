"""Agnes: the dialogue and validation flow behind the six HTTP calls.

The model reads language (``app.understand``). Everything after that is code: names,
data gaps, conflicts with active rules, feasibility and the plan itself. A reply is a
proposal only when the solver found a plan and the final test's checker accepts it.
"""

import dataclasses
import logging
import threading
import time

from app import config, data_audit, dataset, explain, ingest, llm, understand, verify
from app.mining import discover as mining
from app.planning import model as plan_model
from app.rules import engine, kinds, resolve, schema
from app.signals import assess as news_assess
from app.signals import inquiries
from app.signals import replies as supplier_replies
from app.signals import sources as signal_sources

LOGGER = logging.getLogger(__name__)
DATA_CODES = ("missing_value", "bad_value")
# Issues the planner may settle with "apply it as written": the compiled reading is then used.
SOFT_CODES = ("ambiguous_scope",)
MAX_QUESTIONS = 2
# The final test allows 5 minutes per call; the refine solve must end well before that.
CALL_BUDGET_SECONDS = 230.0
DIAGNOSE_TIME = 12.0
DIAGNOSE_BUDGET_SECONDS = 150.0
# The shortest wall-clock limit of a diagnosis solve; with less call time left, the solve is skipped.
DIAGNOSE_MIN_SECONDS = 1.0
# StoredRule.source of a rule that came from a finding in the planner log (bonus track A).
LOG_SOURCE = "planner log: "
REPLY_SOURCE = "supplier reply: "


@dataclasses.dataclass
class Pending:
    """A proposal that waits for approval."""

    rules: list[schema.StoredRule]
    added: list[schema.StoredRule]
    removed: list[schema.StoredRule]
    notes: list[str]
    orders: list[dict]
    check: dict
    program: engine.Program


@dataclasses.dataclass
class OpenContext:
    """The open exchange: what the planner wrote and what Agnes answered."""

    history: list[dict]
    documents: list[ingest.Document]
    signature: frozenset = frozenset()
    asked: int = 0


class Agent:
    """The state of one conversation and the logic of each call."""

    def __init__(self, settings: config.Settings, client: llm.Llm | None = None):
        self.settings = settings
        self.client = client or llm.Llm(settings)
        self.lock = threading.Lock()
        self.ready = threading.Event()
        self.data = dataset.load(str(settings.db_path))
        self.findings = data_audit.audit_path(str(settings.db_path))
        self.basic_orders: list[dict] = []
        self.basic_check: dict | None = None
        self.active: list[schema.StoredRule] = []
        self.next_id = 1
        self.orders: list[dict] = []
        self.check: dict | None = None
        self.pending: Pending | None = None
        self.context: OpenContext | None = None
        self._message_started = 0.0
        self.mining = self._load_mining()
        self.rejected_findings: set[str] = set()
        self.news = self._load_news()
        self.assessments: dict[str, news_assess.Assessment] = {}
        self.replies = self._load_replies()
        self.reply_results: dict[str, supplier_replies.ReplyResult] = {}
        self.rejected_candidates: set[str] = set()
        # The planner UI (app/ui.py) may watch the steps of a call. It only records them and decides nothing.
        self.trace = None

    def _step(self, key: str, label: str, detail: str = "") -> None:
        if self.trace is not None:
            try:
                self.trace.step(key, label, detail)
            except Exception:  # noqa: BLE001 - the view must never break a call.
                LOGGER.exception("The UI trace failed")

    def _note(self, **result) -> None:
        if self.trace is not None:
            try:
                self.trace.note(**result)
            except Exception:  # noqa: BLE001 - the view must never break a call.
                LOGGER.exception("The UI trace failed")

    # Start and reset ------------------------------------------------------------------

    def start(self) -> None:
        """Solve the basic plan once. /health reports ready afterwards."""
        program = engine.compile_rules(self.data, [], self.findings)
        settings = plan_model.SolverSettings(
            workers=self.settings.solver_workers,
            deterministic_time=self.settings.basic_solver_time,
            max_seconds=self.settings.solver_max_seconds,
        )
        outcome = engine.solve(program, settings)
        if not outcome.result.has_plan:
            raise RuntimeError(f"The basic plan has no solution: {outcome.result.status}")
        self.basic_orders = outcome.result.orders
        self.basic_check = outcome.check
        LOGGER.info("Basic plan: cost %.0f in %.1f s", outcome.check["cost"], outcome.result.seconds)
        self.reset()
        self.ready.set()

    def reset(self) -> None:
        self.active = []
        self.next_id = 1
        self.orders = list(self.basic_orders)
        self.check = self.basic_check
        self.pending = None
        self.context = None
        self.rejected_findings = set()
        self.rejected_candidates = set()

    def _load_mining(self) -> mining.MiningResult | None:
        """Read the planner log once. Without a log, the finder is simply off."""
        path = self.settings.planner_log
        if path is None or not path.exists():
            return None
        try:
            result = mining.discover_file(path, self.data)
        except Exception:  # noqa: BLE001 - the bonus track must never stop the service.
            LOGGER.exception("The planner log could not be read; the finder is off")
            return None
        LOGGER.info("Planner log: %d findings, %d one-offs", len(result.discoveries), len(result.one_offs))
        return result

    def _load_news(self) -> dict[str, signal_sources.News]:
        """Read the news items once. Without the folder, the news are simply off."""
        try:
            return {news.id: news for news in signal_sources.load_news()}
        except Exception:  # noqa: BLE001 - the bonus track must never stop the service.
            LOGGER.exception("The news items could not be read")
            return {}

    def _load_replies(self) -> dict[str, signal_sources.Reply]:
        """Read the prepared supplier replies once. Without the folder, the replies are simply off."""
        try:
            return {reply.id: reply for reply in signal_sources.load_replies(self.data["suppliers"])}
        except Exception:  # noqa: BLE001 - the bonus track must never stop the service.
            LOGGER.exception("The supplier replies could not be read")
            return {}

    # Calls -------------------------------------------------------------------------------

    def plan(self) -> dict:
        return {"orders": self.orders}

    def rules(self) -> dict:
        return {
            "rules": [
                {
                    "id": stored.id,
                    "description": stored.rule.description,
                    "source_quote": stored.source_quote,
                    "approved_turn": stored.approved_turn,
                    "rule": stored.rule.model_dump(exclude_defaults=True),
                }
                for stored in self.active
            ]
        }

    def approve(self) -> dict:
        pending = self.pending
        if pending is None:
            return {"orders": self.orders, "explanation": "There is no proposal to approve. The plan did not change."}
        explanation = explain.explanation(
            self.data,
            [(stored.id, stored.rule, stored.rule.description) for stored in pending.added],
            [(stored.id, stored.rule, stored.rule.description) for stored in pending.removed],
            pending.notes,
            self.orders,
            pending.orders,
            self.check,
            pending.check,
            self._scope_products(pending),
        )
        self.active = pending.rules
        self.next_id += len(pending.added)
        self.orders = pending.orders
        self.check = pending.check
        self.pending = None
        self.context = None
        return {"orders": self.orders, "explanation": explanation}

    def _scope_products(self, pending: Pending) -> set[int] | None:
        """The products that the added and removed rules cover; None when a rule covers all."""
        products: set[int] = set()
        for stored in pending.added + pending.removed:
            compiled = pending.program.compiled.get(stored.id)
            scope = compiled.scope if compiled else {}
            if scope.get("products"):
                products |= set(scope["products"])
            elif scope.get("lanes"):
                products |= {product_id for _, product_id in scope["lanes"]}
            elif scope.get("suppliers"):
                products |= {p for (s, p) in pending.program.data["lanes"] if s in scope["suppliers"]}
            else:
                return None
        return products

    def message(self, text: str, files: list[dict]) -> dict:
        started = time.perf_counter()
        self._message_started = started
        self.pending = None
        self._step("read", "Read the message and its files", f"{len(files)} file(s)")
        documents, failed = ingest.read_files(files)
        self._note(
            documents=[
                {"name": d.name, "segments": len(d.segments), "characters": sum(len(s.text) for s in d.segments)}
                for d in documents
            ],
            failed=failed,
            earlier_documents=len(self.context.documents) if self.context else 0,
            history_turns=len(self.context.history) if self.context else 0,
        )
        if failed:
            return self._reply("question", f"I cannot read the file(s) {', '.join(failed)}. Please send them again.")
        context = self.context
        history = list(context.history) if context else []
        all_documents = (context.documents if context else []) + documents
        self._step("understand", "Turned the message into rule entries", self.settings.model)
        try:
            reading = understand.understand(
                self.client, self.data, self._active_for_model(), history, text, all_documents
            )
        except llm.LlmError as error:
            LOGGER.error("Understand failed: %s", error)
            self._note(error=str(error))
            return self._reply(
                "question", "I could not read the rule because the language model did not answer. Please send it again."
            )
        LOGGER.info("Understanding: %s", reading.model_dump_json())
        if self.trace is not None:
            self._note(model=self.settings.model, **_reading_view(reading))
        doubt = None
        if reading.outcome == "rules" and (reading.add or reading.remove_rule_ids) and self.settings.verify:
            reading, doubt = self._check_reading(reading, text, history, all_documents)
        if doubt is not None:
            reply = self._ask("question", doubt, text, history, all_documents, frozenset({("verify", doubt)}))
        elif reading.outcome == "rules" and (reading.add or reading.remove_rule_ids):
            reply = self._handle_rules(text, history, all_documents, reading)
        elif reading.outcome == "decline":
            reply = self._remember("decline", reading.reason or "I cannot express this rule.", text, history, all_documents)
        elif reading.outcome == "question":
            reply = self._ask("question", reading.reason, text, history, all_documents, frozenset())
        else:
            reply = self._ask(
                "question",
                reading.reason or "I found no rule for the purchase plan in your message. Which rule should I apply?",
                text,
                history,
                all_documents,
                frozenset(),
            )
        LOGGER.info("Reply %s after %.1f s", reply["type"], time.perf_counter() - started)
        return reply

    # Findings from the planner log (bonus track A) ------------------------------------------
    # A finding is never active by itself: propose_finding makes it an ordinary proposal, and
    # only POST /approve activates it, exactly like a rule from a message.

    def _finding(self, finding_id: str) -> mining.Discovery:
        for found in self.mining.discoveries if self.mining else []:
            if found.id == finding_id:
                return found
        raise KeyError(finding_id)

    def _finding_status(self, finding_id: str) -> str:
        source = LOG_SOURCE + finding_id
        if any(stored.source == source for stored in self.active):
            return "active"
        if self.pending is not None and any(stored.source == source for stored in self.pending.added):
            return "proposed"
        if finding_id in self.rejected_findings:
            return "rejected"
        return "new"

    def discoveries(self) -> dict:
        if self.mining is None:
            return {"available": False, "discoveries": [], "one_offs": []}
        return {
            "available": True,
            "rows": self.mining.rows,
            "changed_or_rejected": self.mining.changed_or_rejected,
            "explained": self.mining.explained,
            "discoveries": [
                {**found.model_dump(mode="json", exclude_none=True), "status": self._finding_status(found.id)}
                for found in self.mining.discoveries
            ],
            "one_offs": [one_off.model_dump(mode="json") for one_off in self.mining.one_offs],
        }

    def propose_finding(self, finding_id: str, weeks: list[int] | None = None) -> dict:
        """Run a finding through the normal pipeline. With ``weeks`` the planner settles the open question."""
        self._message_started = time.perf_counter()
        found = self._finding(finding_id)
        status = self._finding_status(finding_id)
        if status == "active":
            rule_id = next(s.id for s in self.active if s.source == LOG_SOURCE + finding_id)
            return self._reply("decline", f"This finding is already active as rule {rule_id}. Nothing changed.")
        if found.evidence.stopped:
            return self._reply(
                "decline",
                f"I found this habit in the planner log: {found.title}. But it was {mining.stopped_reason(found.evidence)}, "
                "so I do not propose it as an active rule. If it still applies, tell me in the chat.",
            )
        rule = found.rule
        if weeks and found.pattern != "pause":
            return self._reply("question", "Only the weeks of a break can be set. Please propose this finding without weeks.")
        if weeks:
            plan_weeks = set(self.data["weeks"])
            chosen = sorted(set(weeks))
            if not set(chosen) <= plan_weeks:
                outside = ", ".join(str(week) for week in chosen if week not in plan_weeks)
                return self._reply("question", f"Week(s) {outside} are not in the plan (weeks 1 to 13). Which weeks do you mean?")
            when = f"week {chosen[0]}" if len(chosen) == 1 else "weeks " + ", ".join(map(str, chosen))
            rule = rule.model_copy(
                update={
                    "weeks": schema.WeekSpec(weeks=chosen),
                    "description": (
                        f"Place no orders with {', '.join(rule.suppliers.names)} in {when} "
                        "(break seen in the planner log, weeks set by the planner)."
                    ),
                }
            )
        elif not found.affects_plan:
            return self._reply(
                "decline",
                f"I found this habit in the planner log: {found.title}. {found.note} "
                "I keep it in the list of findings, but I do not add a rule that changes nothing.",
            )
        # From here on this works like a new message: an open proposal or question is replaced.
        self.pending = None
        self.context = None
        self.rejected_findings.discard(finding_id)
        reading = understand.Understanding(
            outcome="rules",
            reason="",
            names=[],
            add=[understand.ProposedRule(description=rule.description, quote=found.evidence.summary, rule=rule)],
            remove_rule_ids=[],
        )
        message = f"Proposal from the planner log: {found.title}. {rule.description}"
        reply = self._handle_rules(message, [], [], reading, source=LOG_SOURCE + finding_id)
        lines = [f"I found this habit in the planner log: {found.title}.", f"Evidence: {found.evidence.summary}"]
        if found.question and not weeks:
            lines.append(f"Open question: {found.question}")
        reply["text"] = "\n".join(lines + [reply["text"]])
        reply["finding"] = finding_id
        return reply

    def reject_finding(self, finding_id: str) -> dict:
        found = self._finding(finding_id)
        if self._finding_status(finding_id) == "active":
            rule_id = next(s.id for s in self.active if s.source == LOG_SOURCE + finding_id)
            return self._reply(
                "decline", f"This finding is already active as rule {rule_id}. Ask me to remove rule {rule_id} instead."
            )
        if self.pending is not None and any(s.source == LOG_SOURCE + finding_id for s in self.pending.added):
            self.pending = None
        self.rejected_findings.add(finding_id)
        return {"type": "rejected", "text": f"I will not propose '{found.title}' again. No rule was changed."}

    # News and inquiry drafts (bonus track B) ---------------------------------------------------
    # Reading news changes nothing: no rule, no plan, no proposal. Drafts are never sent.

    def _news_view(self, news_id: str) -> dict:
        news = self.news[news_id]
        view = {"id": news.id, "title": news.title, "source": news.source, "text": news.text, "assessed": False}
        found = self.assessments.get(news_id)
        if found is not None:
            view.update(
                assessed=True,
                assessment=found.model_dump(mode="json", exclude={"id", "title", "source"}),
                drafts=[draft.model_dump(mode="json") for draft in inquiries.drafts(found, self.data, self.orders)],
            )
        return view

    def signal_news(self) -> dict:
        order = {"affects_plan": 0, "watch": 1, "not_relevant": 2}
        ids = sorted(
            self.news,
            key=lambda news_id: (order[self.assessments[news_id].relevance] if news_id in self.assessments else 3, news_id),
        )
        return {"news": [self._news_view(news_id) for news_id in ids]}

    def assess_news(self, news_id: str) -> dict:
        """Judge one news item (one model call, cached) and draft the inquiries it calls for."""
        news = self.news[news_id]
        if news_id not in self.assessments:
            customers = signal_sources.load_retailers(self.settings.db_path)
            try:
                self.assessments[news_id] = news_assess.Assessor(self.client, self.data, customers).assess(news)
            except llm.LlmError as error:
                LOGGER.error("Assessing the news %s failed: %s", news_id, error)
                return {"type": "question", "text": "I could not read the news item because the language model did not answer. Please try again."}
        return self._news_view(news_id)

    # Supplier replies (bonus track B) ---------------------------------------------------------
    # Like a finding: a candidate from a reply is never active by itself. propose_candidate runs
    # one candidate through the normal pipeline, and only POST /approve activates it.

    def _candidate(self, candidate_id: str) -> supplier_replies.Candidate:
        reply_id = candidate_id.split("--")[0]
        for candidate in self.reply_results[reply_id].candidates if reply_id in self.reply_results else []:
            if candidate.id == candidate_id:
                return candidate
        raise KeyError(candidate_id)

    def _candidate_status(self, candidate: supplier_replies.Candidate) -> str:
        if not candidate.proposable:
            return {"unclear": "question", "no_change": "nothing_to_do", "not_relevant": "nothing_to_do"}.get(
                candidate.statement, "nothing_to_do"
            )
        source = REPLY_SOURCE + candidate.id
        if any(stored.source == source for stored in self.active):
            return "active"
        if self.pending is not None and any(stored.source == source for stored in self.pending.added):
            return "proposed"
        if candidate.id in self.rejected_candidates:
            return "rejected"
        return "new"

    def _reply_view(self, reply_id: str) -> dict:
        reply = self.replies[reply_id]
        view = {"id": reply.id, "from": reply.sender, "subject": reply.subject, "text": reply.text, "read": False}
        result = self.reply_results.get(reply_id)
        if result is not None:
            view.update(
                read=True,
                supplier=result.supplier,
                summary=result.summary,
                candidates=[
                    {
                        **candidate.model_dump(mode="json", exclude_defaults=True),
                        "rules": [rule.model_dump(mode="json", exclude_defaults=True) for rule in candidate.rules],
                        "status": self._candidate_status(candidate),
                    }
                    for candidate in result.candidates
                ],
                useful=any(candidate.proposable or candidate.statement == "unclear" for candidate in result.candidates),
            )
        return view

    def supplier_replies(self) -> dict:
        return {"replies": [self._reply_view(reply_id) for reply_id in sorted(self.replies)]}

    def read_reply(self, reply_id: str) -> dict:
        """Find the constraints in one reply (one model call, cached). Changes no rule and no plan."""
        reply = self.replies[reply_id]
        if reply_id not in self.reply_results:
            try:
                self.reply_results[reply_id] = supplier_replies.read(self.client, reply, self.data)
            except llm.LlmError as error:
                LOGGER.error("Reading the reply %s failed: %s", reply_id, error)
                return {"type": "question", "text": "I could not read the reply because the language model did not answer. Please try again."}
        return self._reply_view(reply_id)

    def propose_candidate(self, candidate_id: str) -> dict:
        """Run one constraint of a reply through the normal pipeline as a proposal."""
        self._message_started = time.perf_counter()
        candidate = self._candidate(candidate_id)
        status = self._candidate_status(candidate)
        quote = " ".join(candidate.quote.split())
        heard = f'{candidate.supplier} replied: "{quote}"'
        if status == "question":
            return self._reply("question", f"{heard}\n{candidate.question} Tell me the answer as a message, and I will propose the rule.")
        if status == "nothing_to_do":
            return self._reply("decline", f"{heard}\nThis changes nothing in the plan, so I propose no rule.")
        if status == "active":
            rule_id = next(s.id for s in self.active if s.source == REPLY_SOURCE + candidate_id)
            return self._reply("decline", f"This is already active as rule {rule_id}. Nothing changed.")
        # From here on this works like a new message: an open proposal or question is replaced.
        self.pending = None
        self.context = None
        self.rejected_candidates.discard(candidate_id)
        reading = understand.Understanding(
            outcome="rules",
            reason="",
            names=[],
            add=[
                understand.ProposedRule(description=rule.description or candidate.description, quote=candidate.quote, rule=rule)
                for rule in candidate.rules
            ],
            remove_rule_ids=[],
        )
        message = f"Rule from the reply of {candidate.supplier}: {candidate.description}"
        reply = self._handle_rules(message, [], [], reading, source=REPLY_SOURCE + candidate_id)
        reply["text"] = f"{heard}\n{reply['text']}"
        reply["candidate"] = candidate_id
        return reply

    def reject_candidate(self, candidate_id: str) -> dict:
        candidate = self._candidate(candidate_id)
        source = REPLY_SOURCE + candidate_id
        if any(stored.source == source for stored in self.active):
            rule_id = next(s.id for s in self.active if s.source == source)
            return self._reply("decline", f"This is already active as rule {rule_id}. Ask me to remove rule {rule_id} instead.")
        if self.pending is not None and any(stored.source == source for stored in self.pending.added):
            self.pending = None
        self.rejected_candidates.add(candidate_id)
        return {"type": "rejected", "text": f"I will not propose '{candidate.description}'. No rule was changed."}

    # Steps -------------------------------------------------------------------------------

    def _sources(self, text: str, history: list[dict], documents: list) -> list[str]:
        return [text] + [turn["text"] for turn in history] + [s.text for d in documents for s in d.segments]

    def _check_reading(
        self, reading: understand.Understanding, text: str, history: list[dict], documents: list
    ) -> tuple[understand.Understanding, str | None]:
        """Verify the reading; on a mismatch read once more with the findings as feedback.

        Returns the reading to use and, when the mismatch remains, the question for the planner.
        It never asks on the first mismatch, and never again when the planner answers a question.
        """
        sources = self._sources(text, history, documents)
        active = self._active_for_model()
        self._step("verify", "Checked the reading against your words", self.settings.model)

        def review(candidate: understand.Understanding) -> tuple[list[str], list[str]]:
            missing_quotes = [p.quote for p in candidate.add if not ingest.quote_found(p.quote, sources)]
            try:
                verdict = verify.verify(
                    self.client, self.data, active, history, text, documents, candidate, self.findings, self.active
                )
            except llm.LlmError as error:
                LOGGER.warning("Verify failed, the reading is used unchecked: %s", error)
                return [], missing_quotes
            return verdict.findings(), missing_quotes

        findings, missing_quotes = review(reading)
        self._note(findings=findings, missing_quotes=missing_quotes)
        if not findings and not missing_quotes:
            return reading, None
        LOGGER.info("Verify findings: %s; quotes not found: %s", findings, missing_quotes)
        try:
            second = understand.understand(
                self.client, self.data, active, history, text, documents, verify.feedback(findings, missing_quotes)
            )
        except llm.LlmError as error:
            LOGGER.warning("Second reading failed: %s", error)
            second = None
        if second is not None and second.outcome == "rules" and (second.add or second.remove_rule_ids):
            LOGGER.info("Second reading: %s", second.model_dump_json())
            reading = second
            findings, missing_quotes = review(second)
            if self.trace is not None:
                self._note(second=_reading_view(second), second_findings=findings, second_missing_quotes=missing_quotes)
            if missing_quotes:
                LOGGER.warning("Quotes still not found verbatim: %s", missing_quotes)
        answering = self.context is not None and self.context.asked > 0
        if not findings or answering:
            return reading, None
        return reading, self._doubt_text(findings)

    @staticmethod
    def _doubt_text(findings: list[str]) -> str:
        return (
            "I am not sure that I read the rule correctly. "
            + " ".join(findings)
            + " Which reading is correct? If my reading is wrong, please state the rule again with the correct value."
        )

    def _active_for_model(self) -> list[dict]:
        return [
            {"id": stored.id, "quote": stored.source_quote, "rule": stored.rule.model_dump(exclude_defaults=True)}
            for stored in self.active
        ]

    @staticmethod
    def _reply(kind: str, text: str) -> dict:
        return {"type": kind, "text": text}

    def _remember(self, kind: str, text: str, message: str, history: list[dict], documents: list) -> dict:
        """Reply and keep the exchange, so that the next message can refer to it."""
        history = history + [{"role": "planner", "text": message}, {"role": f"agnes ({kind})", "text": text}]
        asked = self.context.asked if self.context else 0
        self.context = OpenContext(history[-6:], documents, frozenset(), asked)
        return self._reply(kind, text)

    def _ask(
        self, kind: str, text: str, message: str, history: list[dict], documents: list, signature: frozenset
    ) -> dict:
        asked = (self.context.asked if self.context else 0) + 1
        reply = self._remember(kind, text, message, history, documents)
        self.context.signature = signature
        self.context.asked = asked
        return reply

    def _handle_rules(
        self,
        message: str,
        history: list[dict],
        documents: list,
        reading: understand.Understanding,
        source: str | None = None,
    ) -> dict:
        active_ids = {stored.id for stored in self.active}
        unknown = [rule_id for rule_id in reading.remove_rule_ids if rule_id not in active_ids]
        if unknown:
            return self._ask(
                "question",
                f"I should remove rule(s) {', '.join(unknown)}, but no such rule is active. Which rule do you mean?",
                message,
                history,
                documents,
                frozenset(),
            )
        removed = [stored for stored in self.active if stored.id in reading.remove_rule_ids]
        kept = [stored for stored in self.active if stored.id not in reading.remove_rule_ids]
        added = []
        country_match = self._answered_country_match(reading) if self.context is not None else None
        for index, proposed in enumerate(reading.add):
            rule = proposed.rule.model_copy(update={"description": proposed.description or proposed.rule.description})
            countries = rule.products.supplied_from_countries or rule.products.exclude_supplied_from_countries
            if country_match and countries and rule.products.country_match is None:
                products = rule.products.model_copy(update={"country_match": country_match})
                rule = rule.model_copy(update={"products": products})
            added.append(
                schema.StoredRule(
                    id=f"R{self.next_id + index}",
                    rule=rule,
                    source_quote=proposed.quote,
                    source=source or ("file" if documents else "message"),
                    approved_turn=0,
                )
            )
        rules = kept + added
        new_ids = {stored.id for stored in added}
        names = {stored.id: stored for stored in rules}

        self._step("match", "Matched the rule to the data", "Names to ids, values checked; no model")
        try:
            program = engine.compile_rules(self.data, [(stored.id, stored.rule) for stored in rules], self.findings)
        except engine.CompileError as error:
            issues = error.reason.issues if isinstance(error.reason, resolve.ResolveError) else []
            self._note(error=str(error.reason), issues=[issue.message for issue in issues])
            if issues:
                return self._issues_reply(issues, message, history, documents, None)
            owner = "the new rule" if error.rule_id in new_ids else f"the active rule {error.rule_id}"
            return self._ask(
                "question",
                f"I cannot apply {owner}: {error.reason} Please give the missing value.",
                message,
                history,
                documents,
                frozenset({("compile", str(error))}),
            )

        notes, blocking = [], []
        for rule_id in sorted(new_ids):
            for issue in program.issues(rule_id):
                (notes if issue.code == "note" else blocking).append(issue)
        if self.trace is not None:
            self._note(
                rules=[stored.id for stored in rules],
                new=sorted(new_ids),
                scopes={rule_id: program.compiled[rule_id].scope for rule_id in sorted(new_ids)},
                notes=[issue.message for issue in notes],
                issues=[{"code": issue.code, "text": issue.message} for issue in blocking],
            )
        if blocking:
            conflict = None
            if kept and any(issue.code in DATA_CODES for issue in blocking):
                conflict = self._conflict_with_active(program, rules, new_ids, names)
            reply = self._issues_reply(blocking, message, history, documents, notes, conflict)
            if reply is not None:
                return reply
        notes = list(dict.fromkeys(issue.message for issue in notes))

        self._step("conflicts", "Checked conflicts and capacity", "Numbers, no solve")
        conflict = self._precheck(program, new_ids, names)
        self._note(checked=[stored.id for stored in rules], conflict=conflict[1] if conflict else None,
                   kind=conflict[0] if conflict else None)
        if conflict is not None:
            kind, text = conflict
            if kind == "decline":
                return self._remember(kind, text, message, history, documents)
            return self._ask(kind, text, message, history, documents, frozenset({("precheck", text)}))

        self._step("solve", "Solved the whole plan", f"CP-SAT with {len(rules)} rule(s)")
        # The main solve and the refine solve together stay within the call budget.
        settings = self._settings()
        settings.max_seconds = max(DIAGNOSE_MIN_SECONDS, min(settings.max_seconds, self._call_seconds_left()))
        outcome = engine.solve(
            program,
            settings,
            self.basic_orders,
            refine_gap=self.settings.refine_gap,
            refine_budget=self._refine_budget(),
            approved=self.orders,
            refine_deadline=time.perf_counter() + self._call_seconds_left(),
        )
        self._note(
            status=outcome.result.status,
            ok=outcome.ok,
            seconds=outcome.result.seconds,
            objective=outcome.result.objective,
            bound=outcome.result.bound,
            cost=outcome.check["cost"] if outcome.check else None,
            order_lines=len(outcome.result.orders),
            rules=[stored.id for stored in rules],
            budget=self.settings.solver_time,
        )
        if outcome.ok:
            return self._propose(rules, added, removed, notes, outcome, program)
        if outcome.result.has_plan:
            LOGGER.error("Self-check failed: %s", outcome.check)
            return self._remember(
                "decline",
                "I found a plan, but it does not pass the final check of all rules, so I do not propose it.",
                message,
                history,
                documents,
            )
        self._step("diagnose", "Looked for the rules that cannot hold together", "Short solves without one rule each")
        kind, text = self._diagnose(rules, new_ids, names, outcome.result.status)
        self._note(kind=kind, text=text)
        if kind == "decline":
            return self._remember(kind, text, message, history, documents)
        return self._ask(kind, text, message, history, documents, frozenset({("solve", text)}))

    @staticmethod
    def _answered_country_match(reading: understand.Understanding) -> str | None:
        """The country convention the planner's answer settled, if all rules that state one agree.

        One answer about how to count products with suppliers in several countries covers every rule of the request.
        """
        stated = {
            proposed.rule.products.country_match
            for proposed in reading.add
            if proposed.rule.products.supplied_from_countries and proposed.rule.products.country_match is not None
        }
        return stated.pop() if len(stated) == 1 else None

    def _issues_reply(
        self,
        issues: list[resolve.Issue],
        message: str,
        history: list[dict],
        documents: list,
        notes: list | None,
        conflict: str | None = None,
    ) -> dict | None:
        """Turn blocking issues into a question or data gap; None when the planner already settled them.

        conflict: a conflict with the active rules found at the same time; the reply names both problems.
        """
        signature = frozenset((issue.code, issue.names) for issue in issues)
        context = self.context
        repeated = context is not None and (context.signature == signature or context.asked >= MAX_QUESTIONS)
        if repeated and notes is not None and all(issue.code in SOFT_CODES for issue in issues):
            notes += [
                resolve.Issue("note", f"{issue.message} You asked me to apply the rule as written, so I included them.")
                for issue in issues
            ]
            return None
        messages = list(dict.fromkeys(issue.message for issue in issues))
        if repeated:
            return self._remember(
                "decline",
                "I still cannot apply the rule: " + " ".join(messages) + " No rule was changed.",
                message,
                history,
                documents,
            )
        if conflict is not None:
            text = f"{conflict} Also, the rule depends on data that is missing or wrong: {' '.join(messages)}"
            return self._ask("question", text, message, history, documents, signature)
        kind = "data_gap" if any(issue.code in DATA_CODES for issue in issues) else "question"
        lead = "The rule depends on data that is missing or wrong:" if kind == "data_gap" else "Before I apply the rule:"
        tail = ""
        if any(issue.code == "ambiguous_scope" for issue in issues):
            tail = " Should such a product count when at least one of its suppliers is there, or only when all are?"
        return self._ask(kind, f"{lead} {' '.join(messages)}{tail}", message, history, documents, signature)

    def _call_seconds_left(self) -> float:
        """Seconds of CALL_BUDGET_SECONDS left in this call; a call that set no start counts from now."""
        if not self._message_started:
            return CALL_BUDGET_SECONDS
        return CALL_BUDGET_SECONDS - (time.perf_counter() - self._message_started)

    def _refine_budget(self) -> float:
        """Seconds left for the refine solve, keeping the whole call well below the 5-minute limit."""
        return max(0.0, min(self.settings.refine_budget, self._call_seconds_left()))

    def _settings(self, first_solution: bool = False, deterministic_time: float | None = None) -> plan_model.SolverSettings:
        return plan_model.SolverSettings(
            workers=self.settings.solver_workers,
            deterministic_time=deterministic_time or self.settings.solver_time,
            max_seconds=self.settings.solver_max_seconds,
            first_solution=first_solution,
        )

    # Deterministic prechecks ---------------------------------------------------------------

    def _precheck(
        self, program: engine.Program, new_ids: set[str], names: dict[str, schema.StoredRule]
    ) -> tuple[str, str] | None:
        """Find conflicts that are provable without a solve: stock floors vs capacity and vs stock ceilings."""
        data = program.data
        floor_conflict = self._warehouse_floor_conflict(program, new_ids)
        if floor_conflict is not None:
            return "decline", floor_conflict
        end_floor: dict[tuple, tuple[int, str]] = {}
        start_floor: dict[tuple, tuple[int, str]] = {}
        ceiling: dict[tuple, tuple[int, str]] = {}
        for rule_id in program.order:
            for check in program.compiled[rule_id].checks:
                target = {"end_stock_min": end_floor, "start_stock_min": start_floor}.get(check["type"])
                for item in check.get("items", []) if target is not None else []:
                    key, units = tuple(item[:3]), item[3]
                    if key not in target or units > target[key][0]:
                        target[key] = (units, rule_id)
                if check["type"] == "start_stock_max_on_arrival":
                    for item in check["items"]:
                        key, units = tuple(item[:3]), item[3]
                        if key not in ceiling or units < ceiling[key][0]:
                            ceiling[key] = (units, rule_id)

        for warehouse_id, warehouse in data["warehouses"].items():
            for week in data["weeks"]:
                total, involved = 0, set()
                for product_id in data["products"]:
                    units, rule_id = end_floor.get((product_id, warehouse_id, week), (0, None))
                    total += units
                    if rule_id:
                        involved.add(rule_id)
                capacity = dataset.checker.capacity_in_week(warehouse, week)
                if total > capacity and involved & new_ids:
                    old = sorted(involved - new_ids)
                    reason = (
                        f"The minimum stock in {warehouse['name']} at the end of week {week} adds up to {total:,} "
                        f"units, but the warehouse holds at most {capacity:,} units."
                    )
                    if not old:
                        return "decline", f"I cannot apply this rule: {reason} No plan can obey it, so I decline it."
                    rules_text = "; ".join(explain.rule_text(r, names[r].rule, names[r].rule.description) for r in old)
                    return "question", (
                        f"The new rule conflicts with the active rule(s) {rules_text}. {reason} "
                        "Should I replace the active rule, or change the new one?"
                    )

        if ceiling:
            conflict = self._floor_above_ceiling(data, end_floor, start_floor, ceiling, new_ids)
            if conflict is not None:
                rule_ids, product, warehouse, floor_units, ceiling_units = conflict
                old = [r for r in rule_ids if r not in new_ids]
                rules_text = "; ".join(explain.rule_text(r, names[r].rule, names[r].rule.description) for r in rule_ids)
                lead = "The new rule conflicts with the active rule(s)" if old else "These rules contradict each other:"
                return "question", (
                    f"{lead} {rules_text}. For {product} in {warehouse}, the minimum stock ({floor_units:,} units) is "
                    f"above the maximum stock when an order arrives ({ceiling_units:,} units), so no order can arrive "
                    "and the minimum cannot be kept. Which rule should apply to these products?"
                )
        blocked = self._floor_blocked_by_order_stops(program, end_floor, start_floor, new_ids)
        if blocked is not None:
            rule_ids, product, warehouse, first, short = blocked
            old = [r for r in rule_ids if r not in new_ids]
            rules_text = "; ".join(explain.rule_text(r, names[r].rule, names[r].rule.description) for r in old or rule_ids)
            lead = "The new rule conflicts with the active rule(s)" if old else "These rules contradict each other:"
            weeks_text = ", ".join(f"week {week}: {stock:,} units" for week, stock, _ in short)
            minimum = max(units for _, _, units in short)
            arrival = f"before week {first}" if first is not None else "within the plan"
            return "question", (
                f"{lead} {rules_text}. With the order stop, no new order of {product} can arrive in {warehouse} "
                f"{arrival}. Until then its stock falls below the minimum of {minimum:,} units ({weeks_text}). "
                f"Should I keep the minimum for {product} in {warehouse} only from the first possible arrival on, "
                "replace one of the rules, or change the new one?"
            )
        return None

    @staticmethod
    def _floor_blocked_by_order_stops(
        program: engine.Program, end_floor: dict, start_floor: dict, new_ids: set[str]
    ) -> tuple | None:
        """Return a stock floor that order stops make unreachable: no order can arrive in time, stock is too low.

        Only stops without an exception count. A floor that fails even without the stops is not reported here.
        """
        data = program.data
        stops: dict[tuple, str] = {}
        for rule_id in program.order:
            for check in program.compiled[rule_id].checks:
                if check["type"] != "line_max":
                    continue
                for supplier_id, product_id, warehouse_id, week, maximum, unless_below in check["items"]:
                    if maximum == 0 and unless_below is None:
                        stops.setdefault((supplier_id, product_id, warehouse_id, week), rule_id)
        if not stops:
            return None
        baseline = None
        for product_id, product in sorted(data["products"].items()):
            for warehouse_id, warehouse in sorted(data["warehouses"].items()):
                arrivals = []
                for (supplier_id, lane_product), lane in sorted(data["lanes"].items()):
                    if lane_product != product_id or lane["lead_time_weeks"] is None:
                        continue
                    arrivals += [
                        (week + lane["lead_time_weeks"], stops.get((supplier_id, product_id, warehouse_id, week)))
                        for week in data["weeks"]
                        if dataset.line_exists(data, supplier_id, product_id, week)
                    ]
                free = min((arrival for arrival, _ in arrivals), default=None)
                stopped = min((arrival for arrival, rule_id in arrivals if rule_id is None), default=None)
                stop_rules = {
                    rule_id for arrival, rule_id in arrivals if rule_id and (stopped is None or arrival < stopped)
                }
                if free is None or (stopped is not None and stopped <= free):
                    continue
                if baseline is None:
                    baseline = dataset.checker.simulate(data, {})
                short, floor_rules = [], set()
                for week in data["weeks"]:
                    if week < free or (stopped is not None and week >= stopped):
                        continue
                    key = (product_id, warehouse_id, week)
                    for floors, stock in ((end_floor, baseline["end_stock"]), (start_floor, baseline["start_stock"])):
                        if key in floors and stock[key] < floors[key][0]:
                            short.append((week, stock[key], floors[key][0]))
                            floor_rules.add(floors[key][1])
                            break
                involved = floor_rules | stop_rules
                if short and involved & new_ids:
                    return sorted(involved), product["name"], warehouse["name"], stopped, short
        return None

    @staticmethod
    def _warehouse_floor_conflict(program: engine.Program, new_ids: set[str]) -> str | None:
        """Text of a new warehouse-wide stock floor that no plan can reach: above capacity, or before any order arrives."""
        data = program.data
        baseline = None
        for rule_id in sorted(new_ids):
            for check in program.compiled[rule_id].checks:
                if check["type"] != kinds.WAREHOUSE_STOCK_MIN:
                    continue
                products = check.get("products") or sorted(data["products"])
                arrivals = [dataset.first_arrival_week(data, product_id) for product_id in products]
                first = min((week for week in arrivals if week is not None), default=None)
                short = []
                for warehouse_id, week, units in check["items"]:
                    warehouse = data["warehouses"][warehouse_id]
                    capacity = dataset.checker.capacity_in_week(warehouse, week)
                    if units > capacity:
                        return (
                            f"I cannot apply this rule: it asks for at least {units:,} units in {warehouse['name']} at "
                            f"the end of week {week}, but the warehouse capacity is {capacity:,} units. No plan can "
                            "obey it, so I decline it; no rule was changed."
                        )
                    if first is not None and week >= first:
                        continue
                    if baseline is None:
                        baseline = dataset.checker.simulate(data, {})
                    fixed = sum(baseline["end_stock"][product_id, warehouse_id, week] for product_id in products)
                    if fixed < units:
                        short.append((warehouse["name"], week, fixed, units))
                if short:
                    weeks_text = "; ".join(
                        f"{name}, end of week {week}: at most {fixed:,} units, minimum {units:,}"
                        for name, week, fixed, units in short
                    )
                    if first is None:
                        timing = "No new order can arrive within the plan"
                    else:
                        lead = first - data["weeks"][0]
                        timing = (
                            f"The shortest lead time is {lead} week(s), so the first new order arrives in week {first}"
                        )
                    later = f" I can apply it from week {first} on if you want." if first is not None else ""
                    return (
                        f"I cannot apply this rule: {timing}. Before that, the stock comes only from the starting stock "
                        f"and the open orders, which is too little ({weeks_text}). No plan can obey it, so I decline "
                        f"it; no rule was changed.{later}"
                    )
        return None

    def _floor_above_ceiling(
        self, data: dict, end_floor: dict, start_floor: dict, ceiling: dict, new_ids: set[str]
    ) -> tuple | None:
        """Return a provable floor/ceiling conflict: no arrival is allowed, but stock without arrivals is too low."""
        baseline = dataset.checker.simulate(data, {})
        weeks = data["weeks"]
        for product_id, product in sorted(data["products"].items()):
            lead_times = [
                lane["lead_time_weeks"]
                for (_, lane_product), lane in data["lanes"].items()
                if lane_product == product_id and lane["lead_time_weeks"] is not None
            ]
            if not lead_times:
                continue
            first_arrival = weeks[0] + min(lead_times)
            for warehouse_id, warehouse in sorted(data["warehouses"].items()):
                involved = set()
                blocked = True
                floor_seen = ceiling_seen = 0
                for week in weeks:
                    if week < first_arrival:
                        continue
                    key = (product_id, warehouse_id, week)
                    if key not in ceiling:
                        blocked = False
                        break
                    bounds = [end_floor.get(key), start_floor.get(key), end_floor.get((product_id, warehouse_id, week - 1))]
                    bounds = [bound for bound in bounds if bound is not None]
                    lower = max(bounds, default=None)
                    if lower is None or lower[0] <= ceiling[key][0]:
                        blocked = False
                        break
                    involved |= {lower[1], ceiling[key][1]}
                    floor_seen, ceiling_seen = lower[0], ceiling[key][0]
                if not blocked or not involved & new_ids:
                    continue
                short = any(
                    baseline["end_stock"][product_id, warehouse_id, week] < end_floor[product_id, warehouse_id, week][0]
                    for week in weeks
                    if (product_id, warehouse_id, week) in end_floor
                )
                if short:
                    return sorted(involved), product["name"], warehouse["name"], floor_seen, ceiling_seen
        return None

    # Infeasibility diagnosis -----------------------------------------------------------------

    def _conflict_with_active(
        self, program: engine.Program, rules: list[schema.StoredRule], new_ids: set[str], names: dict
    ) -> str | None:
        """Text of a conflict between the new rules and the active rules, or None (checked despite data issues)."""
        conflict = self._precheck(program, new_ids, names)
        if conflict is not None:
            return conflict[1] if conflict[0] == "question" else None
        if self._feasible(rules) != "INFEASIBLE":
            return None
        kind, text = self._diagnose(rules, new_ids, names, "INFEASIBLE")
        return text if kind == "question" else None

    def _feasible(self, rules: list[schema.StoredRule]) -> str:
        """Status of a short feasibility solve; "UNKNOWN" without a solve when the call has no time left."""
        left = self._call_seconds_left()
        if left < DIAGNOSE_MIN_SECONDS:
            return "UNKNOWN"
        program = engine.compile_rules(self.data, [(stored.id, stored.rule) for stored in rules], self.findings)
        built = plan_model.PlanModel(program.data, program.parts())
        settings = self._settings(True, DIAGNOSE_TIME)
        settings.max_seconds = min(settings.max_seconds, left)
        return built.solve(settings, self.basic_orders).status

    def _diagnose(
        self, rules: list[schema.StoredRule], new_ids: set[str], names: dict, status: str
    ) -> tuple[str, str]:
        """Find which rules cannot hold together. Returns (reply type, text)."""
        started = time.perf_counter()
        data_rules = [s for s in rules if s.id not in new_ids and kinds.get(s.rule.kind).changes_data]
        new_rules = [s for s in rules if s.id in new_ids]
        constraint_rules = [s for s in rules if s.id not in new_ids and not kinds.get(s.rule.kind).changes_data]
        alone = self._feasible(data_rules + new_rules)
        if alone == "INFEASIBLE":
            return "decline", (
                "No purchase plan can obey the new rule with the current data (for example warehouse capacity, "
                "lead times or minimum order quantities), even without the other rules. I decline it; no rule "
                "was changed."
            )
        culprits = []
        for stored in constraint_rules:
            # Out of time: the reply names the culprits found so far, or all constraint rules.
            if (
                self._call_seconds_left() < DIAGNOSE_MIN_SECONDS
                or time.perf_counter() - started > DIAGNOSE_BUDGET_SECONDS
            ):
                break
            others = [s for s in rules if s.id != stored.id]
            if self._feasible(others) in ("OPTIMAL", "FEASIBLE"):
                culprits.append(stored.id)
        involved = culprits or [s.id for s in constraint_rules]
        rules_text = "; ".join(explain.rule_text(r, names[r].rule, names[r].rule.description) for r in involved)
        if status == "INFEASIBLE" or culprits:
            return "question", (
                f"No plan can obey the new rule together with the active rule(s) {rules_text}. "
                "Should I replace one of them, or change the new rule?"
            )
        return "question", (
            f"I could not find a plan that obeys the new rule and the active rule(s) {rules_text} within the time "
            "limit. Should I relax one of them?"
        )

    # Proposal ---------------------------------------------------------------------------------

    def _propose(
        self,
        rules: list[schema.StoredRule],
        added: list[schema.StoredRule],
        removed: list[schema.StoredRule],
        notes: list[str],
        outcome: engine.PlanOutcome,
        program: engine.Program,
    ) -> dict:
        self.pending = Pending(rules, added, removed, notes, outcome.result.orders, outcome.check, program)
        self.context = None
        lines = ["I understood the following. Approve to activate it."]
        lines += [f"New rule {explain.rule_text(s.id, s.rule, s.rule.description)}" for s in added]
        lines += [f"Remove rule {explain.rule_text(s.id, s.rule, s.rule.description)}" for s in removed]
        lines += [f"Note: {note}" for note in notes]
        lines += explain.cost_change(self.check, outcome.check)
        return self._reply("proposal", "\n".join(lines))


def _reading_view(reading: understand.Understanding) -> dict:
    """What the model read, for the planner UI."""
    return {
        "outcome": reading.outcome,
        "reason": reading.reason,
        "rules": [
            {"description": p.description, "quote": p.quote, "kind": p.rule.kind,
             "rule": p.rule.model_dump(mode="json", exclude_defaults=True)}
            for p in reading.add
        ],
        "remove": list(reading.remove_rule_ids),
    }
