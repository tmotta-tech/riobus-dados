from datetime import UTC, datetime
from pathlib import Path

import pytest

from riobus_dados.parsers import (
    coordenada_valida,
    extrair_json,
    para_datetime,
    para_float,
    parse_brt,
    parse_sppo,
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


class TestSppo:
    def test_mantem_so_a_posicao_mais_recente_por_veiculo(self):
        raw = """[
          {"ordem":"A1","linha":"415","latitude":"-22,90","longitude":"-43,20","datahora":"%d","velocidade":"30"},
          {"ordem":"A1","linha":"415","latitude":"-22,91","longitude":"-43,21","datahora":"%d","velocidade":"0"},
          {"ordem":"B2","linha":"474","latitude":"-22,95","longitude":"-43,18","datahora":"%d"},
          {"ordem":"C3","linha":"","latitude":"-22,95","longitude":"-43,18","datahora":"%d"}
        ]""" % (EPOCH_MS - 60_000, EPOCH_MS, EPOCH_MS, EPOCH_MS)
        r = parse_sppo(raw, AGORA)
        assert {p.veiculo_id for p in r.posicoes} == {"A1", "B2"}
        a1 = next(p for p in r.posicoes if p.veiculo_id == "A1")
        assert a1.latitude == -22.91 and a1.velocidade_kmh == 0.0
        assert r.descartes == {"repetido_na_janela": 1, "sem_linha": 1}

    def test_usa_horario_de_envio_quando_falta_o_do_gps(self):
        raw = '[{"ordem":"A1","linha":"415","latitude":-22.9,"longitude":-43.2,"datahoraenvio":"%d"}]' % EPOCH_MS
        r = parse_sppo(raw, AGORA)
        assert r.posicoes[0].gps_em == para_datetime(EPOCH_MS)

    def test_velocidade_absurda_vira_nula(self):
        raw = '[{"ordem":"A1","linha":"415","latitude":-22.9,"longitude":-43.2,"datahora":%d,"velocidade":900}]' % EPOCH_MS
        assert parse_sppo(raw, AGORA).posicoes[0].velocidade_kmh is None
