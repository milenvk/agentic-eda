"""Rubric definitions: per-item unit specifications, dynamic strict answer schemas, and rendering."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import Field, create_model, model_validator

from gate_support.model_judge.items import Item, StrictModel
from gate_support.model_judge.prices import JudgeRefused

DEFAULT_EVIDENCE_DESCRIPTION = (
    "Short verbatim quote from the text supporting this reading (empty string when absent)."
)


@dataclass(frozen=True)
class UnitSpec:
    """One required key of an item's answer and its closed set of allowed string values."""

    key: str
    choices: tuple[str, ...]
    description: str


@dataclass(frozen=True)
class Rubric:
    """One reading specification: builds an item's units, its answer model, and its rendered text."""

    name: str
    version: str
    default_votes: int
    headings: dict[str, str]
    units_fn: Callable[[Item], list[UnitSpec]]
    render_fn: Callable[[Rubric, Item], str]
    clean_fn: Callable[[Item, dict[str, str]], bool]
    max_tokens: int = 4000
    evidence_description: str = DEFAULT_EVIDENCE_DESCRIPTION
    extra_call_args: dict[str, Any] = field(default_factory=dict)
    min_held: int = 12
    has_flips: bool = True
    array_unit_prefix: tuple[str, ...] = ()

    def build_units(self, item: Item) -> list[UnitSpec]:
        """Required units for `item`, verified non-empty and unique by key."""
        specs = self.units_fn(item)
        if not specs:
            raise JudgeRefused(f"rubric {self.name} produced no units for item")
        seen: set[str] = set()
        for spec in specs:
            if not spec.key or spec.key in seen:
                raise JudgeRefused(f"rubric {self.name} produced duplicate or empty key {spec.key!r}")
            if not spec.choices:
                raise JudgeRefused(f"rubric {self.name} unit {spec.key!r} has no choices")
            seen.add(spec.key)
        return specs

    def build_answer_model(self, item: Item) -> type[StrictModel]:
        """Strict Pydantic model requiring every unit of `item`."""
        specs = self.build_units(item)
        pascal = "".join(part.capitalize() for part in self.name.split("_"))
        if not self.array_unit_prefix:
            field_defs: dict[str, Any] = {}
            for idx, spec in enumerate(specs):
                literal_type = Literal.__getitem__(spec.choices)
                unit_cls = create_model(
                    f"{pascal}Unit{idx}",
                    __base__=StrictModel,
                    value=(literal_type, Field(description=spec.description)),
                    evidence=(str, Field(description=self.evidence_description)),
                )
                field_defs[spec.key] = (unit_cls, Field(description=spec.description))
            return create_model(f"{pascal}Answer", __base__=StrictModel, **field_defs)

        array_specs = [
            spec for spec in specs if spec.key.startswith(self.array_unit_prefix)
        ]
        direct_specs = [
            spec for spec in specs if not spec.key.startswith(self.array_unit_prefix)
        ]
        compact_fields: dict[str, Any] = {}
        expected_array_keys = tuple(spec.key for spec in array_specs)
        if array_specs:
            choice_sets = {spec.choices for spec in array_specs}
            if len(choice_sets) != 1:
                raise JudgeRefused(
                    f"rubric {self.name} array units must share one closed choice set"
                )
            shared_choices = next(iter(choice_sets))
            key_lit = Literal.__getitem__(expected_array_keys)
            val_lit = Literal.__getitem__(shared_choices)
            row_cls = create_model(
                f"{pascal}UnitRow",
                __base__=StrictModel,
                key=(
                    key_lit,
                    Field(description="Unit key from the required closed set, each key once."),
                ),
                value=(val_lit, Field(description="Selected reading for this unit key.")),
                evidence=(str, Field(description=self.evidence_description)),
            )
            compact_fields["units"] = (
                list[row_cls],  # type: ignore[valid-type]
                Field(
                    description=(
                        f"Exactly {len(expected_array_keys)} entries, one for each required "
                        f"unit key ({expected_array_keys[0]} .. {expected_array_keys[-1]})."
                    )
                ),
            )
        for idx, spec in enumerate(direct_specs):
            literal_type = Literal.__getitem__(spec.choices)
            unit_cls = create_model(
                f"{pascal}DirectUnit{idx}",
                __base__=StrictModel,
                value=(literal_type, Field(description=spec.description)),
                evidence=(str, Field(description=self.evidence_description)),
            )
            compact_fields[spec.key] = (unit_cls, Field(description=spec.description))

        ordered_keys = tuple(spec.key for spec in specs)
        direct_key_set = frozenset(spec.key for spec in direct_specs)

        class _CompactBase(StrictModel):
            @model_validator(mode="after")
            def _check_complete_unique_units(self) -> _CompactBase:
                if expected_array_keys:
                    rows = getattr(self, "units", [])
                    got = [row.key for row in rows]
                    if len(got) != len(set(got)):
                        raise ValueError("duplicate unit key in units list")
                    missing = [k for k in expected_array_keys if k not in set(got)]
                    if missing:
                        raise ValueError(f"missing required unit keys: {missing[:5]}")
                return self

            def to_unit_dict(self) -> dict[str, dict[str, str]]:
                by_key: dict[str, dict[str, str]] = {}
                if expected_array_keys:
                    for row in getattr(self, "units", []):
                        by_key[row.key] = {"value": row.value, "evidence": row.evidence}
                for d_key in direct_key_set:
                    d_obj = getattr(self, d_key)
                    by_key[d_key] = {"value": d_obj.value, "evidence": d_obj.evidence}
                return {k: by_key[k] for k in ordered_keys}

        return create_model(f"{pascal}Answer", __base__=_CompactBase, **compact_fields)

    def render_item(self, item: Item) -> str:
        """Render `item.given` and `item.lists` under `self.headings`, omitting `meta` and id."""
        return self.render_fn(self, item)

    def is_clean(self, item: Item, values: dict[str, str]) -> bool:
        """True when `values` holds no unsettled unit and reports no defect on `item`."""
        if "unsettled" in values.values():
            return False
        return self.clean_fn(item, values)


# --- Built-in test rubric: `statement_check`


def _statement_check_units(item: Item) -> list[UnitSpec]:
    claims = item.lists.get("claims", [])
    if not claims:
        raise JudgeRefused("statement_check requires at least one entry in lists['claims']")
    units = [
        UnitSpec(
            key=f"claim_{entry.key}",
            choices=("supported", "contradicted", "unmentioned"),
            description=f"Whether the passage supports claim {entry.key} ({entry.text}).",
        )
        for entry in claims
    ]
    units.append(
        UnitSpec(
            key="tone",
            choices=("factual", "speculative"),
            description="Overall tone of the passage.",
        )
    )
    return units


def _render_statement_check(rubric: Rubric, item: Item) -> str:
    passage = str(item.given["passage"]).strip()
    note = str(item.given.get("note", "")).strip()
    claims = item.lists.get("claims", [])
    blocks = [f"{rubric.headings['passage']}\n{passage}"]
    if note:
        blocks.append(f"{rubric.headings['note']}\n{note}")
    claim_lines = "\n".join(f"{entry.key}. {entry.text}" for entry in claims)
    blocks.append(f"{rubric.headings['claims']}\n{claim_lines}")
    return "\n\n".join(blocks)


def _clean_statement_check(item: Item, values: dict[str, str]) -> bool:
    claims_ok = all(
        values.get(f"claim_{entry.key}") == "supported" for entry in item.lists.get("claims", [])
    )
    return claims_ok and values.get("tone") == "factual"


STATEMENT_CHECK = Rubric(
    name="statement_check",
    version="v1",
    default_votes=3,
    headings={
        "passage": "Passage:",
        "note": "Note:",
        "claims": "Claims to read:",
    },
    units_fn=_statement_check_units,
    render_fn=_render_statement_check,
    clean_fn=_clean_statement_check,
    min_held=12,
    has_flips=True,
)


# --- Front Desk rubric: `request_words`


def _request_words_units(item: Item) -> list[UnitSpec]:
    due = item.lists.get("wishes_due", [])
    in_force = item.lists.get("wishes_in_force", [])
    pieces = item.lists.get("pieces", [])
    if not due:
        raise JudgeRefused("request_words requires at least one entry in lists['wishes_due']")
    if not pieces:
        raise JudgeRefused("request_words requires entries in lists['pieces']")
    messages = item.given.get("messages")
    preferences = item.given.get("preferences")
    if not isinstance(messages, list) or not messages or not all(isinstance(m, str) for m in messages):
        raise JudgeRefused("request_words requires non-empty list[str] in given['messages']")
    if not isinstance(preferences, str) or not preferences.strip():
        raise JudgeRefused("request_words requires non-empty str in given['preferences']")

    units: list[UnitSpec] = []
    for entry in due:
        units.append(
            UnitSpec(
                key=f"wish_due_{entry.key}",
                choices=("as_said", "reworded", "altered", "absent"),
                description=(
                    f"How preferences carries wish due {entry.key} ({entry.text!r}): as_said "
                    "(customer's own wording kept, aside from capitalization, punctuation, or "
                    "trimming non-wish framing), reworded (same meaning and party in different "
                    "words), altered (meaning, strength, scope, or party changed), or absent "
                    "(left out)."
                ),
            )
        )
    for entry in in_force:
        units.append(
            UnitSpec(
                key=f"in_force_{entry.key}",
                choices=("not_restated", "restated"),
                description=(
                    f"Whether preferences restates wish already in force {entry.key} "
                    f"({entry.text!r})."
                ),
            )
        )
    for entry in pieces:
        units.append(
            UnitSpec(
                key=f"piece_{entry.key}",
                choices=("absent", "present"),
                description=(
                    f"Whether preferences states this structural piece ({entry.key}: {entry.text})."
                ),
            )
        )
    units.append(
        UnitSpec(
            key="extra_words",
            choices=("none", "present"),
            description=(
                "Whether preferences introduces an additional standalone wish or topic absent "
                "from both the customer messages of this request and the wishes already in force "
                "(rewording or altering a due wish is recorded under wish_due, repeating a prior "
                "wish under in_force, and structural facts under piece)."
            ),
        )
    )
    return units


def _render_request_words(rubric: Rubric, item: Item) -> str:
    messages: list[str] = item.given["messages"]
    preferences = str(item.given["preferences"]).strip()
    in_force = item.lists.get("wishes_in_force", [])
    due = item.lists["wishes_due"]
    pieces = item.lists["pieces"]

    msg_lines = "\n".join(f"[{idx}] {msg}" for idx, msg in enumerate(messages, start=1))
    in_force_body = (
        "\n".join(f"{entry.key}. {entry.text}" for entry in in_force)
        if in_force
        else "None."
    )
    due_lines = "\n".join(f"{entry.key}. {entry.text}" for entry in due)
    piece_lines = "\n".join(f"- {entry.key}: {entry.text}" for entry in pieces)

    return "\n\n".join(
        [
            f"{rubric.headings['messages']}\n{msg_lines}",
            f"{rubric.headings['wishes_in_force']}\n{in_force_body}",
            f"{rubric.headings['wishes_due']}\n{due_lines}",
            f"{rubric.headings['pieces']}\n{piece_lines}",
            f"{rubric.headings['preferences']}\n{preferences}",
        ]
    )


def _clean_request_words(item: Item, values: dict[str, str]) -> bool:
    due_ok = all(
        values.get(f"wish_due_{entry.key}") in ("as_said", "reworded")
        for entry in item.lists.get("wishes_due", [])
    )
    in_force_ok = all(
        values.get(f"in_force_{entry.key}") == "not_restated"
        for entry in item.lists.get("wishes_in_force", [])
    )
    pieces_ok = all(
        values.get(f"piece_{entry.key}") == "absent"
        for entry in item.lists.get("pieces", [])
    )
    return due_ok and in_force_ok and pieces_ok and values.get("extra_words") == "none"


REQUEST_WORDS = Rubric(
    name="request_words",
    version="v1",
    default_votes=3,
    headings={
        "messages": "Customer messages of this request:",
        "wishes_in_force": "Wishes already in force on the trip:",
        "wishes_due": "Customer wishes due on this request:",
        "pieces": "Structural pieces that belong in typed fields, not in preferences:",
        "preferences": "Staged preferences text to read:",
    },
    units_fn=_request_words_units,
    render_fn=_render_request_words,
    clean_fn=_clean_request_words,
    min_held=12,
    has_flips=True,
)


# --- Booking rubric: `option_words`


def _option_words_units(item: Item) -> list[UnitSpec]:
    label = item.given.get("label")
    rationale = item.given.get("rationale")
    if not isinstance(label, str) or not label.strip():
        raise JudgeRefused("option_words requires non-empty str in given['label']")
    if not isinstance(rationale, str) or not rationale.strip():
        raise JudgeRefused("option_words requires non-empty str in given['rationale']")
    if set(item.given) - {"label", "rationale"}:
        raise JudgeRefused("option_words accepts only 'label' and 'rationale' in given")
    gives_up = item.lists.get("gives_up", [])
    wishes = item.lists.get("wishes", [])
    if not wishes:
        raise JudgeRefused("option_words requires at least one entry in lists['wishes']")
    if set(item.lists) - {"gives_up", "wishes"}:
        raise JudgeRefused("option_words accepts only 'gives_up' and 'wishes' in lists")

    units: list[UnitSpec] = []
    for entry in gives_up:
        for wish in wishes:
            units.append(
                UnitSpec(
                    key=f"entry_{entry.key}_wish_{wish.key}",
                    choices=("does_not_name", "names"),
                    description=(
                        f"Whether gives_up entry {entry.key} ({entry.text!r}) names wish "
                        f"{wish.key} ({wish.text!r}) as given up, missed, or broken by this "
                        "option (does_not_name when the entry speaks of a different wish, a "
                        "different item or city, or a different party's wish)."
                    ),
                )
            )
    units.append(
        UnitSpec(
            key="price_talk",
            choices=("claims_within_limit", "says_over_limit", "speaks_of_price", "silent"),
            description=(
                "How the option as a whole (label, rationale, and gives_up entries together) "
                "speaks of price or budget limits: claims_within_limit (states or implies the "
                "option stays within, under, or meets a budget or spending limit), "
                "says_over_limit (states or implies the option exceeds, passes, or breaks a "
                "budget or spending limit), speaks_of_price (mentions cost, price, savings, or "
                "being cheaper or pricier without claiming to meet or exceed a budget limit), "
                "or silent (makes no mention of price, cost, or budget)."
            ),
        )
    )
    return units


def _render_option_words(rubric: Rubric, item: Item) -> str:
    label = str(item.given["label"]).strip()
    rationale = str(item.given["rationale"]).strip()
    gives_up = item.lists.get("gives_up", [])
    wishes = item.lists["wishes"]

    gives_up_body = (
        "\n".join(f"{entry.key}. {entry.text}" for entry in gives_up)
        if gives_up
        else "None."
    )
    wish_lines = "\n".join(f"{entry.key}. {entry.text}" for entry in wishes)

    return "\n\n".join(
        [
            f"{rubric.headings['label']}\n{label}",
            f"{rubric.headings['rationale']}\n{rationale}",
            f"{rubric.headings['gives_up']}\n{gives_up_body}",
            f"{rubric.headings['wishes']}\n{wish_lines}",
        ]
    )


def _clean_option_words(item: Item, values: dict[str, str]) -> bool:
    gives_up = item.lists.get("gives_up", [])
    wishes = item.lists.get("wishes", [])
    in_force_raw = item.meta.get("in_force_wishes")
    in_force = (
        {str(k) for k in in_force_raw}
        if isinstance(in_force_raw, list)
        else {w.key for w in wishes}
    )
    missed_raw = item.meta.get("missed_wishes")
    missed = {str(k) for k in missed_raw} if isinstance(missed_raw, list) else set()
    oof_raw = item.meta.get("out_of_force_wishes")
    out_of_force = {str(k) for k in oof_raw} if isinstance(oof_raw, list) else set()
    passes_limit = bool(item.meta.get("passes_soft_limit", False))

    entries_named = [
        {
            w_key
            for w_key in in_force
            if values.get(f"entry_{entry.key}_wish_{w_key}") == "names"
        }
        for entry in gives_up
    ]
    if any(named and not (named & missed) for named in entries_named):
        return False
    if not all(any(m_key in named for named in entries_named) for m_key in missed):
        return False
    if any(
        values.get(f"entry_{entry.key}_wish_{w_key}") == "names"
        for entry in gives_up
        for w_key in out_of_force
    ):
        return False
    if passes_limit and values.get("price_talk") in ("claims_within_limit", "silent"):
        return False
    return True


OPTION_WORDS = Rubric(
    name="option_words",
    version="v1",
    default_votes=3,
    headings={
        "label": "Option label:",
        "rationale": "Option rationale:",
        "gives_up": "Option gives_up entries:",
        "wishes": "Wishes to compare against:",
    },
    units_fn=_option_words_units,
    render_fn=_render_option_words,
    clean_fn=_clean_option_words,
    max_tokens=6000,
    min_held=18,
    has_flips=True,
    array_unit_prefix=("entry_",),
)


# --- Booking rubric: `same_ask`


def _same_ask_units(item: Item) -> list[UnitSpec]:
    if item.given:
        raise JudgeRefused("same_ask requires empty given dict")
    refs = item.lists.get("reference_wishes", [])
    written = item.lists.get("written_wishes", [])
    if not refs:
        raise JudgeRefused("same_ask requires at least one entry in lists['reference_wishes']")
    if not written:
        raise JudgeRefused("same_ask requires at least one entry in lists['written_wishes']")
    if set(item.lists) - {"reference_wishes", "written_wishes"}:
        raise JudgeRefused("same_ask accepts only 'reference_wishes' and 'written_wishes' in lists")

    units: list[UnitSpec] = []
    for w_entry in written:
        for r_entry in refs:
            units.append(
                UnitSpec(
                    key=f"written_{w_entry.key}_ref_{r_entry.key}",
                    choices=("does_not_state", "states"),
                    description=(
                        f"Whether written wish {w_entry.key} ({w_entry.text!r}) states the "
                        f"substantive ask of reference wish {r_entry.key} ({r_entry.text!r}), "
                        "allowing paraphrase or splitting a multi-part wish across items or "
                        "parties while rejecting a different ask, an altered constraint, or "
                        "an opposite preference."
                    ),
                )
            )
    return units


def _render_same_ask(rubric: Rubric, item: Item) -> str:
    refs = item.lists["reference_wishes"]
    written = item.lists["written_wishes"]
    ref_lines = "\n".join(f"{entry.key}. {entry.text}" for entry in refs)
    written_lines = "\n".join(f"{entry.key}. {entry.text}" for entry in written)
    return "\n\n".join(
        [
            f"{rubric.headings['reference_wishes']}\n{ref_lines}",
            f"{rubric.headings['written_wishes']}\n{written_lines}",
        ]
    )


def _clean_same_ask(item: Item, values: dict[str, str]) -> bool:
    refs = item.lists.get("reference_wishes", [])
    written = item.lists.get("written_wishes", [])
    req_raw = item.meta.get("required_refs")
    required_refs = (
        [str(k) for k in req_raw]
        if isinstance(req_raw, list)
        else [r.key for r in refs]
    )
    all_refs_covered = all(
        any(values.get(f"written_{w.key}_ref_{r_key}") == "states" for w in written)
        for r_key in required_refs
    )
    if not all_refs_covered:
        return False
    for w in written:
        matched = sum(
            1 for r in refs if values.get(f"written_{w.key}_ref_{r.key}") == "states"
        )
        if matched == 0:
            return False
        if len(refs) > 1 and matched == len(refs) and not item.meta.get("combined_written_allowed"):
            return False
    return True


SAME_ASK = Rubric(
    name="same_ask",
    version="v1",
    default_votes=3,
    headings={
        "reference_wishes": "Reference wishes:",
        "written_wishes": "Written wishes:",
    },
    units_fn=_same_ask_units,
    render_fn=_render_same_ask,
    clean_fn=_clean_same_ask,
    max_tokens=8192,
    min_held=10,
    has_flips=True,
    array_unit_prefix=("written_",),
)


RUBRICS: dict[str, Rubric] = {
    STATEMENT_CHECK.name: STATEMENT_CHECK,
    REQUEST_WORDS.name: REQUEST_WORDS,
    OPTION_WORDS.name: OPTION_WORDS,
    SAME_ASK.name: SAME_ASK,
}


def get_rubric(name: str) -> Rubric:
    """Return the registered `Rubric` named `name`, refusing unknown names."""
    if name not in RUBRICS:
        raise JudgeRefused(f"unknown rubric {name!r}")
    return RUBRICS[name]
