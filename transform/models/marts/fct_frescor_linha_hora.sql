-- A métrica principal do projeto: idade do GPS por linha e hora do dia.
-- Fantasmas (sem sinal há mais de 30 min) ficam fora da mediana e do p95,
-- mas entram no percentual, para não esconder o problema.
select
    fonte,
    linha,
    cast(coletado_em_local as date)                              as data,
    hour(coletado_em_local)                                      as hora,
    count(distinct coleta_id)                                    as coletas,
    count(*)                                                     as observacoes,
    count(distinct veiculo_id)                                   as veiculos,
    count(distinct veiculo_id) filter (where faixa_idade = 'recente') as veiculos_ao_vivo,
    median(idade_gps_s) filter (where faixa_idade <> 'fantasma') as mediana_idade_s,
    quantile_cont(idade_gps_s, 0.95) filter (where faixa_idade <> 'fantasma') as p95_idade_s,
    round(100.0 * count(*) filter (where faixa_idade = 'fantasma') / count(*), 1) as pct_fantasma
from {{ ref('stg_posicoes') }}
where linha is not null
group by all
