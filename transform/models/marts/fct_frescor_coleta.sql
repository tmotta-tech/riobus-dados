-- Para cada coleta: quantos veículos estão "ao vivo", defasados ou fantasmas.
-- Responde: "quando abro o mapa, quanto do que vejo é real?"
select
    coleta_id,
    fonte,
    coletado_em_local,
    count(*)                                                    as veiculos,
    count(*) filter (where faixa_idade = 'recente')             as recentes,
    count(*) filter (where faixa_idade = 'defasado')            as defasados,
    count(*) filter (where faixa_idade = 'fantasma')            as fantasmas,
    count(*) filter (where linha is null)                       as sem_linha,
    round(100.0 * count(*) filter (where faixa_idade = 'recente') / count(*), 1) as pct_recentes,
    median(idade_gps_s) filter (where faixa_idade <> 'fantasma') as mediana_idade_s,
    quantile_cont(idade_gps_s, 0.95) filter (where faixa_idade <> 'fantasma') as p95_idade_s
from {{ ref('stg_posicoes') }}
group by all
