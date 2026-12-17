# Build the RegRetriever Windows app (one folder, no console) with PyInstaller.
# Run from the repository root on Windows, after: uv sync --extra gui
# Output: dist\RegRetriever\RegRetriever.exe, zipped as dist\RegRetriever-windows.zip
$ErrorActionPreference = "Stop"
$python = ".\.venv\Scripts\python.exe"
& $python -m pip --version *> $null
& uv pip install --python $python "pyinstaller>=6.10"
& $python -m PyInstaller --noconfirm --clean --windowed `
    --name RegRetriever `
    --collect-data customtkinter `
    --collect-data regretriever `
    --copy-metadata regretriever `
    --collect-all playwright `
    packaging\launcher.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
Compress-Archive -Force -Path dist\RegRetriever -DestinationPath dist\RegRetriever-windows.zip
Write-Output "Built dist\RegRetriever-windows.zip"
