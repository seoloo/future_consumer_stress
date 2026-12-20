{#
  [분석 쿼리 01] 월별 전월 대비 이용금액 증감률, 윈도 함수 LAG

  묻는 것: 시도마다 이번 달 이용금액이 '달력상 바로 전 달'보다 몇 % 늘고 줄었나
  쓰는 표: fct_card_spending_monthly(결제 사실 표), dim_region(시도)
  정답지: mart_kpi_monthly.amount_change_vs_prev_month (% 단위, ×100)
  SQL 기법: LAG, 이름 붙인 윈도(WINDOW), 조건부 CASE

  함정: LAG는 '바로 앞 줄'을 가져옵니다. 중간 달이 빠지면 앞 줄이 두 달 전이라, 그대로 쓰면 두 달 사이 변화를
  전월 대비로 잘못 보입니다. 그래서 앞 줄의 달이 달력상 한 달 전인지 확인하고 아니면 비웁니다.
  amount_change_vs_prev_row는 그 확인 없이 LAG만 쓴 값으로, 틀리는 모양을 보여 주려고 남겼습니다(맞춰 볼 때 쓰지 않음).
#}
with monthly as (
    select
        spending.base_month,
        region.province,
        sum(spending.amount) as amount
    from {{ ref('fct_card_spending_monthly') }} as spending
    join {{ ref('dim_region') }} as region using (region_key)
    group by 1, 2
),

with_previous_row as (
    select
        base_month,
        province,
        amount,
        lag(base_month) over by_province as prev_row_month,
        lag(amount)     over by_province as prev_row_amount
    from monthly
    window by_province as (partition by province order by base_month)
),

with_previous_month as (
    select
        *,
        -- 202601의 한 달 전은 202512. 숫자에서 1을 빼면 해가 바뀔 때 틀리므로 날짜로 바꿔서 계산
        case
            when prev_row_month
                 = to_char(to_date(base_month::text, 'YYYYMM') - interval '1 month', 'YYYYMM')::integer
            then prev_row_amount
        end as prev_month_amount
    from with_previous_row
)

select
    base_month,
    province,
    amount,
    prev_month_amount,
    (amount::double precision / nullif(prev_month_amount, 0) - 1) * 100 as amount_change_vs_prev_month,
    (amount::double precision / nullif(prev_row_amount, 0) - 1) * 100    as amount_change_vs_prev_row
from with_previous_month
