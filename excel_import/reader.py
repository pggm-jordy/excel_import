from snowflake.snowpark import DataFrame, Session

from ._internal._reader_state_manager import _ReaderStateManager
from ._internal._types import ExcelSchema, ExcelSource, ExcelSourceSpec

__all__ = ["ExcelReader", "ExcelSourceSpec"]


class ExcelReader:
    """Read Excel files into Snowpark DataFrames or DuckDB connections.

    ExcelReader supports reading from local files or Snowflake stages.
    The session parameter is optional - you can use to_duckdb() and list_worksheets()
    without a session, then add one later via set_session() if needed for Snowflake operations.
    """

    def __init__(
        self,
        session: Session | None = None,
        *,
        stage_name: str | None = None,
        default_sheet: str | None = None,
        has_header: bool = True,
    ) -> None:
        """Initialize ExcelReader.

        Args:
            session: Optional Snowflake session for DataFrame operations.
                Can be set later via set_session().
            stage_name: Optional Snowflake stage name for reading files from stages.
            default_sheet: Default worksheet name when not explicitly provided.
            has_header: Whether sheets have header rows (default: True).
        """
        self._state = _ReaderStateManager(
            session=session,
            stage_name=stage_name,
            default_sheet=default_sheet,
            has_header=has_header,
        )

    def set_session(self, session: Session) -> None:
        """Set or update the Snowflake session.

        This allows you to start with local operations (e.g., to_duckdb) and later
        enable Snowflake operations by setting a session.

        Args:
            session: Snowflake session to use for DataFrame operations.
        """
        self._state.set_session(session)

    # Internal properties for testing/introspection
    @property
    def _source_resolver(self):
        """Access to internal source resolver (for testing)."""
        return self._state._source_resolver

    @property
    def _workbook_reader(self):
        """Access to internal workbook reader (for testing)."""
        return self._state._workbook_reader

    @property
    def _dataframe_builder(self):
        """Access to internal dataframe builder (for testing)."""
        return self._state._dataframe_builder

    @property
    def _arrow_table_builder(self):
        """Access to internal arrow table builder (for testing)."""
        return self._state._arrow_table_builder

    def to_df(
        self,
        source: ExcelSource,
        *,
        sheet_name: str | None = None,
        schema: ExcelSchema = None,
        has_header: bool | None = None,
        skip_empty_area: bool = False,
    ) -> DataFrame:
        """Read Excel file(s) into a Snowpark DataFrame.

        Args:
            source: File path, directory, stage path, or ExcelSourceSpec list.
            sheet_name: Worksheet name to read. Overridden by per-file sheet_name.
            schema: Schema mapping for column type coercion.
            has_header: Whether the sheet has headers. Overrides default_sheet setting.
            skip_empty_area: Skip empty rows and columns at boundaries.

        Returns:
            Snowpark DataFrame with the Excel data.
        """
        resolved_sources = self._state.get_source_resolver().resolve(source)
        dataframes = [
            self._state.get_dataframe_builder().build(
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
        """Read Excel file(s) and write to a Snowflake table.

        Args:
            source: File path, directory, stage path, or ExcelSourceSpec list.
            table_name: Snowflake table name to write to.
            sheet_name: Worksheet name to read. Overridden by per-file sheet_name.
            schema: Schema mapping for column type coercion.
            has_header: Whether the sheet has headers. Overrides default_sheet setting.
            skip_empty_area: Skip empty rows and columns at boundaries.
            mode: Write mode: "append", "overwrite", "ignore", "error" (default: "overwrite").
        """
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
        """Read Excel file(s) into a DuckDB connection.

        Does not require a Snowflake session. Reads directly to Apache Arrow tables.

        Args:
            source: File path, directory, stage path, or ExcelSourceSpec list.
            table_name: Table name to register in DuckDB.
            sheet_name: Worksheet name to read. Overridden by per-file sheet_name.
            schema: Schema mapping for column type coercion.
            has_header: Whether the sheet has headers. Overrides default_sheet setting.
            skip_empty_area: Skip empty rows and columns at boundaries.

        Returns:
            DuckDB connection with the data registered as table_name.

        Raises:
            ModuleNotFoundError: If DuckDB or PyArrow are not installed.
        """
        try:
            import duckdb
            import pyarrow as pa
        except ModuleNotFoundError as exc:
            raise ModuleNotFoundError(
                "DuckDB support is optional. Install the package with the 'duckdb' extra, for example: pip install excel-import[duckdb]"
            ) from exc

        resolved_sources = self._state.get_source_resolver().resolve(source)
        tables = [
            self._state.get_arrow_table_builder().build(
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
        """List worksheet names in an Excel file.

        Does not require a Snowflake session for local files.

        Args:
            source: File path or stage path to a single Excel file.

        Returns:
            List of worksheet names in the file.
        """
        return self._state.get_workbook_reader().list_worksheets(source)

