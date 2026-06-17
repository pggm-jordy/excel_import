# excel-import

Read Excel files from local paths or a Snowflake stage, using either Snowflake as compute or duckdb for local compute.

## Installation

```bash
pip install -e .
```

For DuckDB support:

```bash
pip install -e .[duckdb]
```

For local development and tests:

```bash
pip install -e .[test]
pytest
```

### Install from GitHub

Because the repository is hosted on GitHub, you can install it directly with `pip`:

```bash
pip install "git+https://github.com/OWNER/REPO.git"
```

With DuckDB support:

```bash
pip install "excel-import[duckdb] @ git+https://github.com/OWNER/REPO.git"
```

You can also target a branch, tag, or commit:

```bash
pip install "git+https://github.com/OWNER/REPO.git@main"
pip install "git+https://github.com/OWNER/REPO.git@v0.1.0"
```

## Two scenario's to load Excel files

### 1. Work in Snowflake (Snowpark compute)

Use this path when your target is Snowflake.

- Methods: `to_df()`, `to_snowflake_table()`
- Session: required during `ExcelReader` initialization
- Compute: Snowflake

```python
from snowflake.snowpark import Session
from excel_import import ExcelReader

session = Session.builder.config("connection_name", "MY_CONNECTION").create()
reader = ExcelReader(session)
```

### 2. Explore locally with DuckDB (local compute)

Use this path when you want local exploration on your own machine.

- Method: `to_duckdb()`
- Session: not required at initialization
- Compute: your local PC

```python
from excel_import import ExcelReader

reader = ExcelReader()
con = reader.to_duckdb("./data/orders.xlsx", table_name="orders")
```

If you start with DuckDB and later need Snowflake, you can add a session with `set_session(session)`.

## How files are read

This section describes source and worksheet resolution rules that apply to both scenarios (`to_df()`/`to_snowflake_table()` and `to_duckdb()`).

`ExcelReader` always does two things in order:

1. Resolve the source into one or more Excel files.
2. Choose one worksheet per resolved file.

When you do not provide a sheet name, the worksheet is chosen in this order:

1. `ExcelSourceSpec.sheet_name` for that specific file, if present.
2. The method-level `sheet_name=` argument, if present.
3. The `default_sheet=` configured on `ExcelReader`, if present.
4. Otherwise, the first worksheet in that workbook.

That means the reader can handle different worksheet names per file, but only when the files are passed explicitly as `ExcelSourceSpec` values.

### Scenario 1: one file, no sheet name

If you pass a single file and do not provide a sheet name, the reader uses `default_sheet=` if you configured one. If not, it reads the first worksheet in the workbook.

```python
df = reader.to_df("./data/file1.xlsx")
```

### Scenario 2: one file, explicit sheet name

If you want a specific worksheet from one file, pass `sheet_name=`.

```python
df = reader.to_df("./data/file1.xlsx", sheet_name="Sheet1")
```

### Scenario 3: all files in one directory, same sheet name

If every file in a directory should be read from the same worksheet, pass the directory and one shared `sheet_name=`.

```python
df = reader.to_df("./data", sheet_name="Sheet1")
```

The same pattern works in stage mode as well:

```python
df = reader.to_df("/incoming", sheet_name="Sheet1")
```

### Scenario 4: all files in one directory, each file has a different sheet name

If each file should use a different worksheet name, a bare directory path is not enough, because the directory itself cannot describe per-file sheet choices. In that case, enumerate the files explicitly with `ExcelSourceSpec`.

```python
df = reader.to_df(
	[
		ExcelSourceSpec("./data/file1.xlsx", sheet_name="Sheet1"),
		ExcelSourceSpec("./data/file2.xlsx", sheet_name="Pets"),
		ExcelSourceSpec("./data/file3.xlsx", sheet_name="Orders"),
	]
)
```

The same idea works for stage files:

```python
df = reader.to_df(
	[
		ExcelSourceSpec("incoming/file1.xlsx", sheet_name="Sheet1"),
		ExcelSourceSpec("incoming/file2.xlsx", sheet_name="Pets"),
	]
)
```

If you mix a method-level `sheet_name=` with `ExcelSourceSpec`, the per-file `ExcelSourceSpec.sheet_name` wins for that file. The method-level `sheet_name=` is only the fallback.

## DuckDB output

Use `to_duckdb()` when you want to read Excel files directly into a DuckDB connection instead of creating a Snowpark DataFrame first.
This path executes locally and uses your machine's compute resources.

`to_duckdb()` uses the same source resolution and worksheet selection rules as `to_df()`:

- a single file can use `sheet_name=`
- a directory can be read with one shared `sheet_name=`
- multiple files can each use their own worksheet via `ExcelSourceSpec`

The method returns a DuckDB connection with the resulting data registered as the table name you provide.

### Single local file to DuckDB

```python
con = reader.to_duckdb(
	"./data/orders.xlsx",
	table_name="orders",
)

con.sql("select * from orders").show()
```

### Single local file with an explicit worksheet

```python
con = reader.to_duckdb(
	"./data/orders.xlsx",
	table_name="orders",
	sheet_name="Sheet1",
)
```

### Directory with one shared worksheet name

```python
con = reader.to_duckdb(
	"./data",
	table_name="orders",
	sheet_name="Sheet1",
)
```

### Multiple files with different worksheet names

```python
con = reader.to_duckdb(
	[
		ExcelSourceSpec("./data/file1.xlsx", sheet_name="Sheet1"),
		ExcelSourceSpec("./data/file2.xlsx", sheet_name="Pets"),
	],
	table_name="orders",
)
```

### Stage files to DuckDB

```python
reader = ExcelReader(session, stage_name="@my_stage")

con = reader.to_duckdb(
	[
		ExcelSourceSpec("incoming/file1.xlsx", sheet_name="Sheet1"),
		ExcelSourceSpec("incoming/file2.xlsx", sheet_name="Pets"),
	],
	table_name="orders",
)
```

Internally, the DuckDB path reads the Calamine rows directly into a `pyarrow.Table`, then registers that Arrow table in DuckDB. It does not rely on Snowpark `to_pandas()`.

## Optional session: start local, add Snowflake later

You can create an `ExcelReader` without a session for local file operations. This is useful when you want to start by exploring data with DuckDB, and optionally add Snowflake later.

### Start with DuckDB, no session required

```python
from excel_import import ExcelReader

# Create reader without session for local files only
reader = ExcelReader()

# Use to_duckdb() without a session
con = reader.to_duckdb(
    "./data/orders.xlsx",
    table_name="orders",
)

con.sql("select * from orders").show()

# You can also list worksheets without a session
worksheet_names = reader.list_worksheets("./data/orders.xlsx")
```

### Add session later to enable Snowflake

```python
from snowflake.snowpark import Session
from excel_import import ExcelReader

# Start with just local file operations
reader = ExcelReader()

# ... do some DuckDB exploration ...

# Later, when you need Snowflake, set the session
session = Session.builder.config("connection_name", "MY_CONNECTION").create()
reader.set_session(session)

# Now you can use Snowflake operations
dataframe = reader.to_df("./data/orders.xlsx")
reader.to_snowflake_table("./data/orders.xlsx", table_name="orders")
```

## Local files

Use local mode when `stage_name` is not set. In this mode, filesystem paths and local directories are allowed.

```python
from snowflake.snowpark import Session

from excel_import import ExcelReader, ExcelSourceSpec


session = Session.builder.config("connection_name", "MY_CONNECTION").create()

reader = ExcelReader(session)

# Once you initiated an ExcelReader object, you can also read
# the sheet names of that file
worksheet_names = reader.list_worksheets("./data/orders.xlsx")

dataframe = reader.to_df("./data/orders.xlsx")
directory_dataframe = reader.to_df("./data")


different_sheets = reader.to_df(
	[
		ExcelSourceSpec("./data/file1.xlsx", sheet_name="Sheet1"),
		ExcelSourceSpec("./data/file2.xlsx", sheet_name="Pets"),
	]
)
```

## Snowflake stage files

Use stage mode when `stage_name` is set. In this mode, the source must be a stage-relative string such as `"file.xlsx"`, `"folder/file.xlsx"`, or `"/folder"`.

```python
from snowflake.snowpark import Session

from excel_import import ExcelReader, ExcelSourceSpec


session = Session.builder.config("connection_name", "MY_CONNECTION").create()

reader = ExcelReader(session, stage_name="@my_stage")

single_file = reader.to_df("my_file.xlsx")
subfolder_file = reader.to_df("my_files/file_one.xlsx")
directory_files = reader.to_df("/my_files")
worksheet_names = reader.list_worksheets("my_file.xlsx")

different_sheets = reader.to_df(
	[
		ExcelSourceSpec("my_file.xlsx", sheet_name="Sheet1"),
		ExcelSourceSpec("my_files/file_two.xlsx", sheet_name="Pets"),
	]
)
```

With `stage_name="@my_stage"`, these sources resolve like this:

- `"my_file.xlsx"` -> `"@my_stage/my_file.xlsx"`
- `"my_files/file_one.xlsx"` -> `"@my_stage/my_files/file_one.xlsx"`
- `"/my_files"` -> files listed under `"@my_stage/my_files"`

Windows-style local paths such as `"C:\\my_file.xlsx"` are rejected in stage mode.

## Validation behavior

- Supported Excel extensions are `.xls`, `.xlsx`, `.xlsm`, and `.xlsb`.
- Duplicate header names are normalized deterministically, for example `Amount`, `Amount_2`, `Amount_3`.
- Rows with more cells than the resolved worksheet schema are rejected with row, sheet, and file context.
- Type coercion failures include row, column, file, and target type details.