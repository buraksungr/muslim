# -*- coding: utf-8 -*-
<#
.SYNOPSIS
    Kurulu exe'de "ortada beliren konsol penceresi" olmadigini dogrular (v1.2.1).

.DESCRIPTION
    Kullanici bildirimi: "Render sirasinda ekranin ortasinda siyah bir konsol
    penceresi beliriyor." Nedeni, alt sureclerin (ffmpeg, kabuk komutlari)
    Windows'ta konsol penceresi acmasiydi. Duzeltme ``core/subproc.py`` icinde:
    her alt surec ``CREATE_NO_WINDOW`` + ``STARTUPINFO(SW_HIDE)`` ile baslar.

    Bu betik, exe render calisirken periyodik olarak **gorunur konsol
    pencerelerini** sayar (Win32 ``EnumWindows`` + ``GetWindowThreadProcessId``
    + ``IsWindowVisible`` + pencere sinifi). Kendi PowerShell penceremiz ve
    runner'in kendi pencereleri haric tutulur.

    Kabul olcutu: ``console_windows == 0``.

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

Add-Type -AssemblyName System.Windows.Forms | Out-Null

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
        "PseudoConsoleWindow", "Windows.UI.Core.CoreWindow"
    };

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
            found.Add("pid=" + pid + " class=" + cls);
            return true;
        }, IntPtr.Zero);
        return found;
    }
}
"@
}

function Get-Count {
    return @([ConsoleWatcher]::VisibleConsoles())
}

Write-Host "[bilgi] Kendi PowerShell penceresi haric tutulacak."
$before = Get-Count
Write-Host ("[bilgi] Baslangicta gorunur konsol: {0}" -f @($before).Count)

if (-not (Test-Path $Exe)) { throw "Exe yok: $Exe" }
$argList = @()
if ($ExtraArgs) { $argList = $ExtraArgs }

$proc = Start-Process -FilePath $Exe -ArgumentList $argList -PassThru -NoNewWindow
Write-Host ("[bilgi] Exe baslatildi (pid {0}); {1} sn izleniyor..." -f $proc.Id, $Seconds)

$worst = 0
$seen = @{}
$deadline = (Get-Date).AddSeconds($Seconds)
while ((Get-Date) -lt $deadline) {
    $now = Get-Count
    $count = @($now).Count
    if ($count -gt $worst) { $worst = $count }
    foreach ($item in $now) {
        if ($item -match "pid=(\d+)") {
            $pidValue = [int]$Matches[1]
            # Kendi kabugumuzu ve izlenen exe'yi sayma
            if ($pidValue -eq $PID) { continue }
            if ($pidValue -eq $proc.Id) { continue }
            $seen[$item] = $true
        }
    }
    Start-Sleep -Milliseconds $PollMs
}

$alive = -not $proc.HasExited
if ($alive) {
    # Render bitmeden cikmasin; en fazla 120 sn daha bekle
    $proc | Wait-Process -Timeout 120 -ErrorAction SilentlyContinue
}
$exitCode = if ($proc.HasExited) { $proc.ExitCode } else { -1 }
Write-Host ("[bilgi] Exe cikis kodu: {0}" -f $exitCode)

$suspicious = @($seen.Keys)
$lines = @()
$lines += "CONSOLE_WINDOW_CHECK"
$lines += ("exe=" + $Exe)
$lines += ("gorunur_konsol_zirve=" + $worst)
$lines += ("supheli_pencereler=" + $suspicious.Count)
foreach ($item in $suspicious) { $lines += ("  " + $item) }
if ($LogPath) {
    $lines | Set-Content -Path $LogPath -Encoding UTF8
    Write-Host ("[bilgi] Sonuc yazildi: " + $LogPath)
}
$lines | ForEach-Object { Write-Host $_ }

# runner'in kendi konsolu (Windows PowerShell) her zaman gorunur olabilir;
# bu yuzden yalnizca **yeni** konsol pencereleri (izleme sirasinda acilan) hata sayilir.
$childConsoles = $suspicious | Where-Object { $_ -notmatch "class=ConsoleWindowClass pid=$PID" }
if (@($childConsoles).Count -gt 0) {
    Write-Host "SONUC=FAIL (render sirasinda konsol penceresi acildi)"
    exit 1
}
Write-Host "SONUC=PASS (konsol penceresi yok)"
exit 0
