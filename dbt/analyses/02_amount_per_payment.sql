{#
  [분석 쿼리 02] 건당 이용금액, 합계끼리 나누기

  묻는 것: 시도마다 한 달 동안 결제 한 건에 평균 얼마를 썼나
  쓰는 표: fct_card_spending_monthly, dim_region
  정답지: mart_kpi_monthly.amount_per_payment (원)
  SQL 기법: SUM ÷ SUM, NULLIF로 0 나누기 막기

  함정: 칸(지역 × 업종 × 연령대 × 성별)마다 건당 금액을 구해 평균 내면 결제가 적은 칸도 같은 무게를 갖게 되어 틀립니다.
  avg_of_cell_ratios가 그 틀린 값입니다(맞춰 볼 때 쓰지 않고, 둘이 얼마나 다른지 보여 주려고 남김).
#}
select
    spending.base_month,
    region.province,
    sum(spending.amount)                                                  as amount,
    sum(spending.payment_count)                                           as payment_count,
    sum(spending.amount)::double precision / nullif(sum(spending.payment_count), 0)
                                                                          as amount_per_payment,
    avg(spending.amount::double precision / nullif(spending.payment_count, 0))
                                                                          as avg_of_cell_ratios
from {{ ref('fct_card_spending_monthly') }} as spending
join {{ ref('dim_region') }} as region using (region_key)
group by 1, 2
