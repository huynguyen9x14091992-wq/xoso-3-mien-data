
import argparse
import logging
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from .lotterymb import LotteryMB
from .lotterymn import LotteryMN
from .lotterymt import LotteryMT

logger = logging.getLogger("vietnam-lottery")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.StreamHandler()
    ]
)


def parse_date(date_str):
    try:
        return datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        raise argparse.ArgumentTypeError(
            "Ngày phải có định dạng YYYY-MM-DD"
        )


def get_latest_saved_date(region):
    csv_file = Path("data") / f"xs{region.lower()}.csv"

    if not csv_file.exists():
        return None

    try:
        df = pd.read_csv(csv_file)

        if "date" not in df.columns or df.empty:
            return None

        dates = pd.to_datetime(df["date"], errors="coerce").dropna()

        if dates.empty:
            return None

        return dates.max().date()

    except Exception:
        logger.exception(f"Cannot read {csv_file}")
        return None


def get_earliest_saved_date(region):
    csv_file = Path("data") / f"xs{region.lower()}.csv"

    if not csv_file.exists():
        return None

    try:
        df = pd.read_csv(csv_file)

        if "date" not in df.columns or df.empty:
            return None

        dates = pd.to_datetime(df["date"], errors="coerce").dropna()

        if dates.empty:
            return None

        return dates.min().date()

    except Exception:
        logger.exception(f"Cannot read {csv_file}")
        return None


def fetch_lottery(
    lottery_instance,
    lottery_type,
    start_date,
    end_date,
    force=False
):
    logger.info(
        f"Fetching {lottery_type}: {start_date} -> {end_date}"
    )

    lottery_instance.load()

    total_days = (end_date - start_date).days + 1
    fetched = 0
    skipped = 0
    failed = 0
    failed_dates = []

    for offset in range(total_days):
        selected_date = start_date + timedelta(days=offset)

        if selected_date in lottery_instance._data and not force:
            logger.info(
                f"Already exists, skipping {selected_date}"
            )
            skipped += 1
            continue

        logger.info(f"FETCHING DATE: {selected_date}")

        try:
            result = lottery_instance.fetch(selected_date)

            if result:
                fetched += 1
                logger.info(f"SUCCESS: {selected_date}")
            else:
                failed += 1
                failed_dates.append(selected_date)
                logger.warning(f"FAILED: {selected_date}")

        except Exception:
            failed += 1
            failed_dates.append(selected_date)
            logger.exception(
                f"Fetch exception for {selected_date}"
            )

    # Save all successful results even if some dates failed.
    if fetched > 0:
        try:
            logger.info("Generating dataframes...")
            lottery_instance.generate_dataframes()

            logger.info("Saving JSON and CSV...")
            lottery_instance.dump()

            logger.info("Saving sparse JSON...")
            lottery_instance.generate_and_dump_sparse_json()

        except Exception:
            logger.exception(
                f"Failed to save data for {lottery_type}"
            )
            return False

    logger.info(
        f"{lottery_type} SUMMARY: "
        f"fetched={fetched}, skipped={skipped}, failed={failed}"
    )

    if failed_dates:
        logger.error("Failed dates:")
        for failed_date in failed_dates:
            logger.error(f"  {failed_date}")

    return failed == 0


def main():
    parser = argparse.ArgumentParser(
        description="Vietnam Lottery Data Fetcher"
    )

    parser.add_argument(
        "--region",
        choices=["MB", "MN", "MT"],
        default="MB",
        help="Lottery region: MB, MN, MT"
    )

    parser.add_argument(
        "--start",
        type=parse_date,
        help="Start date YYYY-MM-DD"
    )

    parser.add_argument(
        "--end",
        type=parse_date,
        help="End date YYYY-MM-DD"
    )

    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing dates by fetching again"
    )

    parser.add_argument(
        "--all-history",
        action="store_true",
        help="Reload all saved historical dates"
    )

    args = parser.parse_args()

    tz = ZoneInfo("Asia/Ho_Chi_Minh")
    today = datetime.now(tz).date()

    end_date = args.end or today

    if args.all_history:
        start_date = args.start or get_earliest_saved_date(args.region)

        if start_date is None:
            parser.error(
                "Cannot determine earliest saved date. "
                "Please specify --start YYYY-MM-DD"
            )

        force = True

    else:
        force = args.force

        if args.start:
            start_date = args.start

        else:
            latest = get_latest_saved_date(args.region)

            if latest and latest < end_date:
                start_date = latest + timedelta(days=1)
            elif latest:
                start_date = end_date
            else:
                start_date = end_date - timedelta(days=7)

    if start_date > end_date:
        parser.error("Start date must not be after end date")

    region_map = {
        "MB": LotteryMB,
        "MN": LotteryMN,
        "MT": LotteryMT
    }

    lottery_instance = region_map[args.region]()

    success = fetch_lottery(
        lottery_instance,
        f"XS{args.region}",
        start_date,
        end_date,
        force=force
    )

    if not success:
        logger.error(
            "Fetch completed with failed dates. "
            "Check logs before using the updated data."
        )
        sys.exit(1)

    logger.info("Fetch completed successfully.")


if __name__ == "__main__":
    main()
