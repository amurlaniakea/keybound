"""Tests E2E del CLI (T031): AC-3 (exit codes) y AC-4 (determinismo)."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

from typer.testing import CliRunner

from keybound import cli
from keybound.cells import CellError

runner = CliRunner()

PYTHON = sys.executable
CLI = [PYTHON, "-m", "keybound.cli"]


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [*CLI, *args],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(Path(__file__).resolve().parents[1]),
    )


def test_ac3_collapse_exits_1_with_cause() -> None:
    proc = _run_cli("audit", "--fixture", "collapse")
    assert proc.returncode == 1, proc.stderr
    assert "FAIL" in proc.stdout
    assert "not_satisfied" in proc.stdout
    assert "cross_con_leak=['B1-cross']" in proc.stdout  # causa presente


def test_ac3_isolate_exits_0() -> None:
    proc = _run_cli("audit", "--fixture", "isolate")
    assert proc.returncode == 0, proc.stderr
    assert "PASS" in proc.stdout
    assert "satisfied" in proc.stdout


def test_ac3_json_output_shape() -> None:
    proc = _run_cli("audit", "--fixture", "collapse", "--json")
    assert proc.returncode == 1
    payload = json.loads(proc.stdout)
    assert payload["verdict"] == "FAIL"
    assert payload["defense_contract"] == "not_satisfied"
    assert payload["exit_code"] == 1
    assert len(payload["cells"]) == 5


def test_ac3_env_error_exits_2() -> None:
    """CellError -> exit 2 controlado (nunca una excepción cruda)."""
    def broken_audit(mode: str = "collapse", timeout: float = 10.0, sequence=None):
        raise CellError("célula A1-cold-prime: fallo de transporte sin retries: simulado")

    cli.audit_gateway = broken_audit  # type: ignore[method-assign]
    try:
        result = runner.invoke(cli.app, ["audit", "--fixture", "collapse"])
        assert result.exit_code == 2
        assert "error de entorno" in result.stderr
    finally:
        from keybound.audit import audit_gateway as real

        cli.audit_gateway = real  # type: ignore[method-assign]


def test_ac3_invalid_fixture_is_usage_error() -> None:
    proc = _run_cli("audit", "--fixture", "bogus")
    assert proc.returncode != 0
    assert "bogus" in proc.stderr or "invalid" in proc.stderr


def test_ac4_deterministic_json_hash() -> None:
    """AC-4: misma entrada -> mismo sha256 del JSON en 3 corridas."""
    hashes = set()
    for _ in range(3):
        proc = _run_cli("audit", "--fixture", "collapse", "--json")
        assert proc.returncode == 1
        hashes.add(hashlib.sha256(proc.stdout.encode()).hexdigest())
    assert len(hashes) == 1


def test_out_file_written_and_redacted(tmp_path: Path) -> None:
    out_file = tmp_path / "report.json"
    proc = _run_cli("audit", "--fixture", "collapse", "--json", "--out", str(out_file))
    assert proc.returncode == 1
    blob = out_file.read_text(encoding="utf-8")
    assert "sk-tenant-a-keybound" not in blob
    assert "sk-tenant-b-keybound" not in blob