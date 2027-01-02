"""A workflow file read by its structure: what its jobs and steps really declare, comments and disabled steps left out.

Standard library only, so it reads the part of YAML that workflow files use: block mappings and lists, block scalars,
quoted and plain scalars, flow lists and mappings. Every value is a string, an absent one is "". What it does not know
(an anchor, an alias, a tag, a merge key, several documents, a tab as indentation, a key written twice) raises
`Unreadable`: a file it cannot read is said unknown by its callers, never read halfway.
"""

from __future__ import annotations

import re


class Unreadable(ValueError):
    """The file uses something this reader does not know, or is not a workflow."""


BLOCK_SCALAR = re.compile(r"^([|>])(?:([+-])?([1-9])?|([1-9])([+-]))\s*(?:#.*)?$")
ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "0": "\0", "a": "\a", "b": "\b", "e": "\x1b", "f": "\f", "v": "\v",
           " ": " ", '"': '"', "/": "/", "\\": "\\", "\t": "\t", "N": "\x85", "_": "\xa0"}


def _blank(rest: str) -> bool:
    """Nothing after a value but spaces, or a comment set off by a space."""
    return not rest.strip() or (rest[0] in " \t" and rest.strip().startswith("#"))


def _folded(text: str) -> str:
    """Line breaks inside a quoted or plain scalar: one is a space, an empty line is a break."""
    if "\n" not in text:
        return text
    first, *rest = text.split("\n")
    out, breaks = first.rstrip(), 0
    for i, line in enumerate(rest):
        line = line.lstrip() if i == len(rest) - 1 else line.strip()
        if not line and i < len(rest) - 1:
            breaks += 1
            continue
        out += ("\n" * breaks or " ") + line
        breaks = 0
    return out


def _quoted(s: str, i: int) -> tuple[str, int]:
    """The quoted scalar that starts at s[i], and where it ends. IndexError: no closing quote in s."""
    quote, j = s[i], i + 1
    if quote == "'":
        while True:
            j = s.find("'", j)
            if j < 0:
                raise IndexError
            if s[j + 1:j + 2] != "'":
                return _folded(s[i + 1:j]).replace("''", "'"), j + 1
            j += 2
    while s[j] != '"':
        j += 2 if s[j] == "\\" else 1
    body = re.sub(r"\\\n[ \t]*", "", s[i + 1:j])

    def char(m: re.Match) -> str:
        code = m.group(1)
        if code[0] in "xuU" and len(code) > 1:
            return chr(int(code[1:], 16))
        if code not in ESCAPES:
            raise Unreadable(f"escape \\{code}")
        return ESCAPES[code]

    return re.sub(r"\\(x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|.)", char, _folded(body)), j + 1


class _Flow:
    """A flow list or mapping ([a, b], {a: b}), on one line or several."""

    def __init__(self, text: str) -> None:
        self.s, self.i = text, 0

    def space(self) -> None:
        while self.i < len(self.s):
            if self.s[self.i] in " \t\n":
                self.i += 1
            elif self.s[self.i] == "#" and self.i and self.s[self.i - 1] in " \t\n":
                end = self.s.find("\n", self.i)
                self.i = len(self.s) if end < 0 else end
            else:
                return

    def at(self) -> str:
        self.space()
        return self.s[self.i]      # IndexError: it never closes

    def node(self):
        c = self.at()
        if c == "[":
            self.i += 1
            out: list = []
            while self.at() != "]":
                out.append(self.node())
                if self.at() == ",":
                    self.i += 1
                elif self.at() != "]":
                    raise Unreadable("flow list")
            self.i += 1
            return out
        if c == "{":
            self.i += 1
            found: dict = {}
            while self.at() != "}":
                key, value = self.scalar(), ""
                if self.at() == ":":
                    self.i += 1
                    value = "" if self.at() in ",}" else self.node()
                if key in found:
                    raise Unreadable(f"key twice: {key}")
                found[key] = value
                if self.at() == ",":
                    self.i += 1
                elif self.at() != "}":
                    raise Unreadable("flow mapping")
            self.i += 1
            return found
        return self.scalar()

    def scalar(self) -> str:
        c = self.at()
        if c in "'\"":
            text, self.i = _quoted(self.s, self.i)
            return text
        if c in "&*!|>%@`,[]{}?#:":
            raise Unreadable(f"flow value starting with {c}")
        start = self.i
        while True:
            c, after = self.s[self.i], self.s[self.i + 1:self.i + 2]
            if c in ",]}" or (c == ":" and (not after or after in " \t\n,]}[{")) or (
                    c == "#" and self.s[self.i - 1] in " \t\n"):
                break
            if c in "[{":
                raise Unreadable("bracket inside a flow value")
            self.i += 1
        return _folded(self.s[start:self.i]).strip()


class _Block:
    def __init__(self, text: str) -> None:
        self.lines, self.n = text.removeprefix("\ufeff").replace("\r\n", "\n").split("\n"), 0

    def peek(self) -> tuple[int, str] | None:
        """(indentation, text) of the next line that says something."""
        while self.n < len(self.lines):
            line = self.lines[self.n]
            text = line.lstrip(" ")
            if not text.strip() or text.lstrip("\t").startswith("#"):
                self.n += 1
                continue
            if text[0] == "\t":
                raise Unreadable("a tab as indentation")
            if re.match(r"(---|\.\.\.)(\s|$)", line):
                raise Unreadable("several documents")
            return len(line) - len(text), text.rstrip()
        return None

    def document(self):
        while self.n < len(self.lines) and (not self.lines[self.n].strip() or self.lines[self.n].lstrip().startswith("#")):
            self.n += 1
        if self.n < len(self.lines) and re.fullmatch(r"---\s*(#.*)?", self.lines[self.n]):
            self.n += 1
        first = self.peek()
        node = self.node(first[0]) if first else ""
        if self.peek():
            raise Unreadable(f"line {self.n + 1}")
        return node

    def node(self, indent: int):
        """The node whose first line is the next one, at this indentation."""
        text = self.peek()[1]
        if re.match(r"-(\s|$)", text):
            return self.sequence(indent)
        if self.key(text):
            return self.mapping(indent)
        self.n += 1
        return self.value(text, indent - 1, False)

    def key(self, text: str) -> tuple[str, str] | None:
        """(key, the rest of the line) when the line opens a mapping entry."""
        if text[0] in "'\"":
            try:
                key, end = _quoted(text, 0)
            except IndexError:
                return None
            m = re.match(r"\s*:(?=\s|$)", text[end:])
            return (key, text[end + m.end():]) if m else None
        m = re.search(r":(?=\s|$)", text)
        if not m or text[0] in "[{" or re.search(r"\s#", text[:m.start()]):
            return None
        key = text[:m.start()].strip()
        if not key or key[0] in "&*!?|>%@`" or key == "<<":
            raise Unreadable(f"key {key!r}")
        return key, text[m.end():]

    def mapping(self, indent: int) -> dict:
        out: dict = {}
        while (here := self.peek()) and here[0] == indent and not re.match(r"-(\s|$)", here[1]):
            pair = self.key(here[1])
            if not pair:
                raise Unreadable(f"line {self.n + 1}")
            if pair[0] in out:
                raise Unreadable(f"key twice: {pair[0]}")
            self.n += 1
            out[pair[0]] = self.value(pair[1], indent, True)
        if here and here[0] > indent:
            raise Unreadable(f"line {self.n + 1}")
        return out

    def sequence(self, indent: int) -> list:
        out: list = []
        while (here := self.peek()) and here[0] == indent and (m := re.match(r"-(\s+|$)", here[1])):
            rest = here[1][m.end():]
            if "\t" in m.group(1):
                raise Unreadable("a tab as indentation")
            if rest and rest[0] != "#" and (re.match(r"-(\s|$)", rest) or self.key(rest)):
                inner = indent + m.end()                 # « - key: value » opens a mapping on the dash's own line
                self.lines[self.n] = " " * inner + rest
                out.append(self.node(inner))
            else:
                self.n += 1
                out.append(self.value(" " + rest, indent, False))
        if here and here[0] > indent:
            raise Unreadable(f"line {self.n + 1}")
        return out

    def value(self, rest: str, parent: int, in_mapping: bool):
        """What follows a key or a dash; the reader already stands on the next line."""
        if _blank(rest):
            here = self.peek()
            if here and here[0] > parent:
                return self.node(here[0])
            if here and in_mapping and here[0] == parent and re.match(r"-(\s|$)", here[1]):
                return self.sequence(parent)
            return ""
        text = rest.strip()
        if text[0] in "|>":
            return self.block_scalar(text, parent)
        if text[0] in "'\"[{":
            return self.enclosed(text)
        if text[0] in "&*!%@`" or re.match(r"[?:-](\s|$)", text):
            raise Unreadable(f"value starting with {text[0]}")
        parts, closed = [], False
        while True:
            comment = re.search(r"\s#", text)
            plain = text[:comment.start()].rstrip() if comment else text
            if re.search(r":(\s|$)", plain):
                raise Unreadable(f"line {self.n}")
            parts.append(plain)
            closed = closed or bool(comment)
            line = self.lines[self.n] if self.n < len(self.lines) else ""
            skipped = self.n
            here = self.peek()
            if not here or here[0] <= parent:
                return _folded("\n".join(parts))
            if closed or line.lstrip().startswith("#") or any(x.lstrip().startswith("#")
                                                             for x in self.lines[skipped:self.n]):
                raise Unreadable("a value cut by a comment")
            parts += [""] * (self.n - skipped)
            text = here[1]
            self.n += 1

    def enclosed(self, text: str):
        """A quoted scalar or a flow collection, which may run over the next lines."""
        for whole in (text, "\n".join([text, *self.lines[self.n:]])):
            try:
                if text[0] in "'\"":
                    node, end = _quoted(whole, 0)
                else:
                    flow = _Flow(whole)
                    node, end = flow.node(), flow.i
            except IndexError:
                continue
            self.n += whole.count("\n", 0, end)
            if not _blank(whole[end:].split("\n", 1)[0] or " "):
                raise Unreadable(f"line {self.n}")
            return node
        raise Unreadable("a value that never closes")

    def block_scalar(self, header: str, parent: int) -> str:
        m = BLOCK_SCALAR.match(header)
        if not m:
            raise Unreadable(f"block scalar {header!r}")
        given = m.group(3) or m.group(4)
        indent = max(parent, 0) + int(given) if given else 0
        body: list[str] = []
        while self.n < len(self.lines):
            line = self.lines[self.n]
            depth = len(line) - len(line.lstrip(" "))
            if line.strip(" "):
                if not indent:
                    if depth <= parent:
                        break
                    indent = depth
                if depth < indent:
                    break
            body.append(line[indent:] if indent else "")
            self.n += 1
        while body and not body[-1]:
            body.pop()
        if m.group(1) == "|":
            return "\n".join(body)
        out, last, blanks = "", None, 0         # folded: one break is a space, except beside a more indented line
        for line in body:
            if not line:
                blanks += 1
                continue
            if last is None:
                out = "\n" * blanks + line
            elif line[0] in " \t" or last[0] in " \t":
                out += "\n" * (blanks + 1) + line
            else:
                out += ("\n" * blanks or " ") + line
            last, blanks = line, 0
        return out


def parse(text: str):
    """The document as dicts, lists and strings, or Unreadable."""
    try:
        return _Block(text).document()
    except (IndexError, RecursionError) as e:
        raise Unreadable(type(e).__name__) from e


# ---------------------------------------------------------------- what a workflow says

def read(text: str) -> dict:
    """A workflow: a mapping whose `jobs`, when present, map a name to a job and whose steps are mappings."""
    doc = parse(text)
    if not isinstance(doc, dict) or not isinstance(doc.get("jobs") or {}, dict):
        raise Unreadable("not a workflow")
    for job in jobs(doc).values():
        if not isinstance(job, dict) or not isinstance(job.get("steps") or [], list) or any(
                not isinstance(s, dict) for s in job.get("steps") or []):
            raise Unreadable("a job or a step that is not one")
    return doc


def jobs(doc: dict) -> dict:
    return doc.get("jobs") or {}


def triggers(doc: dict) -> set[str]:
    """The events of `on`, in its three forms: a word, a list, a mapping."""
    on = doc.get("on") or []
    return {on} if isinstance(on, str) else {x for x in on if isinstance(x, str)}


def uses(doc: dict) -> list[str]:
    """Every action or reusable workflow called, by a job or a step, a disabled one included: one word turns it on."""
    return [x["uses"] for job in jobs(doc).values() for x in (job, *(job.get("steps") or []))
            if isinstance(x.get("uses"), str) and x["uses"]]


def off(node: dict) -> bool:
    """`if: false`, in its usual spellings. Any other condition may hold one day: it is not off."""
    cond = node.get("if")
    if not isinstance(cond, str):
        return False
    cond = re.sub(r"^\$\{\{(.*)\}\}$", r"\1", cond.strip(), flags=re.S).strip().lower()
    return cond == "false" or cond.startswith("false &&")


def live_jobs(doc: dict) -> dict:
    """The jobs that can run: not off, and not waiting on one that is (the code host skips those too, unless their
    condition asks about the status)."""
    live = {name: job for name, job in jobs(doc).items() if not off(job)}
    while True:
        def waits(job: dict) -> bool:
            needs = job.get("needs") or []
            return any(n not in live for n in ([needs] if isinstance(needs, str) else needs)) and not re.search(
                r"\b(always|cancelled|failure)\(", str(job.get("if") or ""))
        kept = {name: job for name, job in live.items() if not waits(job)}
        if len(kept) == len(live):
            return live
        live = kept


def _words(node, key: str = "") -> list[str]:
    if isinstance(node, dict):
        return [w for k, v in node.items() for w in _words(v, k)]
    if isinstance(node, list):
        return [w for v in node for w in _words(v, key)]
    if key == "run":        # a line of the script that is a comment runs nothing
        node = "\n".join(x for x in node.split("\n") if not x.lstrip().startswith("#"))
    return [f"{key}: {node}"]


def live_text(doc: dict) -> str:
    """The words of what can run, one `key: value` a line: no comment, no disabled job or step. Empty: nothing runs."""
    out = []
    for name, job in live_jobs(doc).items():
        steps = [s for s in job.get("steps") or [] if not off(s)]
        if steps or job.get("uses"):
            out += [f"{name}:", *_words({k: v for k, v in job.items() if k != "steps"}), *_words(steps)]
    return "\n".join([*_words({k: doc[k] for k in ("name", "env") if k in doc}), *out]) if out else ""
