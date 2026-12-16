-- Uma posição de GPS aparece em várias coletas seguidas quando o veículo para
-- de transmitir (o feed repete o último ponto). Aqui cada ponto conta uma vez.
-- É isso que torna o pipeline idempotente: recarregar o mesmo arquivo
-- não muda nenhum número.
select *
from {{ ref('stg_posicoes') }}
qualify row_number() over (
    partition by fonte, veiculo_id, gps_em
    order by coletado_em
) = 1
