from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any
import json
import os
import re
import sqlite3


BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(
    os.getenv(
        "SQLITE_DB_PATH",
        "/db/cacm_supervision_enterprise.db",
    )
)
POLICY_PATH = Path(
    os.getenv(
        "QUERY_POLICY_PATH",
        str(BASE_DIR / "query_policy.json"),
    )
)
MAX_METADATA_OBJECTS = int(
    os.getenv("MAX_METADATA_OBJECTS", "4")
)
MAX_METADATA_COLUMNS = int(
    os.getenv("MAX_METADATA_COLUMNS", "40")
)

TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)
METADATA_START_MARKER = "[CACM_GATEWAY_METADATA_V1]"
METADATA_END_MARKER = "[END_CACM_GATEWAY_METADATA_V1]"
USER_REQUEST_MARKER = "[CACM_USER_REQUEST]"
RESERVED_MARKERS = (
    METADATA_START_MARKER,
    METADATA_END_MARKER,
    USER_REQUEST_MARKER,
)
IGNORED_TOKENS = {
    "a",
    "as",
    "dan",
    "data",
    "dengan",
    "dari",
    "di",
    "ingin",
    "ke",
    "master",
    "melihat",
    "saya",
    "tabel",
    "untuk",
    "v",
    "view",
}


class MetadataCatalogError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class MetadataObject:
    name: str
    object_type: str
    columns: tuple[dict[str, Any], ...]


def _tokens(value: str) -> set[str]:
    return {
        token.casefold()
        for token in TOKEN_RE.findall(value)
        if token.casefold() not in IGNORED_TOKENS
    }


def _tokens_match(left: str, right: str) -> bool:
    if left == right:
        return True
    if len(left) < 5 or len(right) < 5:
        return False
    return left in right or right in left


def _overlap_count(
    prompt_tokens: set[str],
    candidate_tokens: set[str],
) -> int:
    return sum(
        1
        for candidate in candidate_tokens
        if any(
            _tokens_match(candidate, prompt)
            for prompt in prompt_tokens
        )
    )


def _quoted_identifier(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


@lru_cache(maxsize=1)
def load_metadata_catalog() -> tuple[MetadataObject, ...]:
    try:
        policy = json.loads(
            POLICY_PATH.read_text(encoding="utf-8")
        )
    except (OSError, ValueError) as exc:
        raise MetadataCatalogError(
            "Query policy tidak dapat dibaca untuk metadata catalog."
        ) from exc

    allowed_tables = policy.get("allowed_tables", [])
    if not isinstance(allowed_tables, list):
        raise MetadataCatalogError(
            "allowed_tables pada query policy tidak valid."
        )

    if not DB_PATH.is_file():
        raise MetadataCatalogError(
            f"Database metadata tidak ditemukan: {DB_PATH}"
        )

    uri = f"file:{DB_PATH.as_posix()}?mode=ro"
    objects: list[MetadataObject] = []

    try:
        connection = sqlite3.connect(uri, uri=True)
        try:
            for allowed_name in allowed_tables:
                if not isinstance(allowed_name, str):
                    continue

                row = connection.execute(
                    """
                    SELECT type, name
                    FROM sqlite_master
                    WHERE lower(name) = lower(?)
                      AND type IN ('table', 'view')
                    """,
                    (allowed_name,),
                ).fetchone()

                if row is None:
                    continue

                object_type, actual_name = row
                pragma_name = _quoted_identifier(actual_name)
                column_rows = connection.execute(
                    f"PRAGMA table_info({pragma_name})"
                ).fetchall()

                columns = tuple(
                    {
                        "name": column[1],
                        "data_type": column[2] or "UNKNOWN",
                        "nullable": not bool(column[3]),
                        "primary_key": bool(column[5]),
                    }
                    for column in column_rows[
                        :MAX_METADATA_COLUMNS
                    ]
                )

                objects.append(
                    MetadataObject(
                        name=actual_name,
                        object_type=object_type,
                        columns=columns,
                    )
                )
        finally:
            connection.close()
    except sqlite3.Error as exc:
        raise MetadataCatalogError(
            "Gagal membaca metadata SQLite."
        ) from exc

    return tuple(objects)


def select_relevant_metadata(
    user_message: str,
) -> list[MetadataObject]:
    prompt_tokens = _tokens(user_message)
    ranked: list[tuple[int, int, str, MetadataObject]] = []

    for metadata_object in load_metadata_catalog():
        object_tokens = _tokens(metadata_object.name)
        column_tokens: set[str] = set()

        for column in metadata_object.columns:
            column_tokens.update(_tokens(str(column["name"])))

        object_hits = _overlap_count(
            prompt_tokens,
            object_tokens,
        )
        column_hits = _overlap_count(
            prompt_tokens,
            column_tokens,
        )
        score = (object_hits * 10) + column_hits

        if score <= 0:
            continue

        view_priority = (
            1 if metadata_object.object_type == "view" else 0
        )
        ranked.append(
            (
                score,
                view_priority,
                metadata_object.name.casefold(),
                metadata_object,
            )
        )

    ranked.sort(
        key=lambda item: (
            -item[0],
            -item[1],
            item[2],
        )
    )

    if not ranked:
        return []

    relevance_floor = max(1, ranked[0][0] // 2)

    return [
        item[3]
        for item in ranked[:MAX_METADATA_OBJECTS]
        if item[0] >= relevance_floor
    ]


def augment_prompt_with_metadata(
    user_message: str,
) -> tuple[str, list[str]]:
    clean_user_message = user_message
    for marker in RESERVED_MARKERS:
        clean_user_message = clean_user_message.replace(
            marker,
            "[RESERVED_MARKER_REMOVED]",
        )

    selected = select_relevant_metadata(user_message)
    if not selected:
        return clean_user_message, []

    object_names = [item.name for item in selected]

    rendered_objects: list[str] = []
    for item in selected:
        rendered_columns = ", ".join(
            (
                f"{column['name']}"
                f" ({column['data_type']})"
            )
            for column in item.columns
        )
        rendered_objects.append(
            "\n".join(
                (
                    f"object_name: {item.name}",
                    f"object_type: {item.object_type}",
                    (
                        "confirmed_exposed_columns: "
                        f"{rendered_columns}"
                    ),
                )
            )
        )

    context = "\n---\n".join(rendered_objects)

    augmented_prompt = f"""{METADATA_START_MARKER}
source=gateway_sqlite_read_only
policy_scope=allowed_tables
Metadata middleware telah mengonfirmasi bahwa setiap
confirmed_exposed_columns di bawah benar-benar diekspos
langsung oleh object_name terkait:
{context}

Untuk permintaan ini, keberadaan nama kolom pada
confirmed_exposed_columns merupakan konfirmasi metadata yang
cukup. Jangan meminta konfirmasi ulang dan jangan mencari JOIN
tambahan apabila satu view telah menyediakan kolom yang diminta.
{METADATA_END_MARKER}

{USER_REQUEST_MARKER}
{clean_user_message}
"""

    return augmented_prompt, object_names
