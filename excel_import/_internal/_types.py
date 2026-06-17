from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from snowflake.snowpark.types import StructType


SourcePath = str | Path


@dataclass(frozen=True)
class ExcelSourceSpec:
    path: SourcePath
    sheet_name: str | None = None


ExcelSourceItem = SourcePath | ExcelSourceSpec
ExcelSource = ExcelSourceItem | Sequence[ExcelSourceItem]
ExcelSchema = StructType | Mapping[str, str] | Sequence[str] | None


@dataclass(frozen=True)
class _WorksheetData:
    file_path: str
    sheet_name: str
    rows: list[list[object]]


@dataclass(frozen=True)
class _ResolvedExcelSource:
    file_path: SourcePath
    sheet_name: str | None = None