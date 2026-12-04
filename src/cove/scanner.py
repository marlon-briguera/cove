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
_TOKEN = re.compile(r"\s*(\|\||&&|!|\(|\)|[A-Za-z_]\w*|\d+)")
_LONE_BRACE = re.compile(r"^[{}]$")
_SYMBOLS = frozenset({"||", "&&", "!", "(", ")"})
# A prototype has a return type before the name; one identifier before `(` is a
# call such as `helper();`, which stays executable. Multi-line declarations are
# not detected.
_PROTOTYPE = re.compile(
    r"^(?!(?:return|if|else|for|while|do|switch|case|goto|sizeof|break|continue)\b)"
    r"(?:[A-Za-z_]\w*[\s*]+)+[A-Za-z_]\w*\s*\([^;{}]*\)\s*;$"
)
# Unknown macros are enumerated exhaustively; past this many in one conditional
# group both outcomes are assumed instead of blowing up exponentially.
_UNKNOWN_CAP = 12


class _ParseError(Exception):
    """An unsupported token or incomplete preprocessor expression."""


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


def _macro_state(name: str, platform: bool, assignment: dict[str, bool]) -> bool:
    if name in _QNX_MACROS:
        return platform is _TARGET
    return assignment.get(name, False)


class _Expression:
    """Evaluate a preprocessor expression for one macro assignment."""

    def __init__(self, tokens: list[str], platform: bool) -> None:
        self.tokens = tokens
        self.pos = 0
        self.platform = platform

    def parse(self, assignment: dict[str, bool]) -> bool:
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

    def _or(self, assignment: dict[str, bool]) -> bool:
        value = self._and(assignment)
        while self._peek() == "||":
            self._take()
            value = self._and(assignment) or value
        return value

    def _and(self, assignment: dict[str, bool]) -> bool:
        value = self._not(assignment)
        while self._peek() == "&&":
            self._take()
            value = self._not(assignment) and value
        return value

    def _not(self, assignment: dict[str, bool]) -> bool:
        if self._peek() == "!":
            self._take()
            return not self._not(assignment)
        return self._atom(assignment)

    def _atom(self, assignment: dict[str, bool]) -> bool:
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
            return _macro_state(name, self.platform, assignment)
        if token.isdigit():
            return token != "0"
        if token in _SYMBOLS:
            raise _ParseError(f"unexpected operator {token!r}")
        return _macro_state(token, self.platform, assignment)


def _directive_tokens(directive: str, expression: str) -> list[str] | None:
    if directive in {"ifdef", "elifdef", "ifndef", "elifndef"}:
        name = expression.split()[0] if expression.split() else ""
        tokens = ["defined", name]
        return ["!", *tokens] if directive in {"ifndef", "elifndef"} else tokens
    return _tokenize(expression)


def _unknown_macros(expressions: list[list[str]]) -> list[str]:
    names = {
        token
        for expression in expressions
        for token in expression
        if token not in _SYMBOLS
        and not token.isdigit()
        and token != "defined"
        and token not in _QNX_MACROS
    }
    return sorted(names)


def _condition(
    prior: list[list[str]], tokens: list[str] | None
) -> dict[bool, tuple[bool, bool]]:
    """`(may be taken, may be skipped)` for each platform.

    `prior` holds the conditions of earlier branches in the same group; they are
    all false whenever control reaches the new branch.
    """
    if tokens is None:
        return {platform: (True, True) for platform in _PLATFORMS}
    names = _unknown_macros([*prior, tokens])
    if len(names) > _UNKNOWN_CAP:
        return {platform: (True, True) for platform in _PLATFORMS}

    states: dict[bool, tuple[bool, bool]] = {}
    for platform in _PLATFORMS:
        may_true = may_false = False
        for bits in itertools.product((False, True), repeat=len(names)):
            assignment = dict(zip(names, bits))
            try:
                if not all(
                    not _Expression(expression, platform).parse(assignment)
                    for expression in prior
                ):
                    continue
                value = _Expression(tokens, platform).parse(assignment)
            except _ParseError:
                may_true = may_false = True
                break
            may_true = may_true or value
            may_false = may_false or not value
        states[platform] = (may_true, may_false)
    return states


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
    """Splice backslash continuations, keeping each logical line's physical span."""
    physical = source_text.splitlines()
    logical: list[tuple[int, int, str]] = []
    i = 0
    while i < len(physical):
        start, count = i + 1, 1
        text = physical[i]
        while text.endswith("\\") and i + 1 < len(physical):
            i += 1
            count += 1
            text = text[:-1] + physical[i]
        if text.endswith("\\"):
            text = text[:-1]
        logical.append((start, count, text))
        i += 1
    return logical


def _open_frame(directive: str, expression: str, parent: dict | None) -> dict:
    """Enter a conditional group, tracking each platform's reachability."""
    tokens = _directive_tokens(directive, expression)
    states = _condition([], tokens)
    frame: dict = {"prior": [tokens] if tokens is not None else None, "state": {}}
    for platform in _PLATFORMS:
        entry = parent["state"][platform]["active"] if parent else True
        may_true, may_false = states[platform]
        frame["state"][platform] = {
            "active": entry and may_true,
            "pending": entry and may_false,
        }
    return frame


def _next_branch(frame: dict, directive: str, expression: str) -> dict:
    """Enter `#elif`/`#else`; every earlier branch was falsy for this build."""
    if directive == "else":
        for platform in _PLATFORMS:
            state = frame["state"][platform]
            state["active"], state["pending"] = state["pending"], False
        return frame

    tokens = _directive_tokens(directive, expression)
    prior = frame["prior"]
    if prior is None or tokens is None:
        states = {platform: (True, True) for platform in _PLATFORMS}
    else:
        states = _condition(prior, tokens)
    for platform in _PLATFORMS:
        state = frame["state"][platform]
        reachable = state["pending"]
        may_true, may_false = states[platform]
        state["active"] = reachable and may_true
        state["pending"] = reachable and may_false
    if prior is not None and tokens is not None:
        frame["prior"] = [*prior, tokens]
    return frame


def scan_qnx_only_lines(source_text: str) -> set[int]:
    """Return 1-based lines that a QNX build compiles and no host build can."""
    qnx_lines: set[int] = set()
    stack: list[dict] = []
    block_comment = False

    for start, count, text in _logical_lines(source_text):
        code, block_comment = _strip_comments(text, block_comment)
        match = _DIRECTIVE.match(code)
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

        if not stack or not _is_code(code.strip()):
            continue
        active = stack[-1]["state"]
        if not active[_HOST]["active"] and active[_TARGET]["active"]:
            qnx_lines.update(range(start, start + count))

    return qnx_lines


def scan_executable_lines(source_text: str) -> set[int]:
    """Return 1-based lines holding code: no blanks, comments, braces or directives."""
    executable: set[int] = set()
    block_comment = False
    for start, count, text in _logical_lines(source_text):
        code, block_comment = _strip_comments(text, block_comment)
        if _is_code(code.strip()):
            executable.update(range(start, start + count))
    return executable
