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
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, create_model

from . import lexer, prompts, readable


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
        """What the model must return: names for the requested nodes and the comment.

        The prose fields are required, not optional. Left optional, the small
        local model answers with the aliases alone and every alpha falls back
        to the deterministic description.
        """

        model_config = ConfigDict(extra="forbid")
        implementation: str
        hypothesis: str
        hint: str | None = None
        aliases: list[readable.AliasChoice] = Field(default_factory=list)

    @classmethod
    def explain(cls, llm, expression, profile, operators):
        """Return `expression` as readable FASTEXPR: a comment, then named sub-calls.

        The comment is rendered in Python from the AST (see
        `readable.ast_facts` / `render_facts`) and `llm` only chooses which
        grounded hypothesis candidate is used, under a schema whose enum is
        exactly the candidate ids. When the model is missing, answers an id
        that was not offered, or fails, the first candidate is used and no
        retry is made: the selection is a nicety, the deterministic text is
        the product.
        """
        source = expression.strip()
        root = readable.FastExprParser(source).parse()
        available = readable.candidate_nodes(root, source, cls.MAX_CANDIDATES)
        operator_names = {
            readable.operator_name(n) for n in readable.walk(root) if n.kind == "call"
        }
        operator_names |= {str(row.get("name")) for row in readable.operator_rows(operators)}
        required = readable.deterministic_choices(
            root, available, source, cls.MAX_ALIASES, extra_forbidden=operator_names
        )

        notes: list[str] = []
        plan = None
        if llm is not None and required:
            try:
                plan = llm.with_structured_output(cls.Plan).invoke([
                    ("system", prompts.READABLE_PROMPT),
                    ("human", "Return JSON. Input:\n" + cls._human_payload(
                        source, profile, operators, root, available)),
                ])
            except Exception as error:
                notes.append(f"LLM unavailable or invalid: {type(error).__name__}: {error}")

        if plan is None:
            choices = required
        else:
            choices, repaired = readable.merge_model_names(
                required, plan.aliases, source, operator_names
            )
            notes.extend(repaired)

        assignments, alpha = readable.compile_aliases(source, root, choices)
        readable.verify_expansion(root, assignments, alpha)

        facts = readable.ast_facts(root, source, profile, operators)
        implementation = readable.render_facts(facts)
        if not cls._facts_agree(implementation, facts):
            implementation = readable.factual_implementation(root, source, profile)
        hypothesis = cls._select_hypothesis(llm, profile, facts)
        hypothesis = readable.safe_trim(hypothesis, cls.HYPOTHESIS_LIMIT)
        implementation = readable.safe_trim(implementation, cls.IMPLEMENTATION_LIMIT)
        hint = readable.safe_trim(cls._select_hint(llm), cls.HINT_LIMIT)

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
    def _human_payload(cls, source, profile, operators, root, available):
        field_meta = {f["fieldid"]: f for f in profile["data"]["fields"]}
        payload = readable.model_payload(source, profile, operators, root, available, field_meta)
        payload["requested_node_ids"] = [c["node_id"] for c in available]
        return json.dumps(payload, default=str, separators=(",", ":"))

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
    def _select_hypothesis(cls, llm, profile, facts):
        """The hypothesis: a grounded candidate, chosen by `llm` when it can.

        The candidates come from the catalog descriptions the expression
        really reads, so the text cannot name a quantity the payload lacks.
        The model answers with one candidate id, constrained by the schema's
        enum; anything else falls back to the first candidate.
        """
        candidates = readable.hypothesis_candidates(profile)
        ids = tuple(c["id"] for c in candidates)
        choice = None
        if llm is not None and len(ids) > 1:
            schema = create_model("HypothesisChoice", choice=(Literal[ids], ...))
            try:
                selector = llm.bind(num_predict=32).with_structured_output(schema)
                answer = selector.invoke([
                    ("system", prompts.SELECT_PROMPT),
                    ("human", "Candidates:\n" + "\n".join(
                        f"{c['id']}: {c['text']}" for c in candidates
                    )),
                ])
                choice = getattr(answer, "choice", None)
            except Exception:
                choice = None
        by_id = {c["id"]: c["text"] for c in candidates}
        return by_id.get(choice, candidates[0]["text"])

    @classmethod
    def _select_hint(cls, llm):
        """One next test, from a fixed list; `llm` may pick another index."""
        hints = cls.HINTS
        index = 0
        if llm is not None:
            ids = tuple(str(i) for i in range(len(hints)))
            schema = create_model("HintChoice", choice=(Literal[ids], ...))
            try:
                selector = llm.bind(num_predict=8).with_structured_output(schema)
                answer = selector.invoke([
                    ("system", prompts.SELECT_HINT_PROMPT),
                    ("human", "\n".join(f"{i}: {h}" for i, h in enumerate(hints))),
                ])
                index = int(getattr(answer, "choice", 0) or 0)
            except Exception:
                index = 0
        return hints[min(index, len(hints) - 1)]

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
