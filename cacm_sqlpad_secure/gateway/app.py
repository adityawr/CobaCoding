"""CACM secure pilot gateway.

The gateway accepts approved scenarios, Copilot Studio responses, and direct
test drafts. Every SQL draft passes through JSON contract validation, SQL AST
parsing, a table allow-list, row capping, and optional read-only preview.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from threading import BoundedSemaphore
from time import monotonic
from typing import Annotated, Any, Literal
from uuid import uuid4
import json
import logging
import os
import re
import sqlite3

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlglot import exp, parse
from sqlglot.errors import ParseError
from copilot_client import CopilotClientError, CopilotRateLimitError, ask_copilot, ask_copilot_turn
from chat_models import ChatMessageRequest
from chat_store import CHAT_STORE, ChatSession
from metadata_catalog import MetadataCatalogError, augment_prompt_with_metadata, load_metadata_catalog


BASE_DIR = Path(__file__).resolve().parent


def env_bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


DB_PATH = Path(os.getenv("SQLITE_DB_PATH", "/db/cacm_supervision_enterprise.db"))
DB_DIALECT = os.getenv("DB_DIALECT", "sqlite").strip().casefold()
POLICY_PATH = Path(os.getenv("QUERY_POLICY_PATH", str(BASE_DIR / "query_policy.json")))
SCENARIO_REGISTRY_PATH = Path(
    os.getenv("SCENARIO_REGISTRY_PATH", str(BASE_DIR / "scenario_registry.json"))
)
MAX_ROWS = int(os.getenv("MAX_ROWS", "200"))
QUERY_TIMEOUT_SECONDS = float(os.getenv("QUERY_TIMEOUT_SECONDS", "5"))
MAX_CONCURRENT_QUERIES = int(os.getenv("MAX_CONCURRENT_QUERIES", "2"))
AUTO_EXECUTE_DRAFTS = env_bool("AUTO_EXECUTE_DRAFTS", False)
COPILOT_ENABLED = env_bool("COPILOT_ENABLED", False)

if not 1 <= MAX_ROWS <= 1000:
    raise RuntimeError("MAX_ROWS harus berada di antara 1 dan 1000.")
if not 0.1 <= QUERY_TIMEOUT_SECONDS <= 30:
    raise RuntimeError("QUERY_TIMEOUT_SECONDS harus berada di antara 0.1 dan 30.")
if not 1 <= MAX_CONCURRENT_QUERIES <= 10:
    raise RuntimeError("MAX_CONCURRENT_QUERIES harus berada di antara 1 dan 10.")

POLICY = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
if not SCENARIO_REGISTRY_PATH.is_file():
    raise RuntimeError(f"Scenario registry tidak ditemukan: {SCENARIO_REGISTRY_PATH}")

SCENARIO_LIST = json.loads(SCENARIO_REGISTRY_PATH.read_text(encoding="utf-8"))
if not isinstance(SCENARIO_LIST, list):
    raise RuntimeError("scenario_registry.json harus memiliki top-level array.")

SCENARIOS_BY_ID: dict[str, dict[str, Any]] = {}
for scenario in SCENARIO_LIST:
    if not isinstance(scenario, dict):
        raise RuntimeError("Setiap skenario harus berupa objek JSON.")
    if scenario.get("enabled") is not True:
        continue
    scenario_id = scenario.get("scenario_id")
    if not isinstance(scenario_id, str) or not scenario_id.strip():
        raise RuntimeError("Skenario aktif wajib memiliki scenario_id.")
    if scenario_id in SCENARIOS_BY_ID:
        raise RuntimeError(f"Terdapat scenario_id aktif yang duplikat: {scenario_id}")
    SCENARIOS_BY_ID[scenario_id] = scenario

ALLOWED_TABLES = {item.casefold() for item in POLICY["allowed_tables"]}
FAMILY_INDICATOR_VIEW = "v_indikator_hubungan_keluarga"
FAMILY_VIEW_SOURCE_COLUMNS = {
    "hubungan_keluarga": {"id_hubungan", "jenis_hubungan", "id_orang_1", "id_orang_2"},
    "pengurus_entitas": {"id_orang", "id_entitas", "jabatan", "status_jabatan"},
}
ALLOWED_SCHEMAS = {item.casefold() for item in POLICY.get("allowed_schemas", [])}
SENSITIVE_COLUMNS = {item.casefold() for item in POLICY.get("sensitive_output_columns", [])}
SENSITIVE_FRAGMENTS = tuple(item.casefold() for item in POLICY.get("sensitive_name_fragments", []))

BLOCKED_FUNCTIONS = {
    "load_extension", "readfile", "writefile", "shell", "openrowset",
    "openquery", "opendatasource", "xp_cmdshell", "dblink", "pg_read_file",
    "pg_ls_dir", "sleep", "pg_sleep", "benchmark",
}
BLOCKED_NODE_KEYS = {
    "insert", "update", "delete", "merge", "create", "drop", "alter",
    "command", "transaction", "commit", "rollback", "grant", "revoke",
    "use", "set", "pragma", "attach", "detach", "copy", "load_data",
    "execute", "into", "lock", "parameter", "sessionparameter",
}

EMAIL_RE = re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b")
IP_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
LONG_ID_RE = re.compile(r"(?<!\d)\d{16}(?!\d)")
SQL_CODE_BLOCK_RE = re.compile(
    r"```(?:sql|sqlite|tsql)?\s*(.*?)\s*```",
    re.IGNORECASE | re.DOTALL,
)
PLACEHOLDER_RE = re.compile(r":([A-Za-z_][A-Za-z0-9_]*)")

logger = logging.getLogger("cacm.security")
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(message)s")
query_slots = BoundedSemaphore(MAX_CONCURRENT_QUERIES)


class SecurityViolation(Exception):
    def __init__(self, code: str, internal_detail: str):
        super().__init__(internal_detail)
        self.code = code
        self.internal_detail = internal_detail


class QueryTimedOut(Exception):
    pass


class AgentResponse(BaseModel):
    model_config = ConfigDict(
        extra="forbid", 
        strict=True, 
        str_strip_whitespace=True
    )
    match_type: Literal["COCOK","MIRIP_SEBAGIAN","TIDAK_COCOK","TIDAK_DITERAPKAN",] = "TIDAK_DITERAPKAN"
    status: Literal["DRAF_SQL", "PERLU_KLARIFIKASI", "JAWABAN_METADATA", "DI_LUAR_CAKUPAN"]
    mode: Literal["ANALISIS_BARU", "SKENARIO_DISETUJUI", "BELUM_DITENTUKAN"]
    dialect: Literal["sqlite", "tsql"]
    sql: Annotated[str, Field(min_length=1, max_length=50_000)] | None
    scenario_id: str | None
    scenario_version: str | None
    scenario_parameters: dict[str, str] = Field(default_factory=dict)
    interpretation: Annotated[str, Field(min_length=1, max_length=10_000)]
    assumptions: list[str]
    questions: list[str]
    knowledge_references: list[str]

    @model_validator(mode="after")
    def consistency(self) -> "AgentResponse":
        if self.status == "DRAF_SQL":
            if not self.sql or self.mode == "BELUM_DITENTUKAN" or self.questions:
                raise ValueError("Draf membutuhkan SQL, mode pasti, dan tanpa klarifikasi tertunda.")
        elif self.sql is not None:
            raise ValueError("Respons selain draf harus memiliki sql=null.")
        if self.status == "PERLU_KLARIFIKASI" and not self.questions:
            raise ValueError("Klarifikasi membutuhkan pertanyaan.")
        if (self.scenario_id is None) != (self.scenario_version is None):
            raise ValueError("ID dan versi skenario harus berpasangan.")
        if self.mode == "SKENARIO_DISETUJUI":
            if not self.scenario_id or self.scenario_id.startswith(("SYN-", "MOCK-")):
                raise ValueError("Skenario simulasi bukan persetujuan organisasi.")
        return self


class PromptRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid", 
        str_strip_whitespace=True
    )
    prompt: Annotated[str, Field(min_length=1, max_length=4_000)]


class ScenarioPrepareRequest(BaseModel):
    model_config = ConfigDict(
            extra="forbid", 
            str_strip_whitespace=True
    )
    parameters: dict[str, str] = Field(
        default_factory=dict
    )
    autorun_requested: bool = False

#model Execute Request
class ScenarioExecuteRequest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
        str_strip_whitespace=True,
    )
    parameters: dict[str, str] = Field(
        default_factory=dict
    )

class RawQueryRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid", 
        str_strip_whitespace=True
    )
    query: Annotated[str, Field(min_length=1, max_length=50_000)]
    dialect: Literal["sqlite"] = "sqlite"


SAMPLES = json.loads((BASE_DIR / "mock_samples.json").read_text(encoding="utf-8"))


def audit(event: str, **fields: Any) -> None:
    payload = {
        "event": event,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        **fields,
    }
    logger.info(json.dumps(payload, ensure_ascii=False, default=str))

def prepare_copilot_prompt(
    user_message: str,
) -> tuple[str, list[str]]:
    try:
        if re.search(r"\b(?:ipar|keluarga|kekerabatan|menantu|mertua)\b", user_message, re.I):
            view = next(
                (item for item in load_metadata_catalog() if item.name.casefold() == FAMILY_INDICATOR_VIEW),
                None,
            )
            if view is not None:
                columns = ", ".join(str(column["name"]) for column in view.columns)
                context = (
                    f"Untuk analisis hubungan keluarga pengurus, gunakan mode ANALISIS_BARU "
                    f"dan view SQLite {view.name} dengan kolom {columns}. "
                    "Nilai jenis_hubungan mencakup 'Ipar', 'Suami/Istri', 'Orang Tua-Anak', "
                    "'Saudara Kandung', dan 'Mertua-Menantu'. Untuk ipar gunakan jenis_hubungan = 'Ipar'. "
                    "Tampilkan entitas, jabatan, status, dan lingkup hubungan sebagai indikator awal. "
                    "Terapkan batasan aktif atau lingkup yang diminta pengguna."
                )
                return f"{user_message}\n\nKonteks skema SIGMA:\n{context}", [view.name]
        _, objects = augment_prompt_with_metadata(user_message)
        return user_message, objects
    except MetadataCatalogError as exc:
        audit(
            "metadata_context_failed",
            detail=str(exc),
        )

        # Kegagalan metadata tidak mematikan chat.
        # Copilot masih dapat meminta klarifikasi.
        return user_message, []

def normalized(text: str) -> str:
    return " ".join(text.casefold().split()).rstrip(".!?")


def sql_string_literal(value: str) -> str:
    """Render a validated string as a SQLite string literal."""
    return "'" + value.replace("'", "''") + "'"


def resolve_scenario_parameters(
    scenario: dict[str, Any],
    supplied_parameters: dict[str, str],
) -> tuple[dict[str, str], list[str]]:
    definitions = scenario.get("parameters", {})
    if not isinstance(definitions, dict):
        raise HTTPException(
            status_code=500,
            detail={"message": "Definisi parameter skenario tidak valid."},
        )

    unknown_parameters = sorted(set(supplied_parameters) - set(definitions))
    if unknown_parameters:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Terdapat parameter yang tidak dikenal.",
                "unknown_parameters": unknown_parameters,
            },
        )

    resolved: dict[str, str] = {}
    missing: list[str] = []
    for parameter_name, specification in definitions.items():
        if not isinstance(specification, dict):
            raise HTTPException(
                status_code=500,
                detail={
                    "message": "Spesifikasi parameter skenario tidak valid.",
                    "parameter": parameter_name,
                },
            )

        value = supplied_parameters.get(parameter_name)
        if value is not None:
            value = value.strip()
        if not value:
            default_value = (
                None
                if specification.get("require_explicit_input") is True
                else specification.get("default")
            )
            value = default_value.strip() if isinstance(default_value, str) else default_value

        if value is None or value == "":
            if specification.get("required") is True:
                missing.append(parameter_name)
            continue

        if parameter_name == "id_periode":
            value = {"PER-001": "PER-2025", "PER-002": "PER-2026-S1", "PER-003": "PER-2026-S2"}.get(value, value)

        parameter_type = specification.get("type", "enum")
        if parameter_type == "enum":
            allowed_values = specification.get("allowed_values", [])
            if not isinstance(allowed_values, list) or value not in allowed_values:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "message": "Nilai parameter tidak diizinkan.",
                        "parameter": parameter_name,
                        "received_value": value,
                        "allowed_values": allowed_values,
                    },
                )
        elif parameter_type == "date":
            try:
                datetime.strptime(value, "%Y-%m-%d")
            except ValueError as exc:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "message": "Parameter tanggal wajib berformat YYYY-MM-DD.",
                        "parameter": parameter_name,
                        "received_value": value,
                    },
                ) from exc
        elif parameter_type == "string":
            max_length = specification.get("max_length", 200)
            if not isinstance(max_length, int) or not 1 <= max_length <= 2_000:
                raise HTTPException(
                    status_code=500,
                    detail={
                        "message": "Batas panjang parameter tidak valid.",
                        "parameter": parameter_name,
                    },
                )
            if len(value) > max_length:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "message": "Nilai parameter terlalu panjang.",
                        "parameter": parameter_name,
                        "max_length": max_length,
                    },
                )
            pattern = specification.get("pattern")
            if pattern is not None:
                if not isinstance(pattern, str):
                    raise HTTPException(
                        status_code=500,
                        detail={
                            "message": "Pola parameter tidak valid.",
                            "parameter": parameter_name,
                        },
                    )
                if re.fullmatch(pattern, value) is None:
                    raise HTTPException(
                        status_code=422,
                        detail={
                            "message": "Format parameter tidak diizinkan.",
                            "parameter": parameter_name,
                            "received_value": value,
                        },
                    )
        elif parameter_type == "integer":
            if re.fullmatch(r"-?\d+", value) is None:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "message": "Parameter wajib berupa bilangan bulat.",
                        "parameter": parameter_name,
                        "received_value": value,
                    },
                )
            integer_value = int(value)
            minimum = specification.get("minimum")
            maximum = specification.get("maximum")
            if isinstance(minimum, int) and integer_value < minimum:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "message": "Nilai parameter di bawah batas minimum.",
                        "parameter": parameter_name,
                        "minimum": minimum,
                    },
                )
            if isinstance(maximum, int) and integer_value > maximum:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "message": "Nilai parameter melebihi batas maksimum.",
                        "parameter": parameter_name,
                        "maximum": maximum,
                    },
                )
            value = str(integer_value)
        else:
            raise HTTPException(
                status_code=500,
                detail={
                    "message": "Tipe parameter skenario belum didukung.",
                    "parameter": parameter_name,
                    "type": parameter_type,
                },
            )
        resolved[parameter_name] = value

    return resolved, missing


def render_scenario_sql(
    scenario: dict[str, Any],
    supplied_parameters: dict[str, str],
) -> tuple[str, dict[str, str]]:
    resolved, missing = resolve_scenario_parameters(scenario, supplied_parameters)
    if missing:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Parameter wajib belum lengkap.",
                "missing_parameters": missing,
            },
        )

    template = scenario.get("sql_template")
    if not isinstance(template, str) or not template.strip():
        raise HTTPException(
            status_code=500,
            detail={"message": "Skenario tidak memiliki SQL template."},
        )

    rendered_sql = template
    for parameter_name, parameter_value in resolved.items():
        exact_placeholder = re.compile(rf":{re.escape(parameter_name)}\b")
        specification = scenario.get("parameters", {}).get(
            parameter_name,
            {},
        )
        rendered_value = (
            parameter_value
            if specification.get("type") == "integer"
            else sql_string_literal(parameter_value)
        )
        rendered_sql = exact_placeholder.sub(
            lambda _match: rendered_value,
            rendered_sql,
        )

    unresolved = sorted(set(PLACEHOLDER_RE.findall(rendered_sql)))
    if unresolved:
        raise HTTPException(
            status_code=500,
            detail={
                "message": "SQL masih memiliki parameter yang belum di-resolve.",
                "unresolved_parameters": unresolved,
            },
        )
    return rendered_sql.strip(), resolved

MARKDOWN_FIELD_VALUES = {
    "Kecocokan": {
        "COCOK",
        "MIRIP_SEBAGIAN",
        "TIDAK_COCOK",
        "TIDAK_DITERAPKAN",
    },
    "Status": {
        "DRAF_SQL",
        "PERLU_KLARIFIKASI",
        "JAWABAN_METADATA",
        "DI_LUAR_CAKUPAN",
    },
    "Mode": {
        "ANALISIS_BARU",
        "SKENARIO_DISETUJUI",
        "BELUM_DITENTUKAN",
    },
}


def markdown_field(
    text: str,
    field_name: str,
) -> str | None:
    patterns = (
        (
            rf"(?im)^\s*\*\*"
            rf"{re.escape(field_name)}:"
            rf"\*\*\s*(.*?)\s*$"
        ),
        (
            rf"(?im)^\s*"
            rf"{re.escape(field_name)}:"
            rf"\s*(.*?)\s*$"
        ),
    )

    for pattern in patterns:
        match = re.search(pattern, text)

        if match is None:
            continue

        value = (
            match.group(1)
            .strip()
            .rstrip("\\")
            .strip()
        )

        if value:
            return value

    return None


def normalized_markdown_enum(
    text: str,
    field_name: str,
    default: str,
) -> str:
    value = markdown_field(
        text,
        field_name,
    )

    if value is None:
        return default

    normalized_value = (
        value.upper()
        .replace(" ", "_")
        .strip()
    )

    allowed = MARKDOWN_FIELD_VALUES[
        field_name
    ]

    if normalized_value not in allowed:
        return default

    return normalized_value


def markdown_questions(
    text: str,
) -> list[str]:
    questions = []

    for line in text.splitlines():
        clean_line = (
            line.strip()
            .lstrip("-")
            .strip()
        )

        if clean_line.endswith("?"):
            questions.append(clean_line)

    return questions[:10]


def markdown_scenario_identity(
    text: str,
) -> tuple[str | None, str | None]:
    """Read an approved scenario identity from the Markdown contract.

    Expected format:
    Skenario: <scenario_id> | <scenario_version> | APPROVED_PILOT
    """
    value = markdown_field(text, "Skenario")
    if value is None:
        return None, None

    if normalized(value) in {
        "tidak ada",
        "tidak ditemukan",
        "none",
        "null",
    }:
        return None, None

    parts = [part.strip() for part in value.split("|")]
    if len(parts) < 2:
        return None, None

    scenario_id = parts[0]
    scenario_version = re.sub(
        r"(?i)^(?:versi|version)\s*[:=]?\s*",
        "",
        parts[1],
    ).strip()

    safe_token = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    if not safe_token.fullmatch(scenario_id):
        return None, None
    if not safe_token.fullmatch(scenario_version):
        return None, None
    return scenario_id, scenario_version


def markdown_scenario_parameters(
    text: str,
    scenario_id: str,
) -> dict[str, str]:
    """Extract only parameters declared by the selected scenario."""
    scenario = SCENARIOS_BY_ID.get(scenario_id)
    if scenario is None:
        return {}

    definitions = scenario.get("parameters", {})
    if not isinstance(definitions, dict):
        return {}

    text_without_sql = SQL_CODE_BLOCK_RE.sub("", text)
    extracted: dict[str, str] = {}
    for parameter_name in definitions:
        pattern = re.compile(
            rf"(?im)(?:^|[\s,;])`?{re.escape(parameter_name)}`?"
            rf"\s*(?:=|:)\s*"
            rf"(?:`([^`\r\n]+)`|'([^'\r\n]+)'|\"([^\"\r\n]+)\"|"
            rf"([A-Za-z0-9_.:/-]+(?:[ \t]+[A-Za-z0-9_.:/-]+)*))"
        )
        match = pattern.search(text_without_sql)
        if match is not None:
            value = next(candidate.strip() for candidate in match.groups() if candidate is not None)
        else:
            row = re.search(
                rf"(?im)^\s*\|\s*[\x60*]*{re.escape(parameter_name)}[\x60*]*\s*\|\s*([^|\r\n]+)\|",
                text_without_sql,
            )
            value = row[1].strip(" \t\x60*") if row else ""
        if value and normalized(value) not in {
            "belum tersedia",
            "belum diberikan",
            "tidak ada",
            "null",
            "none",
        }:
            extracted[parameter_name] = value
    return extracted

def adapt_copilot_response(
    raw_text: str,
) -> AgentResponse:
    text = raw_text.strip()
    json_text = text

    if re.match(
        r"^```json\s*",
        json_text,
        flags=re.IGNORECASE,
    ):
        json_text = re.sub(
            r"^```json\s*",
            "",
            json_text,
            flags=re.IGNORECASE,
        )
        json_text = re.sub(
            r"\s*```$",
            "",
            json_text,
        )

    # Kontrak JSON tetap diprioritaskan jika nanti
    # Copilot sudah menghasilkan JSON native.
    try:
        return AgentResponse.model_validate_json(
            json_text
        )
    except Exception:
        pass

    sql_match = SQL_CODE_BLOCK_RE.search(text)

    match_type = normalized_markdown_enum(
        text=text,
        field_name="Kecocokan",
        default="TIDAK_DITERAPKAN",
    )

    explicit_status = normalized_markdown_enum(
        text=text,
        field_name="Status",
        default=(
            "DRAF_SQL"
            if sql_match is not None
            else "PERLU_KLARIFIKASI"
        ),
    )

    explicit_mode = normalized_markdown_enum(
        text=text,
        field_name="Mode",
        default=(
            "ANALISIS_BARU"
            if sql_match is not None
            else "BELUM_DITENTUKAN"
        ),
    )

    questions = markdown_questions(text)

    # Agent menyatakan DRAF_SQL tetapi tidak
    # memberikan blok SQL. Jangan memaksakan draft.
    if (
        explicit_status == "DRAF_SQL"
        and sql_match is None
    ):
        return AgentResponse(
            match_type=match_type,
            status="PERLU_KLARIFIKASI",
            mode="BELUM_DITENTUKAN",
            dialect=DB_DIALECT,
            sql=None,
            scenario_id=None,
            scenario_version=None,
            interpretation=(
                text[:10_000]
                or "Agent tidak memberikan jawaban."
            ),
            assumptions=[],
            questions=[
                (
                    "Agent menyatakan DRAF_SQL "
                    "tetapi tidak memberikan blok SQL."
                )
            ],
            knowledge_references=[],
        )

    if explicit_status == "DRAF_SQL":
        assert sql_match is not None

        sql = sql_match.group(1).strip()
        scenario_id = None
        scenario_version = None

        # Draft tidak boleh memakai mode belum ditentukan.
        if explicit_mode == "BELUM_DITENTUKAN":
            explicit_mode = "ANALISIS_BARU"

        if explicit_mode == "SKENARIO_DISETUJUI":
            scenario_id, scenario_version = (
                markdown_scenario_identity(text)
            )
            if scenario_id is None:
                return AgentResponse(
                    match_type="COCOK",
                    status="PERLU_KLARIFIKASI",
                    mode="BELUM_DITENTUKAN",
                    dialect=DB_DIALECT,
                    sql=None,
                    scenario_id=None,
                    scenario_version=None,
                    interpretation=(
                        "Agent mengklaim skenario disetujui "
                        "tanpa ID dan versi yang dapat diverifikasi."
                    ),
                    assumptions=[],
                    questions=[
                        (
                            "Sebutkan skenario approved dalam format "
                            "Skenario: <ID> | <versi> | APPROVED_PILOT."
                        )
                    ],
                    knowledge_references=[],
                )
            scenario_parameters = markdown_scenario_parameters(
                text,
                scenario_id,
            )
        else:
            scenario_parameters = {}

        return AgentResponse(
            match_type=match_type,
            status="DRAF_SQL",
            mode=explicit_mode,
            dialect=DB_DIALECT,
            sql=sql,
            scenario_id=scenario_id,
            scenario_version=scenario_version,
            scenario_parameters=scenario_parameters,
            interpretation=(
                text[:10_000]
                or "Agent menghasilkan draft SQL."
            ),
            assumptions=[],
            questions=[],
            knowledge_references=[],
        )

    if explicit_status == "PERLU_KLARIFIKASI":
        scenario_id = None
        scenario_version = None
        scenario_parameters: dict[str, str] = {}
        if explicit_mode == "SKENARIO_DISETUJUI":
            scenario_id, scenario_version = (
                markdown_scenario_identity(text)
            )
            if scenario_id is None:
                explicit_mode = "BELUM_DITENTUKAN"
            else:
                scenario_parameters = markdown_scenario_parameters(
                    text,
                    scenario_id,
                )
        if not questions:
            questions = [
                (
                    "Agent membutuhkan informasi "
                    "bisnis tambahan sebelum membuat SQL."
                )
            ]

        return AgentResponse(
            match_type=match_type,
            status="PERLU_KLARIFIKASI",
            mode=explicit_mode,
            dialect=DB_DIALECT,
            sql=None,
            scenario_id=scenario_id,
            scenario_version=scenario_version,
            scenario_parameters=scenario_parameters,
            interpretation=(
                text[:10_000]
                or "Agent meminta klarifikasi."
            ),
            assumptions=[],
            questions=questions,
            knowledge_references=[],
        )

    # JAWABAN_METADATA atau DI_LUAR_CAKUPAN.
    return AgentResponse(
        match_type=match_type,
        status=explicit_status,
        mode="BELUM_DITENTUKAN",
        dialect=DB_DIALECT,
        sql=None,
        scenario_id=None,
        scenario_version=None,
        interpretation=(
            text[:10_000]
            or "Agent tidak memberikan jawaban."
        ),
        assumptions=[],
        questions=[],
        knowledge_references=[],
    )

def _table_references(tree: exp.Expression) -> list[str]:
    cte_names = {cte.alias_or_name.casefold() for cte in tree.find_all(exp.CTE)}
    references: set[str] = set()
    for table in tree.find_all(exp.Table):
        name = table.name.casefold()
        schema = table.db.casefold() if table.db else ""
        catalog = table.catalog.casefold() if table.catalog else ""
        if not name:
            raise SecurityViolation("INVALID_TABLE", "Table expression tanpa nama.")
        if not schema and not catalog and name in cte_names:
            continue
        if catalog:
            raise SecurityViolation("CROSS_DATABASE", f"Cross-database reference: {catalog}.{schema}.{name}")
        if schema and ALLOWED_SCHEMAS and schema not in ALLOWED_SCHEMAS:
            raise SecurityViolation("SCHEMA_NOT_ALLOWED", f"Schema tidak diizinkan: {schema}")
        key = f"{schema}.{name}" if schema else name
        if key not in ALLOWED_TABLES and name not in ALLOWED_TABLES:
            raise SecurityViolation("TABLE_NOT_ALLOWED", f"Tabel tidak diizinkan: {key}")
        references.add(key)
    if not references:
        raise SecurityViolation("TABLE_REQUIRED", "Query data wajib mereferensikan tabel yang diizinkan.")
    return sorted(references)


def _validate_nodes(tree: exp.Expression) -> None:
    if not isinstance(tree, exp.Query):
        raise SecurityViolation("SELECT_ONLY", f"Root AST bukan query pembacaan: {tree.key}")
    for node in tree.walk():
        if isinstance(node, exp.Placeholder):
            raise SecurityViolation("UNBOUND_SQL_PARAMETER", "SQL masih memiliki placeholder tanpa nilai.")
        if node.key.casefold() in BLOCKED_NODE_KEYS:
            raise SecurityViolation("FORBIDDEN_OPERATION", f"Node AST dilarang: {node.key}")
        if isinstance(node, exp.Func):
            function_name = (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).casefold()
            if function_name in BLOCKED_FUNCTIONS:
                raise SecurityViolation("FORBIDDEN_FUNCTION", f"Fungsi dilarang: {function_name}")
    for star in tree.find_all(exp.Star):
        if not isinstance(star.parent, exp.Count):
            raise SecurityViolation("SELECT_STAR", "SELECT * tidak diizinkan; pilih kolom yang diperlukan.")


def _apply_row_cap(tree: exp.Expression, dialect: str) -> tuple[str, int]:
    cap = MAX_ROWS
    limit_node = tree.args.get("limit")
    if limit_node is not None:
        literal = limit_node.expression
        if isinstance(literal, exp.Literal) and literal.is_int:
            cap = min(int(literal.this), MAX_ROWS)
        else:
            raise SecurityViolation("DYNAMIC_LIMIT", "LIMIT/TOP harus berupa bilangan bulat literal.")
    tree.limit(cap, copy=False)
    return tree.sql(dialect=dialect, pretty=True, comments=False), cap


def _sensitive_output_aliases(tree: exp.Expression) -> set[str]:
    """Conservatively propagate sensitive column names through aliases and CTEs."""
    tainted = set(SENSITIVE_COLUMNS)
    changed = True
    while changed:
        changed = False
        for select in tree.find_all(exp.Select):
            for projection in select.expressions:
                source_names = {column.name.casefold() for column in projection.find_all(exp.Column)}
                output_name = projection.alias_or_name.casefold() if projection.alias_or_name else ""
                if output_name and source_names & tainted and output_name not in tainted:
                    tainted.add(output_name)
                    changed = True
    top_select = tree if isinstance(tree, exp.Select) else next(tree.find_all(exp.Select), None)
    if top_select is None:
        return set()
    return {
        projection.alias_or_name.casefold()
        for projection in top_select.expressions
        if projection.alias_or_name and projection.alias_or_name.casefold() in tainted
    }


def validate_and_rewrite(raw_sql: str, dialect: str) -> tuple[str, list[str], int, set[str]]:
    try:
        statements = [statement for statement in parse(raw_sql, read=dialect) if statement is not None]
    except ParseError as exc:
        raise SecurityViolation("PARSE_ERROR", str(exc)) from exc
    if len(statements) != 1:
        raise SecurityViolation("SINGLE_STATEMENT_REQUIRED", f"Jumlah statement: {len(statements)}")
    tree = statements[0]
    _validate_nodes(tree)
    references = _table_references(tree)
    sensitive_outputs = _sensitive_output_aliases(tree)
    safe_sql, cap = _apply_row_cap(tree, dialect)
    return safe_sql, references, cap, sensitive_outputs


def _sqlite_authorizer(action: int, arg1: str | None, arg2: str | None, _db: str, _trigger: str | None) -> int:
    denied_actions = {
        getattr(sqlite3, name)
        for name in (
            "SQLITE_INSERT", "SQLITE_UPDATE", "SQLITE_DELETE", "SQLITE_ALTER_TABLE",
            "SQLITE_DROP_TABLE", "SQLITE_DROP_VIEW", "SQLITE_DROP_INDEX",
            "SQLITE_CREATE_TABLE", "SQLITE_CREATE_VIEW", "SQLITE_CREATE_INDEX",
            "SQLITE_ATTACH", "SQLITE_DETACH", "SQLITE_PRAGMA", "SQLITE_TRANSACTION",
        )
        if hasattr(sqlite3, name)
    }
    if action in denied_actions:
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_READ and arg1:
        table = arg1.casefold()
        view_read = (
            _db == "main"
            and _trigger == FAMILY_INDICATOR_VIEW
            and FAMILY_INDICATOR_VIEW in ALLOWED_TABLES
            and arg2 in FAMILY_VIEW_SOURCE_COLUMNS.get(table, ())
        )
        if table.startswith("sqlite_") or (table not in ALLOWED_TABLES and not view_read):
            return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_FUNCTION and arg2 and arg2.casefold() in BLOCKED_FUNCTIONS:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def _is_sensitive_name(column: str) -> bool:
    folded = column.casefold()
    return folded in SENSITIVE_COLUMNS or any(fragment in folded for fragment in SENSITIVE_FRAGMENTS)


def _sanitize_value(value: Any, sensitive_column: bool) -> Any:
    if value is None:
        return None
    if sensitive_column:
        return "[REDACTED]"
    if isinstance(value, str) and (EMAIL_RE.search(value) or IP_RE.search(value) or LONG_ID_RE.search(value)):
        return "[REDACTED]"
    return value


def sanitize_rows(
    columns: list[str], rows: list[dict[str, Any]], sensitive_aliases: set[str] | None = None
) -> tuple[list[dict[str, Any]], list[str]]:
    aliases = sensitive_aliases or set()
    sensitive = {column for column in columns if _is_sensitive_name(column) or column.casefold() in aliases}
    cleaned = [
        {column: _sanitize_value(row.get(column), column in sensitive) for column in columns}
        for row in rows
    ]
    return cleaned, sorted(sensitive)


def execute_sqlite(safe_sql: str) -> tuple[list[str], list[dict[str, Any]], float]:
    if not DB_PATH.is_file():
        raise RuntimeError("Database pilot tidak ditemukan.")
    started = monotonic()
    deadline = started + QUERY_TIMEOUT_SECONDS
    uri = f"file:{DB_PATH.as_posix()}?mode=ro&immutable=1"
    connection = sqlite3.connect(uri, uri=True, timeout=1, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA query_only = ON")
        connection.execute("PRAGMA trusted_schema = OFF")
        connection.set_authorizer(_sqlite_authorizer)
        connection.set_progress_handler(lambda: 1 if monotonic() >= deadline else 0, 1_000)
        cursor = connection.execute(safe_sql)
        records = cursor.fetchmany(MAX_ROWS + 1)
        columns = [description[0] for description in (cursor.description or [])]
        rows = [dict(record) for record in records[:MAX_ROWS]]
        return columns, rows, round((monotonic() - started) * 1_000, 2)
    except sqlite3.OperationalError as exc:
        if "interrupted" in str(exc).casefold() or monotonic() >= deadline:
            raise QueryTimedOut from exc
        raise RuntimeError("Eksekusi database gagal.") from exc
    finally:
        connection.set_progress_handler(None, 0)
        connection.close()


def comment_text(response: AgentResponse) -> str:
    lines = [
        "CACM SQL Assistant — tidak ada query yang dieksekusi.",
        "Status: " + response.status,
        "Interpretasi: " + response.interpretation,
    ]
    lines.extend("Pertanyaan: " + question for question in response.questions)
    if not response.questions:
        lines.append("Tidak ada SQL yang dihasilkan.")
    return "\n".join("-- " + line for text in lines for line in text.splitlines())


def process_agent_response(
    response: AgentResponse,
    sample: dict[str, Any] | None = None,
    source: str = "mock_fixture",
    execute_query: bool | None = None,
) -> dict[str, Any]:
    request_id = str(uuid4())
    should_execute = False
    base: dict[str, Any] = {
        "request_id": request_id,
        "received_at": datetime.now(timezone.utc).isoformat(),
        "source": source,
        "contract_validation": "passed",
        "sql_validation": "not_performed",
        "execution_status": "not_performed",
        "result_verification": "not_performed",
        "execution_allowed": False,
        "ready_for_editor": False,
        "row_limit": MAX_ROWS,
        "referenced_tables": [],
        "masked_columns": [],
        "preview": None,
        "agent_response": response.model_dump(),
        "expected_rows": sample.get("expected_rows") if sample else None,
    }
    if response.status != "DRAF_SQL":
        base.update(
            display_message="Perlu klarifikasi. Editor baru hanya berisi komentar.",
            sqlpad_query_text=comment_text(response),
        )
        audit("query_not_executed", request_id=request_id, reason=response.status)
        return base

    assert response.sql is not None
    query_hash = sha256(response.sql.encode("utf-8")).hexdigest()
    if response.dialect != DB_DIALECT:
        audit("query_blocked", request_id=request_id, code="DIALECT_MISMATCH", query_sha256=query_hash)
        raise HTTPException(
            status_code=403,
            detail={"message": "Query tidak valid atau dilarang.", "code": "DIALECT_MISMATCH"},
        )
    try:
        safe_sql, references, cap, sensitive_aliases = validate_and_rewrite(response.sql, response.dialect)
    except SecurityViolation as exc:
        audit("query_blocked", request_id=request_id, code=exc.code, detail=exc.internal_detail, query_sha256=query_hash)
        if exc.code == "UNBOUND_SQL_PARAMETER":
            raise HTTPException(
                status_code=422,
                detail={
                    "message": (
                        "Draf SQL masih memiliki filter tanpa nilai. Minta Copilot membuat ulang "
                        "draf dengan nilai periode dan filter yang lengkap."
                    ),
                    "code": exc.code,
                },
            ) from exc
        raise HTTPException(status_code=403, detail={"message": "Query tidak valid atau dilarang.", "code": exc.code}) from exc

    base.update(
        sql_validation="passed",
        execution_allowed=True,
        ready_for_editor=True,
        row_limit=cap,
        referenced_tables=references,
    )
    header = (
        f"-- CACM SQL ASSISTANT | {source.upper()} | AST VALID | SQLITE READ-ONLY\n"
        f"-- Maksimum {cap} baris | Timeout {QUERY_TIMEOUT_SECONDS:g} detik\n"
        "-- Tetap tinjau query sebelum digunakan sebagai bukti pemeriksaan.\n"
    )
    base["sqlpad_query_text"] = header + safe_sql + ";"

    should_execute = (
        AUTO_EXECUTE_DRAFTS
        if execute_query is None
        else execute_query
    )

    if not should_execute:
        base["display_message"] = (
            "Draf lolos AST dan siap ditinjau; "
            "secure preview dinonaktifkan."
        )

        audit(
            "query_validated",
            request_id=request_id,
            tables=references,
            query_sha256=query_hash,
        )
        return base
    
    if not query_slots.acquire(blocking=False):
        audit("query_rejected_busy", request_id=request_id, query_sha256=query_hash)
        raise HTTPException(status_code=429, detail={"message": "Terlalu banyak query berjalan. Coba kembali.", "code": "BUSY"})
    try:
        columns, rows, duration_ms = execute_sqlite(safe_sql)
        cleaned, masked_columns = sanitize_rows(columns, rows, sensitive_aliases)
    except QueryTimedOut as exc:
        audit("query_timeout", request_id=request_id, tables=references, query_sha256=query_hash)
        raise HTTPException(status_code=408, detail={"message": f"Query melewati batas waktu {QUERY_TIMEOUT_SECONDS:g} detik.", "code": "QUERY_TIMEOUT"}) from exc
    except RuntimeError as exc:
        audit("query_execution_failed", request_id=request_id, tables=references, detail=str(exc), query_sha256=query_hash)
        raise HTTPException(status_code=400, detail={"message": "Eksekusi query gagal.", "code": "DATABASE_ERROR"}) from exc
    finally:
        query_slots.release()

    base.update(
        execution_status="completed",
        display_message="Query lolos AST, dijalankan read-only, dan preview telah dibersihkan.",
        masked_columns=masked_columns,
        preview={
            "columns": columns,
            "rows": cleaned,
            "row_count": len(cleaned),
            "duration_ms": duration_ms,
            "capped_at": cap,
        },
    )
    audit(
        "query_completed",
        request_id=request_id,
        tables=references,
        row_count=len(cleaned),
        masked_columns=masked_columns,
        duration_ms=duration_ms,
        query_sha256=query_hash,
    )
    return base


app = FastAPI(title="CACM Secure AI Gateway", version="1.1.0", docs_url="/docs")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:3000", "http://localhost:3000"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok" if DB_PATH.is_file() else "degraded",
        "mode": "secure_cacm_gateway",
        "database": "sqlite_read_only",
        "dialect": DB_DIALECT,
        "database_found": DB_PATH.is_file(),
        "ast_validation": True,
        "auto_execute_drafts": AUTO_EXECUTE_DRAFTS,
        "max_rows": MAX_ROWS,
        "timeout_seconds": QUERY_TIMEOUT_SECONDS,
        "active_scenarios": len(SCENARIOS_BY_ID),
        "copilot_enabled": COPILOT_ENABLED,
        "copilot_secret_configured": bool(
            os.getenv("COPILOT_DIRECT_LINE_SECRET", "").strip()
        ),
    }


@app.get("/api/scenarios")
def list_scenarios() -> list[dict[str, Any]]:
    return [
        {
            "scenario_id": scenario["scenario_id"],
            "scenario_version": scenario["scenario_version"],
            "scenario_name": scenario["scenario_name"],
            "description": scenario.get("description"),
            "approval_status": scenario["approval_status"],
            "autorun_allowed": scenario.get("autorun_allowed", False),
            "parameters": scenario.get("parameters", {}),
        }
        for scenario in SCENARIOS_BY_ID.values()
    ]

def require_approved_scenario(
    scenario_id: str,
) -> dict[str, Any]:
    scenario = SCENARIOS_BY_ID.get(scenario_id)

    if scenario is None:
        raise HTTPException(
            status_code=404,
            detail={
                "message": (
                    "Skenario tidak ditemukan "
                    "atau tidak aktif."
                ),
                "code": "SCENARIO_NOT_FOUND",
                "scenario_id": scenario_id,
            },
        )

    if (
        scenario.get("approval_status")
        != "APPROVED_PILOT"
    ):
        raise HTTPException(
            status_code=403,
            detail={
                "message": (
                    "Skenario belum berstatus "
                    "APPROVED_PILOT."
                ),
                "code": "SCENARIO_NOT_APPROVED",
                "scenario_id": scenario_id,
            },
        )
    return scenario

def build_scenario_agent_response(
    scenario: dict[str, Any],
    rendered_sql: str,
    resolved_parameters: dict[str, str] | None = None,
) -> AgentResponse:
    return AgentResponse(
        match_type="COCOK",
        status="DRAF_SQL",
        mode="SKENARIO_DISETUJUI",
        dialect=scenario.get(
            "dialect",
            DB_DIALECT,
        ),
        sql=rendered_sql,
        scenario_id=scenario["scenario_id"],
        scenario_version=(
            scenario["scenario_version"]
        ),
        scenario_parameters=resolved_parameters or {},
        interpretation=(
            "Canonical SQL diambil dari "
            "scenario registry "
            f"{scenario['scenario_id']} versi "
            f"{scenario['scenario_version']}."
        ),
        assumptions=[
            (
                "Skenario berstatus "
                "APPROVED_PILOT untuk pengujian."
            )
        ],
        questions=[],
        knowledge_references=[
            "scenario_registry.json"
        ],
    )


def scenario_parameter_question(
    scenario: dict[str, Any],
    parameter_name: str,
) -> str:
    specification = scenario.get("parameters", {}).get(
        parameter_name,
        {},
    )
    display_name = specification.get(
        "display_name",
        parameter_name.replace("_", " "),
    )
    options = specification.get("allowed_options")
    if isinstance(options, list) and options:
        rendered_options = []
        for option in options:
            if not isinstance(option, dict):
                continue
            value = option.get("value")
            label = option.get("label")
            if isinstance(value, str) and isinstance(label, str):
                rendered_options.append(f"{label} (`{value}`)")
        if rendered_options:
            return f"Pilih {display_name}: " + ", ".join(rendered_options) + "."

    allowed_values = specification.get("allowed_values")
    if isinstance(allowed_values, list) and allowed_values:
        values = ", ".join(f"`{value}`" for value in allowed_values)
        return f"Pilih {display_name}: {values}."

    input_hint = specification.get("input_hint")
    if isinstance(input_hint, str) and input_hint.strip():
        return f"Berikan {display_name}. {input_hint.strip()}."
    return f"Berikan nilai untuk {display_name}."


def user_facing_assistant_message(
    raw_response: str,
    response: AgentResponse,
    scenario_canonicalized: bool,
) -> str:
    if response.mode == "SKENARIO_DISETUJUI" and response.status == "PERLU_KLARIFIKASI":
        return response.interpretation + "\n\n" + "\n".join(response.questions)
    if scenario_canonicalized and response.scenario_id in ASSESSMENT_SCENARIOS:
        return response.interpretation
    if response.status != "PERLU_KLARIFIKASI" or not response.questions:
        return raw_response

    additional_questions = [
        question
        for question in response.questions
        if question not in raw_response
    ]
    if not additional_questions:
        return raw_response

    return (
        raw_response.rstrip()
        + "\n\n**Pilihan parameter yang dapat digunakan:**\n"
        + "\n".join(f"- {question}" for question in additional_questions)
    )


ASSESSMENT_SCENARIOS = {"SCN-CACM-001", "SCN-CACM-002"}
INSURANCE_RISK_SCENARIO = "SCN-CACM-003"
PERIOD_LABELS = {
    "PER-2025": "Tahunan 2025",
    "PER-2026-S1": "Semester I 2026",
    "PER-2026-S2": "Semester II 2026",
}


def explicit_assessment_period(message: str) -> str | None:
    periods = set(re.findall(r"\bPER-\d{3,4}(?:-S[12]|-TW[1-4])?\b", message, re.I))
    roman_ordinals = {"I": "1", "II": "2", "III": "3", "IV": "4"}
    for pattern, suffix in (
        (r"(?:semester(?:an)?\s*|[SH])([12]|II|I)", "S"),
        (r"(?:triwulan(?:an)?\s*|TW|Q)([1-4]|IV|III|II|I)", "TW"),
    ):
        for number, year in re.findall(r"\b" + pattern + r"[\s-]+(?:tahun\s+)?(\d{4})\b", message, re.I):
            periods.add(f"PER-{year}-{suffix}{roman_ordinals.get(number.upper(), number)}")
        for year, number in re.findall(r"(?<!PER-)\b(\d{4})[\s-]+" + pattern + r"\b", message, re.I):
            periods.add(f"PER-{year}-{suffix}{roman_ordinals.get(number.upper(), number)}")
    for year in re.findall(r"\b(?:tahun(?:an)?|periode)\s+(\d{4})\b", message, re.I):
        if not any(period.upper().startswith(f"PER-{year}-") for period in periods):
            periods.add(f"PER-{year}")
    for half, year in re.findall(r"\bparuh\s+(pertama|kedua)\s+(?:tahun\s+)?(\d{4})\b", message, re.I):
        periods.discard(f"PER-{year}")
        semester = 1 if half.casefold() == "pertama" else 2
        periods.add(f"PER-{year}-S{semester}")
    if not periods and (year := re.fullmatch(r"\s*(\d{4})\s*", message)):
        periods.add(f"PER-{year[1]}")
    canonical_periods = {period.upper() for period in periods}
    return canonical_periods.pop() if len(canonical_periods) == 1 else None


def insurance_risk_choice(message: str, *, short_reply: bool = False) -> str | None:
    scenario = SCENARIOS_BY_ID[INSURANCE_RISK_SCENARIO]
    choices = scenario["parameters"]["tingkat_risiko"]["allowed_values"]
    options = "|".join(re.escape(choice) for choice in choices)
    direct = re.fullmatch(
        rf"\s*(?:(?:pilih|gunakan)\s+)?(?:(?:tingkat\s+)?risiko\s+)?({options})[.!]?\s*",
        message,
        re.I,
    )
    if direct:
        return next(choice for choice in choices if choice.casefold() == direct[1].casefold())
    if short_reply:
        return None
    matches = {match.casefold() for match in re.findall(rf"\b(?:ber)?risiko\s+({options})\b", message, re.I)}
    return next((choice for choice in choices if matches == {choice.casefold()}), None)


def explicit_npl_threshold(message: str, specification: dict[str, Any]) -> str | None:
    number = r"(\d+(?:[.,]\d+)?)(?![\w.,])"
    qualifier = r"(?:>=|≥|=|:|minimal|sekurang-kurangnya)"
    thresholds = {
        Decimal(value.replace(",", "."))
        for value in re.findall(
            rf"\b(?:ambang(?:\s+NPL)?\s*(?:{qualifier})?\s*|NPL\s*{qualifier}\s*){number}",
            message,
            re.I,
        )
    }
    for value in re.findall(rf"(?:^\s*|\bNPL\s+){number}\s*(?:%|persen\b)", message, re.I):
        thresholds.add(Decimal(value.replace(",", ".")))
    if len(thresholds) != 1:
        return None
    threshold = thresholds.pop()
    return next(
        (value for value in specification["allowed_values"] if Decimal(value) == threshold),
        str(threshold),
    )


def assessment_scope_summary(
    scenario: dict[str, Any],
    resolved: dict[str, str],
    explicit: dict[str, str],
) -> str:
    definitions = scenario["parameters"]
    names = {"id_periode": "Periode penilaian", "ambang_npl": "Ambang NPL"}
    lines = [
        f"**{scenario['scenario_name']}** ({scenario['scenario_id']})",
        "",
        "### Parameter analisis",
    ]
    for parameter in ("id_periode", "ambang_npl"):
        if parameter not in resolved:
            continue
        value = resolved[parameter]
        specification = definitions[parameter]
        if parameter == "id_periode":
            display = f"{PERIOD_LABELS.get(value, value)} ({value})"
            choices = ", ".join(PERIOD_LABELS.get(option, option) for option in specification["allowed_values"])
        else:
            display = f"NPL ≥ {Decimal(value).normalize():f}%"
            choices = ", ".join(f"{Decimal(option).normalize():f}%" for option in specification["allowed_values"])

        if parameter in explicit:
            source = "sesuai permintaan"
        elif value == specification.get("default"):
            source = "belum disebut pada pesan ini, memakai default skenario"
        else:
            source = "ditafsirkan dari percakapan, tinjau sebelum menjalankan"
        lines.append(f"- **{names[parameter]}** — {display} ({source}). Pilihan: {choices}.")

    lines.append(f"- **Status entitas** — {resolved['status_entitas']}.")
    if "ambang_npl" in resolved:
        lines.extend((
            "",
            "Ambang ini adalah filter skenario pilot. Untuk mengubah parameter, "
            "coba **Tampilkan bank aktif dengan NPL minimal 5% untuk Semester II 2026**.",
        ))
    lines.extend(("", "Tinjau draf SQL di editor sebelum menjalankannya."))
    return "\n".join(lines)


def canonicalize_approved_copilot_response(
    response: AgentResponse,
    user_message: str = "",
) -> tuple[AgentResponse, bool]:
    """Replace Copilot SQL with canonical registry SQL for approved mode."""
    if response.mode != "SKENARIO_DISETUJUI":
        return response, False

    if response.match_type != "COCOK":
        raise HTTPException(
            status_code=422,
            detail={
                "message": (
                    "Mode SKENARIO_DISETUJUI wajib memiliki "
                    "kecocokan COCOK."
                ),
                "code": "SCENARIO_CONTRACT_MISMATCH",
            },
        )

    assert response.scenario_id is not None
    assert response.scenario_version is not None
    scenario = require_approved_scenario(response.scenario_id)
    registry_version = str(scenario.get("scenario_version", ""))
    if registry_version != response.scenario_version:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Versi skenario tidak sama dengan registry.",
                "code": "SCENARIO_VERSION_MISMATCH",
                "scenario_id": response.scenario_id,
                "received_version": response.scenario_version,
                "registry_version": registry_version,
            },
        )

    show_scope = response.scenario_id in ASSESSMENT_SCENARIOS
    explicit: dict[str, str] = {}
    if show_scope or response.scenario_id == INSURANCE_RISK_SCENARIO:
        period = explicit_assessment_period(user_message)
        if period is not None:
            explicit["id_periode"] = period
        threshold_specification = scenario["parameters"].get("ambang_npl")
        if threshold_specification is not None:
            threshold = explicit_npl_threshold(user_message, threshold_specification)
            if threshold is not None:
                explicit["ambang_npl"] = threshold
    supplied = {**response.scenario_parameters, **explicit}
    needs_clarification: set[str] = set()
    if response.scenario_id == INSURANCE_RISK_SCENARIO and user_message:
        if risk := insurance_risk_choice(user_message):
            supplied["tingkat_risiko"] = risk
        else:
            supplied.pop("tingkat_risiko", None)
            needs_clarification.add("tingkat_risiko")

    while True:
        try:
            resolved, missing = resolve_scenario_parameters(scenario, supplied)
            break
        except HTTPException as exc:
            parameter = exc.detail.get("parameter") if isinstance(exc.detail, dict) else None
            if exc.status_code != 422 or parameter not in supplied:
                raise
            supplied.pop(parameter)
            needs_clarification.add(parameter)

    needs_clarification.update(missing)
    if needs_clarification:
        for parameter in needs_clarification:
            resolved.pop(parameter, None)
        return (
            AgentResponse(
                match_type="COCOK",
                status="PERLU_KLARIFIKASI",
                mode="SKENARIO_DISETUJUI",
                dialect=DB_DIALECT,
                sql=None,
                scenario_id=response.scenario_id,
                scenario_version=response.scenario_version,
                scenario_parameters=resolved,
                interpretation=(
                    "Skenario ditemukan. Lengkapi atau koreksi parameter berikut "
                    "agar SIGMA dapat menyiapkan draf SQL."
                ),
                assumptions=[],
                questions=[
                    scenario_parameter_question(
                        scenario,
                        parameter_name,
                    )
                    for parameter_name in scenario["parameters"]
                    if parameter_name in needs_clarification
                ],
                knowledge_references=["scenario_registry.json"],
            ),
            False,
        )

    rendered_sql, resolved = render_scenario_sql(scenario, supplied)
    canonical = build_scenario_agent_response(scenario, rendered_sql, resolved)
    if show_scope:
        canonical.interpretation = assessment_scope_summary(scenario, resolved, explicit)
    return canonical, True

@app.post(
    "/api/scenarios/{scenario_id}/prepare"
)
def prepare_scenario(
    scenario_id: str,
    request: ScenarioPrepareRequest,
) -> dict[str, Any]:
    scenario = require_approved_scenario(
        scenario_id
    )

    rendered_sql, resolved_parameters = (
        render_scenario_sql(
            scenario,
            request.parameters,
        )
    )

    agent_response = (
        build_scenario_agent_response(
            scenario,
            rendered_sql,
            resolved_parameters,
        )
    )

    result = process_agent_response(
        agent_response,
        source="approved_scenario_registry",
        execute_query=False,
    )

    result["approval_status"] = (
        scenario["approval_status"]
    )
    result["resolved_parameters"] = (
        resolved_parameters
    )
    result["autorun_requested"] = (
        request.autorun_requested
    )

    result["autorun_allowed"] = bool(
        request.autorun_requested
        and scenario.get("autorun_allowed")
        is True
        and result.get("sql_validation")
        == "passed"
        and result.get("ready_for_editor")
        is True
    )

    return result

@app.post(
    "/api/scenarios/{scenario_id}/execute"
)
def execute_scenario(
    scenario_id: str,
    request: ScenarioExecuteRequest,
) -> dict[str, Any]:
    scenario = require_approved_scenario(
        scenario_id
    )

    if (
        scenario.get("autorun_allowed")
        is not True
    ):
        raise HTTPException(
            status_code=403,
            detail={
                "message": (
                    "Eksekusi skenario "
                    "tidak diizinkan."
                ),
                "code": (
                    "SCENARIO_EXECUTION_"
                    "NOT_ALLOWED"
                ),
                "scenario_id": scenario_id,
            },
        )

    rendered_sql, resolved_parameters = (
        render_scenario_sql(
            scenario,
            request.parameters,
        )
    )

    agent_response = (
        build_scenario_agent_response(
            scenario,
            rendered_sql,
            resolved_parameters,
        )
    )

    result = process_agent_response(
        agent_response,
        source=(
            "approved_scenario_execution"
        ),
        execute_query=True,
    )

    result["approval_status"] = (
        scenario["approval_status"]
    )
    result["resolved_parameters"] = (
        resolved_parameters
    )
    result["scenario_id"] = (
        scenario["scenario_id"]
    )
    result["scenario_version"] = (
        scenario["scenario_version"]
    )

    audit(
        "approved_scenario_executed",
        request_id=result["request_id"],
        scenario_id=(
            scenario["scenario_id"]
        ),
        scenario_version=(
            scenario["scenario_version"]
        ),
        parameter_names=sorted(
            resolved_parameters
        ),
        row_count=(
            result.get("preview") or {}
        ).get("row_count", 0),
    )

    return result

@app.get("/api/mock-prompts")
def mock_prompts() -> list[dict[str, Any]]:
    return [
        {"id": sample["id"], "prompt": sample["prompt"], "expected_status": sample["response"]["status"]}
        for sample in SAMPLES
    ]


@app.post("/api/mock-copilot")
def mock_copilot(request: PromptRequest) -> dict[str, Any]:
    sample = next((item for item in SAMPLES if normalized(item["prompt"]) == normalized(request.prompt)), None)
    if sample:
        return process_agent_response(AgentResponse.model_validate(sample["response"]), sample)
    response = AgentResponse(
        status="PERLU_KLARIFIKASI",
        mode="BELUM_DITENTUKAN",
        dialect="sqlite",
        sql=None,
        scenario_id=None,
        scenario_version=None,
        interpretation="Prompt belum termasuk 10 fixture simulasi. Tidak ada model AI yang memproses teks ini.",
        assumptions=[],
        questions=["Pilih salah satu dari 10 contoh prompt yang tersedia untuk simulasi."],
        knowledge_references=[],
    )
    return process_agent_response(response)

def require_chat_session(
    session_id: str,
):
    session = CHAT_STORE.get(session_id)

    if session is None:
        raise HTTPException(
            status_code=404,
            detail={
                "message": (
                    "Session chat tidak ditemukan "
                    "atau telah kedaluwarsa."
                ),
                "code": "CHAT_SESSION_NOT_FOUND",
            },
        )

    return session

@app.post("/api/chat/sessions")
def create_chat_session() -> dict[str, Any]:
    session = CHAT_STORE.create()
    status = CHAT_STORE.public_status(session)

    audit(
        "chat_session_created",
        session_id=session.session_id,
    )

    return status

@app.get("/api/chat/sessions/{session_id}")
def get_chat_session(
    session_id: str,
) -> dict[str, Any]:
    session = require_chat_session(session_id)

    return CHAT_STORE.public_status(session)

def copilot_rate_limit_response(error: CopilotRateLimitError) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail={"message": str(error), "code": "COPILOT_RATE_LIMITED"},
        headers={"Retry-After": error.retry_after} if error.retry_after else None,
    )


@app.post("/api/copilot-query")
def copilot_query(request: PromptRequest) -> dict[str, Any]:
    if not COPILOT_ENABLED:
        raise HTTPException(
            status_code=503,
            detail={
                "message": "Integrasi Copilot belum diaktifkan.",
                "code": "COPILOT_DISABLED",
            },
        )
    copilot_prompt, metadata_context_objects = (
        prepare_copilot_prompt(request.prompt)
    )

    try:
        raw_response = ask_copilot(copilot_prompt)
    except CopilotRateLimitError as exc:
        audit("copilot_rate_limited")
        raise copilot_rate_limit_response(exc) from exc
    except CopilotClientError as exc:
        audit("copilot_connection_failed", detail=str(exc))
        raise HTTPException(
            status_code=502,
            detail={
                "message": str(exc),
                "code": "COPILOT_CONNECTION_FAILED",
            },
        ) from exc

    agent_response = adapt_copilot_response(raw_response)
    agent_response, scenario_canonicalized = (
        canonicalize_approved_copilot_response(
            agent_response, request.prompt
        )
    )
    result = process_agent_response(
        agent_response, source="copilot_studio"
    )
    result["scenario_canonicalized"] = (
        scenario_canonicalized
    )
    result["raw_agent_format"] = (
        "json"
        if raw_response.lstrip().startswith(("{", "```json"))
        else "markdown_adapter"
    )
    result["metadata_context_objects"] = (
        metadata_context_objects
    )
    return result

@app.post(
    "/api/chat/sessions/{session_id}/messages"
)
def send_chat_message(
    session_id: str,
    request: ChatMessageRequest,
) -> dict[str, Any]:
    session = require_chat_session(session_id)
    with session.turn_lock:
        return process_chat_message(session, request)


def process_chat_message(session: ChatSession, request: ChatMessageRequest) -> dict[str, Any]:
    if session.pending_insurance_parameters is not None:
        # A short clarification reply can be resolved without asking Copilot again.
        if risk := insurance_risk_choice(request.message, short_reply=True):
            scenario = require_approved_scenario(INSURANCE_RISK_SCENARIO)
            supplied = {**session.pending_insurance_parameters, "tingkat_risiko": risk}
            sql, resolved = render_scenario_sql(scenario, supplied)
            response = build_scenario_agent_response(scenario, sql, resolved)
            return finish_chat_turn(session, response, True, "", [], "registry_clarification")

    copilot_prompt, metadata_context_objects = (
        prepare_copilot_prompt(request.message)
    )
    conversation_reused = (
        session.copilot_state is not None
    )

    try:
        copilot_result = ask_copilot_turn(
            prompt=copilot_prompt,
            state=session.copilot_state,
        )
        session.copilot_state = copilot_result.state

    except CopilotRateLimitError as exc:
        audit("copilot_rate_limited", session_id=session.session_id)
        raise copilot_rate_limit_response(exc) from exc
    except CopilotClientError as exc:
        audit(
            "chat_copilot_connection_failed",
            session_id=session.session_id,
            detail=str(exc),
        )

        raise HTTPException(
            status_code=502,
            detail={
                "message": str(exc),
                "code": (
                    "CHAT_COPILOT_CONNECTION_FAILED"
                ),
                "session_id": session.session_id,
            },
        ) from exc

    raw_response = copilot_result.text

    # Adapter lama tetap digunakan sementara agar respons
    # Markdown maupun JSON masih bisa diproses.
    agent_response = adapt_copilot_response(
        raw_response
    )
    agent_response, scenario_canonicalized = (
        canonicalize_approved_copilot_response(
            agent_response, request.message
        )
    )
    return finish_chat_turn(
        session, agent_response, scenario_canonicalized, raw_response, metadata_context_objects,
        "json" if raw_response.lstrip().startswith(("{", "```json")) else "markdown_adapter",
        conversation_reused,
    )


def finish_chat_turn(
    session: ChatSession,
    agent_response: AgentResponse,
    scenario_canonicalized: bool,
    raw_response: str,
    metadata_context_objects: list[str],
    response_format: str,
    conversation_reused: bool = False,
) -> dict[str, Any]:
    gateway_result = process_agent_response(
        agent_response,
        source="copilot_chat",
        execute_query=False,
    )

    gateway_result["raw_agent_format"] = response_format
    gateway_result["scenario_canonicalized"] = (
        scenario_canonicalized
    )

    assistant_message = (
        user_facing_assistant_message(raw_response, agent_response, scenario_canonicalized)
        if raw_response else agent_response.interpretation
    )

    session.pending_insurance_parameters = None
    if agent_response.status == "PERLU_KLARIFIKASI" and agent_response.scenario_id == INSURANCE_RISK_SCENARIO:
        scenario_parameters = SCENARIOS_BY_ID[INSURANCE_RISK_SCENARIO]["parameters"]
        if set(scenario_parameters) - set(agent_response.scenario_parameters) == {"tingkat_risiko"}:
            session.pending_insurance_parameters = agent_response.scenario_parameters
    session.turn_count += 1
    session.touch()

    status = CHAT_STORE.public_status(session)

    audit(
        "chat_message_processed",
        session_id=session.session_id,
        turn_count=session.turn_count,
        conversation_reused=conversation_reused,
        metadata_context_objects=(metadata_context_objects),
        scenario_canonicalized=scenario_canonicalized,
        agent_status=agent_response.status,
        agent_mode=agent_response.mode,
        sql_validation=gateway_result.get(
            "sql_validation"
        ),
    )

    return {
        **status,
        "conversation_reused": (
            conversation_reused
        ),
        "metadata_context_objects": (
            metadata_context_objects
        ),
        "assistant_message": assistant_message,
        "raw_assistant_message": raw_response,
        "agent_response": (
            agent_response.model_dump()
        ),
        "gateway_result": gateway_result,
    }

@app.post(
    "/api/chat/sessions/{session_id}/reset"
)
def reset_chat_session(
    session_id: str,
) -> dict[str, Any]:
    session = CHAT_STORE.reset(session_id)

    if session is None:
        raise HTTPException(
            status_code=404,
            detail={
                "message": (
                    "Session chat tidak ditemukan "
                    "atau telah kedaluwarsa."
                ),
                "code": "CHAT_SESSION_NOT_FOUND",
            },
        )

    audit(
        "chat_session_reset",
        session_id=session.session_id,
    )

    return {
        **CHAT_STORE.public_status(session),
        "message": (
            "Percakapan Copilot telah direset."
        ),
    }

@app.delete(
    "/api/chat/sessions/{session_id}"
)
def delete_chat_session(
    session_id: str,
) -> dict[str, Any]:
    deleted = CHAT_STORE.delete(session_id)

    if not deleted:
        raise HTTPException(
            status_code=404,
            detail={
                "message": (
                    "Session chat tidak ditemukan."
                ),
                "code": "CHAT_SESSION_NOT_FOUND",
            },
        )

    audit(
        "chat_session_deleted",
        session_id=session_id,
    )

    return {
        "session_id": session_id,
        "status": "DELETED",
    }

@app.post("/api/prepare-query")
def prepare_query(response: AgentResponse) -> dict[str, Any]:
    return process_agent_response(response)


@app.post("/api/execute-safe")
def execute_safe(request: RawQueryRequest) -> dict[str, Any]:
    response = AgentResponse(
        status="DRAF_SQL",
        mode="ANALISIS_BARU",
        dialect=request.dialect,
        sql=request.query,
        scenario_id=None,
        scenario_version=None,
        interpretation="Pengujian langsung secure execution endpoint.",
        assumptions=[],
        questions=[],
        knowledge_references=[],
    )
    result = process_agent_response(response)
    result["source"] = "raw_secure_endpoint"
    return result


@app.get("/api/response-contract")
def contract() -> dict[str, Any]:
    return AgentResponse.model_json_schema()
