# -*- coding: utf-8 -*-
<#
.SYNOPSIS
    Kurulu exe'de "ortada beliren konsol penceresi" olmadigini dogrular (v1.2.1).

.DESCRIPTION
    Kullanici bildirimi: "Render sirasinda ekranin ortasinda siyah bir konsol
    penceresi beliriyor." Nedeni, alt sureclerin (ffmpeg, kabuk komutlari)
    Windows'ta konsol penceresi acmasiydi. Duzeltme ``core/subproc.py`` icinde:
    her alt surec ``CREATE_NO_WINDOW`` + ``STARTUPINFO(SW_HIDE)`` ile baslar.

    Bu betik, exe render calisirken periyodik olarak **yeni acilan gorunur
    konsol pencerelerini** sayar (Win32 ``EnumWindows`` + ``IsWindowVisible`` +
    pencere sinifi).

    Baslangicta zaten acik olan pencereler (runner'in kendi PowerShell penceresi
    gibi) **haric** tutulur; yalnizca izleme sirasinda yeni acilanlar ihlal
    sayilir. Kabul olcutu: ``supheli_pencereler == 0``.

    Not: klasik bir konsol penceresinin sahibi ``conhost.exe``'dir; bu yuzden
    PowerShell'in kendi PID'i ile karsilastirmak ise yaramaz. Dislama **pencere
    tanitimi (hwnd)** uzerinden yapilir.

.EXAMPLE
    pwsh -NoProfile -File tools/check_no_console_windows.ps1 `
         -Exe "C:\MuslimStudio\MuslimStudio.exe" -Seconds 25
#>
param(
    [Parameter(Mandatory = $true)][string]$Exe,
    [string[]]$ExtraArgs = @("--render-test", "--render-out", "$env:RUNNER_TEMP\consolecheck"),
    [int]$Seconds = 25,
    [int]$PollMs = 400,
    [string]$LogPath = ""
)

$ErrorActionPreference = "Stop"

if (-not ("ConsoleWatcher" -as [type])) {
Add-Type -TypeDefinition @"
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;

public class ConsoleWatcher {
    public delegate bool EnumProc(IntPtr hWnd, IntPtr lParam);

    [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr p);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern int GetWindowTextLength(IntPtr hWnd);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern int GetClassName(IntPtr hWnd, StringBuilder sb, int max);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);

    //: Konsol penceresi siniflari (klasik konsol + Windows Terminal/conhost)
    static readonly string[] ConsoleClasses = new string[] {
        "ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS",
        "PseudoConsoleWindow"
    };

    /// <summary>Gorunur konsol pencereleri: "hwnd|pid|class" listesi.</summary>
    public static List<string> VisibleConsoles() {
        List<string> found = new List<string>();
        EnumWindows(delegate(IntPtr hWnd, IntPtr lParam) {
            if (!IsWindowVisible(hWnd)) return true;
            if (GetWindowTextLength(hWnd) <= 0) return true;
            StringBuilder sb = new StringBuilder(256);
            GetClassName(hWnd, sb, sb.Capacity);
            string cls = sb.ToString();
            bool isConsole = false;
            foreach (string c in ConsoleClasses) {
                if (cls == c) { isConsole = true; break; }
            }
            if (!isConsole) return true;
            uint pid;
            GetWindowThreadProcessId(hWnd, out pid);
            found.Add(hWnd.ToInt64() + "|" + pid + "|" + cls);
            return true;
        }, IntPtr.Zero);
        return found;
    }
}
"@
}

function Get-Hwnd([string]$entry) {
    return ($entry -split '\|')[0]
}

function Write-Result([string]$verdict) {
    $lines | ForEach-Object { Write-Host $_ }
    if ($LogPath) {
        ($lines + "SONUC=$verdict") | Set-Content -Path $LogPath -Encoding UTF8
        Write-Host ("[bilgi] Sonuc yazildi: " + $LogPath)
    }
}

#: Cikis kodlari — CI bunlari ayirt eder
#:   0 = PASS (konsol penceresi yok)
#:   1 = FAIL (render sirasinda konsol penceresi acildi)  → surum engellenir
#:   2 = ERROR (denetim yapilamadi; or. Windows oturumu yok) → surum engellenmez
$EXIT_PASS = 0
$EXIT_FAIL = 1
$EXIT_ERROR = 2

$lines = @()
$lines += "CONSOLE_WINDOW_CHECK"
$lines += ("exe=" + $Exe)
$proc = $null

try {
    if (-not (Test-Path $Exe)) { throw "Exe yok: $Exe" }

    # 1) Baslangicta acik olan konsollar (bizimki/runner'in ki) — haric tutulur
    $baseline = @{}
    foreach ($item in [ConsoleWatcher]::VisibleConsoles()) {
        $baseline[(Get-Hwnd $item)] = $true
    }
    $lines += ("baslangicta_gorunur_konsol=" + $baseline.Count)
    Write-Host ("[bilgi] Baslangicta gorunur konsol: {0} (haric tutulacak)" -f $baseline.Count)

    # 2) Exe'yi baslat ve izle
    $argList = @()
    if ($ExtraArgs) { $argList = $ExtraArgs }
    $proc = Start-Process -FilePath $Exe -ArgumentList $argList -PassThru -NoNewWindow
    Write-Host ("[bilgi] Exe baslatildi (pid {0}); {1} sn izleniyor..." -f $proc.Id, $Seconds)

    $seen = @{}
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        foreach ($item in [ConsoleWatcher]::VisibleConsoles()) {
            $hwnd = Get-Hwnd $item
            if ($baseline.ContainsKey($hwnd)) { continue }   # onceden vardi
            $seen[$hwnd] = $item                              # yeni acildi
        }
        Start-Sleep -Milliseconds $PollMs
    }

    # 3) Render bitmeden cikmasin; en fazla 120 sn daha bekle
    if (-not $proc.HasExited) {
        $proc | Wait-Process -Timeout 120 -ErrorAction SilentlyContinue
    }
    $exitCode = if ($proc.HasExited) { $proc.ExitCode } else { -1 }
    $lines += ("exe_cikis_kodu=" + $exitCode)
    Write-Host ("[bilgi] Exe cikis kodu: {0}" -f $exitCode)
} catch {
    $lines += ("betik_hatasi=" + $_.Exception.Message)
    if ($LogPath) {
        ($lines + "SONUC=ERROR") | Set-Content -Path $LogPath -Encoding UTF8
    }
    $lines | ForEach-Object { Write-Host $_ }
    # 2 = denetim yapilamadi (gercek ihlal 1'dir; CI bunlari ayirir)
    exit $EXIT_ERROR
}

$suspicious = @($seen.Values)
$lines += ("yeni_gorunur_konsol=" + $suspicious.Count)
$lines += ("supheli_pencereler=" + $suspicious.Count)
foreach ($item in $suspicious) {
    $parts = $item -split '\|'
    $lines += ("  hwnd=" + $parts[0] + " pid=" + $parts[1] + " class=" + $parts[2])
}

if ($suspicious.Count -gt 0) {
    Write-Result "FAIL"
    Write-Host "SONUC=FAIL (render sirasinda konsol penceresi acildi)"
    exit $EXIT_FAIL
}
Write-Result "PASS"
Write-Host "SONUC=PASS (yeni konsol penceresi yok)"
exit $EXIT_PASS
