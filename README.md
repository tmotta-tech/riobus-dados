# RioBus Dados

[![CI](https://github.com/tmotta-tech/riobus-dados/actions/workflows/ci.yml/badge.svg)](https://github.com/tmotta-tech/riobus-dados/actions/workflows/ci.yml)
[![Coleta](https://github.com/tmotta-tech/riobus-dados/actions/workflows/coleta.yml/badge.svg)](https://github.com/tmotta-tech/riobus-dados/actions/workflows/coleta.yml)

> **Quando o ônibus aparece no mapa, de quanto tempo atrás é aquela posição?**

Pipeline de dados aberto que coleta o GPS do BRT e dos ônibus municipais do Rio de Janeiro a cada 10 minutos, mede a idade de cada posição e registra quando os próprios feeds da Prefeitura saem do ar. Roda inteiro de graça, sem servidor: GitHub Actions, Parquet, DuckDB e dbt.

**Relatório ao vivo:** https://tmotta-tech.github.io/riobus-dados/

Nasceu do [RioBus RJ](https://github.com/tmotta-tech/riobus-rj-app), um app Android que mostra os ônibus em tempo real. Construindo o app, ficou claro que o problema mais interessante não era o mapa, e sim a qualidade dos dados por trás dele.

---

## Arquitetura

```mermaid
flowchart LR
    subgraph Fontes["Dados abertos da Prefeitura"]
        BRT["/gps/brt"]
        SPPO["/gps/sppo"]
    end
    subgraph Coleta["GitHub Actions · a cada 10 min"]
        C["coleta.py<br/>download com retry<br/>parsing defensivo<br/>validação"]
    end
    subgraph Bronze["branch dados · Parquet"]
        P["bronze/posicoes<br/>fonte= / data="]
        K["bronze/coletas<br/>status de cada tentativa"]
    end
    subgraph DBT["dbt + DuckDB · a cada 3 h"]
        S["silver<br/>stg_posicoes · stg_coletas<br/>int_posicoes_unicas"]
        G["gold<br/>fct_frescor_linha_hora<br/>fct_frescor_coleta<br/>fct_saude_fontes · dim_linhas"]
    end
    R["Relatório estático<br/>GitHub Pages"]

    BRT --> C
    SPPO --> C
    C --> P
    C --> K
    P --> S
    K --> S
    S --> G
    G --> R
```

| Camada | O que tem | Onde |
|---|---|---|
| **Bronze** | Um Parquet por coleta, imutável. Toda tentativa grava uma linha em `coletas`, inclusive as que falham | [`src/riobus_dados/coleta.py`](src/riobus_dados/coleta.py) |
| **Silver** | Posições normalizadas com a idade do GPS e a faixa (`recente`, `defasado`, `fantasma`); deduplicação por veículo e instante | [`transform/models/staging`](transform/models/staging), [`intermediate`](transform/models/intermediate) |
| **Gold** | Métricas prontas para o relatório | [`transform/models/marts`](transform/models/marts) |

## O que os dados abertos têm de "sujo" (e como o pipeline trata)

| Problema real nos feeds | Tratamento |
|---|---|
| Lixo antes do JSON (BOM, texto do servidor) | `extrair_json` procura o primeiro `{` ou `[` |
| Vírgula decimal: `"-22,87"` | `para_float` aceita os dois formatos |
| Epoch em milissegundos enviado como texto | `para_datetime` aceita número ou texto, em segundos ou ms |
| ISO com `Z` no fim, mas no horário de Brasília | O `Z` é ignorado e o horário é tratado como UTC−3 |
| Coordenadas zeradas ou fora do município | Descartadas e contadas por motivo |
| O mesmo ônibus repetido várias vezes na mesma resposta (SPPO) | Fica só a posição mais recente de cada veículo |
| Veículos sem linha (código `0`) | Viram `null` na camada silver e ficam fora dos rankings |
| Resposta gzip sem cabeçalho avisando | Detecção pelos *magic bytes* |
| Feed fora do ar | A coleta não quebra: grava `status = erro` com o código HTTP |

Tudo isso está coberto por testes em [`tests/`](tests).

## Métricas

| Métrica | Definição |
|---|---|
| **Idade do GPS** | Horário da coleta menos o horário em que o GPS gerou a posição |
| **Ao vivo** | Idade de até 2 minutos |
| **Defasado** | De 2 a 30 minutos |
| **Fantasma** | Mais de 30 minutos: o veículo continua no feed, mas parou de transmitir |
| **Mediana e p95** | Calculados sem os fantasmas, para não inflar o atraso. Os fantasmas aparecem num percentual à parte |
| **Disponibilidade da fonte** | Coletas com `status = ok` ÷ tentativas |

Os limites ficam em [`transform/dbt_project.yml`](transform/dbt_project.yml) (`vars`), num lugar só.

> A idade do GPS mede a **atualização do sinal**, não o atraso da viagem em relação ao horário programado.

## Qualidade e testes

- **Testes unitários (pytest):** parsers, coleta com fonte fora do ar, timeout, resposta vazia e compactação.
- **Testes de dados (dbt):** `not_null`, `unique`, `accepted_values` e testes próprios:
  - [`posicoes_unicas_sao_unicas`](transform/tests/posicoes_unicas_sao_unicas.sql): garante a idempotência. Recarregar o mesmo arquivo não muda nenhum número.
  - [`coletas_sem_posicoes_orfas`](transform/tests/coletas_sem_posicoes_orfas.sql): toda posição vem de uma coleta registrada.
  - [`percentuais_no_intervalo`](transform/tests/percentuais_no_intervalo.sql): recentes + defasados + fantasmas = total.
- **CI:** lint (ruff), testes e `dbt build` sobre uma amostra a cada push.

## Decisões de projeto

- **Por que DuckDB e não um banco ligado 24 h?** O GitHub Actions não mantém um processo entre execuções. Parquet versionado num branch + DuckDB dentro do job custa zero e o SQL é praticamente o mesmo do PostgreSQL.
- **Por que um branch `dados` e não a `main`?** O código fica limpo e o histórico dos dados pode ser reescrito sem afetar o código.
- **Arquivos pequenos:** cada coleta gera ~25 KB. Depois que o dia acaba, [`compactar.py`](src/riobus_dados/compactar.py) junta tudo num Parquet ordenado e o branch `dados` é reescrito num único commit, para o repositório não crescer com o histórico.
- **Gravação atômica:** todo Parquet é escrito num `.tmp` e renomeado. Um arquivo nunca fica pela metade.

## Como rodar localmente

```bash
python -m venv .venv
.venv/Scripts/activate            # Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"

python -m riobus_dados.coleta --saida data                         # uma coleta real
dbt build --project-dir transform --profiles-dir transform         # silver + gold + testes
python -m riobus_dados.relatorio --banco data/riobus.duckdb --saida site
```

Sem internet: `python scripts/gerar_amostra.py amostra` e `RIOBUS_DADOS=amostra` no dbt.

## Próximos passos

- [ ] Chuva × atualização do GPS (dados do Alerta Rio)
- [ ] Alvo PostgreSQL no dbt, com índices e `EXPLAIN ANALYZE` para a consulta "última posição de cada veículo"
- [ ] Benchmark Pandas × Polars × DuckDB com os dados acumulados
- [ ] Teste de falha: interromper uma carga no meio e provar a recuperação

## Stack

`Python` `DuckDB` `dbt` `Parquet` `PyArrow` `SQL` `GitHub Actions` `pytest` `ruff`

## Fonte dos dados

Dados abertos de mobilidade da Prefeitura do Rio de Janeiro (`dados.mobilidade.rio`). Projeto pessoal e independente, sem relação com a Prefeitura.

Licença MIT.
