{#
  [분석 쿼리 06] 시도별 업종 상위 N (보여 주기용)

  묻는 것: 가장 최근 달에 시도마다 이용금액이 큰 업종 상위 N개(기본 3개)
  쓰는 표: fct_card_spending_monthly, dim_region, dim_industry
  정답지: 없음. 보여 주기용이라 순서와 개수가 맞는지만 테스트가 확인함
  SQL 기법: ROW_NUMBER (같은 금액이면 업종 이름순으로 정해 순서가 늘 같게), 서브쿼리로 최근 달 찾기

  상위 개수는 dbt 변수 top_n으로 바꿉니다: --vars "{top_n: 5}"
#}
with by_industry as (
    select
        region.province,
        industry.industry_name,
        sum(spending.amount) as amount
    from {{ ref('fct_card_spending_monthly') }} as spending
    join {{ ref('dim_region') }} as region using (region_key)
    join {{ ref('dim_industry') }} as industry using (industry_code)
    where spending.base_month = (select max(base_month) from {{ ref('fct_card_spending_monthly') }})
    group by 1, 2
),

ranked as (
    select
        *,
        row_number() over (partition by province order by amount desc, industry_name) as rank_in_province,
        amount::double precision / sum(amount) over (partition by province) * 100      as province_amount_share
    from by_industry
)

select province, rank_in_province, industry_name, amount, province_amount_share
from ranked
where rank_in_province <= {{ var('top_n', 3) }}
order by province, rank_in_province
