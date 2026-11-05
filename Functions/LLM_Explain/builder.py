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

from pydantic import BaseModel, ConfigDict, Field

from . import readable

READABLE_PROMPT = """You document quantitative expressions for human readers.
You do NOT write, edit, simplify or reorder executable FASTEXPR.

Python has already chosen which subexpressions get a name. For each entry in
requested_node_ids, propose a short name for it. You may not add a node that is
not requested, and you may not drop one: Python keeps a name either way.

Every argument below is already resolved for you. A field argument carries what
that field measures, a call argument carries what that operator does together
with its own resolved arguments, a number argument carries the literal value.
Use those meanings. Never guess what a field means from its name.

Return JSON matching the supplied schema, nothing else.

aliases: one entry per requested_node_ids, and no other entries. If you cannot
name one, leave it out; Python will supply a safe deterministic name.
- The name must NOT be any word in forbidden_alias_names. That list holds every
  operator name, every field name and every keyword used by the expression.
- The name must NOT be the name of the operator it names, nor a near copy of it.
  "vec_avg" cannot be called "vec_avg" or "vec_average"; call it
  "average_vector" instead. "ts_regression" cannot be called "ts_regression";
  call it "regression_fit" instead. "rank" cannot be called "rank" or "ranked";
  call it "relative_score" instead.
- Name what the call computes, in your own words. NEVER invent what a vendor
  field means; rely only on the supplied metadata.
- Do not name every rank(). A rank of a field is usually not worth a name.

implementation: describe what the expression computes, step by step, starting at
the outermost call and working inwards. For each step, say what it measures in
the terms of the field descriptions you were given, and keep the exact numeric
parameters. Do not invent units or timing that the metadata does not state.
Write it as flowing prose, not as a list of the instruction lines above.
Keep it under 700 characters. Describe the expression only: no code examples, no
"the user wants to" framing, no closing summary, no usage instructions.

hypothesis: always give one, in one or two sentences, built on what the fields
measure. State the economic mechanism the signal could be capturing. For example,
a signal built from analyst earnings revisions and a valuation field could be
capturing the market underreacting to changes in expected profitability. Say
inside the text that the operators were drawn at random, so this is a guess about
the mechanism and not a finding. Never answer with null and never refuse: a
field without a description still measures something, and you can say what the
signal combines even when you cannot say what the vendor field means.
Keep it under 400 characters.

hint: one concrete next step to test, written as a full sentence. For example,
"test whether the signal still works on the TOP500 universe". Never repeat the
wording of these instructions, and never answer with null unless you truly have
no idea; an empty field is worse than an ordinary suggestion. Keep it under 300
characters.
"""

class ReadableAlphaBuilder:
    """Turn a FASTEXPR into the readable form that gets submitted to the platform.

    The model never writes executable FASTEXPR. Python parses the expression
    into an AST, chooses which subexpressions get a name, and the model may
    only propose a different name for a node Python already selected. The
    result is checked on the AST, not on lexemes, and the check fails closed: a
    rewrite that is not the original expression raises rather than being
    emitted.

    The machinery is in Functions/LLM_Explain/readable.py, which follows
    LLM_example/readable_alpha_agent_v2.py. The model still writes the prose of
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

        `llm` (a ChatOllama) is forced into the `Plan` schema. It may only
        rename the nodes Python selected, and its prose fills the comment; when
        the prose is empty or reads like instructions, the deterministic
        description built from the AST and the catalog metadata is used
        instead. The code is rendered from the parsed expression and checked
        against the original AST, so a rewrite that is not the original
        expression raises rather than being emitted.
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

        field_meta = {f["fieldid"]: f for f in profile["data"]["fields"]}
        payload = readable.model_payload(source, profile, operators, root, available, field_meta)
        payload["requested_node_ids"] = [alias.node_id for alias in required]
        payload["forbidden_alias_names"] = sorted(
            readable.original_identifiers(source) | readable.RESERVED | operator_names
        )
        payload["requirement"] = "Suggest only names for requested_node_ids. Do not write code."

        notes: list[str] = []
        plan = None
        if llm is not None and required:
            try:
                plan = llm.with_structured_output(cls.Plan).invoke([
                    ("system", READABLE_PROMPT),
                    ("human", "Return JSON. Input:\n" + json.dumps(payload, default=str, separators=(",", ":"))),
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

        hypothesis = cls._sanitize(plan.hypothesis if plan is not None else "")
        implementation = cls._sanitize(plan.implementation if plan is not None else "")
        if not hypothesis or cls._is_instruction(hypothesis):
            hypothesis = cls._deterministic_hypothesis(profile)
        if not implementation or cls._is_instruction(implementation):
            implementation = readable.factual_implementation(root, source, profile)
        hypothesis = cls._trim(hypothesis, cls.HYPOTHESIS_LIMIT)
        implementation = cls._trim(implementation, cls.IMPLEMENTATION_LIMIT)
        hint = cls._trim(cls._sanitize(plan.hint if plan is not None else ""), cls.HINT_LIMIT)
        if hint and cls._is_instruction(hint):
            hint = ""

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
    def explain_reversed(cls, llm, expression, profile, operators):
        """Return the readable form of `reverse(expression)`.

        `reverse` is the platform's negation: its description is literally
        "- x". Wrapping the alpha in it gives the same signal with the sign
        flipped, which is how a negative correlation is turned into a positive
        one.

        The wrapper goes on the alpha, not on each assignment: the assignments
        stay as they are, so the reader still sees the same sub-calls, and only
        the outermost call changes. The rewritten alpha is verified the same
        way the plain one is — the expansion of the assignments must have the
        AST of `reverse(expression)`.
        """
        source = expression.strip()
        reversed_source = f"reverse({source})"
        reversed_root = readable.FastExprParser(reversed_source).parse()
        available = readable.candidate_nodes(reversed_root, reversed_source, cls.MAX_CANDIDATES)
        operator_names = {
            readable.operator_name(n) for n in readable.walk(reversed_root) if n.kind == "call"
        }
        operator_names |= {str(row.get("name")) for row in readable.operator_rows(operators)}
        required = readable.deterministic_choices(
            reversed_root, available, reversed_source, cls.MAX_ALIASES, extra_forbidden=operator_names
        )

        field_meta = {f["fieldid"]: f for f in profile["data"]["fields"]}
        payload = readable.model_payload(
            reversed_source, profile, operators, reversed_root, available, field_meta
        )
        payload["requested_node_ids"] = [alias.node_id for alias in required]
        payload["forbidden_alias_names"] = sorted(
            readable.original_identifiers(reversed_source) | readable.RESERVED | operator_names
        )
        payload["requirement"] = "Suggest only names for requested_node_ids. Do not write code."

        notes: list[str] = []
        plan = None
        if llm is not None and required:
            try:
                plan = llm.with_structured_output(cls.Plan).invoke([
                    ("system", READABLE_PROMPT),
                    ("human", "Return JSON. Input:\n" + json.dumps(payload, default=str, separators=(",", ":"))),
                ])
            except Exception as error:
                notes.append(f"LLM unavailable or invalid: {type(error).__name__}: {error}")

        if plan is None:
            choices = required
        else:
            choices, repaired = readable.merge_model_names(
                required, plan.aliases, reversed_source, operator_names
            )
            notes.extend(repaired)

        assignments, alpha = readable.compile_aliases(reversed_source, reversed_root, choices)
        readable.verify_expansion(reversed_root, assignments, alpha)

        hypothesis = cls._sanitize(plan.hypothesis if plan is not None else "")
        implementation = cls._sanitize(plan.implementation if plan is not None else "")
        if not hypothesis or cls._is_instruction(hypothesis):
            hypothesis = cls._deterministic_hypothesis(profile)
        if not implementation or cls._is_instruction(implementation):
            implementation = readable.factual_implementation(reversed_root, reversed_source, profile)
        hypothesis = cls._trim(hypothesis, cls.HYPOTHESIS_LIMIT)
        implementation = cls._trim(implementation, cls.IMPLEMENTATION_LIMIT)
        hint = cls._trim(cls._sanitize(plan.hint if plan is not None else ""), cls.HINT_LIMIT)
        if hint and cls._is_instruction(hint):
            hint = ""

        readable_alpha = readable.ReadableAlpha(
            hypothesis=hypothesis,
            implementation=implementation,
            hint=hint,
            assignments=assignments,
            alpha=alpha,
            hypothesis_status="tentative",
            verified=True,
            original_depth=readable.max_call_depth(reversed_root),
            refactored_depth=readable.max_call_depth(readable.FastExprParser(alpha).parse()),
            notes=notes,
        )
        return readable.format_output(readable_alpha, line_width=cls.LINE_WIDTH)

    @staticmethod
    def _is_instruction(text):
        """True when `text` reads as instructions to the reader, not as a description.

        The model sometimes answers with "The user wants to create a custom group
        operator..." or with a usage example. Such a text does not describe what
        this expression computes, so the deterministic description is used instead.
        """
        lowered = text.lower()
        return lowered.startswith((
            "the user", "user wants", "here is", "here's", "create a", "to create",
            "this code", "the following", "usage", "example",
        )) or "the user wants" in lowered

    @staticmethod
    def _trim(text, limit):
        """`text` cut to at most `limit` characters, ending on a sentence boundary.

        The model sometimes answers with a long walkthrough, an example and a
        closing paragraph. The first sentences carry the description, the rest is
        padding that crowds out the code in the submission form, so the text is cut
        where a sentence ends. A text without any sentence end is cut hard.
        """
        if len(text) <= limit:
            return text
        window = text[:limit]
        for mark in (". ", "? ", "! "):
            cut = window.rfind(mark)
            if cut > 0:
                return window[: cut + 1].strip()
        return window.strip()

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
            f"{field['fieldid']} ({field['field_description']})"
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
