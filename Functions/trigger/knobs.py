"""The knobs a trigger may set, and the values that are legal.

The knobs are the values of the run that a trigger can change: the region,
the theme, the number of leaves, the number of alphas, the number of
workers. They travel from the trigger to the run through the environment
of the run, as JSON, so a tuple keeps its shape.
"""

import json
import os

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
MAIL_KNOBS = {
    "THEME": "list",
    "REGION": "list",
    "FIELD_COUNTS": "ints",
    "ALPHA_COUNT": "int",
    "WORKERS": "int",
}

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
    def valid_themes():
        """The categoryid values a theme may name (see Docs/categoryid.md)."""
        return (
            "model", "analyst", "other", "pv", "fundamental", "sentiment", "risk",
            "option", "news", "earnings", "socialmedia", "insiders", "macro",
            "shortinterest", "institutions", "imbalance",
        )

    @staticmethod
    def parse(body):
        """The knobs of a mail body, or a message saying what is wrong with it.

        The body holds one `KEY=VALUE` per line. A line that is not a knob is
        ignored, so a mail can carry a salutation. A knob whose value is not
        legal is refused: the run would fail hours later, inside the
        platform, where the error is much harder to read.

        Returns `(knobs, error)`. Exactly one of the two is not None.
        """
        knobs = {}
        for line in (body or "").splitlines():
            line = line.strip()
            if not line or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip().upper()
            if key not in MAIL_KNOBS:
                continue
            kind = MAIL_KNOBS[key]
            if kind == "list":
                items = [part.strip() for part in value.split(",") if part.strip()]
                if not items:
                    return None, f"{key} is empty"
                if key == "REGION":
                    unknown = [r for r in items if r.upper() not in TriggerKnobs.valid_regions()]
                    if unknown:
                        return None, f"region unknown: {', '.join(unknown)}"
                    items = [r.upper() for r in items]
                if key == "THEME":
                    unknown = [t for t in items if t.lower() not in TriggerKnobs.valid_themes()]
                    if unknown:
                        return None, f"theme unknown: {', '.join(unknown)}"
                    items = [t.lower() for t in items]
                knobs[key] = items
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

        They arrive as JSON so a tuple and a list keep their shape: the
        `FIELD_COUNTS=(2,3)` of a trigger must stay a tuple of two numbers and
        not become the string "2,3". JSON has no tuple, so the knobs that
        are a tuple of numbers are put back into one — otherwise the run
        would see a list where the default is a tuple.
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
        overrides = {key: value for key, value in knobs.items() if key in MAIL_KNOBS}
        if "FIELD_COUNTS" in overrides:
            overrides["FIELD_COUNTS"] = tuple(overrides["FIELD_COUNTS"])
        return overrides
