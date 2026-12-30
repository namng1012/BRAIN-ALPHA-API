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
from typing import Any

from Functions import constants as const

# Where the knobs of a trigger wait for the run. The environment of the
# child process, not a file: the run reads them once, at its start.
RUN_OVERRIDES_ENV = "BRAIN_RUN_OVERRIDES"

# The knobs a trigger may set, and how each one is read out of the mail.
# A knob that is not listed here cannot be set by a trigger: the list is
# the whole surface a trigger can reach.
#
# `ALPHA_COUNT` is bounded because each alpha costs one simulation slot of
# the platform (4 a day). `FIELD_COUNTS` accepts any positive count; the
# expression builder enforces the operator budget for the selected mode.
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
    "SIM_MODE": "sim_mode",
    "NUM_BATCH": "int",
    "UNDERUTILIZED_MODE": "underutilized_mode",
    "MIN_ALPHACOUNT": "int",
    "MIN_COVERAGE": "float",
    "MAX_VALUE_SCORE": "float",
    "MIN_VALUE_SCORE": "float",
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
# `spa-regular` builds SECONDARY alphas: it blends two alphas the store
# already measured (`const.SPA_MODE`). It keeps the three scope knobs — the
# store is read per scope — and empties the three field knobs, because a
# blend reads no field. Its threshold is the platform limit, like
# `theme-regular`.
MODE_SPA_REGULAR = const.SPA_MODE
MODES = (MODE_THEME, MODE_REGULAR, MODE_THEME_REGULAR, MODE_SPA_REGULAR)

# A mode may also be written with an underscore where the name has a
# hyphen. The name of the mode is a word, not a path: `theme_regular` and
# `theme-regular` are the same mode, and a mail that writes it the
# underscore way says the same thing as one that writes the hyphen way.
MODE_ALIASES = {
    "theme_regular": MODE_THEME_REGULAR,
    "spa_regular": MODE_SPA_REGULAR,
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


def carries_knob(body):
    """Does this body ask for a run, or is it only prose?

    A mail that answers a refusal in the thread of the trigger carries the
    corrected config of the run. It is a trigger of its own, even though
    it is a reply — the operator corrected one value and sent it back
    instead of writing a new mail.

    The quoted lines are NOT counted: a mail client quotes the mail it
    answers, so the refused config (`ALPHA_COUNT=9999`) comes back inside
    the reply, and reading it would trigger the run the operator is
    fixing. Only the lines the operator WROTE carry his intent.

    The test is deliberately loose: it asks whether the body holds a line
    that names a knob, not whether the knobs of that line are legal. The
    legality is decided by `TriggerKnobs.parse`, which reports it to the
    operator in the thread.

    A line names a knob in the same way `TriggerKnobs.parse` decides it:
    the name is a knob the project knows, or a name written in the shape
    of a knob name (`ALPHA_COUNTS`) that the parse will refuse. A name
    that is neither (`thanks=alot`) is prose and is not counted.
    """
    for line in (body or "").splitlines():
        line = line.strip()
        if not line or line.startswith(">"):
            continue
        raw_key, sep, _ = line.partition("=")
        if not sep:
            continue
        raw_key = raw_key.strip()
        if canonical_knob(raw_key.upper()) in MAIL_KNOBS:
            return True
        if is_knob_name(raw_key):
            return True
    return False


# The defaults of the two draw filters in `main()`. The webmail guard has to
# evaluate the same pool the run will draw from when the mail leaves either
# knob out.
DEFAULT_UNDERUTILIZED_MODE = "OFF"
DEFAULT_MIN_ALPHACOUNT = 100
DEFAULT_MIN_COVERAGE = 0.8
DEFAULT_MAX_VALUE_SCORE = 4
DEFAULT_MIN_VALUE_SCORE = 1
UNDERUTILIZED_MODES = ("ON", "OFF", "BOTH")

# The maximum of alphas one knob may ask for. It is the DAILY quota of
# simulations of the platform, so a mail that asks for more is refused
# before the run starts — a run that runs out of quota stops in the
# middle, after it has already spent the login of the day.
#
# The cap is on `ALPHA_COUNT` ALONE, and `ALPHA_COUNT` is the number of
# alphas of ONE entry of `FIELD_COUNTS` (see `main.py`, where the default
# is two entries). So the total of a run is
# `len(FIELD_COUNTS) * ALPHA_COUNT` — with the default two entries and
# this cap, a run may ask for twice the daily quota.
MAX_ALPHA_COUNT = 5000
MAX_FIELD_COUNT_BY_MODE = {
    "theme": 3,
    "regular": 2,
    # A `spa-regular` alpha is ONE blend, so a second entry of FIELD_COUNTS
    # would only multiply the total by a count the mode does not use. The
    # knob is accepted at 1 and refused above it; `apply_mode` puts it there
    # when the mail says nothing.
    const.SPA_MODE: 1,
}
# The floor of FIELD_COUNTS of a mode. `theme-regular` is the mode that
# spends the operator budget, so it asks for at least three leaves.
MIN_FIELD_COUNT_BY_MODE = {
    "theme-regular": 3,
}
MAX_WORKERS = 8


# The knobs that narrow what the run draws. They all mean the same
# thing: an empty list does not narrow (it is "everything"), and a
# non-empty list forces the draw to what it names.
#
# Three of them narrow the SCOPE (the market the alpha is built for):
# `REGION`, `DELAY`, `UNIVERSE`. Two of them narrow the FIELDS (the
# catalog the expression reads): `THEME_FIELD`, `SUB_CATEGORY`,
# `DATASET`. The last one is a SETTING of the measurement, not a
# filter: `NEUTRALIZATION` says how the alpha is neutralized.
#
# They live HERE, and not in `main.py`, because two processes need
# them: the run decides them (`RunLogic.apply_mode`) and the watcher of
# the mailbox decides them too, before it starts a run (`parse`). A
# mode that the watcher ignored would refuse a mail that the run would
# have accepted — and a knob the run empties but the watcher still
# checks is a knob that is refused for a reason that no longer exists.
NARROWING_KNOBS = (
    "REGION",
    "DELAY",
    "UNIVERSE",
    "THEME_FIELD",
    "SUB_CATEGORY",
    "DATASET",
    "NEUTRALIZATION",
)

# The value of `REGION` when the run starts and the mail names none: the
# default of `main()`. It is here, and not only in `main.py`, because the
# watcher of the mailbox has to validate a mail against the SAME scope the
# run will draw from. Validated against "every region" a mail is accepted,
# and the run then pins to this one and refuses.
DEFAULT_REGION = ("GLB",)

# The modes that run over ONE region: a batch is locked on its region, so a
# run that drew several of them would split its batches. The operator
# chooses that region; when the mail names several, the FIRST one is kept.
SINGLE_REGION_MODES = (MODE_THEME, MODE_THEME_REGULAR, MODE_SPA_REGULAR)


def effective_scopes(builder, region_codes, delay_codes=(), universe_names=()):
    """The scopes of `builder` that the three scope knobs keep.

    Empty knobs do not narrow: an empty `REGION` means every region of the
    catalog, an empty `DELAY` every delay, an empty `UNIVERSE` every universe.
    """
    regions = set(region_codes or ())
    delays = set(delay_codes or ())
    universes = set(universe_names or ())
    return [
        scope for scope in builder.scopes
        if (not regions or scope["region"] in regions)
        and (not delays or scope["delay"] in delays)
        and (not universes or scope["universe"] in universes)
    ]


def effective_regions(region_codes=()):
    """The regions a run draws from: the knob, or the default when it is empty."""
    return list(region_codes) if region_codes else list(DEFAULT_REGION)


def apply_mode(config):
    """The narrowing knobs, as the mode of the run decides them.

    `MODE=theme` and `MODE=theme-regular` leave them as they are: the run
    follows the knobs, and an empty one narrows nothing. `MODE=regular`
    takes everything — every region, every category — so every knob is
    emptied to say so.

    `MODE=spa-regular` empties the FIELD knobs alone: a blend of two
    measured alphas reads no field of the catalog, so `THEME_FIELD`,
    `SUB_CATEGORY` and `DATASET` have nothing left to narrow. The three
    SCOPE knobs stay — the store is read per scope — and so does
    `NEUTRALIZATION`, which is a setting of the measurement, not a filter
    of a draw. `FIELD_COUNTS` is forced to `(1,)`: one blend is one alpha,
    so a second entry would only multiply the total.

    The mode also decides the operator budget: `theme` uses 8, `regular`
    uses the platform ceiling, and `theme-regular` keeps the configured
    project limit.

    The mode is applied HERE, once, after every override has landed, so
    that every reader of the knobs downstream sees the same value.
    Deciding it in two places would let the scope be drawn from one set of
    regions and the fields from another.
    """
    mode = config.get("MODE")
    if mode == "regular":
        for knob in NARROWING_KNOBS:
            config[knob] = []
        config["OPERATOR_LIMIT"] = 64
    elif mode == const.SPA_MODE:
        for knob in ("THEME_FIELD", "SUB_CATEGORY", "DATASET"):
            config[knob] = []
        config["FIELD_COUNTS"] = (1,)
    if mode in SINGLE_REGION_MODES:
        # One region per run: the first one the mail named, and nothing else.
        # A batch is locked on its region, so a run that drew several of them
        # would split its batches. Recorded so the run announces the cut.
        regions = list(config.get("REGION") or ())
        if len(regions) > 1:
            config["REGION"] = regions[:1]
            config["REGION_CUT"] = {"requested": regions, "used": regions[:1]}
    budget = const.OPERATOR_LIMIT_BY_MODE.get(mode)
    if budget is not None:
        config["OPERATOR_LIMIT"] = budget
    _align_num_batch(config)
    _align_batch_total(config)
    return config


def _align_num_batch(config):
    """Clamp `NUM_BATCH` to what the platform allows, never refusing the mail.

    `NUM_BATCH` is how many batches of a region group run at once, and it is
    only read in `SIM_MODE=multi` and outside `MODE=regular` (whose figure is
    fixed at `REGULAR_CONCURRENT_BATCHES`). A value above the ceiling of the
    region group is lowered to it: the operator asked for more than the
    platform gives, and the run still starts.
    """
    num_batch = config.get("NUM_BATCH")
    if num_batch is None:
        return config
    if config.get("SIM_MODE") != "multi" or config.get("MODE") == MODE_REGULAR:
        del config["NUM_BATCH"]
        return config
    regions = effective_regions(config.get("REGION") or ())
    region = regions[0] if len(regions) == 1 else None
    ceiling = const.num_batch_ceiling(region)
    asked = int(num_batch)
    # A count below one is not a number of batches: the default of the
    # region group is used, and the mail still starts its run.
    default = (const.MULTI_SUBMIT_BATCHES_BY_REGION.get(region, const.MULTI_SUBMIT_BATCHES_DEFAULT)
               if region is not None else const.MULTI_SUBMIT_BATCHES_DEFAULT)
    used = min(asked, ceiling) if asked > 0 else default
    if used != asked:
        config["NUM_BATCH_CLAMPED"] = {"requested": asked, "used": used}
    config["NUM_BATCH"] = used
    return config


def _align_batch_total(config):
    """Make the total count of the alphas fill whole batches.

    The modes of `const.MULTI_SIMULATION_MODES` post their alphas in
    MULTI-SIMULATIONS, and a batch carries a fixed number of them (10, or
    4 for GLB; `regular` always carries 4). A total that does not fill
    whole batches leaves a partial batch at the end of the run.

    The total of a run is `len(FIELD_COUNTS) * ALPHA_COUNT`, and both
    knobs are the operator's. So the total is raised to the next count
    that fills whole batches — and the count per entry of FIELD_COUNTS
    follows, because it has to stay an integer. This holds for `regular`
    too: its batch size does not depend on the region, but a partial batch
    is still a partial batch.

    The regions of the run decide the batch size, except for `regular`
    whose batch size does not depend on the region.

    The raise is recorded in `ALPHA_TOTAL_ALIGNED` so the run announces it:
    the operator asked for one number and the run uses another.
    """
    mode = config.get("MODE")
    if mode not in const.MULTI_SIMULATION_MODES:
        return config
    field_counts = config.get("FIELD_COUNTS") or (1,)
    field_count = len(field_counts)
    regions = config.get("REGION") or []
    total = field_count * int(config.get("ALPHA_COUNT", 0))
    new_total, per_entry = const.align_alpha_total(total, regions, field_count,
                                                   mode=mode)
    if new_total == total:
        return config
    config["ALPHA_COUNT"] = per_entry
    config["ALPHA_TOTAL_ALIGNED"] = {
        "requested_total": total,
        "aligned_total": new_total,
        "batch_divisor": const.multi_batch_divisor(regions, mode=mode),
    }
    return config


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
    def _scope_pairs():
        """The (region, delay) pairs of the platform, with their universes.

        The snapshot of `OPTIONS /simulations` (`config/scopes.yaml`). It
        is the same file the run reads (`CatalogBuilder.pairs`), so the
        pool built here is the pool the run will build.
        """
        import yaml

        return yaml.safe_load(
            const.SCOPES_PATH.read_text(encoding="utf-8"))["scopes"]

    @staticmethod
    def scope_pool(regions=(), delays=(), universes=(), pairs=None):
        """The scopes the three scope knobs leave, and the ones they prune.

        The pool is the shape of `config/scopes.yaml`: a scope is the
        triple (region, delay, universe), and a scope stays in the pool
        when its region is among `regions`, its delay among `delays` and
        its universe among `universes`. An empty knob does not narrow: an
        empty `REGION` means every region the platform has, an empty
        `DELAY` every delay, an empty `UNIVERSE` every universe.

        A region whose scopes are all narrowed away is PRUNED and
        reported, because a region that cannot be drawn from is a fact
        the operator has to see. A pool left with no scope at all is a
        configuration error.

        `pairs` is the list of the (region, delay) pairs with their
        universes. It defaults to the snapshot of the scopes — the file
        the watcher of the mailbox reads, since it has no builder yet. The
        run passes the pairs of its own builder, so the message describes
        the scopes that run will really draw from.

        Returns `(pool, pruned)`. `pool` is the list of the scope keys
        that survive — `REGION_DELAY_UNIVERSE`, the key of the cache
        folder of that scope — and `pruned` the list of the regions that
        were narrowed away.
        """
        if pairs is None:
            pairs = TriggerKnobs._scope_pairs()
        want_regions = set(regions)
        want_delays = set(delays)
        want_universes = set(universes)
        pool = []
        pruned = []
        for region in sorted({pair["region"] for pair in pairs}):
            if want_regions and region not in want_regions:
                continue
            kept = []
            for pair in pairs:
                if pair["region"] != region:
                    continue
                if want_delays and pair["delay"] not in want_delays:
                    continue
                names = [name for name in pair["universes"]
                         if not want_universes or name in want_universes]
                for name in names:
                    kept.append(f"{region}_{pair['delay']}_{name}")
            if not kept:
                # A region the mail NAMED and that has no scope left is
                # pruned and reported; a region the mail did not name is
                # not in the pool at all and there is nothing to report.
                if region in want_regions:
                    pruned.append(region)
                continue
            pool.extend(kept)
        return pool, pruned

    @staticmethod
    def scope_pool_error(regions=(), delays=(), universes=(), pairs=None):
        """The message of a pool that has no scope left, or None.

        One wording, used by BOTH ends: the watcher of the mailbox (which
        refuses the mail before a run starts) and the run itself (which
        raises when the pool turns out to be empty). The operator must
        read the same sentence whichever end caught it.
        """
        if pairs is None:
            pairs = TriggerKnobs._scope_pairs()
        pool, pruned = TriggerKnobs.scope_pool(regions, delays, universes, pairs)
        if pool:
            return None
        named = ", ".join(
            f"{name}={list(value)}" for name, value in (
                ("REGION", regions), ("DELAY", delays), ("UNIVERSE", universes))
            if value
        ) or "REGION=[], DELAY=[], UNIVERSE=[]"
        parts = [f"No scope left: {named} select no (region, delay, "
                 f"universe) the platform accepts."]
        if pruned:
            parts.append(f"Regions whose scopes were all pruned: {', '.join(pruned)}.")
        # The scopes the named regions DO have, whatever the delay and the
        # universe knobs say: the operator needs to see what the platform
        # offers for that region to know what to write instead of guessing.
        available = []
        for pair in pairs:
            if regions and pair["region"] not in set(regions):
                continue
            for universe in pair["universes"]:
                available.append(
                    f"{pair['region']}_{pair['delay']}_{universe}")
        if available:
            shown = ", ".join(available[:12])
            if len(available) > 12:
                shown += "…"
            parts.append(f"Scopes available for those regions: {shown}.")
        return " ".join(parts)

    @staticmethod
    def validate_scope_pool(knobs):
        """The scope knobs of a mail, checked against the snapshot of the scopes.

        Returns the error message, or None when the pool is not empty.

        The check is here, in the watcher of the mailbox, and not in the
        run: a mail whose scope knobs leave no scope at all cannot
        produce a single alpha, and the run would find that out AFTER
        it has opened a session — one login of the budget of the day
        (15) spent to learn something the snapshot of the scopes already
        said.

        The mode is applied first: `MODE=regular` empties the scope
        knobs, so a mail that names `REGION=USA` together with
        `MODE=regular` is a run over every region and NOT a run that is
        refused for naming a region.

        A mail of `MODE=spa-regular` is checked against the SPA STORE and
        not only against the platform: a scope the platform serves is still
        unusable when its table holds fewer than `SPA_MIN_LEGS` measured
        alphas. The two checks say different things and both are kept — a
        `REGION` the platform does not have is a typo, a `REGION` whose
        store is thin is a fact about the store.

        An empty `REGION` is validated as `DEFAULT_REGION`, not as every
        region: the run pins to the default when the mail names none, so a
        mail validated against every region is accepted and the run then
        refuses it.
        """
        effective = apply_mode(dict(knobs))
        regions = effective_regions(effective.get("REGION") or ())
        pool_error = TriggerKnobs.scope_pool_error(
            regions,
            effective.get("DELAY") or (),
            effective.get("UNIVERSE") or (),
        )
        if pool_error is not None:
            return pool_error
        if effective.get("MODE") != const.SPA_MODE:
            return TriggerKnobs._drawable_pool_error(effective, regions)
        from Functions.submit.spa_store import spa_pool_error

        return spa_pool_error(
            regions,
            effective.get("DELAY") or (),
            effective.get("UNIVERSE") or (),
        )

    @staticmethod
    def _drawable_pool_error(effective, regions):
        """Refuse a mail whose every CACHED scope is emptied by the draw's filters.

        The scope snapshot says the triple exists, but the cached archives
        may have no MATRIX/VECTOR field left after `UNDERUTILIZED_MODE` and
        `MIN_ALPHACOUNT`. Checking here, in the watcher of the mailbox,
        replies in the thread of the mail before a login of the day is
        spent on a run that could draw nothing. A partial prune is fine:
        `RunLogic.scope_pool` drops individual empty scopes at run time.

        A scope whose snapshot is missing or from an older schema cannot be
        judged yet: on a cold machine there is no cache, and the data can
        only be fetched after the run has logged in and verified the persona.
        Such a scope is left for `RunLogic.scope_pool` to check after
        `builder.run(data)`, so only a pool whose EVERY scope is cached and
        empty refuses the mail here.
        """
        mode = effective.get("UNDERUTILIZED_MODE") or DEFAULT_UNDERUTILIZED_MODE
        min_alphacount = effective.get("MIN_ALPHACOUNT")
        if min_alphacount is None:
            min_alphacount = DEFAULT_MIN_ALPHACOUNT
        min_coverage = effective.get("MIN_COVERAGE")
        if min_coverage is None:
            min_coverage = DEFAULT_MIN_COVERAGE
        max_value_score = effective.get("MAX_VALUE_SCORE")
        if max_value_score is None:
            max_value_score = DEFAULT_MAX_VALUE_SCORE
        min_value_score = effective.get("MIN_VALUE_SCORE")
        if min_value_score is None:
            min_value_score = DEFAULT_MIN_VALUE_SCORE
        if (mode == "BOTH" or mode not in UNDERUTILIZED_MODES) and min_alphacount in (None, 0):
            return None

        from Functions.catalog.data import CatalogBuilder

        builder = CatalogBuilder(
            min_coverage,
            max_value_score=max_value_score,
            min_value_score=min_value_score,
            underutilized_mode=mode,
            min_alphacount=min_alphacount,
        )
        regions = list(regions)
        delays = effective.get("DELAY") or ()
        universes = effective.get("UNIVERSE") or ()
        drawable = []
        unknown = False
        for scope in builder.scopes:
            if regions and scope["region"] not in regions:
                continue
            if delays and scope["delay"] not in delays:
                continue
            if universes and scope["universe"] not in universes:
                continue
            if not builder.cache.is_current(scope):
                unknown = True
                continue
            if builder.has_drawable(scope):
                drawable.append(builder.cache.key(scope))
        if drawable or unknown:
            return None
        return (
            f"No scope left: UNDERUTILIZED_MODE={mode}, "
            f"MIN_ALPHACOUNT={min_alphacount}, MIN_COVERAGE={min_coverage}, "
            f"MAX_VALUE_SCORE={max_value_score}, MIN_VALUE_SCORE={min_value_score} "
            f"remove every drawable field from the selected scopes."
        )

    @staticmethod
    def valid_theme_fields():
        """The categoryid values a theme field may name (see ../../Docs/platform/catalog/categoryid.md)."""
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
    def parse(body) -> tuple[dict[str, Any] | None, str | None]:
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
        same way it reads the empty default of the config. `FIELD_COUNTS=`
        is the one exception: it is accepted only for `MODE=spa-regular`,
        which ignores it, and is left out of the knobs there; every other
        mode refuses it.

        An old spelling of a knob (`THEME` for `THEME_FIELD`, `THEME_MODE`
        for `MODE`) is resolved to the current name before the lookup, so a
        mail written before the rename still sets the knob it names.

        Returns `(knobs, error)`. Exactly one of the two is not None.
        """
        knobs: dict[str, Any] = {}
        for line in (body or "").splitlines():
            line = line.strip()
            if not line or line.startswith(">"):
                # A quoted line is the mail the operator is answering, not
                # the operator's own line. A reply that quotes the config
                # it wants corrected would otherwise be read with the
                # refused value still in it.
                continue
            if "=" not in line:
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
            elif kind == "sim_mode":
                sim_mode = value.strip().lower()
                if sim_mode not in const.SIM_MODES:
                    return None, f"{key} unknown: {value.strip()}"
                knobs[key] = sim_mode
            elif kind == "underutilized_mode":
                mode = value.strip().upper()
                if not mode:
                    mode = "BOTH"
                if mode not in UNDERUTILIZED_MODES:
                    return None, f"{key} unknown: {value.strip()}"
                knobs[key] = mode
            elif kind == "float":
                text = value.strip()
                if text == "":
                    continue
                try:
                    number = float(text)
                except ValueError:
                    return None, f"{key} is not a number"
                if key == "MIN_COVERAGE" and not 0 <= number < 1:
                    return None, f"{key} must be between 0 and 1"
                if key in ("MAX_VALUE_SCORE", "MIN_VALUE_SCORE") and number < 0:
                    return None, f"{key} must be at least 0"
                knobs[key] = number
            elif kind == "ints":
                try:
                    items = [int(part.strip()) for part in value.split(",") if part.strip()]
                except ValueError:
                    return None, f"{key} is not a list of numbers"
                if not items:
                    # `spa-regular` ignores the count (one blend is one alpha,
                    # `apply_mode` forces it to 1), so an empty line is accepted
                    # there and left out — storing `()` would override the
                    # default and leave the run with zero tasks. Every other
                    # mode refuses it: an empty list would mean "no alpha".
                    if key == "FIELD_COUNTS" and knobs.get("MODE") == const.SPA_MODE:
                        continue
                    return None, f"{key} is empty"
                if any(n < 1 or n > 64 for n in items):
                    return None, f"{key} must be between 1 and 64"
                knobs[key] = tuple(items)
            else:
                if key == "MIN_ALPHACOUNT" and value.strip() == "":
                    knobs[key] = DEFAULT_MIN_ALPHACOUNT
                    continue
                try:
                    number = int(value.strip())
                except ValueError:
                    return None, f"{key} is not a number"
                if key == "ALPHA_COUNT" and not 1 <= number <= MAX_ALPHA_COUNT:
                    return None, f"{key} must be between 1 and {MAX_ALPHA_COUNT}"
                if key == "WORKERS" and not 1 <= number <= MAX_WORKERS:
                    return None, f"{key} must be between 1 and {MAX_WORKERS}"
                if key == "MIN_ALPHACOUNT" and number < 0:
                    return None, f"{key} must be at least 0"
                knobs[key] = number
        mode_value = knobs.get("MODE")
        max_field_count = MAX_FIELD_COUNT_BY_MODE.get(mode_value if isinstance(mode_value, str) else "")
        if max_field_count is not None:
            field_counts = knobs.get("FIELD_COUNTS")
            if field_counts and any(n > max_field_count for n in field_counts):
                return None, (
                    f"FIELD_COUNTS must be between 1 and {max_field_count} "
                    f"for MODE={knobs['MODE']}"
                )
        min_field_count = MIN_FIELD_COUNT_BY_MODE.get(mode_value if isinstance(mode_value, str) else "")
        if min_field_count is not None:
            field_counts = knobs.get("FIELD_COUNTS")
            if field_counts and any(n < min_field_count for n in field_counts):
                return None, (
                    f"FIELD_COUNTS must be at least {min_field_count} "
                    f"for MODE={knobs['MODE']}"
                )
        # The three scope knobs are checked TOGETHER, against the snapshot
        # of the scopes: a scope is the triple (region, delay, universe),
        # so three knobs that each name something legal can still leave
        # no scope at all (ASI has no delay 0). The check is here, before
        # a run starts, so the mail is refused without spending a login.
        scope_error = TriggerKnobs.validate_scope_pool(knobs)
        if scope_error is not None:
            return None, scope_error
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
        if isinstance(overrides.get("SIM_MODE"), str):
            overrides["SIM_MODE"] = overrides["SIM_MODE"].lower()
        return overrides
