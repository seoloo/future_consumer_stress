"""서울 실시간 상권현황 수집 DAG. 기록: docs/notes/32_realtime_collection.md

    collect ─┬▶ upload        객체 저장소에 올림
             ├▶ load_log      수집 기록(누락 포함)을 PostgreSQL 표로
             └▶ check         한 곳도 못 받았으면 실패로 표시

- collect는 로컬 파일로 먼저 저장합니다. 그래서 객체 저장소나 DB가 꺼져 있어도 수집은 계속됩니다.
- 일부 장소만 실패하면 DAG는 성공이고, 실패한 장소는 수집 기록에 남습니다.
- 지난 시각은 다시 받을 수 없어 catchup을 쓰지 않습니다. 언제 실행하든 '지금' 수집 시각에 저장합니다.
"""

from datetime import datetime, timedelta

from airflow.sdk import dag, task

from future_stress.ingest import realtime_commercial

INTERVAL_MINUTES = realtime_commercial.read_interval_minutes()


@dag(
    dag_id="seoul_realtime_commercial",
    description="서울 실시간 상권현황 수집",
    schedule="0 * * * *" if INTERVAL_MINUTES == 60 else f"*/{INTERVAL_MINUTES} * * * *",
    start_date=datetime(2026, 12, 1),
    catchup=False,
    max_active_runs=1,             # 같은 파일을 두 실행이 함께 쓰지 않게
    default_args={"retries": 1, "retry_delay": timedelta(minutes=1)},
    tags=["future_stress", "realtime"],
)
def seoul_realtime_commercial():

    @task
    def collect():
        summary = realtime_commercial.collect_from_environment()
        print(summary)
        return summary

    @task
    def upload():
        return realtime_commercial.upload_from_environment()

    @task
    def load_log():
        return realtime_commercial.load_log_from_environment()

    @task(retries=0)
    def check(summary):
        if summary["success"] == 0:
            raise RuntimeError(f"{summary['slot']} 수집에서 한 곳도 받지 못했습니다: {summary['failed']}")

    collected = collect()
    collected >> [upload(), load_log()]
    check(collected)


seoul_realtime_commercial()
