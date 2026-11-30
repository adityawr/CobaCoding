"""Migrate a CACM SQLite database to readable period IDs and link risk profiles."""

import argparse
import calendar
import json
import re
import sqlite3
import sys
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path

PERIOD = "periode_penilaian"
PROFILE = "profil_risiko_satker"
PERIOD_KEY = "id_periode"
PROFILE_PERIOD = "periode_penilaian"
CALENDAR_YEARS = range(2025, 2028)
KINDS = {"Tahunan": (1, 12, ""), "Semesteran": (2, 6, "-S"), "Triwulanan": (4, 3, "-TW")}
PERIOD_COLUMNS = (PERIOD_KEY, "tahun", "jenis_periode", "nomor_periode", "tanggal_mulai", "tanggal_selesai")
PERIOD_ID_SQL = """
    CASE jenis_periode
        WHEN 'Tahunan' THEN printf('PER-%04d', tahun)
        WHEN 'Semesteran' THEN printf('PER-%04d-S%d', tahun, nomor_periode)
        WHEN 'Triwulanan' THEN printf('PER-%04d-TW%d', tahun, nomor_periode)
    END
""".strip()
PERIOD_CONSTRAINT = f"""
    CONSTRAINT cacm_period_id_v16 CHECK (
        (tahun BETWEEN 1 AND 9999) IS TRUE
        AND (CASE jenis_periode
            WHEN 'Tahunan' THEN nomor_periode = 1
            WHEN 'Semesteran' THEN nomor_periode IN (1, 2)
            WHEN 'Triwulanan' THEN nomor_periode IN (1, 2, 3, 4)
            ELSE 0
        END) IS TRUE
        AND id_periode IS ({PERIOD_ID_SQL})
    )
""".strip()
LEGACY_PERIOD_ID_CHECK = re.compile(
    r"""
    (?:\bCONSTRAINT\s+(?:"[^"]+"|[A-Z_][A-Z_0-9]*)\s+)?
    \bCHECK\s*\(\s*id_periode\s+GLOB\s+'PER-\[0-9\]\*'
    \s+AND\s+substr\s*\(\s*id_periode\s*,\s*5\s*\)\s+NOT\s+GLOB\s+'\*\[\^0-9\]\*'
    \s+AND\s+length\s*\(\s*substr\s*\(\s*id_periode\s*,\s*5\s*\)\s*\)\s*>=\s*\d+\s*\)
    """,
    re.IGNORECASE | re.VERBOSE,
)


def identifier(name):
    return '"' + name.replace('"', '""') + '"'


def canonical_id(year, kind, number):
    count, _, suffix = KINDS[kind]
    if not 1 <= int(year) <= 9999 or not 1 <= int(number) <= count:
        raise ValueError(f"Periode tidak valid: {year}, {kind}, {number}")
    ordinal = f"{int(number)}" if suffix else ""
    return f"PER-{int(year):04d}{suffix}{ordinal}"


def calendar_rows():
    for year in CALENDAR_YEARS:
        for kind, (count, months, _) in KINDS.items():
            for number in range(1, count + 1):
                first_month = (number - 1) * months + 1
                last_month = number * months
                yield (
                    canonical_id(year, kind, number),
                    year,
                    kind,
                    number,
                    date(year, first_month, 1).isoformat(),
                    date(year, last_month, calendar.monthrange(year, last_month)[1]).isoformat(),
                )


def rebuild_table(connection, table, constraint):
    original_sql = connection.execute(
        "SELECT sql FROM sqlite_schema WHERE type = 'table' AND name = ?", (table,)
    ).fetchone()[0]
    recreate = connection.execute(
        "SELECT sql FROM sqlite_schema WHERE tbl_name = ? AND type IN ('index', 'trigger') AND sql IS NOT NULL",
        (table,),
    ).fetchall()

    replaced_legacy_check = 0
    if table == PERIOD:
        original_sql, replaced_legacy_check = LEGACY_PERIOD_ID_CHECK.subn(constraint, original_sql)
        # Older databases may restrict the master to annual and semester records.
        original_sql = re.sub(
            r"""(\bjenis_periode["`\]]?\s+IN\s*\(\s*['"](?:Tahunan|Semesteran)['"]\s*,\s*['"](?:Tahunan|Semesteran)['"])(\s*\))""",
            r"\1, 'Triwulanan'\2",
            original_sql,
            flags=re.IGNORECASE,
        )
    definition_start = original_sql.index("(")
    temporary = identifier(f"_cacm_v16_{table}")
    definition = original_sql[definition_start:]
    if not replaced_legacy_check:
        definition_end = definition.rindex(")")
        definition = definition[:definition_end] + ",\n    " + constraint + definition[definition_end:]
    connection.execute(f"CREATE TABLE {temporary} {definition}")
    columns = [
        row[1]
        for row in connection.execute(f"PRAGMA table_xinfo({identifier(table)})")
        if row[6] == 0
    ]
    destination = ", ".join(map(identifier, columns))
    # The old table rejects suffixed IDs, so convert them as the rows are copied.
    source = ", ".join(
        PERIOD_ID_SQL if table == PERIOD and column == PERIOD_KEY else identifier(column)
        for column in columns
    )
    connection.execute(
        f"INSERT INTO {temporary} ({destination}) SELECT {source} FROM {identifier(table)}"
    )
    connection.execute(f"DROP TABLE {identifier(table)}")
    connection.execute(f"ALTER TABLE {temporary} RENAME TO {identifier(table)}")
    for (statement,) in recreate:
        connection.execute(statement)


def references_to_period(connection):
    tables = connection.execute(
        "SELECT name FROM sqlite_schema WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    )
    for (table,) in tables:
        if table == PERIOD:
            continue
        foreign_keys = list(connection.execute(f"PRAGMA foreign_key_list({identifier(table)})"))
        explicit = {row[3] for row in foreign_keys if row[2] == PERIOD and row[4] in (None, PERIOD_KEY)}
        fk_columns = {row[3] for row in foreign_keys}
        columns = {row[1] for row in connection.execute(f"PRAGMA table_info({identifier(table)})")}
        # Some older tables rely on an application-level reference with the same key name.
        logical = (columns & {PERIOD_KEY, "id_periode_penilaian"}) - fk_columns
        for column in sorted(explicit | logical):
            if (table, column) != (PROFILE, PROFILE_PERIOD):
                yield table, column


def remap(connection, table, column, mapping):
    changes = [(new, old) for old, new in mapping.items() if old != new]
    connection.executemany(
        f"UPDATE {identifier(table)} SET {identifier(column)} = ? WHERE {identifier(column)} = ?",
        changes,
    )


def profile_period_id(value, old_ids, valid_ids, overrides):
    normalized = re.sub(r"[\s_-]+", " ", value.strip().upper())
    if value in overrides:
        return old_ids.get(overrides[value], overrides[value])
    if value.strip().upper() in old_ids:
        return old_ids[value.strip().upper()]
    if value.strip().upper() in valid_ids:
        return value.strip().upper()
    annual = re.fullmatch(r"(?:TAHUN(?:AN)? )?(\d{4})(?: TAHUNAN)?", normalized)
    if annual:
        return canonical_id(annual[1], "Tahunan", 1)
    period_type = r"(SEMESTER(?:AN)?|S|H|TRIWULAN(?:AN)?|TW|Q)\s*([1-4]|IV|III|II|I)"
    year_first = re.fullmatch(r"(\d{4})\s*" + period_type, normalized)
    period_first = re.fullmatch(period_type + r"\s*(?:TAHUN )?(\d{4})", normalized)
    if year_first:
        year, kind, number = year_first.groups()
    elif period_first:
        kind, number, year = period_first.groups()
    else:
        return None
    kind = "Semesteran" if kind.startswith("S") or kind == "H" else "Triwulanan"
    number = {"I": "1", "II": "2", "III": "3", "IV": "4"}.get(number, number)
    if int(number) > KINDS[kind][0]:
        return None
    return canonical_id(year, kind, number)


def migrate(connection, overrides):
    connection.execute("PRAGMA foreign_keys = OFF")
    connection.execute("PRAGMA legacy_alter_table = ON")
    connection.execute("BEGIN IMMEDIATE")
    with connection:
        existing = connection.execute(f"SELECT {', '.join(PERIOD_COLUMNS)} FROM {PERIOD}").fetchall()
        mapping = {row[0]: canonical_id(*row[1:4]) for row in existing}
        if len(set(mapping.values())) != len(existing):
            raise ValueError("Ada beberapa baris master untuk periode kalender yang sama.")
        for row in existing:
            if row[0] in mapping.values() and mapping[row[0]] != row[0]:
                raise ValueError(f"ID master bertabrakan dengan hasil migrasi: {row[0]}")
        seed = list(calendar_rows())
        valid_ids = set(mapping.values()) | {row[0] for row in seed}
        profile_values = connection.execute(
            f"SELECT DISTINCT {PROFILE_PERIOD} FROM {PROFILE} WHERE {PROFILE_PERIOD} IS NOT NULL"
        )
        profile_mapping = {
            value: profile_period_id(value, mapping, valid_ids, overrides)
            for (value,) in profile_values
        }
        unresolved = sorted(value for value, target in profile_mapping.items() if target not in valid_ids)
        if unresolved:
            raise ValueError("Nilai profil belum dapat dipetakan: " + json.dumps(unresolved, ensure_ascii=False))

        references = list(references_to_period(connection))
        for table, column in references:
            remap(connection, table, column, mapping)
        period_sql = connection.execute(
            "SELECT sql FROM sqlite_schema WHERE type = 'table' AND name = ?", (PERIOD,)
        ).fetchone()[0]
        if "cacm_period_id_v16" not in period_sql:
            rebuild_table(connection, PERIOD, PERIOD_CONSTRAINT)
        connection.executemany(
            f"INSERT INTO {PERIOD} ({', '.join(PERIOD_COLUMNS)}) VALUES (?, ?, ?, ?, ?, ?) "
            f"ON CONFLICT ({PERIOD_KEY}) DO NOTHING",
            seed,
        )

        remap(connection, PROFILE, PROFILE_PERIOD, profile_mapping)
        profile_keys = connection.execute(f"PRAGMA foreign_key_list({identifier(PROFILE)})")
        if not any(row[2:5] == (PERIOD, PROFILE_PERIOD, PERIOD_KEY) for row in profile_keys):
            rebuild_table(
                connection, PROFILE,
                f"FOREIGN KEY ({PROFILE_PERIOD}) REFERENCES {PERIOD} ({PERIOD_KEY})",
            )
        violations = connection.execute("PRAGMA foreign_key_check").fetchmany(5)
        if violations:
            raise ValueError(f"Referensi foreign key tidak valid (maksimum 5): {violations}")
        for table, column in references:
            unresolved = connection.execute(
                f"SELECT child.{identifier(column)} FROM {identifier(table)} AS child "
                f"LEFT JOIN {PERIOD} AS period ON period.{PERIOD_KEY} = child.{identifier(column)} "
                f"WHERE child.{identifier(column)} IS NOT NULL AND period.{PERIOD_KEY} IS NULL LIMIT 1"
            ).fetchone()
            if unresolved:
                raise ValueError(f"Referensi {table}.{column} tidak terpetakan: {unresolved[0]!r}")
        return connection.execute(f"SELECT count(*) FROM {PERIOD}").fetchone()[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="uji migrasi pada salinan di memori")
    parser.add_argument("--profile-map", type=Path, help="JSON pemetaan nilai lama profil ke ID periode")
    args = parser.parse_args()
    overrides = json.loads(args.profile_map.read_text(encoding="utf-8")) if args.profile_map else {}
    if not isinstance(overrides, dict) or not all(isinstance(value, str) for value in overrides.values()):
        raise ValueError("--profile-map harus berupa objek JSON berisi pasangan teks ke teks.")

    path = args.database.resolve(strict=True)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source:
        if args.dry_run:
            with closing(sqlite3.connect(":memory:")) as copy:
                source.backup(copy)
                print(f"Dry run lulus: {migrate(copy, overrides)} periode, foreign key valid.")
            return
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup = path.with_name(f"{path.name}.pre-v16-{timestamp}.bak")
        with backup.open("xb"):
            pass
        backup.chmod(0o600)
        with closing(sqlite3.connect(backup)) as copy:
            source.backup(copy)
        print(f"Backup: {backup}")

    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as live:
        print(f"Migrasi selesai: {migrate(live, overrides)} periode, foreign key valid.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, sqlite3.Error, ValueError, KeyError) as error:
        sys.exit(f"Migrasi gagal: {error}")
