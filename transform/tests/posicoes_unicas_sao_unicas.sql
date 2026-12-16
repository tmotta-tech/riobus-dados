-- Garante a idempotência: cada (fonte, veículo, instante do GPS) aparece uma vez.
select fonte, veiculo_id, gps_em, count(*) as n
from {{ ref('int_posicoes_unicas') }}
group by all
having count(*) > 1
