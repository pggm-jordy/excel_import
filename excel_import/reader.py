from snowflake.snowpark import DataFrame, Session
from ._internal._arrow_table_builder import _ArrowTableBuilder
from ._internal._dataframe_builder import _SnowparkDataFrameBuilder
from ._internal._source_resolver import _ExcelSourceResolver
from ._internal._types import ExcelSchema, ExcelSource, ExcelSourceSpec
from ._internal._workbook_reader import _ExcelWorkbookReader

__all__ = ["ExcelReader", "ExcelSourceSpec"]


class ExcelReader:
    def __init__(
        self,
        session: Session,
        *,
        stage_name: str | None = None,
        default_sheet: str | None = None,
        has_header: bool = True,
    ) -> None:
        self._source_resolver = _ExcelSourceResolver(session, stage_name=stage_name)
        self._workbook_reader = _ExcelWorkbookReader(
            source_resolver=self._source_resolver,
            default_sheet=default_sheet,
        )
        self._dataframe_builder = _SnowparkDataFrameBuilder(
            session,
            workbook_reader=self._workbook_reader,
            default_has_header=has_header,
        )
        self._arrow_table_builder = _ArrowTableBuilder(
            workbook_reader=self._workbook_reader,
            default_has_header=has_header,
        )

    def to_df(
        self,
        source: ExcelSource,
        *,
        sheet_name: str | None = None,
        schema: ExcelSchema = None,
        has_header: bool | None = None,
        skip_empty_area: bool = False,
    ) -> DataFrame:
        resolved_sources = self._source_resolver.resolve(source)
        dataframes = [
            self._dataframe_builder.build(
                resolved_source,
                sheet_name=sheet_name,
                schema=schema,
                has_header=has_header,
                skip_empty_area=skip_empty_area,
            )
            for resolved_source in resolved_sources
        ]

        combined = dataframes[0]
        for dataframe in dataframes[1:]:
            combined = combined.union_all(dataframe)
        return combined

    def to_snowflake_table(
        self,
        source: ExcelSource,
        table_name: str,
        *,
        sheet_name: str | None = None,
        schema: ExcelSchema = None,
        has_header: bool | None = None,
        skip_empty_area: bool = False,
        mode: str = "overwrite",
    ) -> None:
        df = self.to_df(
            source,
            sheet_name=sheet_name,
            schema=schema,
            has_header=has_header,
            skip_empty_area=skip_empty_area,
        )
        df.write.save_as_table(table_name, mode=mode)

    def to_duckdb(
        self,
        source: ExcelSource,
        *,
        table_name: str,
        sheet_name: str | None = None,
        schema: ExcelSchema = None,
        has_header: bool | None = None,
        skip_empty_area: bool = False,
    ) -> "duckdb.DuckDBPyConnection":
        try:
            import duckdb
            import pyarrow as pa
        except ModuleNotFoundError as exc:
            raise ModuleNotFoundError(
                "DuckDB support is optional. Install the package with the 'duckdb' extra, for example: pip install excel-import[duckdb]"
            ) from exc

        resolved_sources = self._source_resolver.resolve(source)
        tables = [
            self._arrow_table_builder.build(
                resolved_source,
                sheet_name=sheet_name,
                schema=schema,
                has_header=has_header,
                skip_empty_area=skip_empty_area,
            )
            for resolved_source in resolved_sources
        ]
        table = tables[0] if len(tables) == 1 else pa.concat_tables(tables, promote_options="default")
        con = duckdb.connect()
        con.register(table_name, table)
        return con

    def list_worksheets(self, source: ExcelSource) -> list[str]:
        return self._workbook_reader.list_worksheets(source)
