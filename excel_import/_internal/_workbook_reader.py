from pathlib import Path

from python_calamine import CalamineWorkbook
from snowflake.snowpark.files import SnowflakeFile

from ._source_resolver import _ExcelSourceResolver
from ._types import ExcelSource, _WorksheetData


class _ExcelWorkbookReader:
    def __init__(
        self,
        *,
        source_resolver: _ExcelSourceResolver,
        default_sheet: str | None,
    ) -> None:
        self._source_resolver = source_resolver
        self._default_sheet = default_sheet

    def list_worksheets(self, source: ExcelSource) -> list[str]:
        resolved_sources = self._source_resolver.resolve(source)
        if len(resolved_sources) > 1:
            raise ValueError("Worksheet listing is only supported for single-file sources.")

        workbook = self._open_workbook(resolved_sources[0].file_path)
        return list(workbook.sheet_names)

    def load_worksheet(
        self,
        file_path: str | Path,
        *,
        sheet_name: str | None,
        skip_empty_area: bool,
    ) -> _WorksheetData:
        workbook = self._open_workbook(file_path)
        active_sheet_name = sheet_name or self._default_sheet

        if active_sheet_name is None:
            active_sheet_name = workbook.sheet_names[0]

        sheet = workbook.get_sheet_by_name(active_sheet_name)
        if sheet is None:
            raise ValueError(f"Sheet '{active_sheet_name}' was not found in '{file_path}'.")

        rows = sheet.to_python(skip_empty_area=skip_empty_area)
        if not rows:
            raise ValueError(f"Sheet '{active_sheet_name}' in '{file_path}' is empty.")

        return _WorksheetData(file_path=str(file_path), sheet_name=active_sheet_name, rows=rows)

    def _open_workbook(self, file_path: str | Path) -> CalamineWorkbook:
        if isinstance(file_path, str) and file_path.startswith("@"):
            with SnowflakeFile.open(file_path, mode="rb", require_scoped_url=False) as handle:
                return CalamineWorkbook.from_filelike(handle)

        return CalamineWorkbook.from_path(str(file_path))