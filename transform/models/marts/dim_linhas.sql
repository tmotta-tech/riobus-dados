-- Catálogo de linhas observadas, com o trajeto mais frequente como descrição.
select
    fonte,
    linha,
    mode(trajeto)                       as trajeto_principal,
    count(distinct veiculo_id)          as veiculos_observados,
    min(coletado_em_local)              as primeira_vez,
    max(coletado_em_local)              as ultima_vez
from {{ ref('stg_posicoes') }}
where linha is not null
group by all
