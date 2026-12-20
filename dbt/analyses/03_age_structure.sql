{#
  [분석 쿼리 03] 연령대 구성과 60대 이상 비중

  묻는 것: 시도, 달마다 이용금액이 연령대별로 어떻게 나뉘나, 그중 60대 이상은 몇 %인가
  쓰는 표: fct_card_spending_monthly, dim_region, dim_age_group(is_future_customer 표시)
  정답지: mart_kpi_monthly.age_60_plus_amount_share (% 단위, ×100)
  SQL 기법: 비율 윈도(SUM OVER 로 합계 대비 몫), FILTER(조건에 맞는 줄만 더하기)

  한 줄이 (달, 시도, 연령대)입니다. age_amount_share는 그 연령대의 몫이고,
  age_60_plus_amount_share는 같은 (달, 시도)의 모든 줄에 같은 값이 들어갑니다.
  60대 이상 결제가 한 건도 없는 달은 0으로 둡니다(정답지도 0).
#}
with by_age as (
    select
        spending.base_month,
        region.province,
        spending.age_group,
        age.is_future_customer,
        sum(spending.amount) as amount
    from {{ ref('fct_card_spending_monthly') }} as spending
    join {{ ref('dim_region') }} as region using (region_key)
    join {{ ref('dim_age_group') }} as age using (age_group)
    group by 1, 2, 3, 4
)

select
    base_month,
    province,
    age_group,
    amount,
    amount::double precision / nullif(sum(amount) over in_month, 0) * 100 as age_amount_share,
    coalesce(sum(amount) filter (where is_future_customer) over in_month, 0)::double precision
        / nullif(sum(amount) over in_month, 0) * 100                      as age_60_plus_amount_share
from by_age
window in_month as (partition by base_month, province)
