{#
  [Mart 이상 탐지] 월 × 시군구 × 업종 칸마다 전월 대비 이용금액 변화율이 같은 달의 다른 칸들과 얼마나 다른가

  기록: docs/notes/30_kpi_anomaly.md, 사용 안내: docs/kpi_anomaly.md
  6개월뿐이라 한 칸의 시간 흐름(z-score, 계절 모형)은 못 씀. 같은 달 안에서 칸끼리 견줌.

  1. 범위: 서울특별시, 부산광역시, 경기도의 시군구 × 업종 칸 (합성에는 17개 시도가 있어도 이 셋만)
  2. 전월 대비 변화율(%) = (이번 달 ÷ 지난달 − 1) × 100. '지난달'은 달력상 바로 전 달이라 없으면 비우고 판정에서 뺌
  3. 판정 대상(is_judged) = 지난달이 있고, 이번 달과 지난달 이용금액이 모두 최소 금액 이상인 칸
  4. 달마다 세 지역의 판정 대상 칸을 합쳐 robust z = 0.6745 × (변화율 − 중앙값) ÷ MAD
     (MAD = |변화율 − 중앙값|의 중앙값). 판정 대상이 최소 칸 수보다 적거나 MAD가 0이면 z를 비움
  5. |z| 가 기준을 넘으면 변화율이 중앙값보다 큰 쪽은 '급등', 작은 쪽은 '급락'

  기준값은 dbt 변수로 바꿀 수 있음(dbt_project.yml의 vars 또는 --vars). 이유는 설계 기록에 있음.
#}
{% set min_amount = var('anomaly_min_amount', 100000000) %}
{% set z_threshold = var('anomaly_z_threshold', 3.5) %}
{% set min_cells = var('anomaly_min_cells', 30) %}

with cells as (
    select
        spending.base_month,
        region.province,
        spending.region_key,
        spending.industry_code,
        sum(spending.amount) as amount
    from {{ ref('fct_card_spending_monthly') }} as spending
    join {{ ref('dim_region') }} as region using (region_key)
    where region.has_future_stress
    group by 1, 2, 3, 4
),

with_previous as (
    select
        current_month.*,
        previous_month.amount as prev_month_amount
    from cells as current_month
    left join cells as previous_month
        on previous_month.region_key = current_month.region_key
       and previous_month.industry_code = current_month.industry_code
       and previous_month.base_month
           = to_char(to_date(current_month.base_month::text, 'YYYYMM') - interval '1 month', 'YYYYMM')::integer
),

with_change as (
    select
        *,
        (amount::double precision / nullif(prev_month_amount, 0) - 1) * 100 as amount_change_vs_prev_month,
        coalesce(prev_month_amount >= {{ min_amount }} and amount >= {{ min_amount }}, false) as is_judged
    from with_previous
),

month_median as (
    select base_month,
           count(*) as judged_cells,
           percentile_cont(0.5) within group (order by amount_change_vs_prev_month) as median_change
    from with_change
    where is_judged
    group by 1
),

month_mad as (
    select m.base_month,
           m.judged_cells,
           m.median_change,
           percentile_cont(0.5) within group (order by abs(c.amount_change_vs_prev_month - m.median_change)) as mad
    from with_change as c
    join month_median as m using (base_month)
    where c.is_judged
    group by 1, 2, 3
),

scored as (
    select
        c.*,
        s.judged_cells,
        s.median_change,
        s.mad,
        case when c.is_judged and s.judged_cells >= {{ min_cells }} and s.mad > 0
             then 0.6745 * (c.amount_change_vs_prev_month - s.median_change) / s.mad
        end as robust_z
    from with_change as c
    left join month_mad as s using (base_month)
)

select
    base_month,
    province,
    region_key,
    industry_code,
    amount,
    prev_month_amount,
    amount_change_vs_prev_month,
    is_judged,
    judged_cells,
    median_change,
    mad,
    robust_z,
    case
        when robust_z > {{ z_threshold }} then '급등'
        when robust_z < -{{ z_threshold }} then '급락'
    end as anomaly
from scored
