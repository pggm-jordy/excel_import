from collections.abc import Sequence
from pathlib import Path

from snowflake.snowpark import Session

from ._types import ExcelSource, ExcelSourceItem, ExcelSourceSpec, _ResolvedExcelSource


class _ExcelSourceResolver:
    _SUPPORTED_EXTENSIONS = {".xls", ".xlsx", ".xlsm", ".xlsb"}

    def __init__(self, session: Session, *, stage_name: str | None) -> None:
        self._session = session
        self._stage_name = stage_name

    def resolve(self, source: ExcelSource) -> list[_ResolvedExcelSource]:
        if self._stage_name is not None:
            return self._resolve_stage_sources(source)

        return self._resolve_local_sources(source)

    def _resolve_stage_sources(self, source: ExcelSource) -> list[_ResolvedExcelSource]:
        resolved_sources: list[_ResolvedExcelSource] = []
        for source_item in self._normalize_source_items(source):
            stage_path = source_item.path
            if not isinstance(stage_path, str):
                raise TypeError(
                    "When stage_name is set, source must use stage-relative string paths such as 'file.xlsx' or '/folder'."
                )

            stage_location = self._build_stage_location(stage_path)
            source_suffix = Path(stage_path).suffix.lower()
            if source_suffix:
                if source_suffix not in self._SUPPORTED_EXTENSIONS:
                    supported_extensions = ", ".join(sorted(self._SUPPORTED_EXTENSIONS))
                    raise ValueError(
                        f"Unsupported file extension for stage source: {stage_path}. Supported Excel extensions: {supported_extensions}"
                    )
                resolved_sources.append(_ResolvedExcelSource(stage_location, sheet_name=source_item.sheet_name))
                continue

            file_paths = sorted(
                file_info.name
                for file_info in self._session.file.list(stage_location)
                if Path(file_info.name).suffix.lower() in self._SUPPORTED_EXTENSIONS
            )
            if not file_paths:
                raise ValueError(f"No supported Excel files were found in stage path '{stage_location}'.")

            resolved_sources.extend(
                _ResolvedExcelSource(file_path, sheet_name=source_item.sheet_name) for file_path in file_paths
            )

        return resolved_sources

    def _resolve_local_sources(self, source: ExcelSource) -> list[_ResolvedExcelSource]:
        resolved_sources: list[_ResolvedExcelSource] = []
        for source_item in self._normalize_source_items(source):
            path = Path(source_item.path)
            if path.is_dir():
                file_paths = sorted(
                    candidate
                    for candidate in path.iterdir()
                    if candidate.is_file() and candidate.suffix.lower() in self._SUPPORTED_EXTENSIONS
                )
                if not file_paths:
                    raise ValueError(f"No supported Excel files were found in '{path}'.")
                resolved_sources.extend(
                    _ResolvedExcelSource(candidate, sheet_name=source_item.sheet_name) for candidate in file_paths
                )
                continue

            if not path.exists():
                raise ValueError(f"Path '{path}' does not exist.")

            if not path.is_file():
                raise ValueError(f"Path '{path}' must point to a file or directory.")

            self._validate_supported_excel_paths([path], context="local file")
            resolved_sources.append(_ResolvedExcelSource(path, sheet_name=source_item.sheet_name))

        return resolved_sources

    def _normalize_source_items(self, source: ExcelSource) -> list[ExcelSourceSpec]:
        if isinstance(source, ExcelSourceSpec):
            return [source]

        if isinstance(source, (str, Path)):
            return [ExcelSourceSpec(source)]

        source_items = list(source)
        if not source_items:
            raise ValueError("At least one file path is required.")

        normalized_items: list[ExcelSourceSpec] = []
        for source_item in source_items:
            if isinstance(source_item, ExcelSourceSpec):
                normalized_items.append(source_item)
            elif isinstance(source_item, (str, Path)):
                normalized_items.append(ExcelSourceSpec(source_item))
            else:
                raise TypeError(
                    "Source sequences must contain only path strings, Path objects, or ExcelSourceSpec instances."
                )

        return normalized_items

    def _build_stage_location(self, source: str) -> str:
        stage_name = self._stage_name.strip() if self._stage_name is not None else ""
        if not stage_name:
            raise ValueError("stage_name must not be empty when provided.")
        if not stage_name.startswith("@"):
            stage_name = f"@{stage_name}"

        normalized_source = source.strip()
        if not normalized_source:
            raise ValueError("Stage source must not be empty.")
        if normalized_source.startswith("@"):
            raise ValueError("When stage_name is set, source must be stage-relative and must not include '@'.")
        if "\\" in normalized_source or (len(normalized_source) >= 2 and normalized_source[1] == ":"):
            raise ValueError(
                "When stage_name is set, source must use Snowflake stage-style paths such as 'file.xlsx' or '/folder'."
            )

        normalized_source = normalized_source.lstrip("/")
        if not normalized_source:
            return stage_name.rstrip("/")
        return f"{stage_name.rstrip('/')}/{normalized_source}"

    def _validate_supported_excel_paths(self, paths: Sequence[str | Path], *, context: str) -> None:
        """Validate that all paths have supported Excel extensions."""
        unsupported_paths = [str(path) for path in paths if Path(path).suffix.lower() not in self._SUPPORTED_EXTENSIONS]
        if unsupported_paths:
            supported_extensions = ", ".join(sorted(self._SUPPORTED_EXTENSIONS))
            rendered_paths = ", ".join(unsupported_paths)
            raise ValueError(
                f"Unsupported file extension for {context}: {rendered_paths}. Supported Excel extensions: {supported_extensions}"
            )
