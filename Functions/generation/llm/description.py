"""The alpha description: Idea, rationale for the data, rationale for the operators.

The platform wants a description with every submitted alpha, in this shape:

    Idea:
    Rationale for data used:
    Rationale for operators used:

This module turns a built expression into that text. The template is also the
wire format: the model is asked to answer in exactly these three labelled
lines, and the answer is parsed back by the same markers. That keeps the
model's output and the required format in one place, so a change to the
template is a change to one string.

Two of the three parts are facts that the catalog already holds: what a field
measures, and what an operator computes. The model is given those facts and
arranges them; it is not asked to find them. The first part, the idea, is the
only one that is an interpretation, and it is labelled as a guess because the
operators were drawn at random rather than chosen for a reason.

The description is a separate artifact from the readable FASTEXPR comment.
The comment lives inside the expression; the description is a field of the
alpha, set on the platform through PATCH /alphas/{id}.
"""

import json
import re

# The three labels of the required template, in order. The model must answer
# with exactly these labels, and the answer is parsed by them.
IDEA = "Idea"
DATA = "Rationale for data used"
OPERATORS = "Rationale for operators used"

LABELS = (IDEA, DATA, OPERATORS)

# How long one part of the description may get. The platform form is small,
# and a long rationale crowds out the expression next to it.
PART_LIMIT = 400

# The order the labels appear in, so the output always reads in the same way.
# A label is recognised anywhere in the text, not only at the start of a line:
# the model sometimes writes the next label inline, and a label left inside a
# body would be rendered twice.
_HEAD = re.compile(
    r"\b(?:" + "|".join(re.escape(label) for label in LABELS) + r")\s*:\s*",
    re.IGNORECASE,
)


def parse(text):
    """Split an answer into the three template parts.

    Returns a dict with the three labels as keys. A part that the answer does
    not carry is an empty string, so a missing part is visible to the caller
    instead of raising.
    """
    parts = dict.fromkeys(LABELS, "")
    text = text or ""
    matches = list(_HEAD.finditer(text))
    for index, match in enumerate(matches):
        label = _canonical_label(match.group(0).split(":")[0])
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[match.end():end].strip()
        # A later part with the same label wins: it is the model's answer to
        # the last instruction, not an echo of the template.
        parts[label] = body
    # A body must not carry a label of its own. The regex above already cuts
    # at the next label it recognises; this catches a label the model wrote
    # in a spelling the regex does not know, which would otherwise be
    # rendered a second time inside another part.
    for label in LABELS:
        parts[label] = _cut_at_label(parts[label], exclude=label)
    return parts


def _cut_at_label(text, exclude):
    """`text` cut before the first label other than `exclude`."""
    if not text:
        return text
    for match in _HEAD.finditer(text):
        if _canonical_label(match.group(0).split(":")[0]) != exclude:
            return text[: match.start()].strip()
    return text


def _canonical_label(label):
    """The template's spelling of a label, whatever case the model used."""
    label = label.strip().lower()
    for known in LABELS:
        if known.lower() == label:
            return known
    return label


def render(parts):
    """The three parts back into the template, in the template's order."""
    lines = [f"{label}: {parts.get(label, '')}".rstrip() for label in LABELS]
    return "\n".join(lines)


def operator_facts(profile, operators):
    """What each operator in the expression computes, from the operator table.

    The facts are the operator's own description, quoted. The position of the
    operator in the expression is added, because the same operator in two
    places does two different jobs.
    """
    rows = {str(row.get("name")): row for row in _operator_rows(operators)}
    facts = []
    for level in ("leaf", "join", "post"):
        for name, calls in profile.get("levels", {}).get(level, {}).items():
            for call in calls:
                description = str(rows.get(name, {}).get("description", "")).strip()
                facts.append({
                    "operator": name,
                    "level": level,
                    "description": description,
                    "config": call.get("config", {}),
                })
    return facts


# What `reverse` does, stated plainly. The operator table's own description of
# it is "- x", which is exact but says nothing about the effect on the alpha:
# the negation flips the ranking, so the same alpha ranks the opposite stocks.
REVERSE_DESCRIPTION = (
    "reverse(x) is -x: it negates the signal, so the alpha ranks the same "
    "stocks in the opposite order"
)


def data_facts(profile):
    """What each field of the expression measures, from the catalog.

    The description and the dataset name are quoted from the catalog. A field
    without a description is listed with an empty description rather than
    left out, so the count of fields still matches the expression.
    """
    facts = []
    for field in profile.get("data", {}).get("fields", []):
        facts.append({
            "fieldid": field.get("fieldid", ""),
            "description": str(field.get("field_description", "") or "").strip(),
            "dataset": str(field.get("datasetname", "") or "").strip(),
            "type": field.get("type", ""),
        })
    return facts


def build_payload(expression, profile, operators):
    """Everything the model is shown about one expression, for the description.

    The payload carries the expression, the field facts and the operator facts.
    The field and operator descriptions are already resolved, so the model
    arranges them rather than inventing them.
    """
    return {
        "expression": expression,
        "fields": data_facts(profile),
        "operators": operator_facts(profile, operators),
        "required_labels": list(LABELS),
    }


def build_reversed_payload(expression, profile, operators):
    """The payload for the negated alpha: the same facts, plus the negation.

    The expression handed to the model is `reverse(<expression>)`, so the model
    writes about the alpha that is actually submitted. The operator facts are
    those of the original expression, with `reverse` added at the top, because
    `reverse` wraps the whole signal rather than sitting at one level of the
    tree the profile records.
    """
    facts = operator_facts(profile, operators)
    facts.append({
        "operator": "reverse",
        "level": "outer",
        "description": REVERSE_DESCRIPTION,
        "config": {},
    })
    return {
        "expression": f"reverse({expression})",
        "fields": data_facts(profile),
        "operators": facts,
        "required_labels": list(LABELS),
    }


DESCRIPTION_PROMPT = """You write the description of a quantitative alpha for the platform.

You do NOT write, edit, simplify or reorder executable FASTEXPR.

Answer with exactly three lines, each starting with one of these labels:
Idea:
Rationale for data used:
Rationale for operators used:

Idea: the economic mechanism the signal could be capturing, in one or two
sentences. Build it on what the fields measure. You MUST end it with the
sentence "The operators were drawn at random, so this is a guess about the
mechanism and not a finding." Never answer with null and never refuse.

Rationale for data used: why these fields, in the terms of the descriptions you
were given. Quote what each field measures and say why that quantity belongs
in this signal. Never invent what a vendor field means; rely only on the
supplied descriptions.

Rationale for operators used: why these operators, in the terms of the
descriptions you were given. Say what each one does to the signal, and where
it sits in the expression. The operators were drawn at random, so write the
reasoning as what the operator does here, not as a claim that the operator was
chosen to achieve an effect.

Use the supplied field and operator descriptions. If a field has no
description, say that the field's meaning is not established rather than
guessing.

Keep each part under 400 characters. Write plain prose, no markdown, no code.
"""


def explain(llm, expression, profile, operators):
    """The description of one expression, in the required template.

    `llm` (a ChatOllama) is asked to answer in the template. When the answer
    is missing, unreadable, or empty, the deterministic text is used instead:
    it is built from the catalog facts alone, so it says less but never says
    something the catalog does not support.
    """
    return _render_from_model(llm, build_payload(expression, profile, operators), profile, operators)


def explain_reversed(llm, expression, profile, operators):
    """The description of the negated alpha, in the required template.

    It describes `reverse(<expression>)`, so the text belongs to the alpha that
    is submitted, not to the original one. The field facts are the same — the
    negation reads the same fields — and `reverse` is added to the operator
    facts, since it wraps the whole signal.
    """
    return _render_from_model(
        llm, build_reversed_payload(expression, profile, operators), profile, operators,
        negated=True,
    )


def _render_from_model(llm, payload, profile, operators, negated=False):
    """Ask the model for the three parts, then fill in whatever is missing.

    The deterministic text is the fallback for each part separately, so a model
    that answers only one of the three does not lose the other two.

    `negated` marks the alpha as the negated one. The deterministic text then
    says so, because the fallback is built from the catalog facts and would
    otherwise describe the original alpha.
    """
    answer = ""
    if llm is not None:
        try:
            answer = llm.invoke([
                ("system", DESCRIPTION_PROMPT),
                ("human", "Return the three labelled lines. Input:\n"
                    + json.dumps(payload, default=str, separators=(",", ":"))),
            ]).content
        except Exception:
            answer = ""

    parts = parse(answer)
    for label in LABELS:
        parts[label] = _clean(parts[label])
    if not parts[IDEA]:
        parts[IDEA] = deterministic_idea(profile, negated=negated)
    if not parts[DATA]:
        parts[DATA] = deterministic_data(profile)
    if not parts[OPERATORS]:
        parts[OPERATORS] = deterministic_operators(profile, operators, negated=negated)
    # The caveat is added here and not left to the model: a 0.8b model does
    # not reliably state it, and the operators really were drawn at random,
    # so the idea must not read as a validated finding.
    parts[IDEA] = _trim(parts[IDEA], PART_LIMIT)
    parts[IDEA] = _with_random_caveat(parts[IDEA])
    parts[DATA] = _trim(parts[DATA], PART_LIMIT)
    parts[OPERATORS] = _trim(parts[OPERATORS], PART_LIMIT)
    return render(parts)


def _clean(text):
    """`text` made plain: no markdown, no code fences, ASCII only.

    The description is shown in a form field, so markdown syntax would show
    up literally. Field descriptions do carry non-ASCII characters, so the
    text is transliterated rather than rejected.
    """
    text = text or ""
    text = re.sub(r"```[a-zA-Z]*\n?", " ", text)
    text = text.replace("**", "").replace("__", "").replace("`", "")
    text = " ".join(text.split())
    return text.encode("ascii", "ignore").decode().strip()


def _trim(text, limit):
    """`text` cut to at most `limit` characters, ending on a sentence boundary.

    A text without any sentence end is cut hard.
    """
    if len(text) <= limit:
        return text
    window = text[:limit]
    for mark in (". ", "? ", "! "):
        cut = window.rfind(mark)
        if cut > 0:
            return window[: cut + 1].strip()
    return window.strip()


def _with_random_caveat(text):
    """The idea, with the statement that the operators were drawn at random.

    The model is asked to say this, but a small model does not reliably do
    it, and the caveat is a fact about how the alpha was built rather than
    about the market. So it is appended when the model did not already say
    it.
    """
    lowered = text.lower()
    if "drawn at random" in lowered or "randomly" in lowered:
        return text
    if not text:
        return text
    return (
        text.rstrip(". ")
        + ". The operators were drawn at random, so this is a guess about the "
        "mechanism and not a finding."
    )


def deterministic_idea(profile, negated=False):
    """The idea, built from the catalog without the model."""
    described = [
        field["fieldid"]
        for field in profile.get("data", {}).get("fields", [])
        if field.get("field_description")
    ]
    if not described:
        return (
            "The signal reads fields whose catalog description gives no economic "
            "meaning, so no mechanism can be named from the metadata. The "
            "operators were drawn at random, so any reading of this alpha is a "
            "guess, not a finding."
        )
    # The negation sentence comes first, because `_trim` keeps the beginning of
    # the text and cuts the tail: a sentence added at the end would be the
    # first thing lost when the part runs over its limit.
    negation = (
        "This alpha is the negated form of the signal below: reverse flips the "
        "ranking, so it bets the opposite way and is the candidate to submit "
        "when the original alpha's correlation comes out negative. "
    ) if negated else ""
    return (
        negation
        + "The signal combines " + "; ".join(described) + ". If those quantities "
        "move with future returns, the signal could be capturing the market "
        "pricing that information slowly. The operators were drawn at random, "
        "so this is a guess, not a finding."
    )


def deterministic_data(profile):
    """The data rationale, built from the catalog without the model."""
    facts = data_facts(profile)
    if not facts:
        return "The expression reads no field with a catalog description."
    lines = []
    for fact in facts:
        if fact["description"]:
            lines.append(f"{fact['fieldid']} measures {fact['description']}")
        else:
            lines.append(
                f"{fact['fieldid']} has no catalog description, so what it "
                f"measures is not established"
            )
    return (
        "These quantities are the ones the catalog describes as: "
        + "; ".join(lines)
        + ". They enter the signal directly, so the signal is only as good as "
        "these descriptions."
    )


def deterministic_operators(profile, operators, negated=False):
    """The operator rationale, built from the operator table without the model."""
    facts = operator_facts(profile, operators)
    if not facts:
        return "The expression uses no operator the operator table describes."
    lines = []
    for fact in facts:
        description = fact["description"]
        if not description:
            lines.append(f"{fact['operator']} ({fact['level']} level)")
            continue
        lines.append(f"{fact['operator']} ({fact['level']} level): {description}")
    # The negation comes first for the same reason as in the idea: `_trim`
    # keeps the head of the text and cuts the tail.
    negation = (
        "The whole expression is negated by reverse, which is -x: the alpha ranks "
        "the same stocks in the opposite order, so every operator below acts on "
        "the signal with its sign flipped. "
    ) if negated else ""
    return negation + "The operators in the expression do the following. " + "; ".join(lines)


def _operator_rows(operators):
    if operators is None:
        return []
    if hasattr(operators, "to_dict"):
        try:
            return operators.to_dict("records")
        except (TypeError, ValueError):
            pass
    if isinstance(operators, list):
        return [row for row in operators if isinstance(row, dict)]
    if isinstance(operators, dict):
        return [dict(name=k, description=v) for k, v in operators.items()]
    return []
