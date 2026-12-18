@echo off
rem myFTP release build: compile, test, build the zip + MSI, and (only with
rem --upload) tag, push and publish a GitHub release.
rem
rem   release.bat [--skip-tests] [--date YYYY.MM.DD]
rem       Local build only: dist\myftp-YYYY.MM.DD.zip + .msi + SHA-256 file.
rem       Nothing is tagged, pushed or uploaded.
rem   release.bat --upload
rem       The local build, then: tag YYYY.MM.DD, push the branch and the tag,
rem       and create GitHub release "myftp-YYYY.MM.DD" with the artifacts.
rem       Re-running on the same day REPLACES that day's tag and release.
rem       Requires a clean git tree, gh authenticated, and asks to confirm.
rem
rem Layout of the release: myftp-tray.exe and myftp-server.exe (onedir
rem PyInstaller builds merged into one folder with a shared _internal),
rem plus static\ templates\ assets\ lib\ beside them. packaging\ holds the
rem PyInstaller specs, the WiX product authoring and release_tools.py.
setlocal EnableDelayedExpansion
cd /d "%~dp0"

set "UPLOAD=0"
set "SKIP_TESTS=0"
set "DATE_OVERRIDE="

:parse_args
if "%~1"=="" goto :args_done
if /i "%~1"=="--upload" (set "UPLOAD=1" & shift & goto :parse_args)
if /i "%~1"=="--skip-tests" (set "SKIP_TESTS=1" & shift & goto :parse_args)
if /i "%~1"=="--date" (set "DATE_OVERRIDE=%~2" & shift & shift & goto :parse_args)
if /i "%~1"=="--help" goto :usage
if "%~1"=="-h" goto :usage
if "%~1"=="/" goto :usage
echo Unknown argument: %~1
goto :usage_fail
:args_done

where python >nul 2>nul
if errorlevel 1 (
    echo Python was not found. Install it from https://www.python.org/downloads/
    exit /b 1
)

rem ---- release date: YYYY.MM.DD (override with --date) -------------------
if defined DATE_OVERRIDE (set "RELDATE=%DATE_OVERRIDE%") else (
    for /f "usebackq delims=" %%D in (`powershell -NoProfile -Command "(Get-Date).ToString('yyyy.MM.dd')"`) do set "RELDATE=%%D"
)
python packaging\release_tools.py msi-version "%RELDATE%" >nul 2>nul
if errorlevel 1 (
    echo Invalid release date "%RELDATE%" - expected YYYY.MM.DD.
    exit /b 1
)
for /f "usebackq delims=" %%V in (`python packaging\release_tools.py msi-version "%RELDATE%"`) do set "MSIVERSION=%%V"

set "TAG=%RELDATE%"
set "ZIPNAME=myftp-%RELDATE%.zip"
set "MSINAME=myftp-%RELDATE%.msi"
set "SHANAME=myftp-%RELDATE%-sha256.txt"
set "NOTES=dist\RELEASE_NOTES-%RELDATE%.md"

echo ============================================================
echo  myFTP release %RELDATE%  (tag %TAG%, MSI version %MSIVERSION%)
echo ============================================================

rem ---- upload prechecks: fail fast, before building anything -------------
if "%UPLOAD%"=="1" (
    where git >nul 2>nul || (echo git was not found on PATH. & exit /b 1)
    where gh >nul 2>nul || (echo GitHub CLI ^(gh^) was not found on PATH. Install it from https://cli.github.com/ & exit /b 1)
    gh auth status >nul 2>&1
    if errorlevel 1 (echo gh is not authenticated - run: gh auth login & exit /b 1)
    git status --porcelain > "%TEMP%\myftp-release-status.txt"
    set "DIRTY="
    for /f "usebackq delims=" %%L in ("%TEMP%\myftp-release-status.txt") do set "DIRTY=1"
    if defined DIRTY (
        echo Working tree is not clean - commit or stash first, then release.
        git status --short
        exit /b 1
    )
    rem A same-day rebuild replaces that day's tag/release instead of failing.
    set "REPLACE_TAG="
    git rev-parse -q --verify "refs/tags/%TAG%" >nul 2>nul
    if not errorlevel 1 set "REPLACE_TAG=1"
    git ls-remote --tags origin "refs/tags/%TAG%" > "%TEMP%\myftp-release-remote.txt"
    set "REMOTETAG="
    for /f "usebackq delims=" %%L in ("%TEMP%\myftp-release-remote.txt") do set "REMOTETAG=1"
    if defined REMOTETAG set "REPLACE_TAG=1"
    if defined REPLACE_TAG echo Tag %TAG% already exists - the upload step will replace that day's release.
    for /f "usebackq delims=" %%B in (`git rev-parse --abbrev-ref HEAD`) do set "BRANCH=%%B"
    if "%BRANCH%"=="HEAD" (echo Detached HEAD - check out the branch to release first. & exit /b 1)
)

rem ---- [1/8] compile-check + tests ---------------------------------------
echo.
echo === [1/8] Compile-check ===
python -m compileall -q scripts tray.pyw packaging
if errorlevel 1 goto :fail
if "%SKIP_TESTS%"=="1" (
    echo Tests skipped ^(--skip-tests^).
) else (
    echo Running the test suite...
    python test\run_tests.py
    if errorlevel 1 goto :fail
)

rem ---- [2/8] build tools --------------------------------------------------
echo.
echo === [2/8] Build tools ===
python -c "import PyInstaller" >nul 2>nul
if errorlevel 1 (
    echo Installing PyInstaller...
    python -m pip install PyInstaller
    if errorlevel 1 goto :fail
)
python -c "import PySide6" >nul 2>nul
if errorlevel 1 (
    echo Installing the tray dependencies ^(requirements.txt^)...
    python -m pip install -r requirements.txt
    if errorlevel 1 goto :fail
)
python -c "import PIL" >nul 2>nul
if errorlevel 1 (
    echo Installing Pillow ^(bundled into the server exe for image previews^)...
    python -m pip install Pillow
    if errorlevel 1 goto :fail
)
python -c "import pillow_heif" >nul 2>nul
if errorlevel 1 (
    echo Installing pillow-heif ^(bundled for HEIC previews^)...
    python -m pip install pillow-heif
    if errorlevel 1 goto :fail
)

rem ---- [3/8] compile the exes (PyInstaller, onedir) -----------------------
echo.
echo === [3/8] PyInstaller: myftp-server.exe + myftp-tray.exe ===
if exist "dist\pyi" rmdir /s /q "dist\pyi"
if exist "build\server" rmdir /s /q "build\server"
if exist "build\tray" rmdir /s /q "build\tray"
python -m PyInstaller --noconfirm --clean --workpath "build\server" --distpath "dist\pyi" packaging\myftp-server.spec
if errorlevel 1 goto :fail
python -m PyInstaller --noconfirm --clean --workpath "build\tray" --distpath "dist\pyi" packaging\myftp-tray.spec
if errorlevel 1 goto :fail

rem ---- [4/8] stage one merged folder --------------------------------------
echo.
echo === [4/8] Staging dist\stage\myftp ===
if exist "dist\stage" rmdir /s /q "dist\stage"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; New-Item -ItemType Directory -Force 'dist\stage\myftp' | Out-Null; Copy-Item -Recurse -Force 'dist\pyi\myftp-server\*' 'dist\stage\myftp\'; Copy-Item -Recurse -Force 'dist\pyi\myftp-tray\*' 'dist\stage\myftp\'; Copy-Item -Force 'LICENSE','README.md' 'dist\stage\myftp\'"
if errorlevel 1 goto :fail
if not exist "dist\stage\myftp\myftp-tray.exe" (echo Staged myftp-tray.exe is missing. & goto :fail)
if not exist "dist\stage\myftp\myftp-server.exe" (echo Staged myftp-server.exe is missing. & goto :fail)
python packaging\release_tools.py stamp-version "dist\stage\myftp" "%TAG%" >nul
if errorlevel 1 goto :fail

rem ---- [5/8] smoke-test the staged exes -----------------------------------
echo.
echo === [5/8] Smoke test ===
python packaging\release_tools.py smoke "dist\stage\myftp"
if errorlevel 1 goto :fail

rem ---- [6/8] zip ------------------------------------------------------------
echo.
echo === [6/8] Zip: %ZIPNAME% ===
if exist "dist\%ZIPNAME%" del /q "dist\%ZIPNAME%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "Compress-Archive -Path 'dist\stage\myftp' -DestinationPath 'dist\%ZIPNAME%' -Force"
if errorlevel 1 goto :fail

rem ---- [7/8] MSI (WiX v3 candle/light; fetched once if not on PATH) -------
echo.
echo === [7/8] MSI: %MSINAME% ===
set "CANDLE="
where candle >nul 2>nul && set "CANDLE=candle"
if not defined CANDLE if exist "dist\tools\wix3\candle.exe" set "CANDLE=dist\tools\wix3\candle.exe"
if not defined CANDLE (
    echo WiX Toolset not found - downloading the pinned v3.14.1 binaries ^(41 MB, once^)...
    if not exist "dist\tools" mkdir "dist\tools"
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Invoke-WebRequest -Uri 'https://github.com/wixtoolset/wix3/releases/download/wix3141rtm/wix314-binaries.zip' -OutFile 'dist\tools\wix314-binaries.zip'"
    if errorlevel 1 (
        echo The WiX download failed ^(offline?^). Install WiX v3.14 from https://wixtoolset.org/ and re-run.
        goto :fail
    )
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -Force 'dist\tools\wix314-binaries.zip' -DestinationPath 'dist\tools\wix3-extract'"
    if errorlevel 1 goto :fail
    for /f "usebackq delims=" %%C in (`powershell -NoProfile -Command "(Get-ChildItem -Recurse -Filter candle.exe 'dist\tools\wix3-extract' | Select-Object -First 1).FullName"`) do set "CANDLE=%%C"
    if not defined CANDLE (echo candle.exe was not in the WiX download. & goto :fail)
    echo Using WiX at %CANDLE%
)
for %%F in ("%CANDLE%") do set "WIXDIR=%%~dpF"
set "LIGHT=%WIXDIR%light.exe"
if "%CANDLE%"=="candle" set "LIGHT=light.exe"
if not exist "dist\gen" mkdir "dist\gen"
python packaging\release_tools.py wix-fragment "dist\stage\myftp" "dist\gen\files.wxs"
if errorlevel 1 goto :fail
"%CANDLE%" -nologo -arch x64 -dStagingDir="%CD%\dist\stage\myftp" -dProductVersion=%MSIVERSION% -out dist\gen\ packaging\product.wxs "dist\gen\files.wxs"
if errorlevel 1 goto :fail
"%LIGHT%" -nologo -b "%CD%\dist\stage\myftp" -out "dist\%MSINAME%" "dist\gen\product.wixobj" "dist\gen\files.wixobj"
if errorlevel 1 goto :fail

rem ---- checksums + release notes -------------------------------------------
echo.
echo === Checksums + release notes ===
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-FileHash -Algorithm SHA256 'dist\%ZIPNAME%','dist\%MSINAME%' | ForEach-Object { '{0}  {1}' -f $_.Hash.ToLower(), (Split-Path $_.Path -Leaf) } | Set-Content -Encoding ascii 'dist\%SHANAME%'"
if errorlevel 1 goto :fail
python packaging\release_tools.py notes "%NOTES%" "%RELDATE%" "%ZIPNAME%" "%MSINAME%" "dist\%SHANAME%"
if errorlevel 1 goto :fail

dir "dist\%ZIPNAME%" "dist\%MSINAME%" "dist\%SHANAME%"

rem ---- [8/8] tag + upload (only with --upload) -------------------------------
if not "%UPLOAD%"=="1" (
    echo.
    echo Local build only - nothing was tagged or uploaded.
    echo Re-run with --upload to tag %TAG% and publish the GitHub release.
    exit /b 0
)

echo.
echo === [8/8] Tag and publish ===
choice /M "Create tag %TAG%, push %BRANCH%, and publish release myftp-%RELDATE% on GitHub"
if errorlevel 2 (
    echo Upload cancelled - the local artifacts in dist\ are untouched, and any existing %TAG% release is untouched too.
    exit /b 0
)
rem Replace a same-day release/tag (deleted only now that the new build and
rem tests have succeeded). Each delete tolerates "nothing there" - the
rem precheck may have seen a local-only or remote-only tag.
if defined REPLACE_TAG (
    echo Replacing existing tag/release %TAG%...
    gh release delete "%TAG%" --yes --cleanup-tag >nul 2>&1
    git push origin ":refs/tags/%TAG%" >nul 2>&1
    git tag -d "%TAG%" >nul 2>&1
)
git tag -a "%TAG%" -m "myftp-%RELDATE%"
if errorlevel 1 goto :fail
git push origin "%BRANCH%"
if errorlevel 1 (echo The local tag %TAG% exists but the branch push failed - resolve it, then push both manually. & goto :fail)
git push origin "%TAG%"
if errorlevel 1 (echo The local tag %TAG% exists but its push failed - retry: git push origin %TAG% & goto :fail)
gh release create "%TAG%" --title "myftp-%RELDATE%" --notes-file "%NOTES%" "dist\%ZIPNAME%" "dist\%MSINAME%" "dist\%SHANAME%"
if errorlevel 1 (echo The tag is pushed but the release creation failed - retry: gh release create %TAG% --title "myftp-%RELDATE%" --verify-tag --notes-file "%NOTES%" "dist\%ZIPNAME%" "dist\%MSINAME%" "dist\%SHANAME%" & goto :fail)
echo.
echo Published release myftp-%RELDATE% at tag %TAG%.
gh release view "%TAG%" --json url -q .url
exit /b 0

:fail
echo.
echo RELEASE FAILED - see the output above. Nothing was tagged or uploaded
echo unless a step above already said otherwise.
exit /b 1

:usage
echo myFTP release script - build the zip + MSI for a YYYY.MM.DD release.
echo.
echo   release.bat [--skip-tests] [--date YYYY.MM.DD]
echo       Compile, test, build dist\myftp-YYYY.MM.DD.zip and .msi locally.
echo       Nothing is tagged, pushed or uploaded.
echo   release.bat --upload [--skip-tests] [--date YYYY.MM.DD]
echo       As above, then tag YYYY.MM.DD, push, and publish the GitHub
echo       release "myftp-YYYY.MM.DD" with the zip, the MSI and checksums.
echo       Building again on the same day replaces that day's release.
exit /b 0

:usage_fail
exit /b 1
