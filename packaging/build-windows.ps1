# Build the RegRetriever Windows app. Run from the repository root on Windows, after:
# uv sync --extra gui. The steps are in packaging\build.py, shared with the Linux build.
$ErrorActionPreference = "Stop"
$python = ".\.venv\Scripts\python.exe"
& uv pip install --python $python "pyinstaller>=6.10"
& $python packaging\build.py app
if ($LASTEXITCODE -ne 0) { throw "the build failed" }
