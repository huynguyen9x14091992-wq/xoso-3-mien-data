
import logging
import re
from datetime import date

import pandas as pd
from bs4 import BeautifulSoup

from .lottery_base import LotteryBase
from .models.lottery_mb import ResultMB, ResultMBList

logger = logging.getLogger("vietnam-lottery")


class LotteryMB(LotteryBase):
    def __init__(self) -> None:
        super().__init__("xsmb", ResultMB, ResultMBList)

    def fetch(self, selected_date: date) -> ResultMB | None:
        url = f"https://xoso.com.vn/xsmb-{selected_date:%d-%m-%Y}.html"
        logger.info(f"Fetching URL: {url}")

        try:
            resp = self._http.get(url)

            if resp.status_code != 200:
                logger.error(f"HTTP error: {resp.status_code}")
                return None

            soup = BeautifulSoup(resp.text, "lxml")
            table = soup.find("table", class_="table-result")

            if not table:
                logger.error("Cannot find result table")
                return None

            # Số lượng và độ dài số của từng giải
            prize_config = {
                "ĐB": ("special", 1, 5),
                "1": ("prize1", 1, 5),
                "2": ("prize2", 2, 5),
                "3": ("prize3", 6, 5),
                "4": ("prize4", 4, 4),
                "5": ("prize5", 6, 4),
                "6": ("prize6", 3, 3),
                "7": ("prize7", 4, 2),
            }

            prizes = {}

            for row in table.find_all("tr"):
                cells = row.find_all(["td", "th"])

                if len(cells) != 2:
                    continue

                prize_type = cells[0].get_text(strip=True)
                numbers_text = cells[1].get_text(" ", strip=True)

                if prize_type not in prize_config:
                    continue

                if "..." in numbers_text:
                    logger.warning(
                        f"Incomplete result for {selected_date}: "
                        f"{prize_type} = {numbers_text}"
                    )
                    return None

                prize_name, expected_count, digit_length = (
                    prize_config[prize_type]
                )

                # Tách từng số, không chia chuỗi theo vị trí cố định
                numbers_list = re.findall(r"\d+", numbers_text)

                if len(numbers_list) != expected_count:
                    logger.error(
                        f"Invalid count for {prize_type} on {selected_date}: "
                        f"expected {expected_count}, got {len(numbers_list)}. "
                        f"Raw data: {numbers_text}"
                    )
                    return None

                # Kiểm tra độ dài từng số
                for number in numbers_list:
                    if len(number) != digit_length:
                        logger.error(
                            f"Invalid number length for {prize_type}: "
                            f"{number}, expected {digit_length} digits"
                        )
                        return None

                if expected_count == 1:
                    prizes[prize_name] = int(numbers_list[0])
                else:
                    for i, number in enumerate(numbers_list, 1):
                        prizes[f"{prize_name}_{i}"] = int(number)

            # Kiểm tra toàn bộ giải đã được lấy đủ
            required_keys = [
                "special",
                "prize1",
                "prize2_1", "prize2_2",
                "prize3_1", "prize3_2", "prize3_3",
                "prize3_4", "prize3_5", "prize3_6",
                "prize4_1", "prize4_2", "prize4_3", "prize4_4",
                "prize5_1", "prize5_2", "prize5_3",
                "prize5_4", "prize5_5", "prize5_6",
                "prize6_1", "prize6_2", "prize6_3",
                "prize7_1", "prize7_2", "prize7_3", "prize7_4",
            ]

            missing_keys = [
                key for key in required_keys if key not in prizes
            ]

            if missing_keys:
                logger.error(
                    f"Missing prizes for {selected_date}: {missing_keys}"
                )
                return None

            result = ResultMB(
                date=selected_date,
                special=prizes["special"],
                prize1=prizes["prize1"],
                prize2_1=prizes["prize2_1"],
                prize2_2=prizes["prize2_2"],
                prize3_1=prizes["prize3_1"],
                prize3_2=prizes["prize3_2"],
                prize3_3=prizes["prize3_3"],
                prize3_4=prizes["prize3_4"],
                prize3_5=prizes["prize3_5"],
                prize3_6=prizes["prize3_6"],
                prize4_1=prizes["prize4_1"],
                prize4_2=prizes["prize4_2"],
                prize4_3=prizes["prize4_3"],
                prize4_4=prizes["prize4_4"],
                prize5_1=prizes["prize5_1"],
                prize5_2=prizes["prize5_2"],
                prize5_3=prizes["prize5_3"],
                prize5_4=prizes["prize5_4"],
                prize5_5=prizes["prize5_5"],
                prize5_6=prizes["prize5_6"],
                prize6_1=prizes["prize6_1"],
                prize6_2=prizes["prize6_2"],
                prize6_3=prizes["prize6_3"],
                prize7_1=prizes["prize7_1"],
                prize7_2=prizes["prize7_2"],
                prize7_3=prizes["prize7_3"],
                prize7_4=prizes["prize7_4"],
            )

            self._data[result.date] = result

            logger.info(f"Successfully fetched XSMB {selected_date}")
            logger.info(f"Prize 3 values: {numbers_list}")

            return result

        except Exception:
            logger.exception(f"Error fetching XSMB for {selected_date}")
            return None

    def generate_dataframes(self) -> None:
        if not self._data:
            logger.info("No data to generate dataframes")
            return

        records = [d.model_dump() for d in self._data.values()]

        self._raw_data = pd.DataFrame(records)
        self._raw_data["date"] = pd.to_datetime(
            self._raw_data["date"]
        )

        numeric_columns = self._raw_data.columns.difference(["date"])

        self._raw_data[numeric_columns] = (
            self._raw_data[numeric_columns].astype("int64")
        )

        # 2-digit results
        self._2_digits_data = self._raw_data.copy()

        self._2_digits_data[numeric_columns] = (
            self._2_digits_data[numeric_columns]
            .apply(lambda x: x % 100)
        )

        # Sparse dataframe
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
