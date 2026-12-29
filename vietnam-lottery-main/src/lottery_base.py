
import json
import logging
import os
import time
from abc import ABC, abstractmethod
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Type, TypeVar

import pandas as pd
from cloudscraper import CloudScraper
from pydantic import BaseModel
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger("vietnam-lottery")

T = TypeVar("T", bound=BaseModel)


class SafeCloudScraper(CloudScraper):
    """
    CloudScraper with default timeout and automatic retry.
    """

    def __init__(self):
        super().__init__()

        retry_strategy = Retry(
            total=3,
            connect=3,
            read=3,
            status=3,
            backoff_factor=1,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET"],
            raise_on_status=False,
        )

        adapter = HTTPAdapter(max_retries=retry_strategy)

        self.mount("http://", adapter)
        self.mount("https://", adapter)

    def request(self, method, url, **kwargs):
        kwargs.setdefault("timeout", (10, 30))
        return super().request(method, url, **kwargs)


class LotteryBase(ABC):

    def __init__(
        self,
        data_prefix: str,
        ResultModel: Type[T],
        ResultListModel: Type[BaseModel],
    ) -> None:

        self._http = SafeCloudScraper()

        self._data: Dict[date, Any] = {}

        self._raw_data = pd.DataFrame()
        self._2_digits_data = pd.DataFrame()
        self._sparse_data = pd.DataFrame()

        self._begin_date = date.today()
        self._last_date = date.today()

        self._data_prefix = data_prefix
        self._ResultModel = ResultModel
        self._ResultListModel = ResultListModel

        self._load_failed = False

        self._init_data_files()

    def _init_data_files(self) -> None:

        data_dir = Path("data")
        data_dir.mkdir(parents=True, exist_ok=True)

        files = [
            (f"{self._data_prefix}.json", "[]"),
            (f"{self._data_prefix}.csv", ""),
            (f"{self._data_prefix}-2-digits.csv", ""),
            (f"{self._data_prefix}-sparse.csv", ""),
        ]

        for filename, content in files:
            file_path = data_dir / filename

            if not file_path.exists():
                logger.info(f"Creating {filename}")

                file_path.write_text(
                    content,
                    encoding="utf-8",
                )

    def _atomic_write_json(self, file_path: Path, data: Any) -> None:
        """
        Write JSON to a temporary file first, then replace original.
        """

        temp_path = file_path.with_suffix(
            file_path.suffix + ".tmp"
        )

        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(
                data,
                f,
                indent=2,
                ensure_ascii=False,
            )
            f.flush()
            os.fsync(f.fileno())

        os.replace(temp_path, file_path)

    def _atomic_write_csv(
        self,
        df: pd.DataFrame,
        file_path: Path,
    ) -> None:

        temp_path = file_path.with_suffix(
            file_path.suffix + ".tmp"
        )

        df.to_csv(temp_path, index=False)

        os.replace(temp_path, file_path)

    def load(self) -> None:

        file_path = Path("data") / f"{self._data_prefix}.json"

        if not file_path.exists():
            logger.warning(
                f"Data file {file_path} does not exist. "
                "Starting with empty data."
            )
            return

        try:

            with open(file_path, "r", encoding="utf-8") as f:
                json_data = json.load(f)

            if not isinstance(json_data, list):
                raise ValueError(
                    "JSON root must be a list."
                )

            data = [
                self._ResultModel.model_validate(item)
                for item in json_data
            ]

            loaded_data = {}

            for item in data:

                if isinstance(item, list):

                    if not item:
                        continue

                    selected_date = item[0].date

                    if selected_date not in loaded_data:
                        loaded_data[selected_date] = []

                    loaded_data[selected_date].extend(item)

                else:
                    loaded_data[item.date] = item

            # Only update in-memory data after successful validation.
            self._data = loaded_data

            self.generate_dataframes()

            logger.info(
                f"Successfully loaded {len(self._data)} dates "
                f"from {file_path}"
            )

        except Exception:

            self._load_failed = True

            logger.exception(
                f"CRITICAL: Cannot load existing data from "
                f"{file_path}. Saving is disabled to protect "
                f"existing data."
            )

            raise RuntimeError(
                f"Failed to load existing data: {file_path}. "
                "Aborting to protect existing data."
            )

    def dump(self) -> None:

        if self._load_failed:
            raise RuntimeError(
                "Saving aborted because loading existing data failed."
            )

        if not self._data:
            logger.info("No data to save")
            return

        data_list = []

        for value in self._data.values():

            if isinstance(value, list):
                data_list.extend(value)
            else:
                data_list.append(value)

        data_list.sort(key=lambda x: x.date)

        json_file_path = (
            Path("data") / f"{self._data_prefix}.json"
        )

        json_data = [
            item.model_dump(mode="json")
            for item in data_list
        ]

        self._atomic_write_json(
            json_file_path,
            json_data,
        )

        logger.info(
            f"Saved {len(data_list)} results to {json_file_path}"
        )

        self._dump_dataframe(
            self._raw_data,
            self._data_prefix,
        )

        self._dump_dataframe(
            self._2_digits_data,
            f"{self._data_prefix}-2-digits",
        )

        self._dump_dataframe(
            self._sparse_data,
            f"{self._data_prefix}-sparse",
        )

    def _dump_dataframe(
        self,
        df: pd.DataFrame,
        file_name_prefix: str,
    ) -> None:

        if df.empty:
            return

        csv_path = (
            Path("data") / f"{file_name_prefix}.csv"
        )

        parquet_path = (
            Path("data") / f"{file_name_prefix}.parquet"
        )

        self._atomic_write_csv(df, csv_path)

        temp_parquet = parquet_path.with_suffix(
            parquet_path.suffix + ".tmp"
        )

        df.to_parquet(temp_parquet, index=False)

        os.replace(temp_parquet, parquet_path)

        logger.info(
            f"Saved {len(df)} records to "
            f"{csv_path} and {parquet_path}"
        )

    @abstractmethod
    def fetch(self, selected_date: date) -> Any:
        pass

    @abstractmethod
    def generate_dataframes(self) -> None:
        pass

    def generate_and_dump_sparse_json(self) -> None:

        if not self._data:
            logger.info(
                "No data available to generate sparse JSON."
            )
            return

        sparse_records = []

        sorted_dates = sorted(self._data.keys())

        for selected_date in sorted_dates:

            results = self._data[selected_date]

            record = {
                "date": selected_date.isoformat(),
                **{str(i): 0 for i in range(100)},
            }

            all_numbers = []

            if not isinstance(results, list):
                results = [results]

            for result in results:

                for field_name, field_value in result:

                    if (
                        isinstance(field_value, int)
                        and (
                            "prize" in field_name
                            or "special" in field_name
                        )
                    ):
                        all_numbers.append(field_value)

            for number in all_numbers:

                last_two_digits = number % 100

                record[str(last_two_digits)] += 1

            sparse_records.append(record)

        file_path = (
            Path("data")
            / f"{self._data_prefix}-sparse.json"
        )

        self._atomic_write_json(
            file_path,
            sparse_records,
        )

        logger.info(
            f"Successfully saved sparse data to {file_path}"
        )

    def get_last_date(self) -> date:

        if not self._data:
            return self._last_date

        max_date = self._begin_date

        for key, value in self._data.items():

            if isinstance(value, list) and value:

                max_date = max(
                    max_date,
                    max(d.date for d in value),
                )

            elif isinstance(value, BaseModel):

                max_date = max(
                    max_date,
                    value.date,
                )

            else:
                max_date = max(max_date, key)

        self._last_date = max_date

        return self._last_date

    def get_raw_data(self) -> pd.DataFrame:
        return self._raw_data

    def get_2_digits_data(self) -> pd.DataFrame:
        return self._2_digits_data

    def get_sparse_data(self) -> pd.DataFrame:
        return self._sparse_data


class LotteryMultiProvinceBase(LotteryBase):

    def __init__(
        self,
        data_prefix: str,
        ResultModel: Type[T],
        ResultListModel: Type[BaseModel],
    ) -> None:

        super().__init__(
            data_prefix,
            ResultModel,
            ResultListModel,
        )

        self._data: Dict[date, List[ResultModel]] = {}

    def load(self) -> None:

        file_path = (
            Path("data") / f"{self._data_prefix}.json"
        )

        if not file_path.exists():
            logger.warning(
                f"Data file {file_path} does not exist. "
                "Starting with empty data."
            )
            return

        try:

            with open(file_path, "r", encoding="utf-8") as f:
                json_data = json.load(f)

            if not isinstance(json_data, list):
                raise ValueError(
                    "JSON root must be a list."
                )

            data = [
                self._ResultModel.model_validate(item)
                for item in json_data
            ]

            loaded_data = {}

            for item in data:

                if item.date not in loaded_data:
                    loaded_data[item.date] = []

                loaded_data[item.date].append(item)

            self._data = loaded_data

            self.generate_dataframes()

            logger.info(
                f"Successfully loaded {len(self._data)} dates "
                f"from {file_path}"
            )

        except Exception:

            self._load_failed = True

            logger.exception(
                f"CRITICAL: Cannot load existing data from "
                f"{file_path}. Saving is disabled."
            )

            raise RuntimeError(
                f"Failed to load existing data: {file_path}. "
                "Aborting to protect existing data."
            )

    def dump(self) -> None:

        if self._load_failed:
            raise RuntimeError(
                "Saving aborted because loading existing data failed."
            )

        if not self._data:
            logger.info("No data to save")
            return

        root = [
            item
            for sublist in self._data.values()
            for item in sublist
        ]

        root.sort(key=lambda x: x.date)

        json_file_path = (
            Path("data") / f"{self._data_prefix}.json"
        )

        json_data = [
            item.model_dump(mode="json")
            for item in root
        ]

        self._atomic_write_json(
            json_file_path,
            json_data,
        )

        logger.info(
            f"Saved {len(root)} results to {json_file_path}"
        )

        self._dump_dataframe(
            self._raw_data,
            self._data_prefix,
        )

        self._dump_dataframe(
            self._2_digits_data,
            f"{self._data_prefix}-2-digits",
        )

        self._dump_dataframe(
            self._sparse_data,
            f"{self._data_prefix}-sparse",
        )

    def fetch(self, selected_date: date) -> List[T]:

        url = (
            f"https://xoso.com.vn/"
            f"{self._data_prefix}-{selected_date:%d-%m-%Y}.html"
        )

        logger.info(f"Fetching URL: {url}")

        try:

            resp = self._http.get(url)

            logger.info(
                f"Response status: {resp.status_code}"
            )

            if resp.status_code != 200:

                logger.error(
                    f"Failed to fetch URL {url}, "
                    f"status code: {resp.status_code}"
                )

                return []

            from bs4 import BeautifulSoup

            soup = BeautifulSoup(resp.text, "lxml")

            table = soup.find(
                "table",
                class_="table-result",
            )

            if not table:

                logger.error(
                    f"Could not find result table for "
                    f"{selected_date} at {url}"
                )

                return []

            header = table.find("tr")

            if not header:

                logger.error(
                    "No header row found in result table."
                )

                return []

            provinces = [
                th.text.strip()
                for th in header.find_all("th")[1:]
            ]

            if not provinces:

                logger.warning("No provinces found in header.")
                return []

            logger.info(
                f"Found provinces: {', '.join(provinces)}"
            )

            province_results = {
                province: {}
                for province in provinces
            }

            rows = table.find_all("tr")[1:]

            for row in rows:

                cells = row.find_all(["th", "td"])

                if len(cells) < 2:
                    continue

                prize_type = cells[0].text.strip()

                for province, cell in zip(
                    provinces,
                    cells[1:],
                ):

                    numbers_str = cell.text.strip().split()

                    if any(
                        n == "..." or not n
                        for n in numbers_str
                    ):

                        logger.warning(
                            f"Incomplete data for {province} "
                            f"on {selected_date}: {numbers_str}"
                        )

                        return []

                    try:

                        numbers = [
                            int(n)
                            for n in numbers_str
                        ]

                        province_results[province][
                            prize_type
                        ] = numbers

                    except ValueError:

                        logger.exception(
                            f"Invalid numbers for {province}, "
                            f"prize {prize_type}"
                        )

                        return []

            results = []

            for province in provinces:

                try:

                    prizes = province_results[province]

                    result_instance = (
                        self._create_result_model(
                            selected_date,
                            province,
                            prizes,
                        )
                    )

                    results.append(result_instance)

                    logger.info(
                        f"Successfully processed data for "
                        f"{province} on {selected_date}"
                    )

                except Exception:

                    logger.exception(
                        f"Error creating result for "
                        f"{province} on {selected_date}"
                    )

                    return []

            if results:

                self._data[selected_date] = results

                logger.info(
                    f"Successfully fetched {len(results)} "
                    f"results for date {selected_date}"
                )

                return results

            logger.warning(
                f"No valid results found for date {selected_date}"
            )

            return []

        except Exception:

            logger.exception(
                f"Error fetching {self._data_prefix} "
                f"on {selected_date}"
            )

            return []

    @abstractmethod
    def _create_result_model(
        self,
        selected_date: date,
        province: str,
        prizes: Dict[str, List[int]],
    ) -> T:
        pass
