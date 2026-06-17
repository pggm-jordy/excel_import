"""Internal state management for ExcelReader.

This module handles lazy initialization of all reader components and manages
the state transitions between local-only and Snowflake-enabled modes.
"""

from typing import TypeVar, Callable

from snowflake.snowpark import Session

from ._arrow_table_builder import _ArrowTableBuilder
from ._dataframe_builder import _SnowparkDataFrameBuilder
from ._source_resolver import _ExcelSourceResolver
from ._workbook_reader import _ExcelWorkbookReader

T = TypeVar("T")


class _ReaderStateManager:
    """Manages lazy initialization and state for ExcelReader components."""

    def __init__(
        self,
        session: Session | None = None,
        *,
        stage_name: str | None = None,
        default_sheet: str | None = None,
        has_header: bool = True,
    ) -> None:
        self._session = session
        self._stage_name = stage_name
        self._default_sheet = default_sheet
        self._has_header = has_header

        # Initialize components that will be lazily created
        self._workbook_reader: _ExcelWorkbookReader | None = None
        self._source_resolver: _ExcelSourceResolver | None = None
        self._dataframe_builder: _SnowparkDataFrameBuilder | None = None
        self._arrow_table_builder: _ArrowTableBuilder | None = None

        # Initialize Snowflake-specific components if session is provided
        if session is not None:
            self._initialize_snowflake_components(session)

    def _lazy_init(self, attr_name: str, factory: Callable[[], T]) -> T:
        """Generic lazy initialization helper."""
        attr = getattr(self, f"_{attr_name}", None)
        if attr is None:
            attr = factory()
            setattr(self, f"_{attr_name}", attr)
        return attr

    def get_source_resolver(self) -> _ExcelSourceResolver:
        """Lazily initialize and return the source resolver."""
        if self._source_resolver is None:
            if self._session is None:
                raise ValueError(
                    "Session is required to resolve sources. Set it via set_session() or pass it during initialization."
                )
            self._source_resolver = _ExcelSourceResolver(self._session, stage_name=self._stage_name)
        return self._source_resolver

    def get_workbook_reader(self) -> _ExcelWorkbookReader:
        """Lazily initialize and return the workbook reader."""
        if self._workbook_reader is None:
            self._workbook_reader = _ExcelWorkbookReader(
                source_resolver=self.get_source_resolver(),
                default_sheet=self._default_sheet,
            )
        return self._workbook_reader

    def get_dataframe_builder(self) -> _SnowparkDataFrameBuilder:
        """Lazily initialize and return the dataframe builder."""
        if self._dataframe_builder is None:
            if self._session is None:
                raise ValueError(
                    "Session is required to build Snowflake DataFrames. Set it via set_session() or pass it during initialization."
                )
            self._dataframe_builder = _SnowparkDataFrameBuilder(
                self._session,
                workbook_reader=self.get_workbook_reader(),
                default_has_header=self._has_header,
            )
        return self._dataframe_builder

    def get_arrow_table_builder(self) -> _ArrowTableBuilder:
        """Lazily initialize and return the arrow table builder."""
        if self._arrow_table_builder is None:
            self._arrow_table_builder = _ArrowTableBuilder(
                workbook_reader=self.get_workbook_reader(),
                default_has_header=self._has_header,
            )
        return self._arrow_table_builder

    def set_session(self, session: Session) -> None:
        """Set or update the Snowflake session.

        This allows you to start with local operations (e.g., to_duckdb) and later
        enable Snowflake operations by setting a session.
        """
        self._initialize_snowflake_components(session)

    def _initialize_snowflake_components(self, session: Session) -> None:
        """Initialize Snowflake-dependent components."""
        self._session = session
        self._source_resolver = _ExcelSourceResolver(session, stage_name=self._stage_name)
        self._workbook_reader = _ExcelWorkbookReader(
            source_resolver=self._source_resolver,
            default_sheet=self._default_sheet,
        )
        self._dataframe_builder = _SnowparkDataFrameBuilder(
            session,
            workbook_reader=self._workbook_reader,
            default_has_header=self._has_header,
        )
        self._arrow_table_builder = _ArrowTableBuilder(
            workbook_reader=self._workbook_reader,
            default_has_header=self._has_header,
        )

