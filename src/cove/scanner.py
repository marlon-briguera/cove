"""Direct C preprocessor scanning for QNX-only and executable source lines."""

from __future__ import annotations

import re

# A line is QNX-only when a QNX build compiles it and no host build can. Two
# platform views suffice: host (no QNX macros) and target (__QNX__ and
# __QNXNTO__, both defined on QNX 8.0 x86_64). Conditions on any other macro are
# unknown, so both outcomes stay possible and neither branch is called QNX-only.
_HOST, _TARGET = False, True
_PLATFORMS = (_HOST, _TARGET)
_DIRECTIVE = re.compile(r"^\s*#\s*(\w+)\b(.*)$")
_TOKEN = re.compile(r"\s*(\|\||&&|!|\(|\)|[A-Za-z_]\w*|\d+)")
_LONE_BRACE = re.compile(r"^[{}]$")


def _tokenize(expression: str) -> list[str]:
    return _TOKEN.findall(expression)


class _Expression:
    """Evaluate a preprocessor expression as `(may be true, may be false)`."""

    def __init__(self, tokens: list[str], platform: bool) -> None:
        self.tokens = tokens
        self.pos = 0
        self.platform = platform

    def parse(self) -> tuple[bool, bool]:
        value = self._or()
        if self._peek() is not None:  # trailing junk: treat the whole as unknown
            return True, True
        return value

    def _peek(self) -> str | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def _take(self) -> str:
        token = self.tokens[self.pos]
        self.pos += 1
        return token

    def _or(self) -> tuple[bool, bool]:
        may_true, may_false = self._and()
        while self._peek() == "||":
            self._take()
            right_true, right_false = self._and()
            may_true, may_false = may_true or right_true, may_false and right_false
        return may_true, may_false

    def _and(self) -> tuple[bool, bool]:
        may_true, may_false = self._not()
        while self._peek() == "&&":
            self._take()
            right_true, right_false = self._not()
            may_true, may_false = may_true and right_true, may_false or right_false
        return may_true, may_false

    def _not(self) -> tuple[bool, bool]:
        if self._peek() == "!":
            self._take()
            may_true, may_false = self._not()
            return may_false, may_true
        return self._atom()

    def _atom(self) -> tuple[bool, bool]:
        token = self._take()
        if token == "(":
            value = self._or()
            if self._peek() == ")":
                self._take()
            return value
        if token == "defined":
            if self._peek() == "(":
                self._take()
                name = self._take()
                if self._peek() == ")":
                    self._take()
            else:
                name = self._take()
            return _macro_state(name, self.platform)
        if token == "0":
            return False, True
        if token in {"1", "true"}:
            return True, False
        return True, True  # unknown identifier: may be either


def _macro_state(name: str, platform: bool) -> tuple[bool, bool]:
    if name in {"__QNX__", "__QNXNTO__"}:
        return (True, False) if platform is _TARGET else (False, True)
    return True, True


def _condition(directive: str, expression: str) -> dict[bool, tuple[bool, bool]]:
    """`(may be true, may be false)` for each platform, or its negation."""
    if directive in {"ifdef", "elifdef"}:
        name = expression.split()[0] if expression.split() else ""
        return {platform: _macro_state(name, platform) for platform in _PLATFORMS}
    if directive in {"ifndef", "elifndef"}:
        name = expression.split()[0] if expression.split() else ""
        negated = {}
        for platform in _PLATFORMS:
            may_true, may_false = _macro_state(name, platform)
            negated[platform] = (may_false, may_true)
        return negated
    return {
        platform: _Expression(_tokenize(expression), platform).parse()
        for platform in _PLATFORMS
    }


def _strip_comments(line: str, in_block: bool) -> tuple[str, bool]:
    """Remove comments from one line, returning the code and new block state."""
    code: list[str] = []
    i = 0
    while i < len(line):
        if in_block:
            end = line.find("*/", i)
            if end < 0:
                return "".join(code), True
            i, in_block = end + 2, False
        elif line.startswith("/*", i):
            i, in_block = i + 2, True
        elif line.startswith("//", i):
            break
        else:
            code.append(line[i])
            i += 1
    return "".join(code), in_block


def _is_code(stripped: str) -> bool:
    return (
        bool(stripped)
        and not stripped.startswith("#")
        and not _LONE_BRACE.match(stripped)
    )


def _open_frame(directive: str, expression: str, parent: dict | None) -> dict:
    """Enter a conditional group.

    Per platform, `entry` is whether control reaches the group at all and
    `dead` is whether every build that reaches it already took this branch, so
    no later `#elif`/`#else` can run.
    """
    condition = _condition(directive, expression)
    frame: dict[str, dict[bool, bool]] = {}
    for platform in _PLATFORMS:
        entry = parent[platform]["active"] if parent else True
        may_true, may_false = condition[platform]
        frame[platform] = {
            "entry": entry,
            "active": entry and may_true,
            "dead": entry and not may_false,
        }
    return frame


def _next_branch(frame: dict, directive: str, expression: str) -> dict:
    """Enter `#elif`/`#else`; every earlier branch was falsy for this build."""
    condition = None if directive == "else" else _condition(directive, expression)
    for platform in _PLATFORMS:
        state = frame[platform]
        entry, dead = state["entry"], state["dead"]
        if condition is None:
            state["active"], state["dead"] = entry and not dead, True
        else:
            may_true, may_false = condition[platform]
            state["active"] = entry and not dead and may_true
            state["dead"] = dead or (entry and not may_false)
    return frame


def scan_qnx_only_lines(source_text: str) -> set[int]:
    """Return 1-based lines that a QNX build compiles and no host build can."""
    qnx_lines: set[int] = set()
    stack: list[dict] = []
    block_comment = False

    for number, line in enumerate(source_text.splitlines(), 1):
        code, block_comment = _strip_comments(line, block_comment)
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
        if not stack[-1][_HOST]["active"] and stack[-1][_TARGET]["active"]:
            qnx_lines.add(number)

    return qnx_lines


def scan_executable_lines(source_text: str) -> set[int]:
    """Return 1-based lines holding code: no blanks, comments, braces or directives."""
    executable: set[int] = set()
    block_comment = False
    for number, line in enumerate(source_text.splitlines(), 1):
        code, block_comment = _strip_comments(line, block_comment)
        if _is_code(code.strip()):
            executable.add(number)
    return executable
