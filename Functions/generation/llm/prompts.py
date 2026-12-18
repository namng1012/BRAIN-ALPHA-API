"""The prompts of the language-model builders.

Every prompt is here, together, because each is the wire format of the
model: the answer is parsed back by the same markers the prompt asks for,
so a change to a prompt is a change to one file.

Two families of prompt live here:

- the PRODUCTION ones (`READABLE_PLAN_PROMPT`), which ask for the one
  structured answer the production path uses: optional names for the
  requested nodes, a hypothesis id and a hint id;
- the BENCHMARK ones (`READABLE_PROMPT`, `DESCRIPTION_PROMPT`), which keep
  the free-form shape the benchmark compares against. They are not used by
  the production path any more, and are kept because the comparison is the
  reason they exist.

None of them lets the model write executable FASTEXPR.
"""

READABLE_PROMPT = """You describe quantitative alpha signals for human readers.

Input: JSON with the expression, the fields it reads (fieldid + what the field
measures), the operators it uses, and candidate subexpressions.

Write three prose fields:
- implementation: 3 to 6 complete sentences, from the outermost call inwards.
  Say what each step produces and what it measures, using only the supplied
  field descriptions, and keep the numeric parameters (window, lag, k).
- hypothesis: 1 or 2 complete sentences naming the economic mechanism the
  signal could capture, built on what the fields measure. Say that the
  operators were drawn at random, so it is a guess, not a finding.
- hint: one full sentence with a concrete next test.
Never invent what a vendor field means. Use only the supplied descriptions.
Never list operator names alone. Every sentence must be complete.
Do not copy any sentence of these instructions into your answer.
"""

SELECT_PROMPT = """You pick the best hypothesis about a quantitative alpha.

The candidates are already written and each one is grounded in a field the
expression really reads. Answer with the id of the candidate that best fits the
expression: prefer the one whose field is central to the signal (it appears in
the outermost calls), and prefer "co-movement" when the expression correlates
two quantities, "repricing" when it ranks one over time.

Answer with one id from the list, nothing else.
"""

SELECT_HINT_PROMPT = """You pick the next test for a quantitative alpha.

Answer with the number of the most useful test from the list, nothing else.
"""

# ---------------------------------------------------------------------------
# The production prompt: ONE request per alpha
# ---------------------------------------------------------------------------

READABLE_PLAN_PROMPT = """You name parts of a quantitative alpha and pick its reading.

Input: JSON with the expression, the fields it reads (fieldid + what the field
measures), the operators it uses, and the subexpressions that may be named.

Answer in JSON with three fields:
- aliases: a list of {{"node_id": ..., "name": ...}}. Only for node ids in
  requested_node_ids, at most {max_aliases} of them, and an empty list when no
  name helps. A name is lowercase letters, digits and underscores, starts with
  a letter, and says what the subexpression MEASURES (revision_signal, not
  ts_rank). Never reuse a field name or an operator name as a name.
- hypothesis_id: one id of hypothesis_candidates, the one that best fits the
  expression: "f0_unknown" is the neutral candidate and names no mechanism,
  so pick it when the metadata does not justify an economic story. The field
  candidates are speculative: "repricing" when the expression ranks one
  quantity over time, "co-movement" when it correlates two quantities.
- hint_id: one id of hint_candidates, the most useful next test.

Never invent what a vendor field means: use only the supplied descriptions.
Do not copy any sentence of these instructions into your answer.
"""

# ---------------------------------------------------------------------------
# The prompt of the description builder
# ---------------------------------------------------------------------------

DESCRIPTION_PROMPT = """You write the description of a quantitative alpha for the platform.

You do NOT write, edit, simplify or reorder executable FASTEXPR.

Answer with exactly three lines, each starting with one of these labels:
Idea:
Rationale for data used:
Rationale for operators used:

Idea: the economic mechanism the signal could be capturing, in one or two
COMPLETE sentences. Build it on what the fields measure, in your own words: name
the quantity a field stands for instead of pasting the vendor's sentence. You
MUST end it with the sentence "The operators were drawn at random, so this is a
guess about the mechanism and not a finding." Never answer with null and never
refuse.

Rationale for data used: why these fields, in the terms of the descriptions you
were given. Quote what each field measures and say why that quantity belongs
in this signal. Never invent what a vendor field means; rely only on the
supplied descriptions. Finish every quotation: a cut-off quote is worse than a
short paraphrase.

Rationale for operators used: why these operators, in the terms of the
descriptions you were given. Say what each one does to the signal, and where
it sits in the expression. Write full sentences, not a bare list of operator
names. The operators were drawn at random, so write the reasoning as what the
operator does here, not as a claim that the operator was chosen to achieve an
effect.

Use the supplied field and operator descriptions. If a field has no
description, say that the field's meaning is not established rather than
guessing.

Keep each part under 400 characters. Write plain prose, no markdown, no code.
"""

