-- Disponibilidade de cada feed por dia: o "SLA" dos dados abertos.
select
    fonte,
    cast(coletado_em_local as date)                              as data,
    count(*)                                                     as tentativas,
    count(*) filter (where status = 'ok')                        as ok,
    count(*) filter (where status = 'vazio')                     as vazias,
    count(*) filter (where status = 'erro')                      as erros,
    round(100.0 * count(*) filter (where status = 'ok') / count(*), 1) as pct_disponivel,
    median(duracao_ms) filter (where status = 'ok')              as mediana_latencia_ms,
    sum(recebidos)                                               as registros_recebidos,
    sum(descartados)                                             as registros_descartados,
    round(100.0 * sum(descartados) / nullif(sum(recebidos), 0), 2) as pct_descartados,
    mode(erro) filter (where status = 'erro')                    as erro_mais_comum
from {{ ref('stg_coletas') }}
group by all
