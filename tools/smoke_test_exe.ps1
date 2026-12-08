# Paketlenen ShortsStudio.exe için smoke test.
#
# Kullanım:  pwsh -File tools/smoke_test_exe.ps1 -DistDir "dist\ShortsStudio"
#
# Neden ayrı betik:
#   * exe `console=False` (GUI alt sistemi) derlendiği için çıktısı konsola düşmez;
#     --log ile dosyaya yazdırıyoruz.
#   * `& $exe` bazı durumlarda $LASTEXITCODE bırakmadan döner; Start-Process -Wait
#     her zaman ExitCode verir.
#   * Askıda kalma riskine karşı zaman aşımı var (GUI penceresi açılırsa).
#   * Hata durumunda GitHub Actions annotation'ı yayınlar (log indirilemediğinde de okunur).

param(
    [string]$DistDir = "dist\ShortsStudio",
    [string]$ExeName = "ShortsStudio",
    [int]$TimeoutSeconds = 300
)

$ErrorActionPreference = "Stop"

function Emit-Error([string]$title, [string]$message) {
    $flat = ($message -replace "`r", "" -replace "`n", "%0A")
    $flat = $flat.Replace("%", "%25").Replace("%250A", "%0A")
    if ($flat.Length -gt 3500) { $flat = $flat.Substring(0, 3500) }
    Write-Host "::error title=$title::$flat"
}

# $DistDir mutlak da olabilir (kurulum testi geçici klasör verir)
if ([System.IO.Path]::IsPathRooted($DistDir)) { $distPath = $DistDir }
else { $distPath = Join-Path (Get-Location) $DistDir }
$exe = Join-Path $distPath "$ExeName.exe"
Write-Host "Exe: $exe"
if (-not (Test-Path $exe)) {
    Emit-Error "Exe-smoke-test" "Exe bulunamadi: $exe"
    exit 1
}
Write-Host ("Boyut: {0:N0} bayt" -f (Get-Item $exe).Length)

$log = Join-Path (Get-Location) "selftest-exe.log"
if (Test-Path $log) { Remove-Item $log }

# GUI alt sistemi: offscreen platform ile ekran/oturum gerektirmeden çalışsın.
# (Yalnızca bu betiğin başlattığı süreçler için; eski değer sonda geri konur.)
$prevQt = $env:QT_QPA_PLATFORM
$env:QT_QPA_PLATFORM = "offscreen"

# NOT: Gercek kullanici senaryosu (argumansiz acilis, gercek pencere) ayri bir
# adimda calisir: tools/test_gui_launch.ps1. Burada QT_QPA_PLATFORM=offscreen
# kullandigimiz icin o testi buradan CAGRMIYORUZ (offscreen'de pencere tanitici
# olmaz, MainWindowHandle=0 cikar).

# 0) En temel kontrol: exe hic aciliyor mu? (--version, GUI/arayuz yok)
$verLog = Join-Path (Get-Location) "version-exe.log"
if (Test-Path $verLog) { Remove-Item $verLog }
try {
    $vp = Start-Process -FilePath $exe -ArgumentList @("--version", "--log", $verLog) `
        -PassThru -NoNewWindow -RedirectStandardError "version-exe.err.txt"
    if (-not $vp.WaitForExit(60000)) { try { $vp.Kill() } catch {} }
    Write-Host "version ExitCode: $($vp.ExitCode)  HasExited: $($vp.HasExited)"
} catch {
    Write-Host "version calistirilamadi: $($_.Exception.Message)"
}
if (Test-Path $verLog) {
    Write-Host "----- version-exe.log -----"
    Get-Content $verLog -Encoding utf8 | ForEach-Object { Write-Host $_ }
}
if (Test-Path "version-exe.err.txt") {
    $err = Get-Content "version-exe.err.txt" -Raw
    if ($err) { Write-Host "----- version stderr -----"; Write-Host $err }
}

$proc = $null
$timeout = $false
try {
    $proc = Start-Process -FilePath $exe `
        -ArgumentList @("--selftest", "--with-gui", "--log", $log) `
        -PassThru -NoNewWindow
    if (-not $proc.WaitForExit($TimeoutSeconds * 1000)) {
        $timeout = $true
        try { $proc.Kill() } catch {}
    }
} catch {
    Emit-Error "Exe-smoke-test" "Exe baslatilamadi: $($_.Exception.Message)"
    exit 1
}

$code = if ($proc -and $proc.HasExited) { $proc.ExitCode } else { $null }
Write-Host "ExitCode: $code  Timeout: $timeout"

$text = ""
if (Test-Path $log) {
    $text = Get-Content $log -Raw -Encoding utf8
    Write-Host "----- selftest-exe.log -----"
    Get-Content $log -Encoding utf8 | ForEach-Object { Write-Host $_ }
    Write-Host "----- /log -----"
} else {
    Write-Host "selftest-exe.log OLUSMADI (exe acilmadan coktu olabilir)"
    Write-Host "dist icerigi:"
    Get-ChildItem $distPath | Select-Object Name, Length | Format-Table | Out-String | Write-Host
    $internal = Join-Path $distPath "_internal"
    if (Test-Path $internal) {
        Write-Host "_internal icerigi (ilk 40):"
        Get-ChildItem $internal | Select-Object -First 40 Name | Format-Table | Out-String | Write-Host
    }
}

$problems = @()
if ($timeout) { $problems += "zaman asimi ($TimeoutSeconds s) - exe kapanmadi" }
if ($null -eq $code) { $problems += "cikis kodu alinamadi" }
elseif ($code -ne 0) { $problems += "cikis kodu $code" }
if (-not (Test-Path $log)) { $problems += "log dosyasi yok" }
if ($text -notmatch "SELFTEST_RESULT=PASS") { $problems += "SELFTEST_RESULT=PASS yok" }

if ($problems.Count -gt 0) {
    if ($null -eq $prevQt) { Remove-Item Env:\QT_QPA_PLATFORM -ErrorAction SilentlyContinue }
    else { $env:QT_QPA_PLATFORM = $prevQt }
    $key = ($text -split "`r?`n") |
           Where-Object { $_ -match "(?i)\[X\]|HATA|EKSIK|error|traceback|module|dll|platform" } |
           Select-Object -First 25
    if (-not $key) { $key = ($text -split "`r?`n") | Select-Object -Last 25 }
    if (-not $key) { $key = @("log bos - exe cikti uretmedi") }
    Emit-Error "Exe-smoke-test" ("Cikis=$code Timeout=$timeout Sorunlar: " + ($problems -join ", ") + "`n" + ($key -join "`n"))
    exit 1
}

Write-Host "SMOKE TEST GECTI: dogal ve paketli ortam saglikli."
if ($null -eq $prevQt) { Remove-Item Env:\QT_QPA_PLATFORM -ErrorAction SilentlyContinue }
else { $env:QT_QPA_PLATFORM = $prevQt }
exit 0
