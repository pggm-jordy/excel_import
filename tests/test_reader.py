from pathlib import Path
import sys
from types import SimpleNamespace

import pytest
from snowflake.snowpark.types import BooleanType, StructField, StructType

from excel_import import ExcelReader, ExcelSourceSpec


class DummyFileOperations:
    def __init__(self, entries=None):
        self._entries = entries or []

    def list(self, path):
        return self._entries


class DummySession:
    def __init__(self):
        self.file = DummyFileOperations()
        self.create_dataframe_calls = []

    def create_dataframe(self, values, schema):
        dataframe = DummyDataFrame(values, schema)
        self.create_dataframe_calls.append(dataframe)
        return dataframe


class DummyWriter:
    def __init__(self):
        self.save_calls = []

    def save_as_table(self, table_name, mode="overwrite"):
        self.save_calls.append((table_name, mode))


class DummyDataFrame:
    def __init__(self, values, schema):
        self.values = values
        self.schema = schema
        self.write = DummyWriter()

    def union_all(self, other):
        return DummyDataFrame(self.values + other.values, self.schema)

    def to_pandas(self):
        return {"values": self.values, "schema": self.schema}


def _worksheet(file_path: str, sheet_name: str, rows: list[list[object]]):
    return SimpleNamespace(file_path=file_path, sheet_name=sheet_name, rows=rows)


def _resolved_source(file_path: str, sheet_name: str | None = None):
    return SimpleNamespace(file_path=file_path, sheet_name=sheet_name)


def _stub_single_file_resolution(monkeypatch, reader, file_path: str = "orders.xlsx"):
    monkeypatch.setattr(reader._source_resolver, "resolve", lambda source: [_resolved_source(file_path)])


def test_legacy_main_reexports_excel_reader():
    from main import ExcelReader as LegacyExcelReader

    assert LegacyExcelReader is ExcelReader


def test_to_df_normalizes_duplicate_headers(monkeypatch):
    reader = ExcelReader(DummySession())
    _stub_single_file_resolution(monkeypatch, reader)
    monkeypatch.setattr(
        reader._workbook_reader,
        "load_worksheet",
        lambda *args, **kwargs: _worksheet("orders.xlsx", "Sheet1", [["Amount", "Amount", "", "Amount"], [1, 2, 3, 4]]),
    )

    dataframe = reader.to_df("orders.xlsx")

    assert dataframe.schema == ["Amount", "Amount_2", "column_3", "Amount_3"]


def test_to_df_rejects_unexpected_mapping_columns(monkeypatch):
    reader = ExcelReader(DummySession())
    _stub_single_file_resolution(monkeypatch, reader)
    monkeypatch.setattr(
        reader._workbook_reader,
        "load_worksheet",
        lambda *args, **kwargs: _worksheet("orders.xlsx", "Sheet1", [["id"], [1]]),
    )

    with pytest.raises(ValueError, match="Schema includes columns that are not present in the worksheet: extra"):
        reader.to_df("orders.xlsx", schema={"id": "int", "extra": "string"})


def test_to_df_rejects_unsupported_single_local_file(tmp_path: Path):
    reader = ExcelReader(DummySession())
    csv_path = tmp_path / "orders.csv"
    csv_path.write_text("id\n1\n", encoding="utf-8")

    with pytest.raises(ValueError, match="Unsupported file extension for local file"):
        reader.to_df(csv_path)


def test_to_df_rejects_rows_wider_than_header(monkeypatch):
    reader = ExcelReader(DummySession())
    _stub_single_file_resolution(monkeypatch, reader)

    monkeypatch.setattr(
        reader._workbook_reader,
        "load_worksheet",
        lambda *args, **kwargs: _worksheet("orders.xlsx", "Sheet1", [["name"], ["alice", "unexpected"]]),
    )

    with pytest.raises(
        ValueError,
        match=r"Row 2 in sheet 'Sheet1' from 'orders.xlsx' has 2 columns; expected at most 1.",
    ):
        reader.to_df("orders.xlsx")


def test_to_df_reports_coercion_context(monkeypatch):
    reader = ExcelReader(DummySession())
    _stub_single_file_resolution(monkeypatch, reader, file_path="flags.xlsx")

    monkeypatch.setattr(
        reader._workbook_reader,
        "load_worksheet",
        lambda *args, **kwargs: _worksheet("flags.xlsx", "Sheet1", [["active"], ["maybe"]]),
    )

    with pytest.raises(
        ValueError,
        match=r"Failed to coerce value 'maybe' for column 'active' at row 2 in sheet 'Sheet1' from 'flags.xlsx' to BooleanType.",
    ):
        reader.to_df("flags.xlsx", schema=["bool"])


def test_to_df_rejects_mismatched_structtype_width(monkeypatch):
    reader = ExcelReader(DummySession())
    schema = StructType([StructField("only_column", BooleanType())])
    _stub_single_file_resolution(monkeypatch, reader)
    monkeypatch.setattr(
        reader._workbook_reader,
        "load_worksheet",
        lambda *args, **kwargs: _worksheet("orders.xlsx", "Sheet1", [["first", "second"], [True, False]]),
    )

    with pytest.raises(ValueError, match="StructType field count must match the number of resolved worksheet columns"):
        reader.to_df("orders.xlsx", schema=schema)


def test_list_worksheets_returns_sheet_names(monkeypatch):
    reader = ExcelReader(DummySession())

    monkeypatch.setattr(reader._source_resolver, "resolve", lambda source: [_resolved_source("orders.xlsx")])
    monkeypatch.setattr(
        reader._workbook_reader,
        "_open_workbook",
        lambda file_path: SimpleNamespace(sheet_names=["Sheet1", "Sheet2"]),
    )

    assert reader.list_worksheets("orders.xlsx") == ["Sheet1", "Sheet2"]


def test_to_snowflake_table_saves_dataframe(monkeypatch):
    session = DummySession()
    reader = ExcelReader(session)
    _stub_single_file_resolution(monkeypatch, reader)
    monkeypatch.setattr(
        reader._workbook_reader,
        "load_worksheet",
        lambda *args, **kwargs: _worksheet("orders.xlsx", "Sheet1", [["id"], [1]]),
    )

    reader.to_snowflake_table("orders.xlsx", "ORDERS")

    assert session.create_dataframe_calls[-1].write.save_calls == [("ORDERS", "overwrite")]


def test_to_df_supports_per_file_sheet_names_in_source_specs(monkeypatch):
    reader = ExcelReader(DummySession(), stage_name="@my_stage")
    captured_calls = []

    def fake_load_worksheet(file_path, *, sheet_name, skip_empty_area):
        captured_calls.append((file_path, sheet_name, skip_empty_area))
        return _worksheet(str(file_path), sheet_name or "Sheet1", [["id"], [1]])

    monkeypatch.setattr(reader._workbook_reader, "load_worksheet", fake_load_worksheet)

    reader.to_df(
        [
            ExcelSourceSpec("file1.xlsx", sheet_name="Blad1"),
            ExcelSourceSpec("file2.xlsx", sheet_name="Hond"),
        ]
    )

    assert captured_calls == [
        ("@my_stage/file1.xlsx", "Blad1", False),
        ("@my_stage/file2.xlsx", "Hond", False),
    ]


def test_to_df_uses_global_sheet_name_for_specs_without_override(monkeypatch):
    reader = ExcelReader(DummySession(), stage_name="@my_stage")
    captured_calls = []

    def fake_load_worksheet(file_path, *, sheet_name, skip_empty_area):
        captured_calls.append((file_path, sheet_name, skip_empty_area))
        return _worksheet(str(file_path), sheet_name or "Sheet1", [["id"], [1]])

    monkeypatch.setattr(reader._workbook_reader, "load_worksheet", fake_load_worksheet)

    reader.to_df(
        [
            ExcelSourceSpec("file1.xlsx"),
            ExcelSourceSpec("file2.xlsx", sheet_name="Hond"),
        ],
        sheet_name="Blad1",
    )

    assert captured_calls == [
        ("@my_stage/file1.xlsx", "Blad1", False),
        ("@my_stage/file2.xlsx", "Hond", False),
    ]


def test_to_duckdb_registers_pandas_result_under_table_name(monkeypatch):
    reader = ExcelReader(DummySession())
    connection = SimpleNamespace(register_calls=[])
    arrow_tables = []

    def register(name, value):
        connection.register_calls.append((name, value))

    connection.register = register
    fake_duckdb = SimpleNamespace(connect=lambda: connection)
    fake_pyarrow = SimpleNamespace(
        table=lambda columns: {"kind": "table", "columns": columns},
        concat_tables=lambda tables, promote_options="default": {"kind": "concat", "tables": tables},
    )
    monkeypatch.setitem(sys.modules, "duckdb", fake_duckdb)
    monkeypatch.setitem(sys.modules, "pyarrow", fake_pyarrow)
    _stub_single_file_resolution(monkeypatch, reader)

    def fake_build(resolved_source, **kwargs):
        table = {"file_path": resolved_source.file_path, "kwargs": kwargs}
        arrow_tables.append(table)
        return table

    monkeypatch.setattr(reader._arrow_table_builder, "build", fake_build)

    result = reader.to_duckdb("orders.xlsx", table_name="orders")

    assert result is connection
    assert arrow_tables == [{
        "file_path": "orders.xlsx",
        "kwargs": {
            "sheet_name": None,
            "schema": None,
            "has_header": None,
            "skip_empty_area": False,
        },
    }]
    assert connection.register_calls == [(
        "orders",
        arrow_tables[0],
    )]


def test_to_duckdb_concatenates_multiple_arrow_tables(monkeypatch):
    reader = ExcelReader(DummySession())
    connection = SimpleNamespace(register_calls=[])
    concat_calls = []

    def register(name, value):
        connection.register_calls.append((name, value))

    connection.register = register
    fake_duckdb = SimpleNamespace(connect=lambda: connection)

    def concat_tables(tables, promote_options="default"):
        concat_calls.append((tables, promote_options))
        return {"kind": "concat", "tables": tables}

    fake_pyarrow = SimpleNamespace(
        table=lambda columns: {"kind": "table", "columns": columns},
        concat_tables=concat_tables,
    )
    monkeypatch.setitem(sys.modules, "duckdb", fake_duckdb)
    monkeypatch.setitem(sys.modules, "pyarrow", fake_pyarrow)
    monkeypatch.setattr(
        reader._source_resolver,
        "resolve",
        lambda source: [_resolved_source("file1.xlsx"), _resolved_source("file2.xlsx")],
    )
    monkeypatch.setattr(
        reader._arrow_table_builder,
        "build",
        lambda resolved_source, **kwargs: {"file_path": resolved_source.file_path},
    )

    result = reader.to_duckdb(["file1.xlsx", "file2.xlsx"], table_name="orders")

    assert result is connection
    assert concat_calls == [([
        {"file_path": "file1.xlsx"},
        {"file_path": "file2.xlsx"},
    ], "default")]
    assert connection.register_calls == [(
        "orders",
        {"kind": "concat", "tables": [{"file_path": "file1.xlsx"}, {"file_path": "file2.xlsx"}]},
    )]


def test_to_duckdb_raises_clear_error_without_optional_dependency(monkeypatch):
    reader = ExcelReader(DummySession())
    monkeypatch.delitem(sys.modules, "duckdb", raising=False)

    original_import = __import__

    def fake_import(name, *args, **kwargs):
        if name == "duckdb":
            raise ModuleNotFoundError("No module named 'duckdb'")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", fake_import)

    with pytest.raises(ModuleNotFoundError, match=r"pip install excel-import\[duckdb\]"):
        reader.to_duckdb("orders.xlsx", table_name="orders")