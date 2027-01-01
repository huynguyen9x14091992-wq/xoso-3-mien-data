
import argparse
import logging
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

try:
    from .lotterymb import LotteryMB
    from .lotterymn import LotteryMN
    from .lotterymt import LotteryMT
except ImportError:
    from lotterymb import LotteryMB
    from lotterymn import LotteryMN
    from lotterymt import LotteryMT


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

logger = logging.getLogger("vietnam-lottery")

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"

MAX_RETRIES = 2
RETRY_DELAYS = [3, 6]

# Public, daily-updated XSMB archive (MIT-licensed project; raw results
# collected from Minh Ngoc). One bulk download replaces thousands of slow
# per-day page requests for historical backfills.
XSMB_ARCHIVE_URL = (
    "https://raw.githubusercontent.com/khiemdoan/"
    "vietnam-lottery-xsmb-analysis/refs/heads/main/data/xsmb.csv"
)


def load_xsmb_archive(lottery, dates, force=False):
    """Load requested XSMB draws from the public full-history CSV archive.

    Return requested dates covered by the archive, including non-draw days.
    Those dates are known to have no row in the source and should not be
    retried against the slower HTML scraper.
    """
    requested = sorted(set(normalize_date(d) for d in dates))
    if not requested:
        return set()

    try:
        archive = pd.read_csv(XSMB_ARCHIVE_URL)
        if "date" not in archive.columns:
            raise ValueError("XSMB archive is missing its date column")

        archive["date"] = pd.to_datetime(
            archive["date"], errors="coerce"
        ).dt.date
        archive = archive.dropna(subset=["date"])
        archive = archive[
            (archive["date"] >= requested[0])
            & (archive["date"] <= requested[-1])
        ]

        expected_columns = set(lottery._ResultModel.model_fields) - {"date"}
        missing_columns = expected_columns - set(archive.columns)
        if missing_columns:
            raise ValueError(
                f"XSMB archive is missing columns: {sorted(missing_columns)}"
            )

        requested_set = set(requested)
        latest_requested = requested[-1]
        loaded = 0
        for record in archive.to_dict(orient="records"):
            draw_date = record.pop("date")
            if draw_date not in requested_set:
                continue
            if (
                draw_date in lottery._data
                and not force
                and draw_date != latest_requested
            ):
                continue

            values = {
                name: int(record[name])
                for name in expected_columns
            }
            lottery._data[draw_date] = lottery._ResultModel(
                date=draw_date, **values
            )
            loaded += 1

        covered = {
            d for d in requested
            if archive["date"].min() <= d <= archive["date"].max()
        } if not archive.empty else set()

        logger.info(
            "Loaded %s XSMB draw(s) from archive; archive covers %s requested date(s)",
            loaded,
            len(covered),
        )
        return covered

    except Exception:
        logger.exception(
            "Could not load the public XSMB archive; falling back to the HTML scraper."
        )
        return set()


def get_lottery(region):
    if region == "MB":
        return LotteryMB()
    elif region == "MN":
        return LotteryMN()
    elif region == "MT":
        return LotteryMT()

    raise ValueError(f"Region không hợp lệ: {region}")


def normalize_date(value):
    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()


def get_existing_dates(lottery):
    existing_dates = set()

    for key in lottery._data.keys():
        try:
            existing_dates.add(normalize_date(key))
        except (ValueError, TypeError):
            logger.warning(
                "Bỏ qua khóa ngày không hợp lệ: %s",
                key
            )

    return existing_dates


def get_failed_file(region):
    return DATA_DIR / f"failed-xs{region.lower()}.csv"


def save_failed_dates(region, failed_dates):
    path = get_failed_file(region)
    path.parent.mkdir(parents=True, exist_ok=True)

    if not failed_dates:
        if path.exists():
            path.unlink()

        logger.info("Không còn ngày lỗi.")
        return

    df = pd.DataFrame({
        "date": sorted(set(str(d) for d in failed_dates))
    })

    df.to_csv(path, index=False)

    logger.warning(
        "Đã lưu %s ngày lỗi vào %s",
        len(df),
        path
    )


def load_failed_dates(region):
    path = get_failed_file(region)

    if not path.exists():
        logger.warning(
            "Không tìm thấy file ngày lỗi: %s",
            path
        )
        return []

    try:
        df = pd.read_csv(path)

        if "date" not in df.columns:
            logger.error(
                "File ngày lỗi không có cột date."
            )
            return []

        return sorted(set(
            normalize_date(value)
            for value in df["date"].dropna()
        ))

    except Exception:
        logger.exception(
            "Không đọc được file ngày lỗi."
        )
        return []


def fetch_date_with_retry(
    lottery,
    current_date,
    region
):
    # LotteryMB đã có retry HTTP và retry parse bên trong fetch().
    # Tránh retry lồng nhau gây tăng thời gian chạy lịch sử.
    max_retries = (
        0 if region == "MB"
        else MAX_RETRIES
    )

    for attempt in range(max_retries + 1):
        try:
            logger.info(
                "Đang tải %s - lần thử %s/%s",
                current_date,
                attempt + 1,
                max_retries + 1
            )

            result = lottery.fetch(current_date)

            if result:
                logger.info(
                    "Tải dữ liệu thành công: %s",
                    current_date
                )
                return True

            logger.warning(
                "Dữ liệu ngày %s trả về rỗng hoặc thất bại",
                current_date
            )

        except Exception:
            logger.exception(
                "Lỗi tải dữ liệu ngày %s",
                current_date
            )

        if attempt < max_retries:
            delay = RETRY_DELAYS[attempt]

            logger.info(
                "Chờ %s giây rồi thử lại...",
                delay
            )

            time.sleep(delay)

    logger.error(
        "Thất bại khi tải ngày %s",
        current_date
    )

    return False


def fetch_lottery(region, dates, force=False):
    lottery = get_lottery(region)

    logger.info("Đang load dữ liệu cũ...")
    lottery.load()

    existing_dates = get_existing_dates(lottery)

    failed_dates = []
    fetched_count = 0

    dates = sorted(
        set(normalize_date(d) for d in dates)
    )

    if not dates:
        logger.warning("Không có ngày cần tải.")
        return True

    archive_covered_dates = set()
    if region == "MB":
        dates_before_archive = set(existing_dates)
        archive_covered_dates = load_xsmb_archive(
            lottery, dates, force=force
        )
        existing_dates = get_existing_dates(lottery)
        # The archive may refresh the most recent existing draw too; force
        # an output rebuild whenever it covers requested dates.
        fetched_count += len(archive_covered_dates)

    vn_now = datetime.now(ZoneInfo("Asia/Ho_Chi_Minh"))
    vn_today = vn_now.date()

    # The archive can lag behind the live results. After the draw, fall
    # back to the HTML scraper for any date the archive has not covered.
    # Before the draw, leave today's placeholders for the next run.
    pending_today_dates = {
        d for d in dates
        if region == "MB"
        and d not in archive_covered_dates
        and (
            d > vn_today
            or (d == vn_today and (vn_now.hour, vn_now.minute) < (18, 35))
        )
    }

    # Ngày cuối cùng trong đợt chạy được tải lại
    # để cập nhật kết quả mới nhất nếu JSON đã có ngày đó.
    latest_requested_date = dates[-1]

    for current_date in dates:

        if current_date in pending_today_dates:
            logger.info(
                "Chưa đến giờ lấy kết quả XSMB ngày %s; "
                "bỏ qua cho đến lần chạy sau.",
                current_date
            )
            continue

        if current_date in archive_covered_dates:
            if current_date in existing_dates:
                logger.info(
                    "Đã có dữ liệu %s trong archive XSMB, bỏ qua scraper.",
                    current_date
                )
            # The archive is authoritative for its date range. Dates without
            # a row are non-draw days, so they are not recorded as failures.
            continue

        should_refetch_latest = (
            current_date == latest_requested_date
            and current_date in existing_dates
        )

        if (
            current_date in existing_dates
            and not force
            and not should_refetch_latest
        ):
            logger.info(
                "Đã có dữ liệu %s, bỏ qua.",
                current_date
            )
            continue

        if should_refetch_latest:
            logger.info(
                "Ngày mới nhất %s đã có trong JSON, "
                "tải lại để cập nhật kết quả.",
                current_date
            )

        success = fetch_date_with_retry(
            lottery,
            current_date,
            region
        )

        if success:
            fetched_count += 1
            existing_dates.add(current_date)
        else:
            failed_dates.append(current_date)

    if fetched_count > 0:
        logger.info(
            "Tải thành công %s ngày.",
            fetched_count
        )

        logger.info(
            "Đang tạo lại DataFrame từ dữ liệu mới..."
        )

        lottery.generate_dataframes()

        logger.info(
            "Đang lưu JSON và CSV..."
        )

        lottery.dump()

        logger.info(
            "Đang lưu sparse JSON..."
        )

        lottery.generate_and_dump_sparse_json()

        logger.info(
            "Đã hoàn tất cập nhật dữ liệu."
        )

    else:
        logger.warning(
            "Không có ngày nào tải thành công. "
            "Không ghi đè dữ liệu hiện tại."
        )

    save_failed_dates(region, failed_dates)

    logger.info("Hoàn thành.")
    logger.info(
        "Tải thành công: %s",
        fetched_count
    )
    logger.info(
        "Ngày lỗi: %s",
        len(failed_dates)
    )

    return len(failed_dates) == 0


def date_range(start_date, end_date):
    current_date = start_date

    while current_date <= end_date:
        yield current_date
        current_date += timedelta(days=1)


def main():
    parser = argparse.ArgumentParser(
        description="Fetch lottery data"
    )

    parser.add_argument(
        "--region",
        choices=["MB", "MN", "MT"],
        default="MB"
    )

    parser.add_argument("--start", type=str)
    parser.add_argument("--end", type=str)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--all-history", action="store_true")
    parser.add_argument("--retry-failed", action="store_true")

    args = parser.parse_args()

    vn_today = datetime.now(
        ZoneInfo("Asia/Ho_Chi_Minh")
    ).date()

    if args.retry_failed:
        failed_dates = load_failed_dates(
            args.region
        )

        if not failed_dates:
            logger.info(
                "Không có ngày lỗi để tải lại."
            )
            return

        success = fetch_lottery(
            args.region,
            failed_dates,
            force=True
        )

        if not success:
            sys.exit(1)

        return

    start_date = (
        datetime.strptime(
            args.start,
            "%Y-%m-%d"
        ).date()
        if args.start
        else vn_today
    )

    end_date = (
        datetime.strptime(
            args.end,
            "%Y-%m-%d"
        ).date()
        if args.end
        else vn_today
    )

    if args.all_history:
        lottery = get_lottery(args.region)
        lottery.load()

        existing_dates = get_existing_dates(
            lottery
        )

        if existing_dates:
            start_date = min(existing_dates)
        else:
            start_date = date(2006, 1, 1)

        force = True

    else:
        force = args.force

    if start_date > end_date:
        logger.error(
            "Ngày bắt đầu lớn hơn ngày kết thúc."
        )
        sys.exit(1)

    success = fetch_lottery(
        args.region,
        date_range(start_date, end_date),
        force=force
    )

    if not success:
        sys.exit(1)


if __name__ == "__main__":
    main()
