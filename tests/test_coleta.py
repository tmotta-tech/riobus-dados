from datetime import UTC, datetime
from pathlib import Path

import duckdb

from riobus_dados.coleta import Download, coletar_fonte, montar_url

FIXTURES = Path(__file__).parent / "fixtures"
AGORA = datetime(2026, 12, 16, 23, 46, 0, tzinfo=UTC)


def _ler(caminho: Path, padrao: str):
    return duckdb.sql(
        f"select * from read_parquet('{(caminho / padrao).as_posix()}', hive_partitioning=true)"
    ).fetchall()


def test_coleta_ok_grava_posicoes_e_registro(tmp_path):
    corpo = (FIXTURES / "brt_amostra.json").read_bytes()
    r = coletar_fonte("brt", tmp_path, AGORA, Download(200, corpo, 120, None))
    assert r["status"] == "ok" and r["validos"] == 7 and r["descartados"] == 1
    # Partição pela data de Brasília: 23:46 UTC = 20:46 do dia 16
    assert (tmp_path / "bronze/posicoes/fonte=brt/data=2026-12-16").is_dir()
    assert len(_ler(tmp_path, "bronze/posicoes/**/*.parquet")) == 7
    assert len(_ler(tmp_path, "bronze/coletas/**/*.parquet")) == 1


def test_fonte_fora_do_ar_registra_erro_sem_posicoes(tmp_path):
    r = coletar_fonte("sppo", tmp_path, AGORA, Download(404, b'{"message":"no Route"}', 80, "HTTP 404"))
    assert r["status"] == "erro" and r["http_status"] == 404
    assert not (tmp_path / "bronze/posicoes").exists()
    assert len(_ler(tmp_path, "bronze/coletas/**/*.parquet")) == 1


def test_resposta_vazia(tmp_path):
    r = coletar_fonte("sppo", tmp_path, AGORA, Download(200, b"[]", 50, None))
    assert r["status"] == "vazio"


def test_timeout(tmp_path):
    r = coletar_fonte("brt", tmp_path, AGORA, Download(None, None, 45000, "ReadTimeout: ..."))
    assert r["status"] == "erro" and r["bytes"] is None


def test_url_sppo_usa_janela_em_horario_de_brasilia():
    url = montar_url("sppo", AGORA)
    assert "dataInicial=2026-12-16+20%3A43%3A00" in url
    assert "dataFinal=2026-12-16+20%3A46%3A00" in url
