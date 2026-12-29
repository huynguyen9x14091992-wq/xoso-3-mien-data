import argparse
import logging
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from lotterymb import LotteryMB
from lotterymn import LotteryMN
from lotterymt import LotteryMT


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"

MAX_RETRIES = 3
RETRY_DELAYS = [2, 4, 8]


def get_lottery(region):
    if region == "MB":
        return LotteryMB()
    elif region == "MN":
        return LotteryMN()
    elif region == "MT":
        return LotteryMT()
    else:
        raise ValueError(f"Region không hợp lệ: {region}")


def get_failed_file(region):
    return DATA_DIR / f"failed-xs{region.lower()}.csv"


def save_failed_dates(region, failed_dates):
    path = get_failed_file(region)

    if not failed_dates:
        if path.exists():
            path.unlink()
        logger.info("Không còn ngày lỗi.")
        return

    df = pd.DataFrame({
        "date": sorted(set(str(d) for d in failed_dates))
    })

    df.to_csv(path, index=False)
    logger.warning("Đã lưu %s ngày lỗi vào %s", len(df), path)


def load_failed_dates(region):
    path = get_failed_file(region)

    if not path.exists():
        logger.warning("Không tìm thấy file ngày lỗi: %s", path)
        return []

    try:
        df = pd.read_csv(path)

        if "date" not in df.columns:
            logger.error("File ngày lỗi không có cột date.")
            return []

        return [
            datetime.strptime(str(d), "%Y-%m-%d").date()
            for d in df["date"].dropna()
        ]

    except Exception as exc:
        logger.error("Không đọc được file ngày lỗi: %s", exc)
        return []


def fetch_date_with_retry(lottery, current_date):
    for attempt in range(MAX_RETRIES + 1):
        try:
            logger.info(
                "Đang tải %s - lần thử %s/%s",
                current_date,
                attempt + 1,
                MAX_RETRIES + 1
            )

            result = lottery.fetch(current_date)

            if result is not None:
                return True

            logger.warning(
                "Dữ liệu ngày %s trả về None",
                current_date
            )

        except Exception:
            logger.exception(
                "Lỗi tải dữ liệu ngày %s",
                current_date
            )

        if attempt < MAX_RETRIES:
            delay = RETRY_DELAYS[attempt]
            logger.info("Chờ %s giây rồi thử lại...", delay)
            time.sleep(delay)

    logger.error("Thất bại sau %s lần thử: %s",
                 MAX_RETRIES + 1, current_date)

    return False


def fetch_lottery(
    region,
    start_date,
    end_date,
    force=False
):
    lottery = get_lottery(region)

    logger.info("Đang load dữ liệu cũ...")

    # Nếu load lỗi thì dừng ngay, không tiếp tục ghi dữ liệu.
    lottery.load()

    failed_dates = []
    fetched_count = 0

    current_date = start_date

    while current_date <= end_date:

        date_key = current_date.strftime("%Y-%m-%d")

        if date_key in lottery._data and not force:
            logger.info("Đã có dữ liệu %s, bỏ qua.", date_key)
            current_date += timedelta(days=1)
            continue

        success = fetch_date_with_retry(
            lottery,
            current_date
        )

        if success:
            fetched_count += 1
        else:
            failed_dates.append(date_key)

        current_date += timedelta(days=1)

    # Chỉ dump khi đã load dữ liệu thành công.
    # Nếu có ngày lỗi, vẫn lưu các ngày tải được.
    if fetched_count > 0:
        logger.info("Đang lưu dữ liệu...")
        lottery.dump()

    save_failed_dates(region, failed_dates)

    logger.info("Hoàn thành.")
    logger.info("Tải thành công: %s", fetched_count)
    logger.info("Ngày lỗi: %s", len(failed_dates))

    return len(failed_dates) == 0


def main():
    parser = argparse.ArgumentParser(
        description="Fetch lottery data"
    )

    parser.add_argument(
        "--region",
        choices=["MB", "MN", "MT"],
        default="MB"
    )

    parser.add_argument(
        "--start",
        type=str
    )

    parser.add_argument(
        "--end",
        type=str
    )

    parser.add_argument(
        "--force",
        action="store_true"
    )

    parser.add_argument(
        "--all-history",
        action="store_true"
    )

    parser.add_argument(
        "--retry-failed",
        action="store_true"
    )

    args = parser.parse_args()

    vn_today = datetime.now(
        ZoneInfo("Asia/Ho_Chi_Minh")
    ).date()

    if args.retry_failed:
        failed_dates = load_failed_dates(args.region)

        if not failed_dates:
            logger.info("Không có ngày lỗi để tải lại.")
            return

        start_date = min(failed_dates)
        end_date = max(failed_dates)

        logger.info(
            "Đang tải lại danh sách lỗi từ %s đến %s",
            start_date,
            end_date
        )

        success = fetch_lottery(
            args.region,
            start_date,
            end_date,
            force=True
        )

        if not success:
            sys.exit(1)

        return

    if args.start:
        start_date = datetime.strptime(
            args.start,
            "%Y-%m-%d"
        ).date()
    else:
        start_date = vn_today

    if args.end:
        end_date = datetime.strptime(
            args.end,
            "%Y-%m-%d"
        ).date()
    else:
        end_date = vn_today

    if args.all_history:
        lottery = get_lottery(args.region)
        lottery.load()

        if lottery._data:
            start_date = min(
                datetime.strptime(
                    str(d), "%Y-%m-%d"
                ).date()
                for d in lottery._data.keys()
            )
        else:
            start_date = date(2006, 1, 1)

        force = True
    else:
        force = args.force

    if start_date > end_date:
        logger.error("Ngày bắt đầu lớn hơn ngày kết thúc.")
        sys.exit(1)

    success = fetch_lottery(
        args.region,
        start_date,
        end_date,
        force=force
    )

    if not success:
        sys.exit(1)


if __name__ == "__main__":
    main()
