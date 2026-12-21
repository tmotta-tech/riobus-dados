from datetime import UTC, datetime
from pathlib import Path

import pytest
from google.transit import gtfs_realtime_pb2

from riobus_dados.parsers import (
    coordenada_valida,
    extrair_json,
    para_datetime,
    para_float,
    parse_brt,
    parse_onibus,
)

FIXTURES = Path(__file__).parent / "fixtures"
AGORA = datetime(2026, 12, 16, 23, 46, 0, tzinfo=UTC)
EPOCH_MS = 1797464750000  # 2026-12-16 23:45:50 UTC


class TestConversoes:
    def test_lixo_antes_do_json(self):
        assert extrair_json('\ufeff  <log ok>\n[{"a": 1}]') == [{"a": 1}]

    def test_sem_json(self):
        with pytest.raises(ValueError):
            extrair_json("Service Unavailable")

    @pytest.mark.parametrize(
        "entrada,esperado",
        [("-22,87", -22.87), ("-43.2", -43.2), (12, 12.0), ("1.234,5", 1234.5),
         ("", None), (None, None), ("abc", None), (True, None)],
    )
    def test_para_float(self, entrada, esperado):
        assert para_float(entrada) == esperado

    def test_epoch_ms_como_texto(self):
        assert para_datetime(str(EPOCH_MS)) == datetime(2026, 12, 16, 23, 45, 50, tzinfo=UTC)

    def test_epoch_em_segundos(self):
        assert para_datetime(EPOCH_MS // 1000) == para_datetime(EPOCH_MS)

    def test_iso_com_z_e_horario_de_brasilia(self):
        # Peculiaridade do feed: o "Z" mente, o horário é local (UTC-3).
        assert para_datetime("2026-12-16T20:45:50Z") == datetime(2026, 12, 16, 23, 45, 50, tzinfo=UTC)

    def test_iso_com_offset_explicito(self):
        assert para_datetime("2026-12-16T23:45:50+00:00") == datetime(
            2026, 12, 16, 23, 45, 50, tzinfo=UTC)

    @pytest.mark.parametrize("valor", [0, "0", 123, "ontem", None, 99999999999999])
    def test_horarios_implausiveis(self, valor):
        assert para_datetime(valor) is None

    def test_coordenadas(self):
        assert coordenada_valida(-22.9, -43.2)
        assert not coordenada_valida(0, 0)
        assert not coordenada_valida(-23.55, -46.63)  # São Paulo
        assert not coordenada_valida(None, -43.2)


class TestBrt:
    def test_amostra_real(self):
        r = parse_brt((FIXTURES / "brt_amostra.json").read_bytes(), AGORA)
        assert r.erro is None
        assert r.recebidos == 8
        # 6 reais + 1 com vírgula decimal e epoch em texto; 1 com coordenada zerada
        assert len(r.posicoes) == 7
        assert r.descartes == {"coordenada_invalida": 1}
        virgula = next(p for p in r.posicoes if p.veiculo_id == "998")
        assert virgula.latitude == -23.0 and virgula.velocidade_kmh == 12.0

    def test_formato_inesperado(self):
        r = parse_brt('{"mensagem": "manutencao"}', AGORA)
        assert r.erro == "formato_inesperado" and not r.posicoes

    def test_json_quebrado(self):
        r = parse_brt("<html>502 Bad Gateway</html>", AGORA)
        assert r.erro and r.erro.startswith("json_invalido")

    def test_horario_no_futuro(self):
        raw = ('{"veiculos":[{"codigo":"1","linha":"22","latitude":-22.9,"longitude":-43.3,'
               '"dataHora":%d}]}' % (EPOCH_MS + 3_600_000))
        r = parse_brt(raw, AGORA)
        assert r.descartes == {"horario_no_futuro": 1}


class TestOnibus:
    def _um(self, **campos):
        feed = gtfs_realtime_pb2.FeedMessage()
        feed.header.gtfs_realtime_version = "2.0"
        e = feed.entity.add(id="x")
        v = e.vehicle
        v.vehicle.id = campos.get("id", "A1")
        v.trip.route_id = campos.get("rota", "O0371AAA0A")
        v.position.latitude = campos.get("lat", -22.9)
        v.position.longitude = campos.get("lon", -43.2)
        v.position.speed = campos.get("ms", 10)
        if "ts" not in campos or campos["ts"]:
            v.timestamp = campos.get("ts", EPOCH_MS // 1000)
        return parse_onibus(feed.SerializeToString(), AGORA)

    def test_amostra_real(self):
        r = parse_onibus((FIXTURES / "onibus_amostra.pb").read_bytes(), AGORA)
        assert r.erro is None
        assert r.recebidos == len(r.posicoes) == 6
        assert {p.fonte for p in r.posicoes} == {"onibus"}

    def test_guarda_route_id_e_converte_velocidade(self):
        p = self._um().posicoes[0]
        assert p.linha == "O0371AAA0A"  # a tradução é da camada silver
        assert p.velocidade_kmh == 36.0
        assert p.latitude == -22.9
        assert p.gps_em == para_datetime(EPOCH_MS)

    def test_velocidade_absurda_vira_nula(self):
        assert self._um(ms=277.5).posicoes[0].velocidade_kmh is None

    @pytest.mark.parametrize(
        "campos,motivo",
        [({"lat": 0, "lon": 0}, "coordenada_invalida"), ({"rota": ""}, "sem_linha"),
         ({"id": ""}, "sem_veiculo"), ({"ts": None}, "sem_horario")],
    )
    def test_descartes_contados(self, campos, motivo):
        r = self._um(**campos)
        assert not r.posicoes and r.descartes == {motivo: 1}

    def test_resposta_que_nao_e_protobuf(self):
        r = parse_onibus(b"<html>502 Bad Gateway</html>", AGORA)
        assert r.erro and r.erro.startswith("protobuf_invalido")
