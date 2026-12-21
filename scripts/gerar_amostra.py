"""Gera uma camada bronze de exemplo a partir das fixtures (usado no CI e para testar sem internet)."""

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from riobus_dados.coleta import Download, coletar_fonte

saida = Path(sys.argv[1] if len(sys.argv) > 1 else "amostra")
fixtures = Path(__file__).resolve().parents[1] / "tests/fixtures"
brt = (fixtures / "brt_amostra.json").read_bytes()
onibus = (fixtures / "onibus_amostra.pb").read_bytes()
base = datetime(2026, 12, 16, 23, 46, tzinfo=UTC)
for i in range(6):
    coletar_fonte("brt", saida, base + timedelta(minutes=10 * i), Download(200, brt, 300 + i, None))
    # A última coleta dos ônibus falha, para exercitar a saúde das fontes.
    resposta = Download(200, onibus, 200 + i, None) if i < 5 else Download(503, b"", 90, "HTTP 503")
    coletar_fonte("onibus", saida, base + timedelta(minutes=10 * i), resposta)
print(f"amostra gravada em {saida}")
