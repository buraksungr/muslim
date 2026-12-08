@echo off
REM ===================================================================
REM  Shorts Studio — Windows tek klasörlük .exe paketi
REM  Sonuç: dist\ShortsStudio\ShortsStudio.exe
REM ===================================================================
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo.
echo === Shorts Studio paketleme ===
echo.

REM 1) Python kontrolu (3.11+ onerilir)
where py >nul 2>nul
if %errorlevel%==0 (
    set PY=py -3.11
    %PY% --version >nul 2>nul || set PY=py -3
) else (
    where python >nul 2>nul
    if errorlevel 1 (
        echo [HATA] Python bulunamadi. https://www.python.org/downloads/ adresinden
        echo        Python 3.11+ kurun ve "Add python.exe to PATH" secenegini isaretleyin.
        pause
        exit /b 1
    )
    set PY=python
)
%PY% --version

REM 2) Sanal ortam
if not exist ".venv\Scripts\python.exe" (
    echo [1/5] Sanal ortam olusturuluyor...
    %PY% -m venv .venv || (echo [HATA] venv olusturulamadi & pause & exit /b 1)
) else (
    echo [1/5] Mevcut sanal ortam kullaniliyor.
)
set VPY=.venv\Scripts\python.exe

echo [2/5] Bagimliliklar kuruluyor...
"%VPY%" -m pip install --upgrade pip --quiet
"%VPY%" -m pip install -r requirements-dev.txt || (echo [HATA] pip kurulumu basarisiz & pause & exit /b 1)

REM 3) FFmpeg ikilisini onceden indir (paketleme icin sart)
echo [3/5] FFmpeg ikilisi hazirlaniyor (imageio-ffmpeg)...
"%VPY%" -c "import imageio_ffmpeg,sys; p=imageio_ffmpeg.get_ffmpeg_exe(); print('FFmpeg:', p); sys.exit(0 if p else 1)" || (
    echo [HATA] FFmpeg indirilemedi. Internet baglantinizi kontrol edin. & pause & exit /b 1
)

REM 4) Hizli kendi kendine test (arayuz acilmadan)
echo [4/5] Ortam testi...
"%VPY%" -m shorts_studio --selftest
if errorlevel 1 (
    echo [UYARI] Kendi kendine testte eksikler var. Yine de paketleme denenecek.
)

REM 5) PyInstaller
echo [5/5] PyInstaller ile paketleniyor...
"%VPY%" -m PyInstaller shorts_studio.spec --noconfirm --clean || (
    echo [HATA] Paketleme basarisiz. & pause & exit /b 1
)

echo.
echo ===================================================
echo  TAMAM!  dist\ShortsStudio\ShortsStudio.exe
echo  Bu klasorun tamamini kopyalayarak tasiyabilirsiniz.
echo ===================================================
echo.
echo Paket test ediliyor...
"dist\ShortsStudio\ShortsStudio.exe" --selftest
pause
