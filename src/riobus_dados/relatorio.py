"""Gera o relatório público (HTML estático, sem JavaScript) a partir da camada gold.

Uso:
    python -m riobus_dados.relatorio --banco data/riobus.duckdb --saida site
"""

from __future__ import annotations

import argparse
import html
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import duckdb

MIN_OBS_RANKING = 30


@dataclass
class Serie:
    nome: str
    pontos: list[tuple[datetime, float]]
    classe: str


def _q(con: duckdb.DuckDBPyConnection, sql: str) -> list[tuple]:
    try:
        return con.sql(sql).fetchall()
    except duckdb.Error:
        return []


def _fmt_idade(segundos: float | None) -> str:
    if segundos is None:
        return "—"
    s = int(round(segundos))
    if s < 90:
        return f"{s} s"
    if s < 3600:
        return f"{s / 60:.1f} min".replace(".", ",")
    return f"{s / 3600:.1f} h".replace(".", ",")


def _num(n: float | int | None, casas: int = 0) -> str:
    if n is None:
        return "—"
    texto = f"{n:,.{casas}f}"
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")


def _e(texto: object) -> str:
    return html.escape("" if texto is None else str(texto))


# --------------------------------------------------------------------------
# Gráficos SVG
# --------------------------------------------------------------------------

def svg_linhas(series: list[Serie], titulo: str, sufixo: str = "%", y_max: float = 100) -> str:
    pontos = [p for s in series for p in s.pontos]
    if len(pontos) < 2:
        return '<p class="vazio">Ainda não há coletas suficientes para o gráfico.</p>'
    w, h, ml, mr, mt, mb = 720, 260, 44, 16, 12, 34
    t0 = min(p[0] for p in pontos).timestamp()
    t1 = max(p[0] for p in pontos).timestamp()
    t1 = t1 if t1 > t0 else t0 + 1

    def x(t: datetime) -> float:
        return ml + (t.timestamp() - t0) / (t1 - t0) * (w - ml - mr)

    def y(v: float) -> float:
        return mt + (1 - v / y_max) * (h - mt - mb)

    partes = [f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{_e(titulo)}">']
    for v in (0, 25, 50, 75, 100):
        val = y_max * v / 100
        partes.append(f'<line class="grade" x1="{ml}" x2="{w - mr}" y1="{y(val):.1f}" y2="{y(val):.1f}"/>')
        partes.append(f'<text class="eixo" x="{ml - 6}" y="{y(val) + 4:.1f}" text-anchor="end">'
                      f'{_num(val)}{sufixo}</text>')
    inicio, fim = min(p[0] for p in pontos), max(p[0] for p in pontos)
    partes.append(f'<text class="eixo" x="{ml}" y="{h - 10}">{inicio:%d/%m %H:%M}</text>')
    partes.append(f'<text class="eixo" x="{w - mr}" y="{h - 10}" text-anchor="end">{fim:%d/%m %H:%M}</text>')
    for s in series:
        if not s.pontos:
            continue
        d = " ".join(f"{'M' if i == 0 else 'L'}{x(t):.1f},{y(v):.1f}" for i, (t, v) in enumerate(s.pontos))
        partes.append(f'<path class="serie {s.classe}" d="{d}"/>')
        t, v = s.pontos[-1]
        partes.append(f'<circle class="ponto {s.classe}" cx="{x(t):.1f}" cy="{y(v):.1f}" r="3.5"/>')
    partes.append("</svg>")
    legenda = "".join(f'<span class="leg {s.classe}">{_e(s.nome)}</span>' for s in series if s.pontos)
    return f'<figure>{"".join(partes)}<figcaption>{legenda}</figcaption></figure>'


def barras_horizontais(linhas: list[tuple[str, str, float, str]], escala: float) -> str:
    """linhas: (rótulo, detalhe, valor, texto do valor)."""
    if not linhas:
        return f'<p class="vazio">Nenhuma linha com pelo menos {MIN_OBS_RANKING} observações ainda.</p>'
    itens = []
    for rotulo, detalhe, valor, texto in linhas:
        pct = 0 if escala <= 0 else min(100, valor / escala * 100)
        itens.append(
            f'<li><span class="rot" title="{_e(detalhe)}">{_e(rotulo)}</span>'
            f'<span class="trilho"><span class="barra" style="width:{pct:.1f}%"></span></span>'
            f'<span class="val">{_e(texto)}</span></li>'
        )
    return f'<ol class="barras">{"".join(itens)}</ol>'


# --------------------------------------------------------------------------
# Página
# --------------------------------------------------------------------------

def gerar(banco: Path, saida: Path) -> Path:
    con = duckdb.connect(str(banco), read_only=True)

    ultimo = _q(con, """
        select fonte, coletado_em_local, veiculos, recentes, defasados, fantasmas, sem_linha,
               pct_recentes, mediana_idade_s, p95_idade_s
        from gold.fct_frescor_coleta
        qualify row_number() over (partition by fonte order by coletado_em_local desc) = 1
        order by fonte""")

    totais = _q(con, """
        select count(distinct coleta_id), count(*), min(coletado_em_local), max(coletado_em_local),
               count(distinct veiculo_id), count(distinct linha)
        from silver.stg_posicoes""")
    n_coletas, n_obs, inicio, fim, n_veic, n_linhas = (totais[0] if totais else (0,) * 6)

    serie = _q(con, """
        select fonte, coletado_em_local, pct_recentes,
               round(100.0 * fantasmas / veiculos, 1)
        from gold.fct_frescor_coleta order by 2""")
    series = []
    for fonte, nome in (("brt", "BRT"), ("onibus", "Ônibus municipais")):
        pts = [(r[1], float(r[2])) for r in serie if r[0] == fonte]
        series.append(Serie(f"{nome}: ao vivo (≤ 2 min)", pts, f"s-{fonte}"))
    series.append(Serie("BRT: fantasmas (> 30 min)",
                        [(r[1], float(r[3])) for r in serie if r[0] == "brt"], "s-fantasma"))

    ranking = _q(con, f"""
        select p.fonte, p.linha, any_value(d.trajeto_principal),
               count(*) as obs,
               median(p.idade_gps_s) filter (where p.faixa_idade <> 'fantasma') as mediana,
               quantile_cont(p.idade_gps_s, 0.95) filter (where p.faixa_idade <> 'fantasma') as p95,
               round(100.0 * count(*) filter (where p.faixa_idade = 'fantasma') / count(*), 1) as pct_f
        from silver.stg_posicoes p
        left join gold.dim_linhas d using (fonte, linha)
        where p.linha is not null and p.fonte = 'brt'
        group by 1, 2
        having count(*) >= {MIN_OBS_RANKING}
        order by pct_f desc, p95 desc nulls last
        limit 12""")

    por_hora = _q(con, """
        select hour(coletado_em_local) h,
               round(100.0 * count(*) filter (where faixa_idade = 'recente') / count(*), 1),
               count(distinct coleta_id)
        from silver.stg_posicoes where fonte = 'brt' group by 1 order by 1""")

    saude = _q(con, """
        select fonte, data, tentativas, ok, vazias, erros, pct_disponivel,
               mediana_latencia_ms, pct_descartados, erro_mais_comum
        from gold.fct_saude_fontes order by data desc, fonte limit 14""")
    con.close()

    # --- blocos -----------------------------------------------------------
    cartoes = []
    nomes = {"brt": "BRT", "onibus": "Ônibus municipais"}
    for (fonte, quando, veic, _rec, defas, fant, sem_linha, pct, med, p95) in ultimo:
        cartoes.append(f"""
        <article class="cartao">
          <h3>{_e(nomes.get(fonte, fonte))}</h3>
          <p class="grande">{_num(pct, 0)}%</p>
          <p class="legenda">dos {_num(veic)} veículos no feed estavam <b>ao vivo</b> (GPS com até 2 min)</p>
          <dl>
            <div><dt>Defasados (2–30 min)</dt><dd>{_num(defas)}</dd></div>
            <div><dt>Fantasmas (&gt; 30 min)</dt><dd>{_num(fant)}</dd></div>
            <div><dt>Sem linha atribuída</dt><dd>{_num(sem_linha)}</dd></div>
            <div><dt>Mediana / p95 da idade*</dt><dd>{_fmt_idade(med)} / {_fmt_idade(p95)}</dd></div>
          </dl>
          <p class="nota">Coleta de {quando:%d/%m/%Y às %H:%M}</p>
        </article>""")
    fontes_coletadas = {r[0] for r in ultimo}
    for fonte in ("brt", "onibus"):
        if fonte not in fontes_coletadas:
            cartoes.append(f"""
        <article class="cartao fora">
          <h3>{_e(nomes[fonte])}</h3>
          <p class="grande">sem dados</p>
          <p class="legenda">O feed não devolveu posições válidas no período. Veja a saúde das fontes abaixo.</p>
        </article>""")

    escala = max((r[6] for r in ranking), default=0) or 1
    barras = barras_horizontais(
        [(f"{'BRT' if f == 'brt' else 'Ônibus'} {linha}", traj or "",
          pct_f, f"{_num(pct_f, 1)}% fantasmas · p95 {_fmt_idade(p95)} · n={_num(obs)}")
         for f, linha, traj, obs, med, p95, pct_f in ranking],
        escala,
    )

    horas = "".join(
        f'<li><span class="rot">{h:02d}h</span><span class="trilho"><span class="barra" '
        f'style="width:{pct}%"></span></span><span class="val">{_num(pct, 0)}% · {n} coletas</span></li>'
        for h, pct, n in por_hora
    ) or '<li class="vazio">Sem dados.</li>'

    linhas_saude = "".join(
        f"<tr><td>{_e(nomes.get(f, f))}</td><td>{d:%d/%m}</td><td>{t}</td><td>{ok}</td><td>{v}</td>"
        f"<td>{er}</td><td><b>{_num(pct, 1)}%</b></td><td>{_num(lat)} ms</td>"
        f"<td>{_num(desc, 2)}%</td><td class='erro'>{_e(erro or '')}</td></tr>"
        for f, d, t, ok, v, er, pct, lat, desc, erro in saude
    )

    periodo = (f"{inicio:%d/%m/%Y %H:%M} a {fim:%d/%m/%Y %H:%M}" if inicio else "—")
    gerado = datetime.now().strftime("%d/%m/%Y %H:%M")

    pagina = PAGINA.format(
        cartoes="".join(cartoes),
        grafico=svg_linhas(series, "Percentual de veículos ao vivo por coleta"),
        barras=barras,
        horas=horas,
        linhas_saude=linhas_saude or "<tr><td colspan='10'>Sem coletas.</td></tr>",
        n_coletas=_num(n_coletas), n_obs=_num(n_obs), n_veic=_num(n_veic), n_linhas=_num(n_linhas),
        periodo=periodo, gerado=gerado, min_obs=MIN_OBS_RANKING,
    )
    saida.mkdir(parents=True, exist_ok=True)
    destino = saida / "index.html"
    destino.write_text(pagina, encoding="utf-8")
    return destino


PAGINA = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>RioBus Dados</title>
<meta name="description" content="Quando o ônibus aparece no mapa, de quanto tempo atrás é aquela posição? Pipeline aberto com os dados de GPS do BRT e dos ônibus do Rio.">
<style>
:root {{
  --fundo:#f7f6f2; --papel:#ffffff; --tinta:#1c1d1f; --suave:#5d6066; --linha:#e3e1da;
  --brt:#1f6feb; --onibus:#d97706; --fantasma:#9b2c5f; --trilho:#ecebe6;
}}
@media (prefers-color-scheme: dark) {{
  :root:not([data-theme="light"]) {{
    --fundo:#121314; --papel:#1b1c1e; --tinta:#ececea; --suave:#a1a3a8; --linha:#2c2e31;
    --brt:#5b9bff; --onibus:#f5a524; --fantasma:#e0729f; --trilho:#26282b;
  }}
}}
:root[data-theme="dark"] {{
  --fundo:#121314; --papel:#1b1c1e; --tinta:#ececea; --suave:#a1a3a8; --linha:#2c2e31;
  --brt:#5b9bff; --onibus:#f5a524; --fantasma:#e0729f; --trilho:#26282b;
}}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--fundo); color:var(--tinta);
  font:16px/1.55 ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }}
main {{ max-width:980px; margin:0 auto; padding:40px 16px 64px; }}
h1 {{ font-size:clamp(1.7rem, 4vw, 2.5rem); line-height:1.15; margin:0 0 12px; letter-spacing:-.02em; }}
h2 {{ font-size:1.25rem; margin:48px 0 6px; }}
h3 {{ font-size:1rem; margin:0 0 4px; color:var(--suave); font-weight:600; }}
.sub {{ color:var(--suave); max-width:62ch; margin:0; }}
.meta {{ color:var(--suave); font-size:.85rem; margin-top:14px; }}
.cartoes {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(280px, 1fr)); gap:16px; margin-top:28px; }}
.cartao {{ background:var(--papel); border:1px solid var(--linha); border-radius:12px; padding:20px; }}
.cartao.fora {{ opacity:.8; border-style:dashed; }}
.grande {{ font-size:2.6rem; font-weight:700; margin:4px 0 0; letter-spacing:-.03em; font-variant-numeric:tabular-nums; }}
.legenda {{ margin:0 0 14px; color:var(--suave); font-size:.92rem; }}
dl {{ margin:0; display:grid; gap:6px; }}
dl div {{ display:flex; justify-content:space-between; gap:12px; border-top:1px solid var(--linha); padding-top:6px; font-size:.9rem; }}
dt {{ color:var(--suave); }} dd {{ margin:0; font-variant-numeric:tabular-nums; font-weight:600; }}
.nota, .vazio {{ color:var(--suave); font-size:.82rem; }}
.painel {{ background:var(--papel); border:1px solid var(--linha); border-radius:12px; padding:18px; margin-top:12px; overflow:hidden; }}
figure {{ margin:0; }} svg {{ width:100%; height:auto; display:block; }}
.grade {{ stroke:var(--linha); stroke-width:1; }}
.eixo {{ fill:var(--suave); font-size:11px; }}
.serie {{ fill:none; stroke-width:2.2; stroke-linejoin:round; }}
.s-brt {{ stroke:var(--brt); fill:var(--brt); }} .s-onibus {{ stroke:var(--onibus); fill:var(--onibus); }}
.s-fantasma {{ stroke:var(--fantasma); fill:var(--fantasma); stroke-dasharray:5 4; }}
path.serie {{ fill:none; }}
figcaption {{ display:flex; flex-wrap:wrap; gap:14px; margin-top:8px; font-size:.85rem; color:var(--suave); }}
.leg::before {{ content:""; display:inline-block; width:14px; height:3px; margin-right:6px; vertical-align:middle; background:currentColor; }}
.leg.s-brt {{ color:var(--brt); }} .leg.s-onibus {{ color:var(--onibus); }} .leg.s-fantasma {{ color:var(--fantasma); }}
.barras {{ list-style:none; margin:0; padding:0; display:grid; gap:8px; }}
.barras li {{ display:grid; grid-template-columns:minmax(80px, 120px) 1fr minmax(120px, auto); gap:10px; align-items:center; font-size:.88rem; }}
.rot {{ white-space:nowrap; overflow:hidden; text-overflow:ellipsis; font-weight:600; }}
.trilho {{ background:var(--trilho); border-radius:4px; height:12px; overflow:hidden; }}
.barra {{ display:block; height:100%; background:var(--brt); border-radius:4px; }}
.val {{ color:var(--suave); font-variant-numeric:tabular-nums; text-align:right; }}
.tabela {{ overflow-x:auto; }}
table {{ border-collapse:collapse; width:100%; font-size:.85rem; font-variant-numeric:tabular-nums; }}
th, td {{ text-align:left; padding:7px 8px; border-bottom:1px solid var(--linha); white-space:nowrap; }}
th {{ color:var(--suave); font-weight:600; }}
td.erro {{ color:var(--suave); max-width:220px; overflow:hidden; text-overflow:ellipsis; }}
.metodo {{ color:var(--suave); font-size:.92rem; max-width:72ch; }}
.metodo li {{ margin-bottom:6px; }}
a {{ color:var(--brt); }}
@media (max-width:560px) {{
  .barras li {{ grid-template-columns:70px 1fr; }}
  .barras .val {{ grid-column:1 / -1; text-align:left; }}
}}
</style>
</head>
<body>
<main>
  <h1>Quando o ônibus aparece no mapa, de quanto tempo atrás é aquela posição?</h1>
  <p class="sub">Um pipeline aberto que coleta o GPS do BRT e dos ônibus municipais do Rio a cada 10 minutos,
  mede a idade de cada posição e registra quando os próprios feeds saem do ar.</p>
  <p class="meta">{n_coletas} coletas · {n_obs} observações · {n_veic} veículos · {n_linhas} linhas ·
  período {periodo} · atualizado em {gerado}</p>

  <section class="cartoes">{cartoes}</section>
  <p class="nota">* Mediana e p95 calculados sem os fantasmas, para não esconder nem inflar o atraso.</p>

  <h2>Quanto do mapa está ao vivo, coleta a coleta</h2>
  <p class="sub">Percentual de veículos do feed com posição de até 2 minutos no momento da coleta.</p>
  <div class="painel">{grafico}</div>

  <h2>Linhas do BRT com mais veículos fantasmas</h2>
  <p class="sub">Fantasma: veículo que continua no feed, mas cuja última posição tem mais de 30 minutos.
  Só entram linhas com pelo menos {min_obs} observações. Os ônibus municipais ficam de fora: o feed deles já não traz veículos sem sinal.</p>
  <div class="painel">{barras}</div>

  <h2>BRT ao vivo por hora do dia</h2>
  <div class="painel"><ol class="barras">{horas}</ol></div>

  <h2>Saúde das fontes</h2>
  <p class="sub">Toda tentativa de coleta é registrada, inclusive as que falham. É o "SLA" dos dados abertos.</p>
  <div class="painel tabela"><table>
    <thead><tr><th>Fonte</th><th>Dia</th><th>Tentativas</th><th>OK</th><th>Vazias</th><th>Erros</th>
    <th>Disponível</th><th>Latência</th><th>Descartados</th><th>Erro mais comum</th></tr></thead>
    <tbody>{linhas_saude}</tbody>
  </table></div>

  <h2>Método e limitações</h2>
  <ul class="metodo">
    <li><b>Idade do GPS</b> = horário da coleta menos o horário em que o GPS gerou a posição.
    Mede a atualização do sinal, não o atraso da viagem em relação ao horário programado.</li>
    <li><b>Faixas:</b> ao vivo até 2 min; defasado de 2 a 30 min; fantasma acima de 30 min.</li>
    <li>Registros com coordenadas fora do município, sem horário ou com horário no futuro são descartados
    e contados na tabela de saúde.</li>
    <li><b>BRT e ônibus não são comparáveis entre si.</b> O feed do BRT lista a frota toda, inclusive veículos
    parados há dias. O dos ônibus (GTFS-RT) só traz veículos em viagem e com sinal recente, então um percentual
    alto ali mostra o filtro da origem, não um GPS melhor.</li>
    <li>De 16 a 21/12/2026 a coleta rodou poucas vezes por dia, por limitação do agendador do GitHub, e só com
    dados do BRT. Os ônibus entraram em 21/12/2026, quando a coleta passou a usar o endereço novo da Prefeitura.</li>
    <li>Os horários estão em Brasília (UTC−3).</li>
    <li>Fonte: dados abertos de mobilidade da Prefeitura do Rio (<code>dados.mobilidade.rio</code>).
    Este projeto é independente e não tem relação com a Prefeitura.</li>
  </ul>
</main>
</body>
</html>
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gera o relatório estático.")
    parser.add_argument("--banco", type=Path, default=Path("data/riobus.duckdb"))
    parser.add_argument("--saida", type=Path, default=Path("site"))
    args = parser.parse_args(argv)
    print(gerar(args.banco, args.saida))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
