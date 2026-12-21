"""Parsers defensivos dos feeds de GPS da Prefeitura do Rio.

Os feeds abertos têm vários problemas conhecidos (aprendidos no app RioBus RJ):

* lixo antes do JSON (BOM, espaços, texto de log do servidor);
* números com vírgula decimal ("-22,87") e números enviados como texto;
* epoch em milissegundos enviado como string;
* timestamps ISO com sufixo "Z" que na verdade estão no horário de Brasília;
* coordenadas zeradas ou fora do município;
* velocidades impossíveis (acima de 150 km/h).

Cada função aqui recebe o texto bruto e devolve registros normalizados, sem
lançar exceção por causa de um registro ruim: registros inválidos são contados
e descartados, nunca derrubam a coleta inteira.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from google.protobuf.message import DecodeError
from google.transit import gtfs_realtime_pb2

BRASILIA = timezone(timedelta(hours=-3))  # sem horário de verão desde 2019

# Caixa que envolve o município do Rio de Janeiro, com folga.
LAT_MIN, LAT_MAX = -23.10, -22.70
LON_MIN, LON_MAX = -43.82, -43.08

# Epochs plausíveis: entre 2015 e 2100, em milissegundos.
_EPOCH_MS_MIN = 1_420_070_400_000
_EPOCH_MS_MAX = 4_102_444_800_000


@dataclass(frozen=True)
class Posicao:
    fonte: str
    veiculo_id: str
    linha: str
    latitude: float
    longitude: float
    gps_em: datetime  # UTC
    velocidade_kmh: float | None
    sentido: str | None
    trajeto: str | None


@dataclass
class ResultadoParse:
    posicoes: list[Posicao] = field(default_factory=list)
    recebidos: int = 0
    descartes: dict[str, int] = field(default_factory=dict)
    erro: str | None = None

    def descartar(self, motivo: str) -> None:
        self.descartes[motivo] = self.descartes.get(motivo, 0) + 1

    @property
    def descartados(self) -> int:
        return sum(self.descartes.values())


# --------------------------------------------------------------------------
# Conversões tolerantes
# --------------------------------------------------------------------------

def extrair_json(raw: str | bytes) -> Any:
    """Decodifica JSON ignorando qualquer lixo antes do primeiro '{' ou '['."""
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", errors="replace")
    raw = raw.lstrip("\ufeff")
    inicio = min((i for i in (raw.find("{"), raw.find("[")) if i >= 0), default=-1)
    if inicio < 0:
        raise ValueError("resposta sem JSON")
    obj, _ = json.JSONDecoder().raw_decode(raw[inicio:])
    return obj


def para_float(valor: Any) -> float | None:
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float)):
        return float(valor)
    texto = str(valor).strip()
    if not texto:
        return None
    # "1.234,56" -> "1234.56"; "-22,87" -> "-22.87"
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    try:
        return float(texto)
    except ValueError:
        return None


_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}")


def para_datetime(valor: Any) -> datetime | None:
    """Aceita epoch (s ou ms, número ou texto) e ISO-8601. Devolve UTC."""
    if valor is None or isinstance(valor, bool):
        return None
    numero = para_float(valor) if not isinstance(valor, str) or not _ISO.match(valor.strip()) else None
    if numero is not None:
        ms = numero * 1000 if numero < 1e11 else numero  # epoch em segundos
        if not (_EPOCH_MS_MIN <= ms <= _EPOCH_MS_MAX):
            return None
        return datetime.fromtimestamp(ms / 1000, tz=UTC)
    texto = str(valor).strip()
    if not _ISO.match(texto):
        return None
    # Peculiaridade do feed: "Z" no fim, mas o horário é de Brasília.
    if texto.endswith(("Z", "z")):
        texto = texto[:-1]
    try:
        dt = datetime.fromisoformat(texto.replace(" ", "T"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=BRASILIA)
    return dt.astimezone(UTC)


def coordenada_valida(lat: float | None, lon: float | None) -> bool:
    return (
        lat is not None
        and lon is not None
        and LAT_MIN <= lat <= LAT_MAX
        and LON_MIN <= lon <= LON_MAX
    )


def _texto(obj: dict, *nomes: str) -> str | None:
    for nome in nomes:
        valor = obj.get(nome)
        if valor is None or isinstance(valor, (dict, list)):
            continue
        texto = str(valor).strip()
        if texto:
            return texto
    return None


def _sentido(valor: str | None) -> str | None:
    if not valor:
        return None
    v = valor.strip().lower()
    return {"ida": "ida", "volta": "volta", "circular": "circular"}.get(v, v)


def _validar(
    resultado: ResultadoParse,
    fonte: str,
    obj: Any,
    coletado_em: datetime,
    *,
    id_campos: Iterable[str],
    linha_campos: Iterable[str],
    gps_campos: Iterable[str],
) -> Posicao | None:
    if not isinstance(obj, dict):
        resultado.descartar("nao_objeto")
        return None
    veiculo = _texto(obj, *id_campos)
    if not veiculo:
        resultado.descartar("sem_veiculo")
        return None
    linha = _texto(obj, *linha_campos)
    if not linha:
        resultado.descartar("sem_linha")
        return None
    lat, lon = para_float(obj.get("latitude")), para_float(obj.get("longitude"))
    if not coordenada_valida(lat, lon):
        resultado.descartar("coordenada_invalida")
        return None
    gps_em = None
    for campo in gps_campos:
        gps_em = para_datetime(obj.get(campo))
        if gps_em:
            break
    if gps_em is None:
        resultado.descartar("sem_horario")
        return None
    if gps_em > coletado_em + timedelta(minutes=5):
        resultado.descartar("horario_no_futuro")
        return None
    velocidade = para_float(obj.get("velocidade"))
    if velocidade is not None and not (0 <= velocidade <= 150):
        velocidade = None
    return Posicao(
        fonte=fonte,
        veiculo_id=veiculo,
        linha=linha.upper(),
        latitude=lat,  # type: ignore[arg-type]
        longitude=lon,  # type: ignore[arg-type]
        gps_em=gps_em,
        velocidade_kmh=velocidade,
        sentido=_sentido(_texto(obj, "sentido")),
        trajeto=_texto(obj, "trajeto"),
    )


# --------------------------------------------------------------------------
# Feeds
# --------------------------------------------------------------------------

def parse_brt(raw: str | bytes, coletado_em: datetime) -> ResultadoParse:
    """BRT: {"veiculos": [...]}, um registro por veículo."""
    resultado = ResultadoParse()
    try:
        dados = extrair_json(raw)
    except ValueError as exc:
        resultado.erro = f"json_invalido: {exc}"
        return resultado
    registros = dados.get("veiculos") if isinstance(dados, dict) else dados
    if not isinstance(registros, list):
        resultado.erro = "formato_inesperado"
        return resultado
    resultado.recebidos = len(registros)
    for obj in registros:
        pos = _validar(
            resultado, "brt", obj, coletado_em,
            id_campos=("codigo", "id_veiculo"),
            linha_campos=("linha", "servico"),
            gps_campos=("dataHora", "datahora"),
        )
        if pos:
            resultado.posicoes.append(pos)
    return resultado


def parse_onibus(raw: str | bytes, coletado_em: datetime) -> ResultadoParse:
    """Ônibus municipais: GTFS-RT `vehicle-positions` (protobuf).

    O feed não traz o número da linha, só o `route_id` do GTFS. A camada bronze
    guarda o código como veio e a tradução fica na silver (seed `rotas_gtfs`),
    para que uma tabela de rotas mais nova corrija também as coletas antigas.
    """
    resultado = ResultadoParse()
    feed = gtfs_realtime_pb2.FeedMessage()
    try:
        feed.ParseFromString(raw if isinstance(raw, bytes) else raw.encode())
    except DecodeError as exc:
        resultado.erro = f"protobuf_invalido: {exc}"
        return resultado
    veiculos = [e.vehicle for e in feed.entity if e.HasField("vehicle")]
    resultado.recebidos = len(veiculos)
    for v in veiculos:
        pos = _validar(
            resultado, "onibus",
            {
                "id": v.vehicle.id,
                "route_id": v.trip.route_id,
                "latitude": round(v.position.latitude, 6) if v.HasField("position") else None,
                "longitude": round(v.position.longitude, 6) if v.HasField("position") else None,
                "timestamp": v.timestamp or None,
                # O GTFS-RT define velocidade em m/s.
                "velocidade": round(v.position.speed * 3.6, 1) if v.position.HasField("speed") else None,
                "sentido": str(v.trip.direction_id) if v.trip.HasField("direction_id") else None,
            },
            coletado_em,
            id_campos=("id",),
            linha_campos=("route_id",),
            gps_campos=("timestamp",),
        )
        if pos:
            resultado.posicoes.append(pos)
    return resultado


PARSERS = {"brt": parse_brt, "onibus": parse_onibus}
