"""The knobs a trigger may set, and the values that are legal.

The knobs are the values of the run that a trigger can change: the region,
the theme field, the number of leaves, the number of alphas, the number of
workers. They travel from the trigger to the run through the environment
of the run, as JSON, so a tuple keeps its shape.

`THEME_FIELD` is the categoryid values the FIELD DRAW is restricted to. The
name says "field" on purpose: the knob filters the **fields** the
expression is drawn from, and it has nothing to do with the platform's
"themes" (the business concept of a Power Pool Thematic tournament). The
two share a word and nothing else.
"""

import json
import os
import re

from Functions import constants as const

# Where the knobs of a trigger wait for the run. The environment of the
# child process, not a file: the run reads them once, at its start.
RUN_OVERRIDES_ENV = "BRAIN_RUN_OVERRIDES"

# The knobs a trigger may set, and how each one is read out of the mail.
# A knob that is not listed here cannot be set by a trigger: the list is
# the whole surface a trigger can reach.
#
# `ALPHA_COUNT` is bounded because each alpha costs one simulation slot of
# the platform (4 a day), and `FIELD_COUNTS` is bounded because n leaves
# need n-1 joins and the operator budget is 14.
#
# The seven narrowing knobs all mean the same thing: an EMPTY value does
# not narrow (it is "everything"), a non-empty value FORCES the run to
# what it names. `DELAY` is a list of numbers, so it has a kind of its
# own — the `ints` kind is bounded to the field counts, so the delays
# need one that is not.
MAIL_KNOBS = {
    "THEME_FIELD": "list",
    "SUB_CATEGORY": "list",
    "DATASET": "list",
    "REGION": "list",
    "DELAY": "delays",
    "UNIVERSE": "list",
    "NEUTRALIZATION": "list",
    "FIELD_COUNTS": "ints",
    "ALPHA_COUNT": "int",
    "WORKERS": "int",
    "MODE": "mode",
}

# The shape of a knob NAME: letters, digits and underscores.
#
# A line of the mail that carries an `=` names a knob when the name is
# written the way knob names are written: in capitals, or with an
# underscore in it. A name that is neither ("thanks=alot") is prose that
# happens to carry an `=`, and a mail may greet and sign itself. The
# shape is what tells the two apart, so a mistyped knob is REFUSED
# instead of being swallowed as prose.
KNOB_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")


def is_knob_name(name):
    """Whether a name was written in the shape of a knob name."""
    if not KNOB_NAME.fullmatch(name):
        return False
    return "_" in name or name == name.upper()

# The three modes of a run.
#
# `theme` is the mode that FOLLOWS the two narrowing knobs: the run draws
# its scope from `REGION` and its fields from `THEME_FIELD`, and a knob
# that is empty narrows nothing. Its threshold is the threshold of a
# theme power pool (1.0), NOT the threshold of the platform.
#
# `regular` is the mode that does NOT: the run takes everything — every
# region, every category — and the two knobs are emptied to say so. Its
# threshold is the `LOW_SHARPE` limit of the platform.
#
# `theme-regular` is the mode that FOLLOWS the knobs like `theme` but
# scores like `regular`: the run draws its scope from `REGION` and its
# fields from `THEME_FIELD`, and an alpha is a candidate when it clears
# the platform limit (2.69 on delay 0, 1.58 on delay 1, and the higher
# CHN limits). It is the mode for "mine this region, this theme — but
# only hand me what the platform would accept".
#
# A mode is a decision about the run, and it outranks the knobs it covers:
# `REGION=USA` together with `MODE=regular` is a run over every region,
# because the mode is what the operator asked for last.
MODE_THEME = "theme"
MODE_REGULAR = "regular"
MODE_THEME_REGULAR = "theme-regular"
MODES = (MODE_THEME, MODE_REGULAR, MODE_THEME_REGULAR)

# A mode may also be written with an underscore where the name has a
# hyphen. The name of the mode is a word, not a path: `theme_regular` and
# `theme-regular` are the same mode, and a mail that writes it the
# underscore way says the same thing as one that writes the hyphen way.
MODE_ALIASES = {
    "theme_regular": MODE_THEME_REGULAR,
}


def canonical_mode(mode):
    """The current name of a mode, whatever spelling it arrived in."""
    return MODE_ALIASES.get(mode, mode)

# The name each knob had before it was renamed. `THEME` became
# `THEME_FIELD` when the knob was recognised as what it actually
# filters: the FIELDS the expression is drawn from, not the platform's
# tournament themes. `THEME_MODE` became `MODE` when the mode of the run
# was given a name of its own.
#
# An order that was already written keeps the old name, so the old name
# is resolved wherever a knob name enters the system: the body of a
# mail, and the environment of a run. The resolution has to happen at
# every entry, because a knob name that is not known is REFUSED, not
# ignored — a refused name is told to the operator, but an unknown name
# would mean the order is dropped and the run starts with the default
# instead. Resolving in one place only would leave the other entry with
# the same silent drop.
KNOB_ALIASES = {
    "THEME": "THEME_FIELD",
    "THEME_MODE": "MODE",
}


def canonical_knob(name):
    """The current name of a knob, whatever spelling it arrived in."""
    return KNOB_ALIASES.get(name, name)


# The maximum of alphas one knob may ask for. It is a ceiling, not a
# target: the batch of the project is FIELD_COUNTS=(2,3) with
# ALPHA_COUNT=45, which is 90 alphas in total, so a cap of 60 refused
# mail the operator had every right to send — the trigger died in
# silence and the operator was told nothing.
MAX_ALPHA_COUNT = 200
MAX_FIELD_COUNT = 3
MAX_WORKERS = 16


class TriggerKnobs:
    """The knobs of a trigger: parsed from a mail, read from the environment.

    The two ends of the hand-over are here: `parse` reads the body of a
    trigger mail, `from_env` reads what the trigger left in the
    environment of the run. The knobs themselves travel as JSON, so a
    tuple and a list keep their shape.
    """

    @staticmethod
    def valid_regions():
        """The region codes the platform knows, from the snapshot of the scopes."""
        import yaml

        scopes = yaml.safe_load(const.SCOPES_PATH.read_text(encoding="utf-8"))["scopes"]
        return sorted({pair["region"] for pair in scopes})

    @staticmethod
    def valid_theme_fields():
        """The categoryid values a theme field may name (see ../../Docs/platform/categoryid.md)."""
        return (
            "model", "analyst", "other", "pv", "fundamental", "sentiment", "risk",
            "option", "news", "earnings", "socialmedia", "insiders", "macro",
            "shortinterest", "institutions", "imbalance",
        )

    @staticmethod
    def valid_universes():
        """The universe names the platform knows, from the snapshot of the scopes.

        A universe name is not globally unique (TOP3000 is a universe of
        both USA and GLB), so the name alone says nothing about the region:
        the scope is always the full triple.
        """
        import yaml

        scopes = yaml.safe_load(const.SCOPES_PATH.read_text(encoding="utf-8"))["scopes"]
        return sorted({name for pair in scopes for name in pair["universes"]})

    @staticmethod
    def valid_delays():
        """The delays the platform accepts (see config/scopes.yaml)."""
        import yaml

        scopes = yaml.safe_load(const.SCOPES_PATH.read_text(encoding="utf-8"))["scopes"]
        return sorted({pair["delay"] for pair in scopes})

    @staticmethod
    def _taxonomy():
        """The snapshot of the catalog taxonomy (config/taxonomy.yaml).

        It holds the three levels of the catalog: the categories, the
        subcategories and the datasets, with the nesting between them.
        """
        import yaml

        return yaml.safe_load(const.TAXONOMY_PATH.read_text(encoding="utf-8"))

    @staticmethod
    def valid_sub_categories():
        """The subcategoryid values a sub category may name."""
        return sorted(TriggerKnobs._taxonomy()["subcategories"])

    @staticmethod
    def valid_datasets():
        """The datasetid values a dataset may name."""
        return sorted(TriggerKnobs._taxonomy()["datasets"])

    @staticmethod
    def valid_neutralizations():
        """The neutralization modes the project accepts.

        The platform publishes a longer list for ASI, EUR and GLB, which add
        COUNTRY, but the common eleven are the ones a draw may pick, so one
        alpha's neutralization is comparable with another's in any region.
        """
        from Functions.generation.expression_builder import ExpressionBuilder

        return list(ExpressionBuilder.NEUTRALIZATIONS)

    @staticmethod
    def parse(body):
        """The knobs of a mail body, or a message saying what is wrong with it.

        The body holds one `KEY=VALUE` per line. A line that carries no `=`
        is ignored, so a mail can carry a salutation. A line that names a
        knob that does not exist is REFUSED: the order is not run with the
        default of that knob, it is refused and the operator is told which
        name was not understood. A knob whose value is not legal is refused
        for the same reason: the run would fail hours later, inside the
        platform, where the error is much harder to read.

        A list knob with an empty value is NOT a missing value: it is the
        order "do not narrow this down" — `REGION=` draws from every region,
        `THEME_FIELD=` from every category. The run reads an empty list the
        same way it reads the empty default of the config.

        An old spelling of a knob (`THEME` for `THEME_FIELD`, `THEME_MODE`
        for `MODE`) is resolved to the current name before the lookup, so a
        mail written before the rename still sets the knob it names.

        Returns `(knobs, error)`. Exactly one of the two is not None.
        """
        knobs = {}
        for line in (body or "").splitlines():
            line = line.strip()
            if not line or "=" not in line:
                continue
            raw_key, _, value = line.partition("=")
            raw_key = raw_key.strip()
            key = canonical_knob(raw_key.upper())
            if key not in MAIL_KNOBS:
                if not is_knob_name(raw_key):
                    # A line of prose that happens to carry an `=`. A
                    # mail may greet, and may sign itself.
                    continue
                # A name written in the shape of a knob (`THEME_MODE`,
                # `ALPHA_COUNTS`) but that is not one. It is refused
                # rather than ignored: a knob that is ignored is a knob
                # the run does with its default, and the operator is
                # told nothing. The order is written by a human, so a
                # name that is not understood is a mistake to report,
                # not a line to swallow.
                return None, f"knob unknown: {raw_key.upper()}"
            kind = MAIL_KNOBS[key]
            if kind == "list":
                items = [part.strip() for part in value.split(",") if part.strip()]
                if not items:
                    # An empty list knob is not a missing value: it is the
                    # order "do not narrow this down". The run reads an
                    # empty REGION as "draw from every region" and an
                    # empty THEME_FIELD as "draw from every category" —
                    # the same thing the defaults of the config mean, so
                    # the operator writes what they mean instead of
                    # having to know which lines to leave out.
                    knobs[key] = []
                    continue
                if key == "REGION":
                    unknown = [r for r in items if r.upper() not in TriggerKnobs.valid_regions()]
                    if unknown:
                        return None, f"region unknown: {', '.join(unknown)}"
                    items = [r.upper() for r in items]
                if key == "THEME_FIELD":
                    unknown = [t for t in items if t.lower() not in TriggerKnobs.valid_theme_fields()]
                    if unknown:
                        return None, f"theme field unknown: {', '.join(unknown)}"
                    items = [t.lower() for t in items]
                if key == "SUB_CATEGORY":
                    unknown = [s for s in items if s.lower() not in TriggerKnobs.valid_sub_categories()]
                    if unknown:
                        return None, f"sub category unknown: {', '.join(unknown)}"
                    items = [s.lower() for s in items]
                if key == "DATASET":
                    unknown = [d for d in items if d.lower() not in TriggerKnobs.valid_datasets()]
                    if unknown:
                        return None, f"dataset unknown: {', '.join(unknown)}"
                    items = [d.lower() for d in items]
                if key == "UNIVERSE":
                    unknown = [u for u in items if u.upper() not in TriggerKnobs.valid_universes()]
                    if unknown:
                        return None, f"universe unknown: {', '.join(unknown)}"
                    items = [u.upper() for u in items]
                if key == "NEUTRALIZATION":
                    unknown = [n for n in items if n.upper() not in TriggerKnobs.valid_neutralizations()]
                    if unknown:
                        return None, f"neutralization unknown: {', '.join(unknown)}"
                    items = [n.upper() for n in items]
                knobs[key] = items
            elif kind == "delays":
                try:
                    items = [int(part.strip()) for part in value.split(",") if part.strip()]
                except ValueError:
                    return None, f"{key} is not a list of numbers"
                if not items:
                    # An empty list knob is not a missing value: it is the
                    # order "do not narrow this down" — DELAY= draws from
                    # every delay.
                    knobs[key] = []
                    continue
                legal = TriggerKnobs.valid_delays()
                unknown = [n for n in items if n not in legal]
                if unknown:
                    return None, f"delay unknown: {', '.join(str(n) for n in unknown)}"
                knobs[key] = items
            elif kind == "mode":
                mode = canonical_mode(value.strip().lower())
                if mode not in MODES:
                    return None, f"{key} unknown: {value.strip()}"
                knobs[key] = mode
            elif kind == "ints":
                try:
                    items = [int(part.strip()) for part in value.split(",") if part.strip()]
                except ValueError:
                    return None, f"{key} is not a list of numbers"
                if not items:
                    return None, f"{key} is empty"
                if any(n < 1 or n > MAX_FIELD_COUNT for n in items):
                    return None, f"{key} must be between 1 and {MAX_FIELD_COUNT}"
                knobs[key] = tuple(items)
            else:
                try:
                    number = int(value.strip())
                except ValueError:
                    return None, f"{key} is not a number"
                if key == "ALPHA_COUNT" and not 1 <= number <= MAX_ALPHA_COUNT:
                    return None, f"{key} must be between 1 and {MAX_ALPHA_COUNT}"
                if key == "WORKERS" and not 1 <= number <= MAX_WORKERS:
                    return None, f"{key} must be between 1 and {MAX_WORKERS}"
                knobs[key] = number
        return knobs, None

    @staticmethod
    def from_env():
        """The knobs the environment of the run carries, or nothing.

        The knobs arrive as JSON so a tuple and a list keep their shape: the
        `FIELD_COUNTS=(2,3)` of a trigger must stay a tuple of two numbers and
        not become the string "2,3". JSON has no tuple, so the knobs that
        are a tuple of numbers are put back into one — otherwise the run
        would see a list where the default is a tuple.

        A knob that arrives under an old name is read under its current
        name, like the body of a mail is.
        """
        raw = os.environ.get(RUN_OVERRIDES_ENV)
        if not raw:
            return {}
        try:
            knobs = json.loads(raw)
        except ValueError:
            return {}
        if not isinstance(knobs, dict):
            return {}
        overrides = {}
        for key, value in knobs.items():
            key = canonical_knob(key)
            if key in MAIL_KNOBS:
                overrides[key] = value
        if "FIELD_COUNTS" in overrides:
            overrides["FIELD_COUNTS"] = tuple(overrides["FIELD_COUNTS"])
        if isinstance(overrides.get("MODE"), str):
            overrides["MODE"] = canonical_mode(overrides["MODE"].lower())
        return overrides
