"""The grammar of the FASTEXPR parser.

The tokenizer, the binding powers of the operators and the words that may
not be used as a name. The binding powers are used solely for parsing and
equivalence validation: an unrecognized syntax fails the parse rather than
guessing its meaning.
"""

import re

TOKEN_RE = re.compile(
    r'''(?P<WS>\s+)
       |(?P<STRING>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')
       |(?P<NUMBER>(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)
       |(?P<IDENT>[A-Za-z_][A-Za-z_0-9]*)
       |(?P<OP>\*\*|<=|>=|==|!=|&&|\|\||[()+\-*/%<>=!~?:,.\[\]])
       |(?P<BAD>.)''',
    re.VERBOSE | re.DOTALL,
)

# Binding powers used solely for parsing and equivalence validation. An
# unrecognized syntax fails the parse rather than guessing its meaning.
INFIX_BP: dict[str, tuple[int, int]] = {
    "||": (10, 11), "or": (10, 11),
    "&&": (20, 21), "and": (20, 21),
    "==": (30, 31), "!=": (30, 31),
    "<": (40, 41), "<=": (40, 41), ">": (40, 41), ">=": (40, 41),
    "+": (50, 51), "-": (50, 51),
    "*": (60, 61), "/": (60, 61), "%": (60, 61),
    "**": (80, 80),
}

PREFIX_OPS = {"+", "-", "!", "~", "not"}

RESERVED = {
    "true", "false", "nan", "null", "none", "and", "or", "not", "if", "else",
    "alpha", "inf", "infinity",
}

ALIAS_RE = re.compile(r"^[a-z][a-z0-9_]*$")
