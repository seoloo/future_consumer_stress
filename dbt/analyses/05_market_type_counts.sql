{#
  [분석 쿼리 05] 상권 유형별 건수

  묻는 것: 분석 대상 상권이 4유형(지속성장형, 착시성장형, 회복기회형, 구조취약형)으로 각각 몇 곳씩, 지역별로 몇 곳인가
  쓰는 표: fct_market_diagnosis(상권 진단), dim_analysis_area(시도)
  정답지: gold_market_type_counts (Gold, 서울, 부산, 경기 열). fct_market_diagnosis의 분석 대상 수와도 같아야 함
  SQL 기법: GROUP BY, CASE로 가로 펼치기

  읽기 계정(bi_reader)은 mart만 읽으므로 Gold 표 대신 mart의 진단 표에서 셉니다. 한 곳도 없는 유형은 줄이 나오지 않습니다
  (Gold는 유형 기준표에서 시작해 0으로 보임).
#}
select
    diagnosis.market_type,
    sum(case when area.province = '서울특별시' then 1 else 0 end) as seoul,
    sum(case when area.province = '부산광역시' then 1 else 0 end) as busan,
    sum(case when area.province = '경기도'     then 1 else 0 end) as gyeonggi,
    count(*)                                                      as total
from {{ ref('fct_market_diagnosis') }} as diagnosis
join {{ ref('dim_analysis_area') }} as area using (analysis_area_key)
where diagnosis.market_type is not null
group by diagnosis.market_type
order by diagnosis.market_type
