"""분석 전체에서 함께 쓰는 설정값.

왜 따로 모았나요?
    원래 노트북에서는 [202601, ..., 202606], 0.75, 3 같은 숫자가 셀마다 반복해서
    직접 적혀 있었습니다. 기준을 바꾸려면 모든 셀을 찾아 고쳐야 했고, 한 곳이라도
    빠지면 결과가 조용히 달라졌습니다. 여기 한 번만 정의하고 모든 모듈이 가져다 씁니다.
"""

from pathlib import Path

# ---------------------------------------------------------------------------
# 경로
# ---------------------------------------------------------------------------
# 이 파일 위치(src/future_stress/config.py)에서 두 단계 위가 저장소 루트입니다.
# 노트북은 "../data/raw" 같은 상대경로를 써서 실행 위치에 따라 깨졌기 때문에,
# 파일 위치를 기준으로 한 절대경로를 사용합니다.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
RAW_DATA_DIR = DATA_DIR / "raw"                         # 공모전 원본을 처음 넣어 두는 곳 (저장소에 올리지 않음)
KOSIS_RAW_DIR = RAW_DATA_DIR / "kosis"                  # KOSIS API로 받은 장래인구 원본 응답 (kosis.py)
REALTIME_DIR = DATA_DIR / "realtime" / "seoul_commercial"   # 서울 실시간 상권현황 원본 응답 (realtime_commercial.py)
REALTIME_SAMPLE_DIR = DATA_DIR / "realtime_sample"      # 샘플 키로 시험한 결과. 실제 수집 기록과 섞이지 않게 따로
OUTPUT_DIR = PROJECT_ROOT / "output"                    # 공모전 결과표와 같은 형식의 CSV
PUBLISHED_RESULTS_DIR = PROJECT_ROOT / "contest" / "results"   # 발표자료에 실린 결과 (비교 기준)

# ---------------------------------------------------------------------------
# 메달리온 아키텍처 계층 (Bronze → Silver → Gold)
# ---------------------------------------------------------------------------
# 데이터를 '얼마나 다듬어졌는가'에 따라 세 층으로 나눠 저장합니다.
# 각 층은 바로 앞 층만 읽기 때문에, 문제가 생기면 어느 층에서 생겼는지 바로 알 수 있고
# 그 층부터 다시 만들면 됩니다. 세 층 모두 원본에서 나온 데이터라 저장소에는 올리지 않습니다.
BRONZE_DIR = DATA_DIR / "bronze"   # 원본 그대로 + 적재 영수증(_manifest.json)
SILVER_DIR = DATA_DIR / "silver"   # 정제, 표준화된 데이터 (원본과 같은 단위, 집계 전)
GOLD_DIR = DATA_DIR / "gold"       # 분석 결과 (Stress, 4유형, 검증, 전략)

# 합성 데이터로 돌릴 때는 원본 결과와 섞이지 않도록 data/synthetic 아래에 따로 만듭니다.
# raw, bronze, silver, gold, output이 모두 이 폴더 안에 생기고, 시드만 같으면 언제든 다시 만들 수 있어 저장소에 올리지 않습니다.
SYNTHETIC_DIR = DATA_DIR / "synthetic"
SYNTHETIC_RAW_DIR = SYNTHETIC_DIR / "raw"
SYNTHETIC_OUTPUT_DIR = SYNTHETIC_DIR / "output"

# ---------------------------------------------------------------------------
# 분석 기간
# ---------------------------------------------------------------------------
# 현재 성장 판정(첫 달 → 마지막 달, 월별 증감)에 쓰는 개월 수. 분석 기간은 '데이터의 마지막 달부터 거꾸로 6개월'입니다.
# 새 달 원본이 오면 기간이 한 달씩 옮겨 갑니다 (예: 7월이 오면 2 ~ 7월). card_spending.analysis_months()
ANALYSIS_LENGTH = 6

# 공모전 원본의 분석 기간 (공모전 결과표, 합성 데이터의 기본 6개월). 원본의 마지막 달이 202606이라 위 규칙으로도 같은 기간이 됩니다.
ANALYSIS_MONTHS = [202601, 202602, 202603, 202604, 202605, 202606]
FIRST_MONTH = ANALYSIS_MONTHS[0]
LAST_MONTH = ANALYSIS_MONTHS[-1]

# BC카드 원본은 결제 10건 이하인 칸(시군구 × 성별 × 연령 × 업종 × 월)을 빼고 제공됩니다. 원본의 가장 작은 칸이 11건.
# 작은 칸에서 개인이 드러날 수 있어 제공처가 정한 기준으로 보고, 새 원본도 이 기준을 지키는지 검사합니다 (dbt 테스트).
MIN_CARD_PAYMENT_COUNT = 11

# 경기 유동인구 원본(외부유입 보정 검증)의 기간. 결제 분석 기간과 달리 원본이 정해진 기간이라 옮겨 가지 않습니다.
GYEONGGI_FLOW_MONTHS = [202601, 202602, 202603]


def months_ending(end_month, length=ANALYSIS_LENGTH):
    """end_month에서 거꾸로 length개월 (달력 기준으로 연속). 예: months_ending(202602, 3) → [202512, 202601, 202602]"""
    index = (end_month // 100) * 12 + (end_month % 100 - 1)
    return [(i // 12) * 100 + i % 12 + 1 for i in range(index - length + 1, index + 1)]

# 배치 월을 정할 때 쓰는 시간대. Airflow는 실행 시각을 UTC로 넘겨주는데, 한국 시간 1일 0시는 UTC로는 전날이라
# 그대로 읽으면 한 달이 어긋납니다 (orchestration.batch_month_for_run).
TIMEZONE = "Asia/Seoul"

# 서울 실시간 상권현황 수집 범위의 기본값. 20곳 × 하루 48번 = 960회 (하루 한도를 1,000회로 가정, 확인 필요).
# .env의 REALTIME_PLACE_COUNT, REALTIME_INTERVAL_MINUTES로 바꿉니다.
REALTIME_PLACE_COUNT = 20
REALTIME_INTERVAL_MINUTES = 30

# 장래인구 증감률의 기준연도와 비교연도.
# "2026년 인구 대비 2035, 2040년에 몇 % 늘거나 줄어드는가"를 계산합니다.
POPULATION_BASE_YEAR = 2026
POPULATION_TARGET_YEARS = [2030, 2035, 2040]

# Future Stress를 계산하는 연도. 발표자료는 2035와 2040을 함께 보여줍니다.
STRESS_YEARS = [2035, 2040]

# ---------------------------------------------------------------------------
# 판정 기준값
# ---------------------------------------------------------------------------
# 분석 대상 규모 기준: 업종 총이용금액이 상위 25% (= 75분위수 이상)인 지역 × 업종만 사용.
# 규모가 작은 사례는 몇 건의 결제만으로 증감률이 크게 흔들리기 때문입니다.
SIZE_TOP_PERCENT = 25

# 규모 기준을 바꿔도 결론이 유지되는지 확인할 때 쓰는 후보값 (민감도 분석).
SIZE_SENSITIVITY_TOP_PERCENTS = [20, 25, 30]

# 현재 성장 판정: 5번의 월간 변화 중 전월보다 오른 달이 이 값 이상이어야 합니다.
MIN_RISING_MONTHS = 3

# 방어형 고객 후보를 찾을 때 "같은 업종에서 이 연령대 비중이 높은 편"의 기준 (75분위수).
BENCHMARK_QUANTILE = 0.75

# 고객 구성 재조정 시뮬레이션에서 한 번에 옮길 수 있는 고객 비중의 최대치 (%p).
MAX_CUSTOMER_SHIFT_PP = 5

# 다변화 재조정 시뮬레이션의 목표 위험완화율 (%).
TARGET_MITIGATION_PERCENT = 10
