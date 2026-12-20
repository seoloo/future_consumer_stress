{#
  [분석 쿼리 04] 이용금액 변화를 건수 효과와 건당 금액 효과로 나누기

  묻는 것: 전월보다 이용금액이 바뀐 것이 결제 건수가 바뀌어서인가, 건당 금액이 바뀌어서인가
  쓰는 표: fct_card_spending_monthly, dim_region
  정답지: src/future_stress/analysis/change_decomposition.py의 volume_price(시도 단위) 결과
  SQL 기법: CTE 여러 겹, LAG(달 간격 확인), 샤플리 중간값 공식

    이용금액 A = 건수 N × 건당 금액 P
    건수 효과    = ΔN × (P0 + P1) / 2
    건당 효과    = ΔP × (N0 + N1) / 2
    건수 효과 + 건당 효과 = 이용금액 변화 (정확히)

  지난달이 없는 달(첫 달, 빠진 달의 다음 달)은 만들지 않습니다. 두 달 전과 비교하지 않기 위해서입니다.
#}
with monthly as (
    select
        spending.base_month,
        region.province,
        sum(spending.amount)::double precision        as amount,
        sum(spending.payment_count)::double precision as payment_count
    from {{ ref('fct_card_spending_monthly') }} as spending
    join {{ ref('dim_region') }} as region using (region_key)
    group by 1, 2
),

with_previous_row as (
    select
        *,
        lag(base_month)    over by_province as prev_row_month,
        lag(amount)        over by_province as prev_row_amount,
        lag(payment_count) over by_province as prev_row_count
    from monthly
    window by_province as (partition by province order by base_month)
),

paired as (
    select
        base_month,
        province,
        amount,
        payment_count,
        prev_row_amount as prev_amount,
        prev_row_count  as prev_payment_count
    from with_previous_row
    where prev_row_month
          = to_char(to_date(base_month::text, 'YYYYMM') - interval '1 month', 'YYYYMM')::integer
),

with_prices as (
    select
        *,
        prev_amount / nullif(prev_payment_count, 0) as prev_price,
        amount / nullif(payment_count, 0)           as price
    from paired
)

select
    base_month,
    province,
    amount - prev_amount                                                  as change,
    (payment_count - prev_payment_count) * (prev_price + price) / 2       as count_effect,
    (price - prev_price) * (prev_payment_count + payment_count) / 2       as price_effect
from with_prices
