-- Posições normalizadas, com a idade do GPS no momento da coleta.
-- Idade = quanto tempo antes da coleta aquela posição foi gerada pelo GPS:
-- é o "atraso" do ponto que o passageiro vê no mapa.
with fonte as (
    select * from {{ source('bronze', 'posicoes') }}
)

select
    f.coleta_id,
    f.fonte,
    f.veiculo_id,
    -- Linha "0" é usada pelo feed para veículo sem serviço atribuído (garagem).
    -- O feed dos ônibus manda o route_id do GTFS; sem tradução conhecida, o código
    -- fica como está, para nenhuma linha sumir em silêncio.
    case
        when f.linha in ('0', '00', '000') then null
        when f.fonte = 'onibus' then coalesce(r.linha, f.linha)
        else f.linha
    end                                                                      as linha,
    coalesce(f.trajeto, r.nome)                                              as trajeto,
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
from fonte f
left join {{ ref('rotas_gtfs') }} r on f.fonte = 'onibus' and r.route_id = f.linha
