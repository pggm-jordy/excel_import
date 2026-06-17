from collections.abc import Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal

from snowflake.snowpark.types import (
    BooleanType,
    DateType,
    DecimalType,
    DoubleType,
    LongType,
    StringType,
    StructType,
    TimestampType,
)

from ._types import ExcelSchema, _ResolvedExcelSource, _WorksheetData
from ._workbook_reader import _ExcelWorkbookReader
from ._worksheet_parser import _WorksheetParser


class _ArrowTableBuilder:
    def __init__(
        self,
        *,
        workbook_reader: _ExcelWorkbookReader,
        default_has_header: bool,
    ) -> None:
        self._workbook_reader = workbook_reader
        self._worksheet_parser = _WorksheetParser(default_has_header=default_has_header)

    def build(
        self,
        source: _ResolvedExcelSource,
        *,
        sheet_name: str | None,
        schema: ExcelSchema,
        has_header: bool | None,
        skip_empty_area: bool,
    ) -> "pyarrow.Table":
        import pyarrow as pa

        effective_sheet_name = source.sheet_name or sheet_name
        worksheet = self._workbook_reader.load_worksheet(
            source.file_path,
            sheet_name=effective_sheet_name,
            skip_empty_area=skip_empty_area,
        )
        column_names, values, _ = self._worksheet_parser.parse(
            worksheet,
            schema=schema,
            has_header=has_header,
        )
        column_specs = self._build_column_specs(column_names, schema)

        if column_specs is None:
            return pa.table(self._rows_to_columns(column_names, values))

        coerced_rows = [
            self._coerce_row(
                row,
                column_specs,
                worksheet=worksheet,
                row_number=row_number,
            )
            for row_number, row in enumerate(values, start=2 if (has_header if has_header is not None else self._worksheet_parser._default_has_header) else 1)
        ]
        columns = self._rows_to_columns(column_names, coerced_rows)
        arrays = [
            pa.array(columns[name], type=arrow_type)
            for name, _, arrow_type in column_specs
        ]
        return pa.Table.from_arrays(arrays, names=column_names)

    def _build_column_specs(
        self,
        column_names: Sequence[str],
        schema: ExcelSchema,
    ) -> list[tuple[str, str, "pyarrow.DataType"]] | None:
        import pyarrow as pa

        if schema is None:
            return None

        if isinstance(schema, StructType):
            if len(schema.fields) != len(column_names):
                raise ValueError(
                    "StructType field count must match the number of resolved worksheet columns. "
                    f"Expected {len(column_names)}, received {len(schema.fields)}."
                )

            return [
                (column_name, logical_type, arrow_type)
                for column_name, logical_type, arrow_type in (
                    self._snowpark_field_to_spec(field.name, field.datatype, pa)
                    for field in schema.fields
                )
            ]

        if isinstance(schema, Mapping):
            missing_columns = [name for name in column_names if name not in schema]
            if missing_columns:
                missing = ", ".join(missing_columns)
                raise ValueError(f"Missing schema entries for columns: {missing}")

            unexpected_columns = [name for name in schema if name not in column_names]
            if unexpected_columns:
                unexpected = ", ".join(unexpected_columns)
                raise ValueError(f"Schema includes columns that are not present in the worksheet: {unexpected}")

            return [
                (name, normalized_type, self._arrow_type_from_name(normalized_type, pa))
                for name, normalized_type in (
                    (column_name, self._normalize_type_name(schema[column_name]))
                    for column_name in column_names
                )
            ]

        if len(column_names) != len(schema):
            raise ValueError("Schema length must match the number of columns.")

        return [
            (column_name, normalized_type, self._arrow_type_from_name(normalized_type, pa))
            for column_name, normalized_type in (
                (name, self._normalize_type_name(type_name))
                for name, type_name in zip(column_names, schema)
            )
        ]

    def _snowpark_field_to_spec(self, name: str, datatype: object, pa) -> tuple[str, str, "pyarrow.DataType"]:
        if isinstance(datatype, StringType):
            return name, "string", pa.string()
        if isinstance(datatype, DateType):
            return name, "date", pa.date32()
        if isinstance(datatype, TimestampType):
            return name, "timestamp", pa.timestamp("us")
        if isinstance(datatype, BooleanType):
            return name, "boolean", pa.bool_()
        if isinstance(datatype, LongType):
            return name, "integer", pa.int64()
        if isinstance(datatype, DoubleType):
            return name, "double", pa.float64()
        if isinstance(datatype, DecimalType):
            precision = getattr(datatype, "precision", 38)
            scale = getattr(datatype, "scale", 18)
            return name, "decimal", pa.decimal128(precision, scale)

        raise ValueError(f"Unsupported schema datatype '{type(datatype).__name__}' for Arrow conversion.")

    def _normalize_type_name(self, excel_type: str) -> str:
        normalized_type = excel_type.strip().lower()
        supported_types = {
            "text",
            "string",
            "varchar",
            "date",
            "datetime",
            "timestamp",
            "bool",
            "boolean",
            "int",
            "integer",
            "long",
            "float",
            "double",
            "number",
            "decimal",
        }
        if normalized_type not in supported_types:
            raise ValueError(f"Unsupported Excel column type '{excel_type}'.")
        return normalized_type

    def _arrow_type_from_name(self, normalized_type: str, pa):
        if normalized_type in {"text", "string", "varchar"}:
            return pa.string()
        if normalized_type == "date":
            return pa.date32()
        if normalized_type in {"datetime", "timestamp"}:
            return pa.timestamp("us")
        if normalized_type in {"bool", "boolean"}:
            return pa.bool_()
        if normalized_type in {"int", "integer", "long"}:
            return pa.int64()
        if normalized_type in {"float", "double", "number"}:
            return pa.float64()
        if normalized_type == "decimal":
            return pa.decimal128(38, 18)

        raise ValueError(f"Unsupported Excel column type '{normalized_type}'.")

    def _coerce_row(
        self,
        row: Sequence[object],
        column_specs: Sequence[tuple[str, str, "pyarrow.DataType"]],
        *,
        worksheet: _WorksheetData,
        row_number: int,
    ) -> list[object]:
        coerced_row: list[object] = []
        for index, (column_name, logical_type, _) in enumerate(column_specs):
            value = row[index] if index < len(row) else None
            try:
                coerced_row.append(self._coerce_value(value, logical_type))
            except Exception as exc:
                raise ValueError(
                    f"Failed to coerce value {value!r} for column '{column_name}' at row {row_number} "
                    f"in sheet '{worksheet.sheet_name}' from '{worksheet.file_path}' to {logical_type}."
                ) from exc
        return coerced_row

    def _coerce_value(self, value: object, logical_type: str) -> object:
        if value is None or value == "":
            return None

        if logical_type in {"text", "string", "varchar", "string"}:
            return str(value)

        if logical_type == "date":
            if isinstance(value, datetime):
                return value.date()
            if isinstance(value, date):
                return value
            return date.fromisoformat(str(value))

        if logical_type in {"datetime", "timestamp"}:
            if isinstance(value, datetime):
                return value
            if isinstance(value, date):
                return datetime.combine(value, datetime.min.time())
            return datetime.fromisoformat(str(value))

        if logical_type in {"bool", "boolean"}:
            if isinstance(value, bool):
                return value
            normalized = str(value).strip().lower()
            if normalized in {"true", "1", "yes", "y"}:
                return True
            if normalized in {"false", "0", "no", "n"}:
                return False
            raise ValueError(f"Cannot convert value '{value}' to bool.")

        if logical_type in {"int", "integer", "long"}:
            return int(value)

        if logical_type in {"float", "double", "number"}:
            return float(value)

        if logical_type == "decimal":
            return Decimal(str(value))

        raise ValueError(f"Unsupported Excel column type '{logical_type}'.")

    def _rows_to_columns(self, column_names: Sequence[str], rows: Sequence[Sequence[object]]) -> dict[str, list[object]]:
        return {
            column_name: [row[index] if index < len(row) else None for row in rows]
            for index, column_name in enumerate(column_names)
        }