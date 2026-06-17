from pathlib import Path

from snowflake.snowpark import DataFrame, Session

from ._schema_mapper import _SnowparkSchemaMapper
from ._types import ExcelSchema, _ResolvedExcelSource
from ._workbook_reader import _ExcelWorkbookReader
from ._worksheet_parser import _WorksheetParser


class _SnowparkDataFrameBuilder:
    def __init__(
        self,
        session: Session,
        *,
        workbook_reader: _ExcelWorkbookReader,
        default_has_header: bool,
    ) -> None:
        self._session = session
        self._workbook_reader = workbook_reader
        self._worksheet_parser = _WorksheetParser(default_has_header=default_has_header)
        self._schema_mapper = _SnowparkSchemaMapper()

    def build(
        self,
        source: _ResolvedExcelSource,
        *,
        sheet_name: str | None,
        schema: ExcelSchema,
        has_header: bool | None,
        skip_empty_area: bool,
    ) -> DataFrame:
        effective_sheet_name = source.sheet_name or sheet_name
        worksheet = self._workbook_reader.load_worksheet(
            source.file_path,
            sheet_name=effective_sheet_name,
            skip_empty_area=skip_empty_area,
        )
        column_names, values, header_enabled = self._worksheet_parser.parse(
            worksheet,
            schema=schema,
            has_header=has_header,
        )
        snowpark_schema = self._schema_mapper.build_schema(column_names, schema)

        if snowpark_schema is None:
            return self._session.create_dataframe(values, schema=column_names)

        coerced_values = self._schema_mapper.coerce_rows(
            values,
            snowpark_schema,
            column_names=column_names,
            worksheet=worksheet,
            first_row_number=2 if header_enabled else 1,
        )
        return self._session.create_dataframe(coerced_values, schema=snowpark_schema)