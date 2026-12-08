@echo off
REM ===================================================================
REM  Muslim Studio — Windows tek klasörlük .exe paketi
REM  Sonuç: dist\MuslimStudio\MuslimStudio.exe
REM
REM  CI (GitHub Actions) uyumu:
REM   * /ci bayrağı (veya CI ortam değişkeni): hiçbir adımda "pause" yapmaz.
REM   * --selftest çıktısı dosyaya yönlendirilip ECHO edilir (exe console=False).
REM   * Herhangi bir hata ERRORLEVEL != 0 ile çıkar.
REM ===================================================================
setlocal enabledelayedexpansion
cd /d "%~dp0"

set "CI_MODE=0"
if /i "%~1"=="/ci" set "CI_MODE=1"
if /i "%~1"=="--ci" set "CI_MODE=1"
if not "%CI%"=="" set "CI_MODE=1"

echo.
echo === Muslim Studio paketleme ===
echo.

REM 1) Python 3.11 (yoksa 3.x, yoksa python) — blok içi değişken genişletme
REM    sorunlarını önlemek için goto tabanlı seçim kullanılır.
set "PY="
py -3.11 --version >nul 2>nul
if errorlevel 1 goto try_py3
set "PY=py -3.11"
goto have_py
:try_py3
py -3 --version >nul 2>nul
if errorlevel 1 goto try_python
set "PY=py -3"
goto have_py
:try_python
python --version >nul 2>nul
if errorlevel 1 goto no_py
set "PY=python"
:have_py
%PY% --version

REM 2) Sanal ortam
if exist ".venv\Scripts\python.exe" (
    echo [1/5] Mevcut sanal ortam kullaniliyor.
    goto have_venv
)
echo [1/5] Sanal ortam olusturuluyor...
%PY% -m venv .venv
if errorlevel 1 (
    echo [HATA] venv olusturulamadi.
    goto fail
)
:have_venv
set "VPY=.venv\Scripts\python.exe"

echo [2/5] Bagimliliklar kuruluyor...
"%VPY%" -m pip install --upgrade pip --quiet
if errorlevel 1 goto fail
"%VPY%" -m pip install -r requirements-dev.txt
if errorlevel 1 goto fail

REM 3) FFmpeg ikilisini onceden indir (paketleme icin sart)
echo [3/5] FFmpeg ikilisi hazirlaniyor (imageio-ffmpeg)...
"%VPY%" -c "import imageio_ffmpeg,sys; p=imageio_ffmpeg.get_ffmpeg_exe(); print('FFmpeg:', p); sys.exit(0 if p else 1)"
if errorlevel 1 (
    echo [HATA] FFmpeg indirilemedi. Internet baglantinizi kontrol edin.
    goto fail
)

REM 4) Kaynak koddan hizli ortam testi (arayuz acilmadan)
echo [4/5] Ortam testi (kaynak)...
"%VPY%" -m muslim_studio --selftest
if errorlevel 1 echo [UYARI] Kaynak testinde eksikler var; paketleme yine denenecek.

REM 5) PyInstaller (6.x: cipher kaldirildi, spec bu surume gore yazildi)
echo [5/5] PyInstaller ile paketleniyor...
"%VPY%" -m PyInstaller muslim_studio.spec --noconfirm --clean
if errorlevel 1 (
    echo [HATA] Paketleme basarisiz.
    goto fail
)

if not exist "dist\MuslimStudio\MuslimStudio.exe" (
    echo [HATA] dist\MuslimStudio\MuslimStudio.exe olusmadi.
    goto fail
)

REM 5b) Paket icerigi: FFmpeg + fontlar + Qt platform eklentisi
echo Paket icerigi dogrulaniyor...
"%VPY%" "tools\verify_bundle.py" "dist\MuslimStudio"
if errorlevel 1 goto fail

echo.
echo ===================================================
echo  TAMAM!  dist\MuslimStudio\MuslimStudio.exe
echo  Bu klasorun tamamini kopyalayarak tasiyabilirsiniz.
echo ===================================================
echo.

REM --- Smoke test: exe console=False oldugu icin cikti dosyaya alinir ---
if not exist "build" mkdir "build"
set "SELFTEST_LOG=build\selftest.log"
echo Paket test ediliyor: MuslimStudio.exe --selftest --with-gui
"dist\MuslimStudio\MuslimStudio.exe" --selftest --with-gui --log "%SELFTEST_LOG%" >nul 2>&1
set "SELFTEST_RC=%ERRORLEVEL%"
type "%SELFTEST_LOG%"
findstr /C:"SELFTEST_RESULT=PASS" "%SELFTEST_LOG%" >nul
if errorlevel 1 (
    echo [HATA] Kendi kendine test PASS isareti uretmedi.
    goto fail
)
if not "%SELFTEST_RC%"=="0" (
    echo.
    echo [HATA] Paketlenen exe kendi kendine testi gecemedi ^(cikis kodu %SELFTEST_RC%^).
    goto fail
)
echo Paket testi gecti.
goto ok

:no_py
echo [HATA] Python bulunamadi. https://www.python.org/downloads/ adresinden
echo        Python 3.11+ kurun ve "Add python.exe to PATH" secenegini isaretleyin.
:fail
if "%CI_MODE%"=="0" pause
exit /b 1

:ok
if "%CI_MODE%"=="0" pause
exit /b 0
