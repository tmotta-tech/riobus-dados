from datetime import UTC, datetime, timedelta
from pathlib import Path

import duckdb

from riobus_dados.coleta import Download, coletar_fonte
from riobus_dados.compactar import NOME_COMPACTADO, compactar_particao, particoes

FIXTURES = Path(__file__).parent / "fixtures"


def _contar(pasta: Path) -> int:
    return duckdb.sql(f"select count(*) from read_parquet('{pasta.as_posix()}/*.parquet')").fetchall()[0][0]


def test_compacta_e_e_idempotente(tmp_path):
    corpo = (FIXTURES / "brt_amostra.json").read_bytes()
    base = datetime(2026, 12, 16, 23, 46, tzinfo=UTC)
    for i in range(3):
        coletar_fonte("brt", tmp_path, base + timedelta(minutes=10 * i), Download(200, corpo, 100, None))

    pasta = tmp_path / "bronze/posicoes/fonte=brt/data=2026-12-16"
    antes = _contar(pasta)
    assert len(list(pasta.glob("*.parquet"))) == 3

    for tipo, p in particoes(tmp_path):
        compactar_particao(tipo, p)
    assert [a.name for a in pasta.glob("*.parquet")] == [NOME_COMPACTADO]
    assert _contar(pasta) == antes

    # Segunda passada não muda nada.
    assert compactar_particao("posicoes", pasta) == (0, 0)
    assert _contar(pasta) == antes
