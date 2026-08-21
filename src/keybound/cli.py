# SPDX-FileCopyrightText: 2026 Pedro Sordo Martínez <amurlaniakea@gmail.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Copyright (C) 2026 Pedro Sordo Martínez
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as
# published by the Free Software Foundation, either version 3 of the
# License, or (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.
#

"""CLI de keybound (T030).

``keybound audit --fixture {collapse,isolate} [--json] [--out PATH]``

Exit codes (AC-3):
- 0 = PASS (defense contract satisfecho)
- 1 = FAIL (colapso de dominio de cache detectado)
- 2 = error de entorno (CellError de transporte/protocolo u otro fallo)

Nunca vuelca credenciales: la salida usa report_to_dict (T021).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Annotated, Optional

import typer

from keybound.audit import AuditReport, audit_gateway, report_to_dict
from keybound.cells import CellError

app = typer.Typer(
    help="keybound: auditoría de aislamiento de prompt cache en relays LLM (arXiv:2608.17485)"
)


@app.callback()
def _main() -> None:
    """keybound — audit-tool del defense contract de cache multi-tenant."""


def _render_table(report: AuditReport) -> str:
    lines = [
        f"fixture: {report.fixture} | verdict: {report.verdict} "
        f"| defense_contract: {report.defense_contract}",
        "cell            tenant prompt  cached  domain(principal, namespace)",
    ]
    for cell in report.cells:
        ns = cell.domain.namespace or "-"
        lines.append(
            f"{cell.id:<15} {cell.tenant:<6} {cell.prompt_id:<6} "
            f"{cell.cached_tokens:<7} ({cell.domain.principal}, {ns})"
        )
    cause = report.cause
    lines.append(
        f"cause: {cause['domain_count']} dominio(s); "
        f"cross_con_leak={cause['cross_cells_with_leak']}"
    )
    return "\n".join(lines)


@app.command()
def audit(
    fixture: Annotated[str, typer.Option(help="modo del gateway: collapse | isolate")] = "collapse",
    json_output: Annotated[bool, typer.Option("--json", help="salida JSON")] = False,
    out: Annotated[Optional[Path], typer.Option(help="escribir salida a archivo")] = None,
) -> None:
    """Ejecuta las células E2 y veredicta el defense contract."""
    try:
        report = audit_gateway(mode=fixture)
    except CellError as exc:
        print(f"keybound: error de entorno (célula sin retries): {exc}", file=sys.stderr)
        raise typer.Exit(code=2) from exc
    except Exception as exc:  # cualquier otro fallo de entorno
        print(f"keybound: error de entorno: {exc}", file=sys.stderr)
        raise typer.Exit(code=2) from exc

    payload = report_to_dict(report)
    text = (
        json.dumps(payload, ensure_ascii=False, indent=2)
        if json_output
        else _render_table(report)
    )
    if out is not None:
        out.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    raise typer.Exit(code=report.exit_code)


if __name__ == "__main__":
    app()