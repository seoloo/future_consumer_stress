# KPI 이상 탐지 사용 안내

서울, 부산, 경기의 시군구 × 업종 칸 중 이번 달에 다른 칸보다 유난히 크게 늘거나 줄어든 칸을 찾는 표(`mart_kpi_anomaly`)의 읽는 법입니다. 왜 이렇게 만들었는지는 [설계 기록 30](notes/30_kpi_anomaly.md)에 있습니다. 아래 예시는 모두 **합성 데이터**(`synthetic_mart`)입니다.

## 어떻게 판정하나

1. 칸마다 전월 대비 이용금액 변화율(%)을 구합니다. 달력상 지난달이 없으면 비우고 판정에서 뺍니다.
2. 이번 달과 지난달 이용금액이 모두 1억 원 이상인 칸만 판정 대상입니다.
3. 달마다 세 지역의 판정 대상 칸을 합쳐 변화율의 중앙값과 MAD를 구하고, `robust z = 0.6745 × (변화율 − 중앙값) ÷ MAD`를 계산합니다.
4. `|z| > 3.5`이면 중앙값보다 큰 쪽은 `급등`, 작은 쪽은 `급락`입니다.
5. 그 달 판정 대상이 30칸 미만이거나 MAD가 0이면 z를 비웁니다.

## 열

| 열 | 뜻 |
|---|---|
| `base_month`, `province`, `region_key`, `industry_code` | 달, 시도, 시군구, 업종 코드 |
| `amount`, `prev_month_amount` | 이번 달, 달력상 지난달 이용금액(원) |
| `amount_change_vs_prev_month` | 전월 대비 증감률(%) |
| `is_judged` | 판정 대상인지 |
| `median_change`, `mad` | 그 달 판정 대상 칸의 변화율 중앙값(%), MAD(%p) |
| `robust_z` | 점수. 판정 대상이 아니면 비어 있음 |
| `anomaly` | `급등`, `급락`, 아니면 비어 있음 |

## 결과 예시 (합성 데이터)

| base_month | region_key | industry_code | 이용금액(원) | 변화율(%) | robust z | anomaly |
|---|---|---|---:|---:|---:|---|
| 202603 | 부산광역시 해운대구 | 8301 | 919,100,000 | 9.4 | 3.63 | 급등 |
| 202604 | 서울특별시 중구 | 8021 | 894,400,000 | -10.5 | -4.26 | 급락 |
| 202604 | 부산광역시 영도구 | 8003 | 571,040,000 | -9.4 | -3.81 | 급락 |
| 202606 | 경기도 수원시 팔달구 | 4020 | 2,311,890,000 | -9.6 | -3.55 | 급락 |

그 달 변화율 중앙값은 -0.3% 안팎, MAD는 1.6 ~ 1.9%p였습니다.

## 쓸 때 주의

- '다른 칸보다 튀었다'일 뿐 '평소와 다르다'가 아닙니다. 6개월뿐이라 계절성과 이상을 가를 수 없습니다.
- 모든 칸이 함께 움직인 달(연휴, 달 길이)은 잡지 않습니다. 시도 단위 변화는 `mart_kpi_monthly`로 봅니다.
- 기준값은 dbt 변수로 바꿔 볼 수 있습니다: `anomaly_min_amount`(기본 100000000), `anomaly_z_threshold`(기본 3.5), `anomaly_min_cells`(기본 30).

```powershell
docker compose run --rm dbt build --target synthetic --vars "{raw_schema: raw_synthetic, anomaly_z_threshold: 3.0}" --select mart_kpi_anomaly
```

## 테스트

```powershell
.venv\Scripts\python -m pytest -q -rs tests\test_kpi_anomaly.py
```

CI에서는 dbt build, compile 뒤에 이 파일만 따로 다시 돌립니다(앞의 pytest 때는 건너뜀).
