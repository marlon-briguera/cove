"""Direct C preprocessor scanning for QNX-only and executable source lines."""

from __future__ import annotations

import itertools
import re

# A line is QNX-only when a QNX build compiles it and no host build can. Two
# platform views suffice: host (no QNX macros) and target (__QNX__ and
# __QNXNTO__, both defined on QNX 8.0 x86_64). Conditions on any other macro are
# unknown, so both outcomes stay possible and neither branch is called QNX-only.
_HOST, _TARGET = False, True
_PLATFORMS = (_HOST, _TARGET)
_QNX_MACROS = frozenset({"__QNX__", "__QNXNTO__"})
_DIRECTIVE = re.compile(r"^\s*#\s*(\w+)\b(.*)$")
_TOKEN = re.compile(r"\s*(\|\||&&|!|\(|\)|[A-Za-z_]\w*|0[xX][0-9A-Fa-f]+|\d+)")
_LONE_BRACE = re.compile(r"^[{}]$")
_SYMBOLS = frozenset({"||", "&&", "!", "(", ")"})
# A prototype has a return type before the name; one identifier before `(` is a
# call such as `helper();`, which stays executable.
_PROTOTYPE = re.compile(
    r"^(?!(?:return|if|else|for|while|do|switch|case|goto|sizeof|break|continue)\b)"
    r"(?:[A-Za-z_]\w*[\s*]+)+[A-Za-z_]\w*\s*\([^;{}]*\)\s*;$"
)
# The same declaration before its `(` has closed; it may span physical lines.
_PROTOTYPE_START = re.compile(
    r"^(?!(?:return|if|else|for|while|do|switch|case|goto|sizeof|break|continue)\b)"
    r"(?:[A-Za-z_]\w*[\s*]+)+[A-Za-z_]\w*\s*\([^;{}]*$"
)
# A prototype may break after its return type: `static int` / `helper(void);`.
_TYPE_FRAGMENT = re.compile(
    r"^(?!(?:return|if|else|for|while|do|switch|case|goto|sizeof|break|continue)\b)"
    r"(?:[A-Za-z_]\w*[\s*]+)+[A-Za-z_]\w*[\s*]*$"
)
# How many physical lines a single prototype may run on.
_PROTOTYPE_LOOKAHEAD = 8
# Unknown macros are enumerated exhaustively over {undefined, 0, nonzero}; past
# this many in one conditional group both outcomes are assumed instead of
# blowing up exponentially.
_UNKNOWN_CAP = 8
_UNKNOWN_VALUES = ((False, 0), (True, 0), (True, 1))


class _ParseError(Exception):
    """An unsupported token or incomplete preprocessor expression."""


def _literal(token: str) -> int | None:
    """Value of a C integer literal, or None if the token is not one."""
    try:
        return int(token, 0)
    except ValueError:
        return None


def _tokenize(expression: str) -> list[str] | None:
    tokens: list[str] = []
    pos = 0
    while pos < len(expression):
        if expression[pos].isspace():
            pos += 1
            continue
        match = _TOKEN.match(expression, pos)
        if match is None:  # `~`, char/string literals, stray punctuation
            return None
        tokens.append(match.group(1))
        pos = match.end()
    return tokens


class _Expression:
    """Evaluate a preprocessor expression for one macro assignment.

    `assignment` holds every macro known to be defined and its integer value, so
    `defined(FEATURE)` and `!FEATURE` can both be true when FEATURE is `0`.
    """

    def __init__(self, tokens: list[str], platform: bool) -> None:
        self.tokens = tokens
        self.pos = 0
        self.platform = platform

    def parse(self, assignment: dict[str, int]) -> bool:
        value = self._or(assignment)
        if self._peek() is not None:
            raise _ParseError("trailing tokens")
        return value

    def _peek(self) -> str | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def _take(self) -> str:
        if self.pos >= len(self.tokens):
            raise _ParseError("unexpected end of expression")
        token = self.tokens[self.pos]
        self.pos += 1
        return token

    def _or(self, assignment: dict[str, int]) -> bool:
        value = self._and(assignment)
        while self._peek() == "||":
            self._take()
            value = self._and(assignment) or value
        return value

    def _and(self, assignment: dict[str, int]) -> bool:
        value = self._not(assignment)
        while self._peek() == "&&":
            self._take()
            value = self._not(assignment) and value
        return value

    def _not(self, assignment: dict[str, int]) -> bool:
        if self._peek() == "!":
            self._take()
            return not self._not(assignment)
        return self._atom(assignment)

    def _atom(self, assignment: dict[str, int]) -> bool:
        token = self._take()
        if token == "(":
            value = self._or(assignment)
            if self._peek() != ")":
                raise _ParseError("unbalanced parentheses")
            self._take()
            return value
        if token == "defined":
            if self._peek() == "(":
                self._take()
                name = self._take()
                if self._peek() != ")":
                    raise _ParseError("unbalanced defined(...)")
                self._take()
            else:
                name = self._take()
            return name in assignment or (
                name in _QNX_MACROS and self.platform is _TARGET
            )
        value = _literal(token)
        if value is not None:
            return value != 0
        if token in _SYMBOLS:
            raise _ParseError(f"unexpected operator {token!r}")
        if token in _QNX_MACROS:
            return self.platform is _TARGET
        return assignment.get(token, 0) != 0


def _directive_tokens(directive: str, expression: str) -> list[str] | None:
    if directive in {"ifdef", "elifdef", "ifndef", "elifndef"}:
        name = expression.split()[0] if expression.split() else ""
        tokens = ["defined", name]
        return ["!", *tokens] if directive in {"ifndef", "elifndef"} else tokens
    tokens = _tokenize(expression)
    if tokens is None:
        return None
    # A function-like macro call such as `ENABLED(FEATURE)` is unsupported, so
    # the condition is unknown rather than a constraint on later branches.
    try:
        for platform in _PLATFORMS:
            _Expression(tokens, platform).parse({})
    except _ParseError:
        return None
    return tokens


def _unknown_macros(expressions: list[list[str]]) -> list[str]:
    names = {
        token
        for expression in expressions
        for token in expression
        if token not in _SYMBOLS
        and _literal(token) is None
        and token != "defined"
        and token not in _QNX_MACROS
    }
    return sorted(names)


def _assignments(names: list[str]) -> list[dict[str, int]]:
    return [
        {name: value for name, (defined, value) in zip(names, combo) if defined}
        for combo in itertools.product(_UNKNOWN_VALUES, repeat=len(names))
    ]


def _condition(
    guard: list[list[str]], tokens: list[str] | None
) -> dict[bool, tuple[bool, bool]]:
    """`(may be taken, may be skipped)` for each platform.

    `guard` holds expressions that are all true wherever this branch is reached
    (enclosing branches plus earlier branches of this group, already negated).
    """
    names = _unknown_macros([*guard, *([tokens] if tokens is not None else [])])
    if len(names) > _UNKNOWN_CAP:
        return {platform: (True, True) for platform in _PLATFORMS}

    assignments = _assignments(names)
    states: dict[bool, tuple[bool, bool]] = {}
    for platform in _PLATFORMS:
        may_true = may_false = False
        for assignment in assignments:
            try:
                if not all(
                    _Expression(expression, platform).parse(assignment)
                    for expression in guard
                ):
                    continue
                if tokens is None:
                    may_true = may_false = True
                    continue
                value = _Expression(tokens, platform).parse(assignment)
            except _ParseError:
                may_true = may_false = True
                break
            may_true = may_true or value
            may_false = may_false or not value
        states[platform] = (may_true, may_false)
    return states


def _reachable(guard: list[list[str]]) -> dict[bool, bool]:
    names = _unknown_macros(guard)
    if len(names) > _UNKNOWN_CAP:
        return {platform: True for platform in _PLATFORMS}
    assignments = _assignments(names)
    reachable: dict[bool, bool] = {}
    for platform in _PLATFORMS:
        reachable[platform] = any(
            all(
                _Expression(expression, platform).parse(assignment)
                for expression in guard
            )
            for assignment in assignments
        )
    return reachable


def _strip_comments(line: str, in_block: bool) -> tuple[str, bool]:
    """Replace comments with whitespace, keeping string/char literals intact."""
    code: list[str] = []
    i = 0
    quote: str | None = None
    while i < len(line):
        char = line[i]
        if in_block:
            end = line.find("*/", i)
            if end < 0:
                return "".join(code) + " ", True
            i, in_block = end + 2, False
            code.append(" ")
            continue
        if quote:
            code.append(char)
            if char == "\\" and i + 1 < len(line):
                code.append(line[i + 1])
                i += 2
                continue
            if char == quote:
                quote = None
            i += 1
            continue
        if char in "\"'":
            quote = char
            code.append(char)
            i += 1
            continue
        if line.startswith("/*", i):
            i, in_block = i + 2, True
            continue
        if line.startswith("//", i):
            return "".join(code) + " ", False
        code.append(char)
        i += 1
    return "".join(code), in_block


def _is_code(stripped: str) -> bool:
    return (
        bool(stripped)
        and not stripped.startswith("#")
        and not _LONE_BRACE.match(stripped)
        and not _PROTOTYPE.match(stripped)
    )


def _logical_lines(source_text: str) -> list[tuple[int, int, str]]:
    """Splice continuations and multi-line comments, keeping each physical span."""
    physical = source_text.splitlines()
    logical: list[tuple[int, int, str]] = []
    i = 0
    while i < len(physical):
        start, count = i + 1, 1
        text = ""
        in_block = False
        while True:
            code, in_block = _strip_comments(physical[i], in_block)
            continued = code.endswith("\\")
            if continued:
                code = code[:-1]
            text += code
            if (continued or in_block) and i + 1 < len(physical):
                i += 1
                count += 1
                continue
            break
        logical.append((start, count, text))
        i += 1
    return logical


def _comment_only_lines(physical: list[str]) -> set[int]:
    """Physical lines whose only content is comment (never executable)."""
    only: set[int] = set()
    in_block = False
    for number, line in enumerate(physical, 1):
        code, in_block = _strip_comments(line, in_block)
        # Blank lines inside an open block comment are part of that comment.
        if not code.strip() and (line.strip() or in_block):
            only.add(number)
    return only


def _prototype_lines(logical: list[tuple[int, int, str]]) -> set[int]:
    """Physical lines covered by a declaration spanning several lines."""
    covered: set[int] = set()
    for index, (start, _, text) in enumerate(logical):
        stripped = text.strip()
        if start in covered:
            continue
        if _PROTOTYPE_START.match(stripped):
            joined, end = stripped, index
        elif _TYPE_FRAGMENT.match(stripped) and index + 1 < len(logical):
            joined, end = stripped + " " + logical[index + 1][2].strip(), index + 1
        else:
            continue
        while (
            end + 1 < len(logical)
            and end - index < _PROTOTYPE_LOOKAHEAD
            and ";" not in joined
            and "{" not in joined
            and "}" not in joined
        ):
            end += 1
            joined += " " + logical[end][2].strip()
        if ";" in joined and _PROTOTYPE.match(joined):
            for line_start, line_count, _ in logical[index : end + 1]:
                covered.update(range(line_start, line_start + line_count))
    return covered


def _negate(tokens: list[str]) -> list[str]:
    return ["!", "(", *tokens, ")"]


def _open_frame(directive: str, expression: str, parent: dict | None) -> dict:
    """Enter a conditional group, tracking each platform's reachability."""
    enclosing: list[list[str]] = parent["path"] if parent else []
    tokens = _directive_tokens(directive, expression)
    states = _condition(enclosing, tokens)
    frame: dict = {
        "enclosing": enclosing,
        "prior": [],
        "branch": tokens,
        "path": [*enclosing, *([tokens] if tokens is not None else [])],
        "state": {},
    }
    for platform in _PLATFORMS:
        entry = parent["state"][platform]["active"] if parent else True
        may_true, may_false = states[platform]
        frame["state"][platform] = {
            "active": entry and may_true,
            "pending": entry and may_false,
        }
    return frame


def _next_branch(frame: dict, directive: str, expression: str) -> dict:
    """Enter `#elif`/`#else`; earlier branches are false for this build."""
    enclosing = frame["enclosing"]
    prior = frame["prior"]
    if frame["branch"] is not None:
        prior = [*prior, _negate(frame["branch"])]
    guard = [*enclosing, *prior]

    if directive == "else":
        reachable = _reachable(guard)
        for platform in _PLATFORMS:
            state = frame["state"][platform]
            state["active"] = state["pending"] and reachable[platform]
            state["pending"] = False
        frame["prior"] = prior
        frame["branch"] = None
        frame["path"] = guard
        return frame

    tokens = _directive_tokens(directive, expression)
    states = _condition(guard, tokens)
    for platform in _PLATFORMS:
        state = frame["state"][platform]
        reachable = state["pending"]
        may_true, may_false = states[platform]
        state["active"] = reachable and may_true
        state["pending"] = reachable and may_false
    frame["prior"] = prior
    frame["branch"] = tokens
    frame["path"] = [*guard, *([tokens] if tokens is not None else [])]
    return frame


def _classified_lines(source_text: str) -> list[tuple[int, int, str]]:
    """Logical lines that may hold code, minus multi-line prototype spans."""
    logical = _logical_lines(source_text)
    prototypes = _prototype_lines(logical)
    return [entry for entry in logical if entry[0] not in prototypes]


def scan_qnx_only_lines(source_text: str) -> set[int]:
    """Return 1-based lines that a QNX build compiles and no host build can."""
    qnx_lines: set[int] = set()
    stack: list[dict] = []

    for start, count, text in _classified_lines(source_text):
        match = _DIRECTIVE.match(text)
        if match:
            directive, expression = match.group(1), match.group(2).strip()
            if directive in {"if", "ifdef", "ifndef"}:
                stack.append(
                    _open_frame(directive, expression, stack[-1] if stack else None)
                )
            elif directive in {"elif", "elifdef", "elifndef", "else"} and stack:
                stack[-1] = _next_branch(stack[-1], directive, expression)
            elif directive == "endif" and stack:
                stack.pop()
            continue

        if not stack or not _is_code(text.strip()):
            continue
        active = stack[-1]["state"]
        if not active[_HOST]["active"] and active[_TARGET]["active"]:
            qnx_lines.update(range(start, start + count))

    return qnx_lines - _comment_only_lines(source_text.splitlines())


def scan_executable_lines(source_text: str) -> set[int]:
    """Return 1-based lines holding code: no blanks, comments, braces or directives."""
    executable: set[int] = set()
    for start, count, text in _classified_lines(source_text):
        if _is_code(text.strip()):
            executable.update(range(start, start + count))
    return executable - _comment_only_lines(source_text.splitlines())
