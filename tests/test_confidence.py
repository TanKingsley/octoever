"""Confidence scoring 测试。"""
import pytest
from octoever.confidence.scorer import (
    compute_signals, _consistency_score, _syntax_score,
    _columns_score, _tables_score, _execution_score, _result_score,
)
from octoever.llm.base import GenerationResult


class TestSignalScoring:
    def test_consistency_all_same(self):
        candidates = [
            GenerationResult(sql="SELECT * FROM users"),
            GenerationResult(sql="SELECT * FROM users"),
        ]
        assert _consistency_score(candidates) == 30

    def test_consistency_different(self):
        candidates = [
            GenerationResult(sql="SELECT * FROM users"),
            GenerationResult(sql="SELECT * FROM orders"),
        ]
        assert _consistency_score(candidates) == 15

    def test_consistency_one_candidate(self):
        candidates = [GenerationResult(sql="SELECT * FROM users")]
        assert _consistency_score(candidates) == 30

    def test_syntax_first_pass(self):
        assert _syntax_score(True, False) == 20

    def test_syntax_fixed(self):
        assert _syntax_score(True, True) == 10

    def test_syntax_failed(self):
        assert _syntax_score(False, False) == 0

    def test_columns_all_found(self):
        score, warns = _columns_score(
            "SELECT id, name FROM users",
            "[users]: id (INTEGER), name (VARCHAR)",
        )
        assert score == 20
        assert len(warns) == 0

    def test_columns_missing(self):
        score, warns = _columns_score(
            "SELECT id, email FROM users",
            "[users]: id (INTEGER), name (VARCHAR)",
        )
        assert score <= 10
        assert len(warns) > 0

    def test_tables_found(self):
        score, warns = _tables_score(
            "SELECT * FROM users JOIN orders ON users.id=orders.user_id",
            "[users]: ... [orders]: ...",
        )
        assert score == 5

    def test_execution_score(self):
        assert _execution_score(True) == 15
        assert _execution_score(False) == 0

    def test_result_score_normal(self):
        score, warns = _result_score(100)
        assert score == 10

    def test_result_score_empty(self):
        score, warns = _result_score(0)
        assert score == 5
        assert len(warns) > 0

    def test_compute_signals_integration(self):
        candidates = [
            GenerationResult(sql="SELECT id, name FROM users"),
            GenerationResult(sql="SELECT id, name FROM users"),
        ]
        schema = "[users]: id (INTEGER) PK, name (VARCHAR)"
        result = compute_signals(
            candidates=candidates,
            chosen_sql="SELECT id, name FROM users",
            is_valid=True,
            was_fixed=False,
            schema_text=schema,
            execution_success=True,
            row_count=42,
        )
        assert result.score >= 80
        assert result.level == "high"
