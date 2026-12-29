
import argparse
import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
import json

import pandas as pd

from .lotterymb import LotteryMB
from .lotterymn import LotteryMN
from .lotterymt import LotteryMT
from .lottery_base import LotteryBase

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler("lottery.log", mode="w"),
        logging.StreamHandler()
    ]
)

logger = logging.getLogger("vietnam-lottery")


def _fetch_lottery_data(
    lottery_instance: LotteryBase,
    lottery_type: str,
    start_date: date,
    end_date: date,
    force: bool = False
) -> bool:

    logger.info(
        f"Fetching {lottery_type} from {start_date} to {end_date}"
    )

    try:
        lottery_instance.load()

        delta = (end_date - start_date).days + 1
        success_count = 0
        updated_count = 0

        for i in range(delta):
            selected_date = start_date + timedelta(days=i)

            if selected_date in lottery_instance._data and not force:
                logger.info(
                    f"Data for {lottery_type} on {selected_date} "
                    f"already exists. Skipping."
                )
                success_count += 1
                continue

            try:
                logger.info(
                    f"Fetching {lottery_type}: {selected_date}"
                )

                result = lottery_instance.fetch(selected_date)

                if result:
                    success_count += 1
                    updated_count += 1

                    logger.info(
                        f"Updated {lottery_type} for {selected_date}"
                    )
                else:
                    logger.warning(
                        f"No valid data for {lottery_type} "
                        f"on {selected_date}"
                    )

            except Exception:
                logger.exception(
                    f"Error fetching {lottery_type} "
                    f"for {selected_date}"
                )

        if success_count > 0:
            lottery_instance.generate_dataframes()
            lottery_instance.dump()
            lottery_instance.generate_and_dump_sparse_json()

            logger.info(
                f"Successfully processed {success_count}/{delta} "
                f"days of {lottery_type}"
            )

            logger.info(
                f"Actually fetched and updated: {updated_count} days"
            )

            return True

        logger.error(f"No valid {lottery_type} data fetched")
        return False

    except Exception:
        logger.exception(
            f"Error in {lottery_type} fetch process"
        )
        return False


def parse_date(date_str: str) -> date:
    try:
        return datetime.strptime(
            date_str, "%Y-%m-%d"
        ).date()

    except ValueError as e:
        raise argparse.ArgumentTypeError(
            f"Invalid date format: {e}. Use YYYY-MM-DD"
        )


def get_date_range(args: argparse.Namespace) -> tuple[date, date]:

    start_date = args.start
    end_date = args.end

    if end_date is None:
        tz = ZoneInfo("Asia/Ho_Chi_Minh")
        now = datetime.now(tz)
        end_date = now.date()

        logger.info(f"Current time in Vietnam: {now.time()}")

    if start_date is None:

        data_file = "data/xsmb.csv"

        if args.region:
            region_code = args.region.lower()
            data_file = f"data/xs{region_code}.csv"

        try:
            df = pd.read_csv(data_file)

            latest_date_str = df["date"].max()

            latest_date = datetime.strptime(
                latest_date_str, "%Y-%m-%d"
            ).date()

            if latest_date < end_date:
                start_date = latest_date + timedelta(days=1)
            else:
                start_date = end_date

        except (
            FileNotFoundError,
            pd.errors.EmptyDataError,
            KeyError
        ):
            logger.warning(
                f"Could not determine latest date from {data_file}. "
                f"Defaulting to 7 days ago."
            )

            start_date = end_date - timedelta(days=7)

    logger.info(
        f"Date range: {start_date} to {end_date}"
    )

    return start_date, end_date


if __name__ == "__main__":

    try:
        parser = argparse.ArgumentParser(
            description="Fetch lottery results for specific or all regions"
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
            "--region",
            type=str,
            choices=["MB", "MN", "MT"],
            help="Lottery region MB, MN or MT"
        )

        parser.add_argument(
            "--force",
            action="store_true",
            help="Fetch and overwrite existing dates"
        )

        args = parser.parse_args()

        start_date, end_date = get_date_range(args)

        if start_date > end_date:
            parser.error(
                "Start date cannot be after end date"
            )

        region_map = {
            "MB": ("XSMB", LotteryMB()),
            "MN": ("XSMN", LotteryMN()),
            "MT": ("XSMT", LotteryMT())
        }

        regions_to_process = (
            [args.region] if args.region
            else region_map.keys()
        )

        success = {}

        for region_code in regions_to_process:

            if region_code in region_map:

                region_name, lottery_instance = (
                    region_map[region_code]
                )

                status = _fetch_lottery_data(
                    lottery_instance,
                    region_name,
                    start_date,
                    end_date,
                    force=args.force
                )

                success[region_name] = status

        summary = []

        for region, status in success.items():

            result = "succeeded" if status else "failed"

            summary.append(
                f"{region}: {result}"
            )

        if summary:

            summary_msg = (
                "Lottery Data Fetch Summary:\n"
                + "\n".join(summary)
            )

            logger.info(summary_msg)

        else:
            logger.info("No regions were processed.")

    except Exception:
        logger.exception(
            "Critical error in lottery fetch process"
        )
