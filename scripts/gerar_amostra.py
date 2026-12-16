"""Gera uma camada bronze de exemplo a partir das fixtures (usado no CI e para testar sem internet)."""

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from riobus_dados.coleta import Download, coletar_fonte

saida = Path(sys.argv[1] if len(sys.argv) > 1 else "amostra")
corpo = (Path(__file__).resolve().parents[1] / "tests/fixtures/brt_amostra.json").read_bytes()
base = datetime(2026, 12, 16, 23, 46, tzinfo=UTC)
for i in range(6):
    coletar_fonte("brt", saida, base + timedelta(minutes=10 * i), Download(200, corpo, 300 + i, None))
    coletar_fonte("sppo", saida, base + timedelta(minutes=10 * i), Download(404, b"{}", 90, "HTTP 404"))
print(f"amostra gravada em {saida}")
