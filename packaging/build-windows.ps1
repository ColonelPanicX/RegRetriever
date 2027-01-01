# Build the RegRetriever Windows app (one folder, no console) with PyInstaller.
# Run from the repository root on Windows, after: uv sync --extra gui
# Output: dist\RegRetriever\RegRetriever.exe, zipped as dist\RegRetriever-windows.zip
# One folder, not one file: Qt's libraries stay separate files, as the LGPL expects.
$ErrorActionPreference = "Stop"
$python = ".\.venv\Scripts\python.exe"
& $python -m pip --version *> $null
& uv pip install --python $python "pyinstaller>=6.10"
& $python -m PyInstaller --noconfirm --clean --windowed `
    --name RegRetriever `
    --icon regretriever\gui\assets\regretriever.ico `
    --collect-data regretriever `
    --copy-metadata regretriever `
    --collect-all playwright `
    --exclude-module tkinter `
    --exclude-module PySide6.QtQml `
    --exclude-module PySide6.QtQuick `
    --exclude-module PySide6.QtQuickWidgets `
    --exclude-module PySide6.QtPdf `
    --exclude-module PySide6.QtPdfWidgets `
    --exclude-module PySide6.QtNetwork `
    --exclude-module PySide6.QtOpenGL `
    --exclude-module PySide6.QtOpenGLWidgets `
    --exclude-module PySide6.QtSql `
    --exclude-module PySide6.QtTest `
    --exclude-module PySide6.QtDesigner `
    --exclude-module PySide6.QtHelp `
    --exclude-module PySide6.QtUiTools `
    --exclude-module PySide6.QtXml `
    --exclude-module PySide6.QtConcurrent `
    --exclude-module PySide6.QtDBus `
    --exclude-module PySide6.QtPrintSupport `
    --exclude-module PySide6.QtSvgWidgets `
    packaging\launcher.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

# Not needed by a widgets-only, English-only app: Qt's software OpenGL fallback (20 MB)
# and Qt's own translations (7 MB).
Remove-Item -Force dist\RegRetriever\_internal\PySide6\opengl32sw.dll -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force dist\RegRetriever\_internal\PySide6\translations -ErrorAction SilentlyContinue

# License notices for the bundled Qt libraries (LGPL-3.0), next to the .exe.
$qt = & $python -c "import PySide6; print(PySide6.__version__)"
Copy-Item LICENSE dist\RegRetriever\LICENSE.txt
$notice = Get-Content packaging\THIRD-PARTY-NOTICES.txt -Raw
Set-Content dist\RegRetriever\THIRD-PARTY-NOTICES.txt ($notice + "`r`nQt version: PySide6 $qt`r`n")
New-Item -ItemType Directory -Force dist\RegRetriever\licenses | Out-Null
Copy-Item packaging\licenses\*.txt dist\RegRetriever\licenses\

Compress-Archive -Force -Path dist\RegRetriever -DestinationPath dist\RegRetriever-windows.zip
Write-Output "Built dist\RegRetriever-windows.zip"
