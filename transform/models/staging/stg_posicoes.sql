-- Posições normalizadas, com a idade do GPS no momento da coleta.
-- Idade = quanto tempo antes da coleta aquela posição foi gerada pelo GPS:
-- é o "atraso" do ponto que o passageiro vê no mapa.
with fonte as (
    select * from {{ source('bronze', 'posicoes') }}
)

select
    coleta_id,
    fonte,
    veiculo_id,
    -- Linha "0" é usada pelo feed para veículo sem serviço atribuído (garagem).
    case when linha in ('0', '00', '000') then null else linha end           as linha,
    trajeto,
    sentido,
    latitude,
    longitude,
    velocidade_kmh,
    coletado_em,
    gps_em,
    (coletado_em at time zone 'America/Sao_Paulo')                           as coletado_em_local,
    greatest(epoch(coletado_em) - epoch(gps_em), 0)::integer                 as idade_gps_s,
    case
        when epoch(coletado_em) - epoch(gps_em) <= {{ var('idade_recente_s') }} then 'recente'
        when epoch(coletado_em) - epoch(gps_em) <= {{ var('idade_fantasma_s') }} then 'defasado'
        else 'fantasma'
    end                                                                      as faixa_idade
from fonte
