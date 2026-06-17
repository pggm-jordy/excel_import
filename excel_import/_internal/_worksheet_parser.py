from collections.abc import Mapping, Sequence

from snowflake.snowpark.types import StructType

from ._types import ExcelSchema, _WorksheetData


class _WorksheetParser:
    def __init__(self, *, default_has_header: bool) -> None:
        self._default_has_header = default_has_header

    def parse(
        self,
        worksheet: _WorksheetData,
        *,
        schema: ExcelSchema,
        has_header: bool | None,
    ) -> tuple[list[str], list[list[object]], bool]:
        header_enabled = self._default_has_header if has_header is None else has_header
        normalized_rows = [list(row) for row in worksheet.rows]

        if header_enabled:
            column_names = self._normalize_column_names(normalized_rows[0])
            values = normalized_rows[1:]
        else:
            first_row_length = len(normalized_rows[0])
            if isinstance(schema, StructType):
                column_names = [field.name for field in schema.fields]
            elif isinstance(schema, Mapping):
                column_names = list(schema.keys())
            else:
                column_names = [f"column_{index + 1}" for index in range(first_row_length)]

            if len(column_names) != first_row_length:
                raise ValueError("Resolved column names do not match the width of the worksheet.")

            values = normalized_rows

        self._validate_row_widths(
            values,
            expected_width=len(column_names),
            worksheet=worksheet,
            first_data_row_number=2 if header_enabled else 1,
        )
        return column_names, values, header_enabled

    def _normalize_column_names(self, row: Sequence[object]) -> list[str]:
        column_names: list[str] = []
        seen_names: dict[str, int] = {}
        for index, value in enumerate(row, start=1):
            if value is None or str(value).strip() == "":
                base_name = f"column_{index}"
            else:
                base_name = str(value).strip()

            occurrence = seen_names.get(base_name, 0) + 1
            seen_names[base_name] = occurrence
            if occurrence == 1:
                column_names.append(base_name)
            else:
                column_names.append(f"{base_name}_{occurrence}")
        return column_names

    def _validate_row_widths(
        self,
        rows: Sequence[Sequence[object]],
        *,
        expected_width: int,
        worksheet: _WorksheetData,
        first_data_row_number: int,
    ) -> None:
        for row_number, row in enumerate(rows, start=first_data_row_number):
            actual_width = len(row)
            if actual_width > expected_width:
                raise ValueError(
                    f"Row {row_number} in sheet '{worksheet.sheet_name}' from '{worksheet.file_path}' has {actual_width} columns; "
                    f"expected at most {expected_width}."
                )