from pathlib import Path
import os
import sys
import unittest


TEST_DB = os.environ.get("CACM_TEST_DB")
if not TEST_DB:
    raise SystemExit("Set CACM_TEST_DB ke path cacm_supervision_enterprise.db sebelum menjalankan test.")

os.environ["SQLITE_DB_PATH"] = str(Path(TEST_DB).resolve())
os.environ["QUERY_POLICY_PATH"] = str(Path(__file__).parents[1] / "gateway" / "query_policy.json")
os.environ["AUTO_EXECUTE_DRAFTS"] = "true"
sys.path.insert(0, str(Path(__file__).parents[1] / "gateway"))

import app  # noqa: E402
from fastapi import HTTPException  # noqa: E402


class SecurityPipelineTests(unittest.TestCase):
    def execute(self, sql: str):
        response = app.AgentResponse(
            status="DRAF_SQL",
            mode="ANALISIS_BARU",
            dialect="sqlite",
            sql=sql,
            scenario_id=None,
            scenario_version=None,
            interpretation="test",
            assumptions=[],
            questions=[],
            knowledge_references=[],
        )
        return app.process_agent_response(response)

    def assert_blocked(self, sql: str, code: str):
        with self.assertRaises(HTTPException) as caught:
            self.execute(sql)
        self.assertEqual(caught.exception.status_code, 403)
        self.assertEqual(caught.exception.detail["code"], code)

    def test_safe_query_is_limited_and_executed(self):
        result = self.execute("SELECT id_entitas, nama_entitas FROM master_entitas ORDER BY id_entitas")
        self.assertEqual(result["sql_validation"], "passed")
        self.assertEqual(result["execution_status"], "completed")
        self.assertLessEqual(result["preview"]["row_count"], 200)
        self.assertIn("LIMIT 200", result["sqlpad_query_text"])

    def test_cte_and_count_star_are_allowed(self):
        result = self.execute(
            "WITH p AS (SELECT id_entitas, COUNT(*) AS n FROM pengaduan_konsumen "
            "GROUP BY id_entitas) SELECT id_entitas, n FROM p ORDER BY id_entitas"
        )
        self.assertEqual(result["execution_status"], "completed")

    def test_dml_is_blocked(self):
        self.assert_blocked("DELETE FROM master_entitas", "SELECT_ONLY")

    def test_multiple_statements_are_blocked(self):
        self.assert_blocked(
            "SELECT id_entitas FROM master_entitas; SELECT id_entitas FROM master_entitas",
            "SINGLE_STATEMENT_REQUIRED",
        )

    def test_support_table_is_blocked(self):
        self.assert_blocked("SELECT nama_tabel FROM kamus_data", "TABLE_NOT_ALLOWED")

    def test_select_star_is_blocked(self):
        self.assert_blocked("SELECT * FROM master_entitas", "SELECT_STAR")

    def test_cross_database_is_blocked(self):
        self.assert_blocked("SELECT id_entitas FROM other.main.master_entitas", "CROSS_DATABASE")

    def test_sensitive_column_is_redacted(self):
        result = self.execute("SELECT nama_lengkap FROM sdm_auditor LIMIT 1")
        self.assertEqual(result["preview"]["rows"][0]["nama_lengkap"], "[REDACTED]")
        self.assertEqual(result["masked_columns"], ["nama_lengkap"])

    def test_sensitive_alias_is_still_redacted(self):
        result = self.execute("SELECT nama_lengkap AS auditor FROM sdm_auditor LIMIT 1")
        self.assertEqual(result["preview"]["rows"][0]["auditor"], "[REDACTED]")
        self.assertEqual(result["masked_columns"], ["auditor"])

    def test_sensitive_cte_alias_is_still_redacted(self):
        result = self.execute(
            "WITH x AS (SELECT nama_lengkap AS auditor FROM sdm_auditor) "
            "SELECT auditor AS petugas FROM x LIMIT 1"
        )
        self.assertEqual(result["preview"]["rows"][0]["petugas"], "[REDACTED]")

    def test_dangerous_function_is_blocked(self):
        self.assert_blocked(
            "SELECT load_extension(nama_entitas) AS x FROM master_entitas",
            "FORBIDDEN_FUNCTION",
        )

    def test_database_timeout_interrupts_expensive_query(self):
        previous = app.QUERY_TIMEOUT_SECONDS
        app.QUERY_TIMEOUT_SECONDS = 0.001
        try:
            with self.assertRaises(HTTPException) as caught:
                self.execute(
                    "SELECT COUNT(*) AS n FROM master_entitas a "
                    "CROSS JOIN master_entitas b CROSS JOIN master_entitas c "
                    "CROSS JOIN master_entitas d"
                )
            self.assertEqual(caught.exception.status_code, 408)
            self.assertEqual(caught.exception.detail["code"], "QUERY_TIMEOUT")
        finally:
            app.QUERY_TIMEOUT_SECONDS = previous

    def test_all_five_sql_fixtures_pass(self):
        for sample in app.SAMPLES[:5]:
            with self.subTest(sample=sample["id"]):
                result = app.process_agent_response(app.AgentResponse.model_validate(sample["response"]), sample)
                self.assertEqual(result["execution_status"], "completed")

def test_scenario_prepare_never_executes(
    self,
):
    result = app.prepare_scenario(
        "SCN-CACM-001",
        app.ScenarioPrepareRequest(
            parameters={}
        ),
    )

    self.assertEqual(
        result["sql_validation"],
        "passed",
    )
    self.assertEqual(
        result["execution_status"],
        "not_performed",
    )
    self.assertIsNone(result["preview"])

def test_approved_scenario_executes_defaults(
    self,
):
    result = app.execute_scenario(
        "SCN-CACM-001",
        app.ScenarioExecuteRequest(
            parameters={}
        ),
    )

    self.assertEqual(
        result["sql_validation"],
        "passed",
    )
    self.assertEqual(
        result["execution_status"],
        "completed",
    )
    self.assertEqual(
        result["resolved_parameters"][
            "id_periode"
        ],
        "PER-2026-S1",
    )
    self.assertIsNotNone(
        result["preview"]
    )

def test_scenario_accepts_allowed_period(
    self,
):
    result = app.execute_scenario(
        "SCN-CACM-001",
        app.ScenarioExecuteRequest(
            parameters={
                "id_periode": "PER-003"
            }
        ),
    )

    self.assertEqual(
        result["execution_status"],
        "completed",
    )
    self.assertEqual(
        result["resolved_parameters"][
            "id_periode"
        ],
        "PER-2026-S2",
    )

def test_scenario_rejects_injection(
    self,
):
    with self.assertRaises(
        HTTPException
    ) as caught:
        app.execute_scenario(
            "SCN-CACM-001",
            app.ScenarioExecuteRequest(
                parameters={
                    "status_entitas": (
                        "Aktif' OR 1=1 --"
                    )
                }
            ),
        )

    self.assertEqual(
        caught.exception.status_code,
        422,
    )

def test_unknown_scenario_is_rejected(
    self,
):
    with self.assertRaises(
        HTTPException
    ) as caught:
        app.execute_scenario(
            "SCN-CACM-999",
            app.ScenarioExecuteRequest(
                parameters={}
            ),
        )

    self.assertEqual(
        caught.exception.status_code,
        404,
    )
    self.assertEqual(
        caught.exception.detail["code"],
        "SCENARIO_NOT_FOUND",
    )

if __name__ == "__main__":
    unittest.main(verbosity=2)
