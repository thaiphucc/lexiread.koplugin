"""Read Open English WordNet 2025 WNDB files without NLTK.

The parser reads the four lexical categories directly from the pinned
``english-wordnet-2025.zip`` archive.  It exposes canonical index entries,
exact exception-list mappings, Morphy-style surface aliases, and topic
membership derived from synset pointers.

Public API
----------
``load(path, targets=None, expected_sha256=None) -> WordNet``
    Open a WNDB zip.  When ``targets`` is given, only those canonical
    headwords are retained as entries; alias resolution then only accepts
    canonical lemmas in that target set.  Raw exception mappings still
    contain every base form from the ``.exc`` files.  When
    ``expected_sha256`` is supplied it is checked before the archive is
    opened; the source manifest owns the pinned value.

``WordNet.entry(word, pos) -> Entry | None``
    Canonical index entry for one POS.  ``pos`` accepts ``noun``, ``verb``,
    ``adjective``, ``adverb`` and the WNDB aliases ``n``, ``v``, ``a``/``s``,
    ``r``, ``adj``, ``adv``.  Lookup is case-insensitive and spaces are
    treated as the WNDB underscore in collocations.

``WordNet.entries(pos) -> Mapping[str, Entry]``
    All retained canonical entries for a POS.

``WordNet.exceptions(surface, pos) -> list[str]``
    Exact base forms listed in the POS ``.exc`` file.  These are raw facts:
    they are not filtered by ``targets`` and do not imply that the base form
    is present in the index.

``WordNet.candidates(surface, pos=None) -> set[str]``
    Alias candidates from exact exception entries, or, only when the POS has
    no exception for the surface, from Morphy suffix detachment.  Candidates
    must be canonical entries in the loaded target set.  Adverbs have no
    suffix rules.  Suffix rules are applied to simple alphabetic/apostrophised
    or hyphenated tokens, not to underscore collocations.

``WordNet.all_forms(surface, pos=None) -> set[str]``
    The alias set for a surface.  If the surface is itself a canonical entry
    in any requested POS, the exact headword wins and is the only result.
    Otherwise this is ``candidates()`` unioned over the requested POS.  This
    is the method to use for ``insulated -> {"insulate"}`` and for the
    standalone noun ``refutation -> {"refutation"}``.

``WordNet.topics(word, pos=None) -> list[tuple[str, str]]``
    ``(synset_offset, topic_synset_offset)`` pairs for a canonical word.
    Noun and verb topics come from ``;c``/``;r``/``;u`` domain pointers.
    Adjective and adverb topics additionally use the lexical ``\\``
    pertainym/derived-from pointer.  ``-c``/``-r``/``-u`` are the inverse
    "member of this domain" relation and are deliberately not used, and
    derivational/family ``+`` pointers never create aliases.

``WordNet.surface_forms`` / ``WordNet.all_forms_set``
    Frozenset of loaded canonical headwords plus every exception surface.

Entry objects are immutable, iterable over their synset offsets, and expose
``word``, ``pos``, ``synsets``, ``pointers``, ``sense_count`` and
``tag_sense_count``.  Offsets are kept as zero-filled eight-character strings
because they are identifiers, not quantities.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Mapping
from zipfile import ZipFile

POS_ORDER: tuple[str, ...] = ("noun", "verb", "adjective", "adverb")

POS_ALIASES: dict[str, str] = {
    "n": "noun",
    "noun": "noun",
    "v": "verb",
    "verb": "verb",
    "a": "adjective",
    "s": "adjective",
    "adj": "adjective",
    "adjective": "adjective",
    "r": "adverb",
    "adv": "adverb",
    "adverb": "adverb",
}

# (index member, data member, exception member) for each lexical category.
POS_FILENAMES: dict[str, tuple[str, str, str]] = {
    "noun": ("index.noun", "data.noun", "noun.exc"),
    "verb": ("index.verb", "data.verb", "verb.exc"),
    "adjective": ("index.adj", "data.adj", "adj.exc"),
    "adverb": ("index.adv", "data.adv", "adv.exc"),
}

_POS_TAGS = {"noun": "n", "verb": "v", "adjective": "a", "adverb": "r"}
_SS_TYPES = {
    "noun": frozenset({"n"}),
    "verb": frozenset({"v"}),
    "adjective": frozenset({"a", "s"}),
    "adverb": frozenset({"r"}),
}
_POINTER_POS = frozenset({"n", "v", "a", "r", "s"})
_DOMAIN_POINTERS = frozenset({";c", ";r", ";u"})
_PERTAIN_POINTER = frozenset(["\\"])
_TOPIC_POINTERS = {
    "noun": _DOMAIN_POINTERS,
    "verb": _DOMAIN_POINTERS,
    "adjective": _DOMAIN_POINTERS | _PERTAIN_POINTER,
    "adverb": _DOMAIN_POINTERS | _PERTAIN_POINTER,
}

# Morphy's rules of detachment (suffix, replacement).  Adverbs have none.
MORPHY_RULES: dict[str, tuple[tuple[str, str], ...]] = {
    "noun": (
        ("s", ""),
        ("ses", "s"),
        ("xes", "x"),
        ("zes", "z"),
        ("ches", "ch"),
        ("shes", "sh"),
        ("men", "man"),
        ("ies", "y"),
    ),
    "verb": (
        ("s", ""),
        ("ies", "y"),
        ("es", "e"),
        ("es", ""),
        ("ed", "e"),
        ("ed", ""),
        ("ing", "e"),
        ("ing", ""),
    ),
    "adjective": (
        ("er", ""),
        ("est", ""),
        ("er", "e"),
        ("est", "e"),
    ),
    "adverb": (),
}

_SIMPLE_SURFACE = re.compile(r"^[a-z]+(?:['-][a-z]+)*$")


class WordNetError(ValueError):
    """Raised when a WNDB archive does not match the documented schema."""


@dataclass(frozen=True)
class Entry:
    """One canonical index entry for a single lexical category."""

    word: str
    pos: str
    synsets: tuple[str, ...]
    pointers: tuple[str, ...] = ()
    sense_count: int = 0
    tag_sense_count: int = 0

    def __iter__(self):
        return iter(self.synsets)

    def __len__(self) -> int:
        return len(self.synsets)

    def __bool__(self) -> bool:
        return True

    def __contains__(self, synset: object) -> bool:
        return synset in self.synsets

    def __getitem__(self, index):
        return self.synsets[index]


def normalize_pos(pos: str) -> str:
    """Return the canonical POS name for a WNDB/English alias."""

    if not isinstance(pos, str):
        raise TypeError(f"POS must be a string, got {type(pos).__name__}")
    try:
        return POS_ALIASES[pos.strip().lower()]
    except KeyError:
        raise ValueError(f"unsupported POS: {pos!r}") from None


def _normalize_word(word: str) -> str:
    if not isinstance(word, str):
        raise TypeError(f"word must be a string, got {type(word).__name__}")
    return re.sub(r"\s+", "_", word.strip().lower())


def _check_offset(token: str, where: str) -> str:
    if len(token) != 8 or not token.isdigit():
        raise WordNetError(f"{where}: invalid synset offset {token!r}")
    return token


def _resolve_members(archive: ZipFile) -> dict[str, str]:
    required = {name for names in POS_FILENAMES.values() for name in names}
    found: dict[str, list[str]] = {}
    for info in archive.infolist():
        if info.is_dir():
            continue
        base = PurePosixPath(info.filename).name
        if base in required:
            found.setdefault(base, []).append(info.filename)
    missing = sorted(required - set(found))
    if missing:
        raise WordNetError(f"WNDB archive is missing members: {', '.join(missing)}")
    members: dict[str, str] = {}
    for base, names in found.items():
        if len(names) > 1:
            raise WordNetError(
                f"WNDB archive has ambiguous member {base}: {', '.join(sorted(names))}"
            )
        members[base] = names[0]
    return members


def _read_index(
    archive: ZipFile,
    member: str,
    pos: str,
    keep: frozenset[str] | None,
) -> dict[str, Entry]:
    entries: dict[str, Entry] = {}
    expected_tag = _POS_TAGS[pos]
    with archive.open(member) as stream:
        for lineno, raw in enumerate(stream, 1):
            line = raw.decode("utf-8").rstrip("\r\n")
            if not line.strip() or line.startswith("  "):
                continue
            where = f"{member}:{lineno}"
            parts = line.split()
            if len(parts) < 7:
                raise WordNetError(f"{where}: truncated index line")
            word = _normalize_word(parts[0])
            if parts[1] != expected_tag:
                raise WordNetError(
                    f"{where}: expected POS {expected_tag!r}, got {parts[1]!r}"
                )
            try:
                synset_count = int(parts[2])
                pointer_count = int(parts[3])
            except ValueError:
                raise WordNetError(f"{where}: invalid index counts") from None
            if synset_count < 0 or pointer_count < 0:
                raise WordNetError(f"{where}: negative index count")
            if len(parts) != 6 + pointer_count + synset_count:
                raise WordNetError(f"{where}: index field count does not match header")
            pointers = tuple(parts[4 : 4 + pointer_count])
            try:
                sense_count = int(parts[4 + pointer_count])
                tag_sense_count = int(parts[5 + pointer_count])
            except ValueError:
                raise WordNetError(f"{where}: invalid sense counts") from None
            if sense_count != synset_count:
                raise WordNetError(f"{where}: sense_cnt does not match synset_cnt")
            offsets = tuple(
                _check_offset(token, where) for token in parts[6 + pointer_count :]
            )
            if keep is not None and word not in keep:
                continue
            if word in entries:
                raise WordNetError(f"{where}: duplicate index entry {word!r}")
            entries[word] = Entry(
                word=word,
                pos=pos,
                synsets=offsets,
                pointers=pointers,
                sense_count=sense_count,
                tag_sense_count=tag_sense_count,
            )
    return entries


def _read_data(
    archive: ZipFile,
    member: str,
    pos: str,
    needed: set[str],
    topic_sink: dict[tuple[str, str], list[tuple[str, str, str]]],
) -> None:
    """Parse data records for ``needed`` offsets and collect topic pointers."""

    if not needed:
        return
    found: set[str] = set()
    allowed_ss_types = _SS_TYPES[pos]
    topic_symbols = _TOPIC_POINTERS[pos]
    with archive.open(member) as stream:
        for lineno, raw in enumerate(stream, 1):
            line = raw.decode("utf-8").rstrip("\r\n")
            if not line.strip() or line.startswith("  "):
                continue
            where = f"{member}:{lineno}"
            body = line.split("|", 1)[0]
            parts = body.split()
            if len(parts) < 5:
                raise WordNetError(f"{where}: truncated data line")
            offset = _check_offset(parts[0], where)
            if offset not in needed:
                continue
            if offset in found:
                raise WordNetError(f"{where}: duplicate data synset {offset}")
            try:
                if len(parts[1]) != 2 or not parts[1].isdigit():
                    raise ValueError("lex_filenum")
                if parts[2] not in allowed_ss_types:
                    raise ValueError("ss_type")
                word_count = int(parts[3], 16)
                if word_count <= 0:
                    raise ValueError("w_cnt")
                cursor = 4 + 2 * word_count
                if len(parts) <= cursor:
                    raise ValueError("word list")
                pointer_count = int(parts[cursor])
                if pointer_count < 0:
                    raise ValueError("p_cnt")
                cursor += 1
                if len(parts) < cursor + 4 * pointer_count:
                    raise ValueError("pointer list")
            except ValueError:
                raise WordNetError(f"{where}: malformed data header") from None

            pointers: list[tuple[str, str, str]] = []
            for _ in range(pointer_count):
                symbol, target, target_pos, source_target = parts[cursor : cursor + 4]
                _check_offset(target, where)
                if target_pos not in _POINTER_POS:
                    raise WordNetError(f"{where}: invalid pointer POS {target_pos!r}")
                if len(source_target) != 4:
                    raise WordNetError(
                        f"{where}: invalid pointer source/target {source_target!r}"
                    )
                try:
                    int(source_target, 16)
                except ValueError:
                    raise WordNetError(
                        f"{where}: invalid pointer source/target {source_target!r}"
                    ) from None
                cursor += 4
                if symbol in topic_symbols:
                    pointers.append((target, target_pos, symbol))
            if pointers:
                topic_sink.setdefault((pos, offset), []).extend(pointers)
            found.add(offset)
    missing = needed - found
    if missing:
        sample = ", ".join(sorted(missing)[:5])
        raise WordNetError(
            f"{member}: {len(missing)} indexed synsets missing from data ({sample})"
        )


def _read_exceptions(
    archive: ZipFile, member: str
) -> dict[str, tuple[str, ...]]:
    mapping: dict[str, list[str]] = {}
    with archive.open(member) as stream:
        for lineno, raw in enumerate(stream, 1):
            line = raw.decode("utf-8").rstrip("\r\n")
            if not line.strip() or line.startswith("  "):
                continue
            parts = line.split()
            if len(parts) < 2:
                raise WordNetError(f"{member}:{lineno}: truncated exception line")
            surface = _normalize_word(parts[0])
            bases = mapping.setdefault(surface, [])
            for base in parts[1:]:
                base = _normalize_word(base)
                if base not in bases:
                    bases.append(base)
    return {surface: tuple(bases) for surface, bases in mapping.items()}


class WordNet:
    """A loaded WNDB lexicon.  Use :func:`load` to construct one."""

    def __init__(
        self,
        *,
        path: Path,
        entries: Mapping[str, Mapping[str, Entry]],
        exceptions: Mapping[str, Mapping[str, tuple[str, ...]]],
        topics_by_synset: Mapping[tuple[str, str], list[tuple[str, str, str]]],
        targets: frozenset[str] | None,
        sha256: str | None,
    ) -> None:
        self.path = Path(path)
        self.targets = targets
        self.sha256 = sha256
        self._entries = {
            pos: MappingProxyType(dict(entries.get(pos, {}))) for pos in POS_ORDER
        }
        self._exceptions = {
            pos: MappingProxyType(
                {surface: tuple(bases) for surface, bases in exceptions.get(pos, {}).items()}
            )
            for pos in POS_ORDER
        }

        topics_by_word: dict[str, dict[str, tuple[tuple[str, str], ...]]] = {}
        for pos in POS_ORDER:
            by_word: dict[str, tuple[tuple[str, str], ...]] = {}
            for word, entry in self._entries[pos].items():
                pairs: list[tuple[str, str]] = []
                seen: set[tuple[str, str]] = set()
                for synset in entry.synsets:
                    for topic_offset, _target_pos, _symbol in topics_by_synset.get(
                        (pos, synset), ()
                    ):
                        pair = (synset, topic_offset)
                        if pair not in seen:
                            seen.add(pair)
                            pairs.append(pair)
                if pairs:
                    by_word[word] = tuple(pairs)
            topics_by_word[pos] = by_word
        self._topics_by_word = {
            pos: MappingProxyType(topics_by_word[pos]) for pos in POS_ORDER
        }

        surfaces: set[str] = set()
        for pos in POS_ORDER:
            surfaces.update(self._entries[pos])
            surfaces.update(self._exceptions[pos])
        self._surface_forms = frozenset(surfaces)

    def entries(self, pos: str) -> Mapping[str, Entry]:
        """Return the retained canonical entries for ``pos``."""

        return self._entries[normalize_pos(pos)]

    def entry(self, word: str, pos: str) -> Entry | None:
        """Return the canonical entry for ``word`` in ``pos``, if loaded."""

        return self._entries[normalize_pos(pos)].get(_normalize_word(word))

    def exceptions(self, surface: str, pos: str) -> list[str]:
        """Return the exact base forms listed for ``surface`` in ``pos``."""

        key = _normalize_word(surface)
        return list(self._exceptions[normalize_pos(pos)].get(key, ()))

    def candidates(self, surface: str, pos: str | None = None) -> set[str]:
        """Return exception/Morphy alias candidates present in the index.

        An exception entry suppresses suffix rules for that POS, matching
        Morphy.  The returned set is filtered to canonical entries retained by
        the optional ``targets`` argument to :func:`load`.
        """

        key = _normalize_word(surface)
        positions = POS_ORDER if pos is None else (normalize_pos(pos),)
        found: set[str] = set()
        for current in positions:
            table = self._entries[current]
            exact_exceptions = self._exceptions[current].get(key)
            if exact_exceptions is not None:
                found.update(base for base in exact_exceptions if base in table)
                continue
            if not _SIMPLE_SURFACE.match(key):
                continue
            for suffix, ending in MORPHY_RULES[current]:
                if len(key) <= len(suffix) or not key.endswith(suffix):
                    continue
                candidate = key[: -len(suffix)] + ending
                if candidate in table:
                    found.add(candidate)
        return found

    def all_forms(self, surface: str, pos: str | None = None) -> set[str]:
        """Return the alias set for ``surface`` with exact headwords winning."""

        key = _normalize_word(surface)
        positions = POS_ORDER if pos is None else (normalize_pos(pos),)
        exact = {key for current in positions if key in self._entries[current]}
        if exact:
            return exact
        return self.candidates(key, pos)

    def aliases(self, surface: str, pos: str | None = None) -> set[str]:
        """Alias for :meth:`all_forms`."""

        return self.all_forms(surface, pos)

    def topics(self, word: str, pos: str | None = None) -> list[tuple[str, str]]:
        """Return ``(synset, topic_synset)`` pairs for a canonical word."""

        key = _normalize_word(word)
        positions = POS_ORDER if pos is None else (normalize_pos(pos),)
        result: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()
        for current in positions:
            for pair in self._topics_by_word[current].get(key, ()):
                if pair not in seen:
                    seen.add(pair)
                    result.append(pair)
        return result

    @property
    def surface_forms(self) -> frozenset[str]:
        """All loaded canonical headwords and raw exception surfaces."""

        return self._surface_forms

    @property
    def all_forms_set(self) -> frozenset[str]:
        """Alias for :attr:`surface_forms`."""

        return self._surface_forms

    def __contains__(self, surface: object) -> bool:
        return isinstance(surface, str) and _normalize_word(surface) in self._surface_forms

    def __repr__(self) -> str:
        counts = ", ".join(f"{pos}={len(self._entries[pos])}" for pos in POS_ORDER)
        return f"WordNet({self.path.name!r}, {counts})"


def load(
    path: Path,
    targets: set[str] | None = None,
    expected_sha256: str | None = None,
) -> WordNet:
    """Load an Open English WordNet 2025 WNDB zip.

    ``targets`` optionally restricts canonical entries (and therefore alias
    resolution) to the supplied headwords.  ``expected_sha256`` is an
    optional caller-owned pin; the source manifest is the single source of
    truth for the real digest.
    """

    path = Path(path)
    digest: str | None = None
    if expected_sha256 is not None:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != expected_sha256.lower():
            raise ValueError(
                f"OEWN archive SHA-256 mismatch: expected {expected_sha256}, got {digest}"
            )

    keep: frozenset[str] | None = None
    if targets is not None:
        keep = frozenset(_normalize_word(target) for target in targets)

    with ZipFile(path) as archive:
        members = _resolve_members(archive)
        entries = {
            pos: _read_index(archive, members[POS_FILENAMES[pos][0]], pos, keep)
            for pos in POS_ORDER
        }
        topics_by_synset: dict[tuple[str, str], list[tuple[str, str, str]]] = {}
        for pos in POS_ORDER:
            needed = {
                synset for entry in entries[pos].values() for synset in entry.synsets
            }
            _read_data(
                archive,
                members[POS_FILENAMES[pos][1]],
                pos,
                needed,
                topics_by_synset,
            )
        exceptions = {
            pos: _read_exceptions(archive, members[POS_FILENAMES[pos][2]])
            for pos in POS_ORDER
        }

    return WordNet(
        path=path,
        entries=entries,
        exceptions=exceptions,
        topics_by_synset=topics_by_synset,
        targets=keep,
        sha256=digest,
    )


__all__ = [
    "Entry",
    "MORPHY_RULES",
    "POS_ALIASES",
    "POS_FILENAMES",
    "POS_ORDER",
    "WordNet",
    "WordNetError",
    "load",
    "normalize_pos",
]#