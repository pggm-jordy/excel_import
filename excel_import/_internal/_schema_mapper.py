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
    StructField,
    StructType,
    TimestampType,
)

from ._types import ExcelSchema, _WorksheetData


class _SnowparkSchemaMapper:
    _TYPE_MAPPING = {
        "text": lambda: StringType(),
        "string": lambda: StringType(),
        "varchar": lambda: StringType(),
        "date": lambda: DateType(),
        "datetime": lambda: TimestampType(),
        "timestamp": lambda: TimestampType(),
        "bool": lambda: BooleanType(),
        "boolean": lambda: BooleanType(),
        "int": lambda: LongType(),
        "integer": lambda: LongType(),
        "long": lambda: LongType(),
        "float": lambda: DoubleType(),
        "double": lambda: DoubleType(),
        "number": lambda: DoubleType(),
        "decimal": lambda: DecimalType(38, 18),
    }

    def build_schema(
        self,
        column_names: Sequence[str],
        schema: ExcelSchema,
    ) -> StructType | None:
        if schema is None:
            return None

        if isinstance(schema, StructType):
            if len(schema.fields) != len(column_names):
                raise ValueError(
                    "StructType field count must match the number of resolved worksheet columns. "
                    f"Expected {len(column_names)}, received {len(schema.fields)}."
                )
            return schema

        if isinstance(schema, Mapping):
            missing_columns = [name for name in column_names if name not in schema]
            if missing_columns:
                missing = ", ".join(missing_columns)
                raise ValueError(f"Missing schema entries for columns: {missing}")

            unexpected_columns = [name for name in schema if name not in column_names]
            if unexpected_columns:
                unexpected = ", ".join(unexpected_columns)
                raise ValueError(f"Schema includes columns that are not present in the worksheet: {unexpected}")

            fields = [StructField(name, self._resolve_type(schema[name])) for name in column_names]
            return StructType(fields)

        if len(column_names) != len(schema):
            raise ValueError("Schema length must match the number of columns.")

        fields = [
            StructField(column_name, self._resolve_type(column_type))
            for column_name, column_type in zip(column_names, schema)
        ]
        return StructType(fields)

    def coerce_rows(
        self,
        rows: Sequence[Sequence[object]],
        schema: StructType,
        *,
        column_names: Sequence[str],
        worksheet: _WorksheetData,
        first_row_number: int,
    ) -> list[list[object]]:
        return [
            self._coerce_row(
                row,
                schema,
                column_names=column_names,
                worksheet=worksheet,
                row_number=row_number,
            )
            for row_number, row in enumerate(rows, start=first_row_number)
        ]

    def _resolve_type(self, excel_type: str):
        normalized_type = excel_type.strip().lower()
        factory = self._TYPE_MAPPING.get(normalized_type)
        if factory is None:
            raise ValueError(f"Unsupported Excel column type '{excel_type}'.")
        return factory()

    def _coerce_row(
        self,
        row: Sequence[object],
        schema: StructType,
        *,
        column_names: Sequence[str],
        worksheet: _WorksheetData,
        row_number: int,
    ) -> list[object]:
        coerced_row: list[object] = []
        for index, field in enumerate(schema.fields):
            value = row[index] if index < len(row) else None
            display_name = column_names[index] if index < len(column_names) else field.name
            try:
                coerced_row.append(self._coerce_value(value, field.datatype))
            except Exception as exc:
                raise ValueError(
                    f"Failed to coerce value {value!r} for column '{display_name}' at row {row_number} "
                    f"in sheet '{worksheet.sheet_name}' from '{worksheet.file_path}' to {type(field.datatype).__name__}."
                ) from exc
        return coerced_row

    def _coerce_value(self, value: object, datatype: object) -> object:
        if value is None or value == "":
            return None

        # Use a mapping to dispatch to the right coercer
        coercers = {
            StringType: self._coerce_string,
            DateType: self._coerce_date,
            TimestampType: self._coerce_timestamp,
            BooleanType: self._coerce_boolean,
            LongType: self._coerce_long,
            DoubleType: self._coerce_double,
            DecimalType: self._coerce_decimal,
        }
        
        coercer = coercers.get(type(datatype))
        if coercer:
            return coercer(value)
        return value

    def _coerce_string(self, value: object) -> str:
        return str(value)

    def _coerce_date(self, value: object) -> date:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        return date.fromisoformat(str(value))

    def _coerce_timestamp(self, value: object) -> datetime:
        if isinstance(value, datetime):
            return value
        if isinstance(value, date):
            return datetime.combine(value, datetime.min.time())
        return datetime.fromisoformat(str(value))

    def _coerce_boolean(self, value: object) -> bool:
        if isinstance(value, bool):
            return value
        normalized = str(value).strip().lower()
        true_values = {"true", "1", "yes", "y"}
        false_values = {"false", "0", "no", "n"}
        if normalized in true_values:
            return True
        if normalized in false_values:
            return False
        raise ValueError(f"Cannot convert value '{value}' to bool.")

    def _coerce_long(self, value: object) -> int:
        return int(value)

    def _coerce_double(self, value: object) -> float:
        return float(value)

    def _coerce_decimal(self, value: object) -> Decimal:
        return Decimal(str(value))
