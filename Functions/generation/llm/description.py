"""The alpha description: Idea, rationale for the data, rationale for the operators.

The platform wants a description with every submitted alpha, in this shape:

    Idea:
    Rationale for data used:
    Rationale for operators used:

This module turns a built expression into that text. The template is also the
wire format of the MODEL path: `explain` asks the model to answer in exactly
these three labelled lines, and the answer is parsed back by the same markers.
That keeps the model's output and the required format in one place, so a
change to the template is a change to one string.

The PRODUCTION path does not use the model for the description: `describe`
renders the three lines from the catalog facts alone. The text is then the
same whether a model is available or not, and the alpha costs one request
fewer.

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

from Functions import constants as const

from . import prompts
from .deadline import Deadline
from .models import cpu_fallback_llm, is_gpu_failure

# The order the labels appear in, so the output always reads in the same way.
# A label is recognised anywhere in the text, not only at the start of a line:
# the model sometimes writes the next label inline, and a label left inside a
# body would be rendered twice.
_HEAD = re.compile(
    r"\b(?:" + "|".join(re.escape(label) for label in const.LABELS) + r")\s*:\s*",
    re.IGNORECASE,
)


def parse(text):
    """Split an answer into the three template parts.

    Returns a dict with the three labels as keys. A part that the answer does
    not carry is an empty string, so a missing part is visible to the caller
    instead of raising.
    """
    parts: dict[str, str] = dict.fromkeys(const.LABELS, "")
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
    for label in const.LABELS:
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
    for known in const.LABELS:
        if known.lower() == label:
            return known
    return label


def render(parts):
    """The three parts back into the template, in the template's order."""
    lines = [f"{label}: {parts.get(label, '')}".rstrip() for label in const.LABELS]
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
        "required_labels": list(const.LABELS),
    }


def explain(llm, expression, profile, operators, deadline=None, stats=None):
    """The description of one expression, in the required template.

    This is the MODEL path, kept for the benchmark: `llm` (a ChatOllama) is
    asked to answer in the template. When the answer is missing, unreadable,
    or empty, the deterministic text is used instead: it is built from the
    catalog facts alone, so it says less but never says something the catalog
    does not support.

    `deadline` is the per-alpha budget shared with the readable form (see
    `deadline.Deadline`): when it is spent the model is not called at all and
    the three deterministic parts are used. `stats` counts the attempt.

    The production path does not call this function any more: it calls
    `describe`, which makes no request.
    """
    return _render_from_model(
        llm, build_payload(expression, profile, operators), profile, operators,
        deadline, stats,
    )


def describe(profile, operators, facts=None):
    """The three-line description, rendered from the facts alone, no model.

    The production path's description. The three parts are the same
    deterministic ones `explain` falls back to, so the text of an alpha does
    not depend on whether a model was available: it is the catalog's own
    account of the fields and the operators, plus the explicit caveat that
    the operators were drawn at random.

    `profile` is the profile of the built expression (its `data.fields` and
    `levels`), `operators` is the operator table. `facts` is the one fact
    representation of the alpha (`readable.semantic_facts`), built by the
    readable form and passed in; the description reads it instead of
    re-extracting the fields and the operators. An empty dict means the
    readable form had nothing to share, and the parts fall back to the
    profile alone.
    """
    facts = facts or {}
    selections = facts.get("selections", {})
    # The neutral selection names no mechanism, so the Idea line states none:
    # the same claim as the comment, in its own words.
    selected = (
        selections.get("hypothesis")
        if selections.get("hypothesis_id") != "f0_unknown" else None
    )
    parts = {
        const.IDEA: deterministic_idea(profile, facts, selected),
        const.DATA: deterministic_data(profile, facts),
        const.OPERATORS: deterministic_operators(profile, operators, facts),
    }
    parts[const.IDEA] = _trim(parts[const.IDEA], const.PART_LIMIT)
    parts[const.IDEA] = _with_random_caveat(parts[const.IDEA])
    parts[const.DATA] = _trim(parts[const.DATA], const.PART_LIMIT)
    parts[const.OPERATORS] = _trim(parts[const.OPERATORS], const.PART_LIMIT)
    return render(parts)


def _render_from_model(llm, payload, profile, operators, deadline=None, stats=None):
    """Ask the model for the three parts, then fill in whatever is missing.

    The deterministic text is the fallback for each part separately, so a model
    that answers only one of the three does not lose the other two. The
    deterministic text is also the whole answer when the deadline is spent.
    """
    answer = ""
    deadline = deadline or Deadline()
    if llm is not None and not deadline.expired():
        messages = [
            ("system", prompts.DESCRIPTION_PROMPT),
            ("human", "Return the three labelled lines. Input:\n"
                + json.dumps(payload, default=str, separators=(",", ":"))),
        ]
        try:
            answer = deadline.ask(llm, messages, stats).content
        except Exception as error:
            fallback = cpu_fallback_llm(llm) if is_gpu_failure(error) else None
            if fallback is None:
                answer = ""
            else:
                try:
                    answer = deadline.ask(fallback, messages, stats).content
                except Exception:
                    answer = ""
                else:
                    if stats is not None:
                        stats.add(cpu_fallbacks=1)

    parts = parse(answer)
    for label in const.LABELS:
        parts[label] = _clean(parts[label])
    if not parts[const.IDEA]:
        parts[const.IDEA] = deterministic_idea(profile)
    if not parts[const.DATA]:
        parts[const.DATA] = deterministic_data(profile)
    if not parts[const.OPERATORS]:
        parts[const.OPERATORS] = deterministic_operators(profile, operators)
    if stats is not None and not answer.strip():
        stats.add(deterministic_fallbacks=1)
    # The caveat is added here and not left to the model: a 0.8b model does
    # not reliably state it, and the operators really were drawn at random,
    # so the idea must not read as a validated finding.
    parts[const.IDEA] = _trim(parts[const.IDEA], const.PART_LIMIT)
    parts[const.IDEA] = _with_random_caveat(parts[const.IDEA])
    parts[const.DATA] = _trim(parts[const.DATA], const.PART_LIMIT)
    parts[const.OPERATORS] = _trim(parts[const.OPERATORS], const.PART_LIMIT)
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
    """`text` cut to at most `limit` characters, at a boundary a reader can follow.

    Delegates to `readable.safe_trim`: no half word, no half sentence, no open
    parenthesis. A text with no safe boundary is kept whole.
    """
    from .readable import safe_trim
    return safe_trim(text, limit)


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


def deterministic_idea(profile, facts=None, hypothesis=None):
    """The idea, built from the catalog without the model.

    It states what is observed (the fields the expression reads, as the
    catalog describes them) and then the ONE selected hypothesis, when one
    was selected: `hypothesis` is the text of the validated selection, which
    the readable comment shows too. Different wording, same claim.

    A field whose description is missing is not counted, and the first
    sentence says so. The caveat is always there.
    """
    if facts and "fields" in facts:
        records = facts["fields"]
    else:
        records = profile.get("data", {}).get("fields", [])
    described = [
        record["fieldid"] for record in records
        if record.get("description") or record.get("field_description")
    ]
    if not described:
        observed = (
            "The signal reads fields whose catalog description gives no economic "
            "meaning, so no mechanism can be named from the metadata."
        )
    else:
        observed = "The signal combines " + "; ".join(described) + "."
    if hypothesis:
        return (
            observed + " Hypothesis, not established: "
            + _first_sentence(hypothesis).rstrip(". ") + ". The operators were "
            "drawn at random, so this is a guess, not a finding."
        )
    return (
        observed + " No mechanism is named: what the expression computes is "
        "stated, but nothing in the metadata shows which economic quantity the "
        "signal follows. The operators were drawn at random, so any reading of "
        "this alpha is a guess, not a finding."
    )


def deterministic_data(profile, facts=None):
    """The data rationale, built from the catalog without the model.

    `facts` is the shared representation (`readable.semantic_facts`): its
    field records are the fields the AST really reads, each with `known` set.
    Without it (the model path of `explain`), the profile's field records are
    used directly.
    """
    if facts and "fields" in facts:
        records = facts["fields"]
    else:
        records = data_facts(profile)
    lines = []
    for fact in records:
        if fact.get("description"):
            lines.append(
                f"{fact['fieldid']} measures {_first_sentence(fact['description'])}"
            )
        else:
            lines.append(
                f"{fact['fieldid']} has no catalog description, so what it "
                f"measures is not established"
            )
    if not lines:
        return "The expression reads no field with a catalog description."
    return (
        "These quantities are the ones the catalog describes as: "
        + "; ".join(lines)
        + ". They enter the signal directly, so the signal is only as good as "
        "these descriptions."
    )


def deterministic_operators(profile, operators, facts=None):
    """The operator rationale, built from the operator table without the model.

    `facts` is the shared representation: `facts["operators"]` holds each
    distinct operator once, with its definition, its level and its call count.
    Without it (the model path of `explain`), the profile's levels and the
    operator table are read directly.
    """
    if facts and facts.get("operators"):
        rows = facts["operators"]
    else:
        rows = [
            {"operator": fact["operator"], "level": fact["level"],
             "definition": _first_sentence(fact["description"])}
            for fact in operator_facts(profile, operators)
        ]
    if not rows:
        return "The expression uses no operator the operator table describes."
    # One line per DISTINCT operator, not per call: a blend repeats `rank`
    # a dozen times, and the same description twelve times is noise.
    windows = {}
    for step in (facts or {}).get("steps", []):
        for window in step.get("windows", []):
            windows.setdefault(step["operator"], [])
            if window not in windows[step["operator"]]:
                windows[step["operator"]].append(window)
    by_level = {}
    seen = set()
    for row in rows:
        if row["operator"] in seen:
            continue
        seen.add(row["operator"])
        by_level.setdefault(row["level"] or "unknown", []).append(row)
    # The expression is read from the inside out: leaf operators first, the
    # final combination last. The order of the profile's levels is arbitrary.
    order = ["leaf", "join", "post", "unknown"]
    levels = [level for level in order if level in by_level]
    levels += [level for level in by_level if level not in levels]
    lines = []
    for level in levels:
        for row in by_level[level]:
            description = _first_sentence(row.get("definition", ""))
            over = windows.get(row["operator"])
            horizon = f", window {', '.join(over)}" if over else ""
            label = f"{row['operator']} ({level} level{horizon})"
            lines.append(f"{label}: {description}" if description else label)
    return "The operators in the expression do the following. " + "; ".join(lines)


def _first_sentence(text, limit=160):
    """The first sentence of `text`, at most `limit` characters, never mid-word."""
    text = " ".join((text or "").split())
    if not text:
        return ""
    cut = len(text)
    for mark in (". ", "? ", "! "):
        found = text.find(mark)
        if 0 <= found < cut:
            cut = found + 1
    text = text[:cut].strip()
    if len(text) <= limit:
        return text
    window = text[:limit]
    space = window.rfind(" ")
    return (window[:space] if space > 0 else window).rstrip(",;: ") + "..."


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
