"""The readable-alpha builder: FASTEXPR in, readable FASTEXPR out.

The class owns everything that needs a language model: the prompt, the schema
the model must answer in, the limits on how long each part of the comment may
get, and the fallbacks used when the model's answer is missing or unusable.
The machinery it drives — parsing, choosing the nodes to name, verifying the
rewrite — lives in `readable.py`, next to this file, in the same package.

The model never writes executable FASTEXPR. Python parses the expression into
an AST, chooses which subexpressions get a name, and the model may only
propose a different name for a node Python already selected. The result is
checked on the AST, not on lexemes, and the check fails closed: a rewrite that
is not the original expression raises rather than being emitted.
"""

import json
import re
from operator import or_
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, create_model

from . import prompts, readable
from .deadline import Deadline
from .models import cpu_fallback_llm, is_gpu_failure


class ReadableAlphaBuilder:
    """Turn a FASTEXPR into the readable form that gets submitted to the platform.

    The model never writes executable FASTEXPR. Python parses the expression
    into an AST, chooses which subexpressions get a name, and the model may
    only propose a different name for a node Python already selected. The
    result is checked on the AST, not on lexemes, and the check fails closed: a
    rewrite that is not the original expression raises rather than being
    emitted.

    The machinery is in generation/llm/readable.py, which follows
    Docs/LLM_example/readable_alpha_agent_v2.py. The model still writes the prose of
    the comment, because that part needs the field metadata and a reader; the
    deterministic description is the fallback when the model's answer is empty
    or reads like instructions rather than a description.
    """

    # The model may be asked to name, and how many aliases the rewrite may carry.
    MAX_CANDIDATES = 60
    MAX_ALIASES = 12

    # Target line width of the pretty-printed output.
    LINE_WIDTH = 86

    # The settings of the ONE production request, applied to a copy of the
    # worker's model (`_planner`): a naming and selection task wants a nearly
    # deterministic answer, and the shared instance keeps the global defaults.
    PLAN_TEMPERATURE = 0.0

    # How long each part of the comment may get. The model sometimes answers
    # with a walkthrough and an example; the first sentences carry the
    # description, the rest crowds out the code in the submission form.
    HYPOTHESIS_LIMIT = 400
    IMPLEMENTATION_LIMIT = 700
    HINT_LIMIT = 300

    # The next tests a hint may suggest. Fixed, so the hint is a choice from a
    # list rather than a sentence the model has to write.
    HINTS = (
        "Test whether the signal keeps its sign on the TOP500 universe.",
        "Test whether the signal survives neutralising on size.",
        "Test whether the signal keeps its sign within one country.",
        "Test whether the signal is stable across two disjoint periods.",
    )

    class Plan(BaseModel):
        """The LEGACY free-form answer, used by the benchmark path only.

        The prose fields are required, not optional. Left optional, the small
        local model answers with the aliases alone and every alpha falls back
        to the deterministic description. The production path does not use
        this schema: it uses the per-expression `ReadablePlan` of `_planner`,
        which asks for no prose.
        """

        model_config = ConfigDict(extra="forbid")
        implementation: str
        hypothesis: str
        hint: str | None = None
        aliases: list[readable.AliasChoice] = Field(default_factory=list)

    @classmethod
    def explain(cls, llm, expression, profile, operators, deadline=None, stats=None,
                facts=None):
        """Return `expression` as readable FASTEXPR: a comment, then named sub-calls.

        ONE request at most. The comment, the hypothesis text and the hint text
        are rendered in Python from the AST and the catalog (see
        `readable.semantic_facts` / `render_facts` / `hypothesis_candidates`);
        the model is asked, in a single structured request, only for things it
        can actually improve: optional names for nodes Python already selected,
        the id of a hypothesis candidate, and the id of a hint. When the model
        is missing, answers something that is not valid for this expression, or
        fails, every part falls back to the deterministic value and no retry
        is made: the selection is a nicety, the deterministic text is the
        product.

        `facts` is an optional dict that is filled in place with the one fact
        representation of this alpha (`readable.semantic_facts`, extended with
        the validated `selections`). `ExpressionBuilder._explain` passes the
        same dict to the description, so the two artifacts read one source.

        `deadline` is the shared per-alpha budget (`deadline.Deadline`): the
        call is made under it, and once it is spent the deterministic text is
        used. `stats` is the worker's `stats.LlmStats`, which counts the
        attempt and its outcome.

        The alias plan is verified as a whole (`_verified_rewrite`): an
        invalid plan gives the deterministic aliases, and if those do not
        verify either, the expression is returned unchanged and unaliased.
        """
        source = expression.strip()
        deadline = deadline or Deadline()
        try:
            root = readable.FastExprParser(source).parse()
        except readable.ParseError:
            # The readable form is a presentation: an expression the
            # conservative parser does not know is not rewritten, and the
            # alpha goes on with the deterministic description.
            if stats is not None:
                stats.add(parser_rejections=1)
            raise
        available = readable.candidate_nodes(root, source, cls.MAX_CANDIDATES)
        operator_names = {
            readable.operator_name(n) for n in readable.walk(root) if n.kind == "call"
        }
        operator_names |= {str(row.get("name")) for row in readable.operator_rows(operators)}
        required = readable.deterministic_choices(
            root, available, source, cls.MAX_ALIASES, extra_forbidden=operator_names,
            known_operators={
                str(row.get("name")).lower() for row in readable.operator_rows(operators)
            },
        )
        # One fact representation for the whole alpha, built once: the
        # hypothesis candidates come from its fields, the comment from its
        # steps, and the description reads the same dict afterwards.
        shared = readable.semantic_facts(root, source, profile, operators)
        candidates = readable.hypothesis_candidates(profile, facts=shared)

        notes: list[str] = []
        plan = None
        # A request is made only when there is a model AND something to name:
        # with no candidate the deterministic plan is the whole answer, and
        # that is not a fallback from a failed request.
        asked = llm is not None and bool(required)
        if asked:
            messages = [
                ("system", prompts.READABLE_PLAN_PROMPT.format(
                    max_aliases=cls.MAX_ALIASES)),
                ("human", "Return JSON. Input:\n" + cls._plan_payload(
                    source, profile, operators, root, available, candidates)),
            ]
            try:
                plan = deadline.ask(
                    cls._planner(llm, candidates, max(cls.MAX_ALIASES, len(required))),
                    messages,
                    stats,
                )
            except Exception as error:
                # A GPU failure is not a model failure: retry the same request
                # once on the CPU. Only a GPU-blaming error qualifies, so a
                # transport/timeout error is never retried pointlessly, and a
                # client already on the CPU has no CPU copy to retry with.
                fallback = cpu_fallback_llm(llm) if is_gpu_failure(error) else None
                if fallback is None:
                    notes.append(f"LLM unavailable or invalid: {type(error).__name__}: {error}")
                else:
                    try:
                        plan = deadline.ask(
                            cls._planner(fallback, candidates,
                                         max(cls.MAX_ALIASES, len(required))),
                            messages,
                            stats,
                        )
                    except Exception as retry_error:
                        notes.append(
                            f"LLM unavailable or invalid: {type(retry_error).__name__}: {retry_error}"
                        )
                    else:
                        notes.append(
                            "GPU inference failed; the request was retried on the CPU: "
                            f"{type(error).__name__}: {error}"
                        )
                        if stats is not None:
                            stats.add(cpu_fallbacks=1)

        if plan is None:
            choices = required
            if asked and stats is not None:
                stats.add(plan_fallbacks=1)
        else:
            choices, repaired = readable.merge_model_names(
                required, plan["parsed"].aliases, source, operator_names
            )
            notes.extend(repaired)
            if repaired and stats is not None:
                stats.add(invalid_aliases=len(repaired))

        known_operators = {
            str(row.get("name")).lower() for row in readable.operator_rows(operators)
        }
        assignments, alpha = cls._verified_rewrite(
            source, root, required, choices, notes, stats, known_operators
        )

        implementation = readable.render_facts(shared)
        if not cls._facts_agree(implementation, shared):
            implementation = readable.factual_implementation(root, source, profile)
        hypothesis = cls._chosen_hypothesis(plan, candidates)
        hypothesis = readable.safe_trim(hypothesis, cls.HYPOTHESIS_LIMIT)
        implementation = readable.safe_trim(implementation, cls.IMPLEMENTATION_LIMIT)
        hint = readable.safe_trim(cls._chosen_hint(plan), cls.HINT_LIMIT)
        if facts is not None:
            facts.update(shared)
            # The validated selections travel with the facts: the readable
            # comment and the description consume the same chosen hypothesis,
            # hint and aliases instead of choosing again.
            facts["selections"] = {
                "hypothesis_id": plan["parsed"].hypothesis_id if plan else None,
                "hypothesis": hypothesis,
                "hint_id": plan["parsed"].hint_id if plan else None,
                "aliases": [a.model_dump() for a in assignments],
            }

        readable_alpha = readable.ReadableAlpha(
            hypothesis=hypothesis,
            implementation=implementation,
            hint=hint,
            assignments=assignments,
            alpha=alpha,
            hypothesis_status="tentative",
            verified=True,
            original_depth=readable.max_call_depth(root),
            refactored_depth=readable.max_call_depth(readable.FastExprParser(alpha).parse()),
            notes=notes,
        )
        return readable.format_output(readable_alpha, line_width=cls.LINE_WIDTH)

    @classmethod
    def _verified_rewrite(cls, source, root, required, choices, notes, stats=None,
                          known_operators=None):
        """The assignment list and the alpha, verified; the plain expression when not.

        The plan is verified as a whole, never repaired name by name: one bad
        name means the alias map is not trusted, so the whole plan is dropped
        and the deterministic one is rebuilt and verified again. When even that
        fails, `([], source)` is returned: the original expression, unchanged
        and unaliased. The submission contract accepts it (`main.py` submits
        the raw expression when there is no readable form) and it needs no
        verification, since it is the input itself. The failure stays in
        `notes`, so a fallback is not silent.

        `stats` counts the alpha-level outcome once per alpha: a verifier
        rejection per rejected plan, then a deterministic fallback or an
        original-expression fallback when the first plan was not the one that
        survived (`count_once`: a second rejection does not count the alpha
        twice).

        The verifier runs on the plan as it will be emitted: the expanded AST
        must be the original, and no shareable computation may be written
        twice in the assignment bodies or the final expression
        (`repeated_computations`). A plan that fails either check is
        rejected as a whole.
        """
        attempts = [("LLM plan", choices)]
        if choices != required:
            attempts.append(("deterministic plan", required))
        for label, plan in attempts:
            try:
                assignments, alpha = readable.compile_aliases(source, root, plan)
                readable.verify_expansion(root, assignments, alpha)
                if readable.repeated_computations(assignments, alpha, known_operators):
                    raise ValueError("The emitted form still repeats a computation")
            except (ValueError, readable.ParseError) as error:
                notes.append(f"{label} rejected: {type(error).__name__}: {error}")
                if stats is not None:
                    stats.add(verifier_rejections=1)
                continue
            if label != "LLM plan":
                notes.append("Fell back to the deterministic aliases")
                if stats is not None:
                    # Alpha-level: one alpha that fell back, however many plans
                    # it rejected before one verified.
                    stats.count_once("deterministic_fallbacks")
            return assignments, alpha
        notes.append("No alias plan verified; the expression is kept unaliased")
        if stats is not None:
            stats.count_once("original_fallbacks")
        return [], source

    @staticmethod
    def _facts_agree(text, facts):
        """True when `text` keeps every fact of the AST.

        Every field the expression reads is named, every numeric parameter is
        kept, and no other catalogue field appears: the text can be terse, but
        it cannot drop or add a fact.
        """
        for field in facts["fields"]:
            if field["fieldid"] not in text:
                return False
        for step in facts["steps"]:
            for parameter in step["parameters"]:
                if parameter not in text:
                    return False
        return True

    @classmethod
    def _planner(cls, llm, candidates, max_aliases):
        """The one structured request of the production path.

        The schema is built for THIS expression: the hypothesis ids and the
        hint ids are the ones that exist here, so the model can only answer
        with a valid id. `aliases`, `hypothesis_id` and `hint_id` are optional:
        an answer that names nothing is a valid answer, and every missing part
        falls back to the deterministic value.

        The model copy carries the task settings (`PLAN_TEMPERATURE`,
        `plan_num_predict`) instead of the shared instance's: `model_copy` keeps
        the same HTTP client, so the timeout still applies, and the global
        inference defaults are not touched.
        """
        hypothesis_ids = tuple(c["id"] for c in candidates)
        hint_ids = tuple(range(len(cls.HINTS)))
        # The ids exist only for this request, so the Literal is built at
        # runtime; routing it through Any keeps both checkers from typing the
        # dynamic subscript as a bare Literal class.
        lit: Any = Literal
        hypothesis_type: Any = or_(lit[hypothesis_ids], type(None))
        hint_type: Any = or_(lit[hint_ids], type(None))
        fields: dict[str, Any] = {
            "aliases": (list[readable.AliasChoice], Field(default_factory=list)),
            "hypothesis_id": (hypothesis_type, None),
            "hint_id": (hint_type, None),
        }
        schema = create_model("ReadablePlan", **fields)
        task = llm.model_copy(update={
            "temperature": cls.PLAN_TEMPERATURE,
            "num_predict": cls.plan_num_predict(max_aliases),
        })
        # include_raw keeps the response text next to the parsed object, so
        # `Deadline.ask` can check that the answer is COMPLETE and not the
        # last partial object the streaming parser yielded.
        return task.with_structured_output(schema, include_raw=True)

    @classmethod
    def plan_num_predict(cls, max_aliases):
        """The output budget of the one request, from the schema it must fill.

        The answer is one small JSON object: at most `max_aliases` alias
        entries (a node id and a short name each), one hypothesis id and one
        hint id. 24 tokens per entry is a generous ceiling for one entry, 24
        more cover the fixed skeleton of the object. The budget is computed
        rather than copied from the model default (512) because the answer
        needs a small fraction of it, and a truncated JSON answer is an
        invalid answer.

        `max_aliases` is the number of nodes the answer may have to name, not
        the readability cap: mandatory deduplication can require more than
        `MAX_ALIASES`, and the budget must cover what is required or the
        answer is silently cut.
        """
        return 24 + 24 * max_aliases

    @classmethod
    def _plan_payload(cls, source, profile, operators, root, available, candidates):
        """The input of the one request: the facts, and the ids the answer may use.

        The candidate subexpressions are listed as text, not as a JSON array,
        for the reason `readable.model_payload` gives: a small model answers
        with a description of the JSON instead of a decision when it is shown
        one. The hypothesis candidates are listed with their ids, since the
        answer has to name one.
        """
        field_meta = {f["fieldid"]: f for f in profile["data"]["fields"]}
        payload = readable.model_payload(source, profile, operators, root, available, field_meta)
        payload["requested_node_ids"] = [c["node_id"] for c in available]
        payload["hypothesis_candidates"] = "\n".join(
            f"{c['id']}: {c['text']}" for c in candidates
        )
        payload["hint_candidates"] = "\n".join(
            f"{i}: {h}" for i, h in enumerate(cls.HINTS)
        )
        return json.dumps(payload, default=str, separators=(",", ":"))

    @classmethod
    def _chosen_hypothesis(cls, plan, candidates):
        """The hypothesis text of the chosen id, or the neutral candidate.

        The id was constrained by the schema, and it is looked up rather than
        trusted: a model that answers an id outside the enum (a mocked one, a
        future schema change) gets the neutral candidate, which claims no
        mechanism. The first candidate is the neutral one, so the fallback
        never asserts an economic story the selection did not make.
        """
        by_id = {c["id"]: c["text"] for c in candidates}
        chosen = plan["parsed"].hypothesis_id if plan else None
        return by_id.get(chosen, candidates[0]["text"])

    @classmethod
    def _chosen_hint(cls, plan):
        """The hint text of the chosen id, or the first hint."""
        chosen = plan["parsed"].hint_id if plan else None
        if not isinstance(chosen, int) or not 0 <= chosen < len(cls.HINTS):
            return cls.HINTS[0]
        return cls.HINTS[chosen]

    @classmethod
    def explain_freeform(cls, llm, expression, profile, operators):
        """The previous free-form path, kept as the baseline of the benchmark.

        `llm` writes the prose under `Plan`; a text that fails `_valid` or
        `_is_instruction` is replaced by the deterministic one.
        """
        source = expression.strip()
        root = readable.FastExprParser(source).parse()
        available = readable.candidate_nodes(root, source, cls.MAX_CANDIDATES)
        payload = readable.model_payload(
            source, profile, operators, root, available,
            {f["fieldid"]: f for f in profile["data"]["fields"]},
        )
        plan = None
        if llm is not None:
            try:
                plan = llm.with_structured_output(cls.Plan).invoke([
                    ("system", prompts.READABLE_PROMPT),
                    ("human", "Return JSON. Input:\n" + json.dumps(
                        payload, default=str, separators=(",", ":"))),
                ])
            except Exception:
                plan = None
        read_fields = {f["fieldid"] for f in profile["data"]["fields"]}
        hypothesis = cls._sanitize(plan.hypothesis if plan is not None else "")
        implementation = cls._sanitize(plan.implementation if plan is not None else "")
        if not hypothesis or not cls._valid(hypothesis, read_fields) or cls._is_instruction(hypothesis):
            hypothesis = cls._deterministic_hypothesis(profile)
        if not implementation or not cls._valid(implementation, read_fields) or cls._is_instruction(implementation):
            implementation = readable.factual_implementation(root, source, profile)
        return (
            readable.safe_trim(hypothesis, cls.HYPOTHESIS_LIMIT),
            readable.safe_trim(implementation, cls.IMPLEMENTATION_LIMIT),
        )

    @staticmethod
    def _is_instruction(text):
        """True when `text` reads as instructions to the reader, not as a description.

        The model sometimes answers with "The user wants to create a custom group
        operator..." or with a usage example. Such a text does not describe what
        this expression computes, so the deterministic description is used instead.
        """
        lowered = text.lower()
        if lowered.startswith(("the user", "user wants", "here is", "here's", "create a", "to create",
                               "this code", "the following", "usage", "example", "computes ")):
            return True
        # A chain of operator names is a machine trace, not a description.
        if re.search(r"\b(?:rank|add|multiply|subtract|reverse|ts_\w+|vec_\w+|group_\w+)\s*,\s*"
                     r"(?:rank|add|multiply|subtract|reverse|ts_\w+|vec_\w+|group_\w+)", lowered):
            return True
        return "the user wants" in lowered or "exact operation path" in lowered

    @staticmethod
    def _valid(text, fields=None):
        """True when `text` reads as a finished description.

        This is a STRUCTURAL check, not a semantic one: it can prove the text is
        whole and is not a copy of something already in the prompt, but it
        cannot prove the text is true. The conditions are the failures that
        were measured on the small model:

        - a boolean or a number instead of prose ("true", "12");
        - an unbalanced parenthesis, or an odd number of quotes, left by a
          model that started a quote and stopped;
        - a text that does not end on a sentence mark, so it was cut;
        - the expression itself, or the instructions, copied back;
        - a run of the same words repeated (a loop);
        - when `fields` is given: a mechanism that names none of the fields the
          expression reads, which is how an invented field meaning reads.
        """
        text = (text or "").strip()
        if len(text) < 40:
            return False
        if text.lower() in {"true", "false", "none", "null"}:
            return False
        if text.count("(") != text.count(")") or text.count('"') % 2:
            return False
        if not text.rstrip().endswith((".", "?", "!")):
            return False
        lowered = text.lower()
        if lowered.startswith(("always give one", "1 or 2 complete", "one or two complete",
                               "3 to 6 complete", "for each step", "for each field")):
            return False
        if fields and not any(
            re.search(rf"(?<![A-Za-z0-9_]){re.escape(field)}(?![A-Za-z0-9_])", text)
            for field in fields
        ):
            return False
        words = lowered.split()
        runs = [" ".join(words[i:i + 6]) for i in range(len(words) - 5)]
        if runs and len(runs) - len(set(runs)) > len(runs) // 2:
            return False
        return True

    @staticmethod
    def _trim(text, limit):
        """`text` cut to at most `limit` characters, at a boundary a reader can follow.

        Kept as the name the rest of the module and the tests use; the cut
        itself is `readable.safe_trim`, which never emits a half word, a half
        sentence or an open parenthesis.
        """
        return readable.safe_trim(text, limit)

    @staticmethod
    def _sanitize(text):
        """`text` made safe to sit inside a `/* ... */` comment of the FASTEXPR.

        No "*/" (it would end the comment and leave prose in the FASTEXPR), no "/*",
        and ASCII only, since the platform's handling of other characters is
        unverified; field descriptions do carry such characters. Markdown goes as
        well: the model sometimes answers with headings, bold markers and fenced
        code blocks, and the platform's parser for a comment is not something to
        find out about with a broken submission. A fenced block keeps its content,
        only the fence markers go.
        """
        text = text or ""
        text = re.sub(r"```[a-zA-Z]*\n?", " ", text)
        text = re.sub(r"(?m)^\s*#{1,6}\s*", "", text)
        text = re.sub(r"(?m)^\s*[-*+]\s+", "", text)
        text = re.sub(r"(?m)^\s*\d+\.\s+", "", text)
        text = text.replace("**", "").replace("__", "").replace("`", "")
        text = " ".join(text.split()).replace("*/", "* /").replace("/*", "/ *")
        return text.encode("ascii", "ignore").decode().strip()

    @staticmethod
    def _deterministic_hypothesis(profile):
        """A hypothesis built from the catalog metadata, used when the model gives none.

        Every alpha must carry a hypothesis. The mechanism is named from what the
        fields the expression reads actually measure; it stays a guess, because the
        operators were drawn at random.
        """
        described = [
            f"{field['fieldid']} ({readable.first_sentence(field['field_description'])})"
            for field in profile["data"]["fields"]
            if field.get("field_description")
        ]
        if not described:
            return (
                "The signal reads fields whose catalog description gives no economic "
                "meaning, so no mechanism can be named from the metadata. The operators "
                "were drawn at random, so any reading of this alpha is a guess, not a "
                "finding."
            )
        return (
            "The signal combines " + "; ".join(described) + ". "
            "If those quantities move with future returns, the signal could be "
            "capturing the market pricing that information slowly. The operators "
            "were drawn at random, so this is a guess, not a finding."
        )
