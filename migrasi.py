import os
import sqlite3
from contextlib import closing
from pathlib import Path

from pymongo import MongoClient

# Path relatif terhadap lokasi script, bukan folder terminal.
SQLITE_DB = (
    Path.home()
    / "CobaCoding"
    / "cacm_sqlpad_secure"
    / "sqlpad-db"
    / "cacm_supervision_enterprise.db"
)

# Connection string dibaca dari environment variable.
MONGO_URI = os.environ.get("MONGO_URI")
MONGO_DB_NAME = "database_CACM_dummy"

BATCH_SIZE = 1000


def quote_identifier(name):
    """Escape nama tabel/kolom SQLite."""
    return '"' + name.replace('"', '""') + '"'


def migrasi_data():
    if not MONGO_URI:
        raise RuntimeError("Environment variable MONGO_URI belum diisi.")

    if not SQLITE_DB.is_file():
        raise FileNotFoundError(
            f"File SQLite tidak ditemukan: {SQLITE_DB}"
        )

    # mode=ro: hanya membaca dan tidak membuat file DB baru jika path salah.
    sqlite_uri = SQLITE_DB.as_uri() + "?mode=ro"

    with closing(
        sqlite3.connect(sqlite_uri, uri=True)
    ) as sqlite_conn:
        sqlite_conn.row_factory = sqlite3.Row

        # Snapshot pembacaan konsisten selama migrasi.
        sqlite_conn.execute("BEGIN")

        integrity = [
            row[0]
            for row in sqlite_conn.execute("PRAGMA integrity_check")
        ]
        if integrity != ["ok"]:
            raise RuntimeError(
                f"Pemeriksaan SQLite gagal: {integrity}"
            )

        tables = [
            row["name"]
            for row in sqlite_conn.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table'
                  AND name NOT GLOB 'sqlite_*'
                ORDER BY name
                """
            )
        ]

        if not tables:
            raise RuntimeError(
                "SQLite tidak memiliki tabel pengguna. "
                "MongoDB tidak dihapus."
            )

        # Hitung sumber sebelum menghapus database tujuan.
        expected_counts = {}
        for table_name in tables:
            table_sql = quote_identifier(table_name)
            expected_counts[table_name] = sqlite_conn.execute(
                f"SELECT COUNT(*) FROM {table_sql}"
            ).fetchone()[0]

        print(f"SQLite sumber : {SQLITE_DB}")
        print(f"MongoDB tujuan: {MONGO_DB_NAME}")
        print(f"Jumlah tabel  : {len(tables)}")
        print(f"Jumlah baris  : {sum(expected_counts.values()):,}")

        with MongoClient(
            MONGO_URI,
            serverSelectionTimeoutMS=15000,
        ) as mongo_client:
            # Pastikan koneksi berhasil sebelum penghapusan.
            mongo_client.admin.command("ping")

            print(f"\nMenghapus database '{MONGO_DB_NAME}'...")
            mongo_client.drop_database(MONGO_DB_NAME)

            mongo_db = mongo_client[MONGO_DB_NAME]

            for table_name in tables:
                table_sql = quote_identifier(table_name)

                # Buat collection meskipun tabel sumber kosong.
                collection = mongo_db.create_collection(table_name)

                cursor = sqlite_conn.execute(
                    f"SELECT * FROM {table_sql}"
                )

                inserted = 0

                while True:
                    rows = cursor.fetchmany(BATCH_SIZE)
                    if not rows:
                        break

                    documents = [dict(row) for row in rows]

                    collection.insert_many(
                        documents,
                        ordered=True,
                    )
                    inserted += len(documents)

                actual = collection.count_documents({})
                expected = expected_counts[table_name]

                if actual != expected:
                    raise RuntimeError(
                        f"Jumlah data berbeda pada '{table_name}': "
                        f"SQLite={expected}, MongoDB={actual}"
                    )

                print(
                    f"[OK] {table_name}: "
                    f"SQLite={expected:,}, MongoDB={actual:,}"
                )

            print("\nMigrasi selesai. Jumlah data seluruh tabel cocok.")


if __name__ == "__main__":
    migrasi_data()