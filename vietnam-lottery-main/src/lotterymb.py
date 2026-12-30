
import logging
import re
import time
from datetime import date

import pandas as pd
from bs4 import BeautifulSoup

from .lottery_base import LotteryBase
from .models.lottery_mb import ResultMB, ResultMBList

logger = logging.getLogger("vietnam-lottery")


class LotteryMB(LotteryBase):
    MAX_RETRIES = 3
    RETRY_DELAYS = [2, 4, 8]

    def __init__(self) -> None:
        super().__init__("xsmb", ResultMB, ResultMBList)

    def fetch(self, selected_date: date) -> ResultMB | None:
        url = f"https://xoso.com.vn/xsmb-{selected_date:%d-%m-%Y}.html"

        for attempt in range(self.MAX_RETRIES + 1):
            logger.info(
                f"Fetching URL: {url}, "
                f"attempt {attempt + 1}/{self.MAX_RETRIES + 1}"
            )

            try:
                resp = self._http.get(url, timeout=(10, 30))

                logger.info(f"Response status: {resp.status_code}")

                if resp.status_code != 200:
                    raise ValueError(
                        f"Failed to fetch URL {url}, "
                        f"status code: {resp.status_code}"
                    )

                soup = BeautifulSoup(resp.text, "lxml")
                table = soup.find("table", class_="table-result")

                if not table:
                    raise ValueError("Could not find result table")

                prizes = {}

                expected = {
                    "ĐB": (1, 5),
                    "1": (1, 5),
                    "2": (2, 5),
                    "3": (6, 5),
                    "4": (4, 4),
                    "5": (6, 4),
                    "6": (3, 3),
                    "7": (4, 2),
                }

                for row in table.find_all("tr"):
                    cells = row.find_all(["td", "th"])

                    if len(cells) != 2:
                        continue

                    prize_type = cells[0].get_text(strip=True)
                    numbers = cells[1].get_text(" ", strip=True)

                    logger.info(
                        f"XSMB {selected_date} prize={prize_type} "
                        f"raw={numbers}"
                    )

                    if prize_type not in expected:
                        continue

                    if "..." in numbers:
                        raise ValueError(
                            f"Incomplete data for {selected_date}: "
                            f"{prize_type} = {numbers}"
                        )

                    number_list = re.findall(r"\d+", numbers)
                    expected_count, expected_length = expected[prize_type]

                    if len(number_list) != expected_count or any(
                        len(n) != expected_length for n in number_list
                    ):
                        raise ValueError(
                            f"Invalid prize {prize_type}: {numbers}"
                        )

                    if prize_type == "ĐB":
                        prizes["special"] = int(number_list[0])

                    elif prize_type == "1":
                        prizes["prize1"] = int(number_list[0])

                    elif prize_type == "2":
                        prizes["prize2_1"] = int(number_list[0])
                        prizes["prize2_2"] = int(number_list[1])

                    else:
                        for i, num in enumerate(number_list, 1):
                            prizes[f"prize{prize_type}_{i}"] = int(num)

                required_keys = [
                    "special",
                    "prize1",
                    "prize2_1",
                    "prize2_2",
                    "prize3_1",
                    "prize3_2",
                    "prize3_3",
                    "prize3_4",
                    "prize3_5",
                    "prize3_6",
                    "prize4_1",
                    "prize4_2",
                    "prize4_3",
                    "prize4_4",
                    "prize5_1",
                    "prize5_2",
                    "prize5_3",
                    "prize5_4",
                    "prize5_5",
                    "prize5_6",
                    "prize6_1",
                    "prize6_2",
                    "prize6_3",
                    "prize7_1",
                    "prize7_2",
                    "prize7_3",
                    "prize7_4",
                ]

                missing_keys = [
                    key for key in required_keys if key not in prizes
                ]

                if missing_keys:
                    raise ValueError(
                        f"Missing data for {selected_date}: {missing_keys}"
                    )

                result = ResultMB(
                    date=selected_date,
                    **prizes,
                )

                self._data[result.date] = result

                logger.info(
                    f"Successfully fetched XSMB {selected_date}"
                )

                return result

            except Exception:
                logger.exception(
                    f"Error fetching XSMB for {selected_date}, "
                    f"attempt {attempt + 1}/{self.MAX_RETRIES + 1}"
                )

                if attempt < self.MAX_RETRIES:
                    delay = self.RETRY_DELAYS[attempt]

                    logger.warning(
                        f"Retrying {selected_date} after {delay} seconds"
                    )

                    time.sleep(delay)

        logger.error(
            f"Failed to fetch XSMB {selected_date} "
            f"after {self.MAX_RETRIES + 1} attempts"
        )

        return None

    def generate_dataframes(self) -> None:
        if not self._data:
            logger.info("No data to generate dataframes")
            return

        records = [
            d.model_dump()
            for d in sorted(self._data.values(), key=lambda item: item.date)
        ]

        self._raw_data = pd.DataFrame(records)
        self._raw_data["date"] = pd.to_datetime(
            self._raw_data["date"]
        )

        numeric_columns = self._raw_data.columns.difference(["date"])

        self._raw_data[numeric_columns] = (
            self._raw_data[numeric_columns].astype("int64")
        )

        self._2_digits_data = self._raw_data.copy()

        self._2_digits_data[numeric_columns] = (
            self._2_digits_data[numeric_columns]
            .apply(lambda x: x % 100)
        )

        sparse_records = []

        for record in records:
            sparse_record = {
                "date": record["date"],
                **{str(i): 0 for i in range(100)}
            }

            all_numbers = [
                value for key, value in record.items()
                if key != "date"
            ]

            for number in all_numbers:
                last_two_digits = number % 100
                sparse_record[str(last_two_digits)] += 1

            sparse_records.append(sparse_record)

        self._sparse_data = pd.DataFrame(sparse_records)

        self._sparse_data["date"] = pd.to_datetime(
            self._sparse_data["date"]
        )

        column_names = ["date"] + [str(i) for i in range(100)]
        self._sparse_data.columns = column_names

        logger.info(
            f"Generated dataframes with data from "
            f"{min(self._data.keys())} to {max(self._data.keys())}"
        )
