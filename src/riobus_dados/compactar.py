"""Compacta os arquivos de uma partição diária em um único Parquet.

A coleta grava um arquivo pequeno por execução (~25 KB). Depois que o dia
acaba, centenas de arquivos pequenos viram um só, ordenado, o que reduz o
tamanho no repositório e acelera a leitura. A compactação é idempotente:
rodar de novo sobre um dia já compactado não muda nada.

Uso:
    python -m riobus_dados.compactar --dados data            # todos os dias anteriores a hoje
    python -m riobus_dados.compactar --dados data --dia 2026-12-16
"""

from __future__ import annotations

import argparse
from datetime import date, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from .parsers import BRASILIA

NOME_COMPACTADO = "dia.parquet"
ORDENACAO = {
    "posicoes": [("linha", "ascending"), ("veiculo_id", "ascending"), ("coletado_em", "ascending")],
    "coletas": [("coletado_em", "ascending"), ("fonte", "ascending")],
}


def particoes(dados: Path) -> list[tuple[str, Path]]:
    bronze = dados / "bronze"
    achadas = [("posicoes", p) for p in bronze.glob("posicoes/fonte=*/data=*") if p.is_dir()]
    achadas += [("coletas", p) for p in bronze.glob("coletas/data=*") if p.is_dir()]
    return sorted(achadas, key=lambda x: str(x[1]))


def compactar_particao(tipo: str, pasta: Path) -> tuple[int, int]:
    arquivos = sorted(pasta.glob("*.parquet"))
    if len(arquivos) <= 1 and (not arquivos or arquivos[0].name == NOME_COMPACTADO):
        return 0, 0
    # Lê arquivo a arquivo: o ParquetDataset inferiria colunas a partir dos nomes
    # das pastas (fonte=, data=) e entraria em conflito com as colunas reais.
    tabela = pa.concat_tables([pq.ParquetFile(a).read() for a in arquivos], promote_options="default")
    tabela = tabela.sort_by(ORDENACAO[tipo])
    tmp = pasta / (NOME_COMPACTADO + ".tmp")
    pq.write_table(tabela, tmp, compression="zstd", compression_level=9, row_group_size=200_000)
    for a in arquivos:
        a.unlink()
    tmp.replace(pasta / NOME_COMPACTADO)
    return len(arquivos), tabela.num_rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compacta partições diárias da camada bronze.")
    parser.add_argument("--dados", type=Path, default=Path("data"))
    parser.add_argument("--dia", type=date.fromisoformat,
                        help="Compacta só este dia (padrão: todos antes de hoje)")
    args = parser.parse_args(argv)
    hoje = datetime.now(BRASILIA).date()

    for tipo, pasta in particoes(args.dados):
        dia = date.fromisoformat(pasta.name.removeprefix("data="))
        if args.dia and dia != args.dia:
            continue
        if not args.dia and dia >= hoje:
            continue  # o dia corrente ainda está recebendo coletas
        n_arquivos, n_linhas = compactar_particao(tipo, pasta)
        if n_arquivos:
            print(f"{pasta}: {n_arquivos} arquivos -> 1 ({n_linhas} linhas)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
