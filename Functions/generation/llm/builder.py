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
            readable.original_identifiers(source) | lexer.RESERVED | operator_names
        )
        payload["requirement"] = "Suggest only names for requested_node_ids. Do not write code."

        notes: list[str] = []
        plan = None
        if llm is not None and required:
            try:
                plan = llm.with_structured_output(cls.Plan).invoke([
                    ("system", prompts.READABLE_PROMPT),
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
        read_fields = {f["fieldid"] for f in profile["data"]["fields"]}
        if not hypothesis or not cls._valid(hypothesis, read_fields) or cls._is_instruction(hypothesis):
            hypothesis = cls._deterministic_hypothesis(profile)
        if not implementation or not cls._valid(implementation, read_fields) or cls._is_instruction(implementation):
            implementation = readable.factual_implementation(root, source, profile)
        hypothesis = readable.safe_trim(hypothesis, cls.HYPOTHESIS_LIMIT)
        implementation = readable.safe_trim(implementation, cls.IMPLEMENTATION_LIMIT)
        hint = readable.safe_trim(cls._sanitize(plan.hint if plan is not None else ""), cls.HINT_LIMIT)
        if hint and (cls._is_instruction(hint) or not cls._valid(hint)):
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
