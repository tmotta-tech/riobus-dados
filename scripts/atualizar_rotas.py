"""Atualiza a seed `rotas_gtfs` (route_id -> número da linha) a partir do GTFS oficial (~25 MB).

Uso: python scripts/atualizar_rotas.py
"""

import csv
import io
import zipfile
from pathlib import Path

import requests

from riobus_dados.coleta import USER_AGENT

URL = "https://dados.mobilidade.rio/gtfs/schedule"
DESTINO = Path(__file__).resolve().parents[1] / "transform/seeds/rotas_gtfs.csv"

resposta = requests.get(URL, timeout=120, headers={"User-Agent": USER_AGENT})
resposta.raise_for_status()
with zipfile.ZipFile(io.BytesIO(resposta.content)) as z:
    rotas = list(csv.DictReader(io.StringIO(z.read("routes.txt").decode("utf-8-sig"))))

DESTINO.parent.mkdir(exist_ok=True)
with DESTINO.open("w", encoding="utf-8", newline="") as f:
    saida = csv.writer(f, lineterminator="\n")
    saida.writerow(["route_id", "linha", "nome"])
    saida.writerows(sorted((r["route_id"], r["route_short_name"], r["route_long_name"]) for r in rotas))
print(f"{len(rotas)} rotas em {DESTINO}")
