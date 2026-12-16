"""Coleta: baixa os feeds, valida e grava a camada bronze em Parquet.

Uso:
    python -m riobus_dados.coleta --saida data            # todas as fontes
    python -m riobus_dados.coleta --saida data --fonte brt

Layout gravado (particionamento estilo Hive, lido direto pelo DuckDB):
    data/bronze/posicoes/fonte=brt/data=2026-12-16/20261216T234500Z.parquet
    data/bronze/coletas/data=2026-12-16/20261216T234500Z_brt.parquet

Toda execução grava uma linha em `coletas`, inclusive quando a fonte falha:
é isso que permite medir a saúde de cada fonte ao longo do tempo.
"""

from __future__ import annotations

import argparse
import gzip
import logging
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import requests

from .parsers import BRASILIA, PARSERS, ResultadoParse

log = logging.getLogger("riobus_dados.coleta")

URLS = {
    "brt": "https://dados.mobilidade.rio/gps/brt",
    "sppo": "https://dados.mobilidade.rio/gps/sppo",
}
USER_AGENT = "riobus-dados/0.1 (coleta de dados abertos; uso nao comercial)"
LIMITE_BYTES = 80 * 1024 * 1024
JANELA_SPPO = timedelta(minutes=3)

SCHEMA_POSICOES = pa.schema([
    ("coleta_id", pa.string()),
    ("fonte", pa.string()),
    ("coletado_em", pa.timestamp("ms", tz="UTC")),
    ("veiculo_id", pa.string()),
    ("linha", pa.string()),
    ("latitude", pa.float64()),
    ("longitude", pa.float64()),
    ("gps_em", pa.timestamp("ms", tz="UTC")),
    ("velocidade_kmh", pa.float64()),
    ("sentido", pa.string()),
    ("trajeto", pa.string()),
])

SCHEMA_COLETAS = pa.schema([
    ("coleta_id", pa.string()),
    ("fonte", pa.string()),
    ("coletado_em", pa.timestamp("ms", tz="UTC")),
    ("status", pa.string()),  # ok | vazio | erro
    ("http_status", pa.int32()),
    ("bytes", pa.int64()),
    ("duracao_ms", pa.int64()),
    ("recebidos", pa.int64()),
    ("validos", pa.int64()),
    ("descartados", pa.int64()),
    ("motivos_descarte", pa.string()),
    ("erro", pa.string()),
])


@dataclass
class Download:
    http_status: int | None
    corpo: bytes | None
    duracao_ms: int
    erro: str | None


def montar_url(fonte: str, agora: datetime) -> str:
    if fonte != "sppo":
        return URLS[fonte]
    fmt = "%Y-%m-%d %H:%M:%S"
    fim = agora.astimezone(BRASILIA)
    inicio = fim - JANELA_SPPO
    return requests.Request(
        "GET", URLS["sppo"],
        params={"dataInicial": inicio.strftime(fmt), "dataFinal": fim.strftime(fmt)},
    ).prepare().url  # type: ignore[return-value]


def baixar(url: str, tentativas: int = 3, timeout: int = 45) -> Download:
    inicio = time.monotonic()
    ultimo_erro, status = None, None
    for tentativa in range(1, tentativas + 1):
        try:
            with requests.get(
                url, timeout=timeout, stream=True,
                headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"},
            ) as resp:
                status = resp.status_code
                if resp.status_code >= 500 and tentativa < tentativas:
                    ultimo_erro = f"HTTP {resp.status_code}"
                    time.sleep(2 ** tentativa)
                    continue
                corpo = bytearray()
                for bloco in resp.iter_content(64 * 1024):
                    corpo.extend(bloco)
                    if len(corpo) > LIMITE_BYTES:
                        raise ValueError("resposta acima do limite de tamanho")
                dados = bytes(corpo)
                if dados[:2] == b"\x1f\x8b":  # servidor manda gzip sem avisar
                    dados = gzip.decompress(dados)
                erro = None if resp.ok else f"HTTP {resp.status_code}"
                return Download(status, dados, _ms(inicio), erro)
        except (requests.RequestException, ValueError, OSError) as exc:
            ultimo_erro = f"{type(exc).__name__}: {exc}"
            if tentativa < tentativas:
                time.sleep(2 ** tentativa)
    return Download(status, None, _ms(inicio), ultimo_erro)


def _ms(inicio: float) -> int:
    return int((time.monotonic() - inicio) * 1000)


def coletar_fonte(fonte: str, saida: Path, agora: datetime | None = None,
                  download: Download | None = None) -> dict:
    """Coleta uma fonte e grava bronze. Nunca lança exceção por falha da fonte."""
    agora = agora or datetime.now(UTC)
    coleta_id = f"{agora:%Y%m%dT%H%M%SZ}_{fonte}"
    download = download or baixar(montar_url(fonte, agora))

    resultado = ResultadoParse()
    if download.corpo is not None and download.erro is None:
        resultado = PARSERS[fonte](download.corpo, agora)

    erro = download.erro or resultado.erro
    if erro:
        status = "erro"
    elif not resultado.posicoes:
        status = "vazio"
    else:
        status = "ok"

    dia = agora.astimezone(BRASILIA).date().isoformat()
    if resultado.posicoes:
        destino = saida / "bronze" / "posicoes" / f"fonte={fonte}" / f"data={dia}"
        destino.mkdir(parents=True, exist_ok=True)
        tabela = pa.Table.from_pylist(
            [
                {
                    "coleta_id": coleta_id,
                    "fonte": p.fonte,
                    "coletado_em": agora,
                    "veiculo_id": p.veiculo_id,
                    "linha": p.linha,
                    "latitude": p.latitude,
                    "longitude": p.longitude,
                    "gps_em": p.gps_em,
                    "velocidade_kmh": p.velocidade_kmh,
                    "sentido": p.sentido,
                    "trajeto": p.trajeto,
                }
                for p in resultado.posicoes
            ],
            schema=SCHEMA_POSICOES,
        )
        _gravar_atomico(tabela, destino / f"{coleta_id}.parquet")

    registro = {
        "coleta_id": coleta_id,
        "fonte": fonte,
        "coletado_em": agora,
        "status": status,
        "http_status": download.http_status,
        "bytes": len(download.corpo) if download.corpo is not None else None,
        "duracao_ms": download.duracao_ms,
        "recebidos": resultado.recebidos,
        "validos": len(resultado.posicoes),
        "descartados": resultado.descartados,
        "motivos_descarte": ",".join(f"{k}={v}" for k, v in sorted(resultado.descartes.items())) or None,
        "erro": (erro or "")[:500] or None,
    }
    destino = saida / "bronze" / "coletas" / f"data={dia}"
    destino.mkdir(parents=True, exist_ok=True)
    _gravar_atomico(pa.Table.from_pylist([registro], schema=SCHEMA_COLETAS),
                    destino / f"{coleta_id}.parquet")
    return registro


def _gravar_atomico(tabela: pa.Table, caminho: Path) -> None:
    """Grava num .tmp e renomeia: um arquivo nunca fica pela metade."""
    tmp = caminho.with_suffix(".parquet.tmp")
    pq.write_table(tabela, tmp, compression="zstd")
    tmp.replace(caminho)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--saida", type=Path, default=Path("data"))
    parser.add_argument("--fonte", choices=sorted(URLS), action="append")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    fontes = args.fonte or sorted(URLS)
    agora = datetime.now(UTC).replace(microsecond=0)
    for fonte in fontes:
        r = coletar_fonte(fonte, args.saida, agora)
        log.info("%s: %s | %s válidos de %s | %s ms%s", fonte, r["status"], r["validos"],
                 r["recebidos"], r["duracao_ms"], f" | {r['erro']}" if r["erro"] else "")
    # Fonte fora do ar não é falha do pipeline: o status já ficou registrado
    # em `coletas` e aparece no relatório de saúde das fontes.
    return 0


if __name__ == "__main__":
    sys.exit(main())
