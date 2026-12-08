# GERÇEK KULLANICI SENARYOSU testi.
#
# Kullanıcı exe'ye çift tıklar: argüman yok, konsol yok, arayüz açılır.
# Bu betik tam olarak bunu dener ve klasik "console=False + sys.stderr is None"
# çökmesini yakalar.
#
# Kullanım:
#   pwsh -File tools/test_gui_launch.ps1 -Exe "dist\MuslimStudio\MuslimStudio.exe"
#   pwsh -File tools/test_gui_launch.ps1 -Exe "$env:LOCALAPPDATA\Programs\MuslimStudio\MuslimStudio.exe" -LogDir "$env:TEMP\sslogs"
#
# Kontroller:
#   1. Süreç argümansız başlatılır (konsol yok).
#   2. 15 sn sonra süreç HÂLÂ çalışıyor olmalı (çökmemiş).
#   3. MainWindowHandle != 0  (ana pencere açılmış).
#   4. Günlükte "Traceback"/"crash"/"CRITICAL" yok; "ana pencere açıldı" var.
#   5. Süreç kapatılır (temiz çıkış).
# Hata durumunda günlük dosyası ::error:: annotation'ına yazılır.

param(
    [Parameter(Mandatory = $true)][string]$Exe,
    [string]$LogDir = "",
    [int]$WaitSeconds = 15
)

$ErrorActionPreference = "Stop"

function Emit-Error([string]$title, [string]$message) {
    $flat = ($message -replace "`r", "" -replace "`n", "%0A")
    $flat = $flat.Replace("%", "%25").Replace("%250A", "%0A")
    if ($flat.Length -gt 3500) { $flat = $flat.Substring(0, 3500) }
    Write-Host "::error title=$title::$flat"
}

function Get-CandidateLogDirs([string]$dir) {
    # Uygulama günlüğü şu sırayla yazar: SETUP_LOG_DIR → %LOCALAPPDATA%\MuslimStudio\logs
    $list = @()
    if ($dir) { $list += $dir }
    if ($env:SETUP_LOG_DIR) { $list += $env:SETUP_LOG_DIR }
    if ($env:LOCALAPPDATA) { $list += (Join-Path $env:LOCALAPPDATA "MuslimStudio\logs") }
    if ($env:APPDATA) { $list += (Join-Path $env:APPDATA "MuslimStudio\logs") }
    return $list
}

# Gerçek kullanıcı senaryosu: native Qt platformu (windows). Üst betikten
# QT_QPA_PLATFORM=offscreen sızmışsa pencere tanıtıcısı (hwnd) oluşmaz.
if ($env:QT_QPA_PLATFORM) {
    Write-Host "QT_QPA_PLATFORM miras alindi: $($env:QT_QPA_PLATFORM) -> kaldiriliyor"
    Remove-Item Env:\QT_QPA_PLATFORM -ErrorAction SilentlyContinue
}

$exePath = (Resolve-Path $Exe).Path
Write-Host "=== GUI acilis testi ==="
Write-Host "Exe: $exePath"
if (-not (Test-Path $exePath)) {
    Emit-Error "Gui-launch" "Exe bulunamadi: $exePath"
    exit 1
}

# Günlük klasörü: -LogDir verilmediyse uygulamanın kullanacağı yeri seç.
# (Workflow SETUP_LOG_DIR tanımlar; uygulama onu %LOCALAPPDATA%'ya tercih eder.)
if (-not $LogDir) {
    if ($env:SETUP_LOG_DIR) { $LogDir = $env:SETUP_LOG_DIR }
    else { $LogDir = Join-Path $env:LOCALAPPDATA "MuslimStudio\logs" }
}
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$env:SETUP_LOG_DIR = $LogDir
Write-Host "LogDir: $LogDir"

# Eski günlükleri temizle ki bu çalıştırmaya ait izler karışmasın
foreach ($d in (Get-CandidateLogDirs $LogDir)) {
    if (Test-Path $d) {
        Get-ChildItem $d -Filter "app.log*" -ErrorAction SilentlyContinue |
            Remove-Item -Force -ErrorAction SilentlyContinue
    }
}
$logFile = Join-Path $LogDir "app.log"

# Gerçek kullanıcı: hiçbir argüman yok, yönlendirme yok, konsol yok.
$proc = Start-Process -FilePath $exePath -PassThru
Write-Host "Baslatildi: pid=$($proc.Id)"

$problems = @()

# 2) 15 saniye bekle; bu süre içinde çökmemeli
$alive = -not $proc.WaitForExit($WaitSeconds * 1000)
$proc.Refresh()
$hwnd = 0
try { $hwnd = [int64]$proc.MainWindowHandle } catch { $hwnd = 0 }
$exitCode = if ($proc.HasExited) { $proc.ExitCode } else { $null }

Write-Host "Alive: $alive  MainWindowHandle: $hwnd  ExitCode: $exitCode"

if (-not $alive) { $problems += "surec $WaitSeconds sn icinde kapandi (cokme?) exit=$exitCode" }
if ($hwnd -eq 0) { $problems += "MainWindowHandle=0 (ana pencere acilmadi)" }

# 4) Günlük kontrolü
$logText = ""
if (Test-Path $logFile) {
    $logText = Get-Content $logFile -Raw -Encoding utf8
    Write-Host "----- app.log (son 30 satir) -----"
    Get-Content $logFile -Encoding utf8 -Tail 30 | ForEach-Object { Write-Host $_ }
    Write-Host "----- /app.log -----"
    if ($logText -match "(?i)Traceback") { $problems += "gunlukte Traceback var" }
    if ($logText -match "(?i)CRITICAL") { $problems += "gunlukte CRITICAL kayit var" }
    if ($logText -match "sys\.stderr is None") { $problems += "stderr None hatasi" }
    if ($logText -notmatch "ana pencere a") { $problems += "gunlukte 'ana pencere acildi' yok" }
} else {
    # Beklenen yer dışına yazılmış olabilir: bilinen konumlara da bak
    foreach ($d in (Get-CandidateLogDirs $LogDir)) {
        $candidate = Join-Path $d "app.log"
        if (Test-Path $candidate) { $logFile = $candidate; break }
    }
    if (Test-Path $logFile) {
        $logText = Get-Content $logFile -Raw -Encoding utf8
        Write-Host "Gunluk bulundu (alternatif konum): $logFile"
        Get-Content $logFile -Encoding utf8 -Tail 30 | ForEach-Object { Write-Host $_ }
        if ($logText -match "(?i)Traceback") { $problems += "gunlukte Traceback var" }
        if ($logText -notmatch "ana pencere a") { $problems += "gunlukte 'ana pencere acildi' yok" }
    } else {
        $problems += "gunluk dosyasi olusmadi: $logFile"
        $problems += "SETUP_LOG_DIR=$($env:SETUP_LOG_DIR) LOCALAPPDATA=$($env:LOCALAPPDATA)"
    }
}

# 5) Kapat
if (-not $proc.HasExited) {
    Write-Host "Surec kapatiliyor..."
    try { $proc.CloseMainWindow() | Out-Null } catch {}
    if (-not $proc.WaitForExit(10000)) { try { $proc.Kill() } catch {} }
}

if ($problems.Count -gt 0) {
    $snippet = ($logText -split "`r?`n") | Select-Object -Last 25
    Emit-Error "Gui-launch" ("Sorunlar: " + ($problems -join " | ") + "`n" + ($snippet -join "`n"))
    exit 1
}

Write-Host "GUI ACILIS TESTI GECTI: argumansiz basladi, pencere acildi, gunluk temiz."
exit 0
