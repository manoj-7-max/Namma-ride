"""Small private-by-default, operator-verified catalog for local place search."""

import json
from functools import lru_cache
from unicodedata import category, normalize

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.road_routing import DEFAULT_SEARCH_AREA
from app.service_area import parse_service_area

MAX_CATALOG_BYTES = 64 * 1024
MAX_ENTRIES = 150


def normalized_words(value: str) -> tuple[str, ...]:
    # Preserve Tamil vowel marks; punctuation and separators split words.
    value = normalize("NFKC", value).casefold()
    return tuple(
        "".join(
            ch if category(ch)[0] in ("L", "M", "N") else " " for ch in value
        ).split()
    )


def clean_text(text: str, *, minimum: int) -> str:
    cleaned = text.strip()
    if (
        len(cleaned) < minimum
        or not normalized_words(cleaned)
        or any(category(ch)[0] == "C" for ch in cleaned)
    ):
        raise ValueError("Invalid place name or alias")
    return cleaned


class PilotPOI(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    label: str = Field(min_length=3, max_length=160)
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)
    aliases: tuple[str, ...] = ()

    @field_validator("label")
    @classmethod
    def clean_label(cls, value: str) -> str:
        return clean_text(value, minimum=3)

    @field_validator("aliases", mode="before")
    @classmethod
    def clean_aliases(cls, value: object) -> tuple[str, ...]:
        if not isinstance(value, list) or len(value) > 8:
            raise ValueError("Use up to eight aliases per entry")
        if not all(isinstance(alias, str) and len(alias) <= 100 for alias in value):
            raise ValueError("Invalid alias length or type")
        return tuple(clean_text(alias, minimum=3) for alias in value)


@lru_cache(maxsize=4)
def load_pilot_pois(config: str) -> tuple[PilotPOI, ...]:
    if not config.strip():
        return ()
    if len(config.encode("utf-8")) > MAX_CATALOG_BYTES:
        raise ValueError("Pilot place catalog exceeds 64 KiB")
    try:
        entries = json.loads(config)
        if not isinstance(entries, list) or len(entries) > MAX_ENTRIES:
            raise ValueError
        # Reject numeric-looking strings, booleans and unexpected keys.
        catalog = tuple(PilotPOI.model_validate(entry) for entry in entries)
        keys = {
            (normalized_words(poi.label), poi.latitude, poi.longitude)
            for poi in catalog
        }
        if len(keys) != len(catalog):
            raise ValueError
        return catalog
    except (ValueError, RecursionError):
        # Do not include the raw list in validation errors or startup logs.
        raise ValueError("Invalid pilot place catalog") from None


def one_typo(left: str, right: str) -> bool:
    if sum(ch.isalpha() for ch in left) < 4 or abs(len(left) - len(right)) > 1:
        return False
    if len(left) == len(right):
        differences = [
            i for i, (a, b) in enumerate(zip(left, right, strict=True)) if a != b
        ]
        return len(differences) <= 1 or (
            len(differences) == 2
            and differences[1] == differences[0] + 1
            and left[differences[0]] == right[differences[1]]
            and left[differences[1]] == right[differences[0]]
        )
    short, long = sorted((left, right), key=len)
    index = next(
        (i for i, (a, b) in enumerate(zip(short, long, strict=False)) if a != b),
        len(short),
    )
    return short[index:] == long[index + 1 :]


def match_rank(query: tuple[str, ...], candidate: tuple[str, ...]) -> int | None:
    if query == candidate:
        return 0
    if (
        len(query) <= len(candidate)
        and query[:-1] == candidate[: len(query) - 1]
        and candidate[len(query) - 1].startswith(query[-1])
    ):
        return 1
    if all(word in candidate for word in query):
        return 2
    # A single typo in the entire query, and all remaining words must match exactly.
    missing = tuple(word for word in query if word not in candidate)
    if len(missing) == 1 and any(
        one_typo(missing[0], word) for word in candidate if word not in query
    ):
        return 3
    return None


def search_catalog(
    config: str,
    service_area: str,
    query: str,
    *,
    allow_outside: bool = False,
    return_config: str = "",
) -> list[dict]:
    area = parse_service_area(service_area) or DEFAULT_SEARCH_AREA
    extra = parse_service_area(return_config)
    words = normalized_words(query)
    if not words or len(words) > 12:
        return []
    ranked = []
    for poi in load_pilot_pois(config):
        if (
            not allow_outside
            and not area.contains(poi.latitude, poi.longitude)
            and (extra is None or not extra.contains(poi.latitude, poi.longitude))
        ):
            continue
        label_words = normalized_words(poi.label)
        ranks = [
            rank
            for name in (poi.label, *poi.aliases)
            if (rank := match_rank(words, normalized_words(name))) is not None
        ]
        if ranks:
            ranked.append((min(ranks), label_words, poi.latitude, poi.longitude, poi))
    return [
        {
            "label": poi.label,
            "latitude": poi.latitude,
            "longitude": poi.longitude,
            "_aliases": poi.aliases,
        }
        for _, _, _, _, poi in sorted(ranked, key=lambda item: item[:4])[:5]
    ]


def merge_places(local: list[dict], photon: list[dict]) -> list[dict]:
    merged = list(local[:5])
    for place in photon:
        label = normalized_words(place["label"])
        if not label:
            continue
        if not any(
            abs(place["latitude"] - previous["latitude"]) <= 0.0005
            and abs(place["longitude"] - previous["longitude"]) <= 0.0005
            and any(
                label[: len(words)] == words or words[: len(label)] == label
                for name in (previous["label"], *previous.get("_aliases", ()))
                if (words := normalized_words(name))
            )
            for previous in merged
        ):
            merged.append(place)
        if len(merged) >= 5:
            break
    return [
        {key: place[key] for key in ("label", "latitude", "longitude")}
        for place in merged[:5]
    ]
