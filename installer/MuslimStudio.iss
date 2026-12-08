; ===========================================================================
;  Muslim Studio — Inno Setup kurulum betiği
;
;  Derleme (CI veya yerel):
;    ISCC.exe /DAppVersion=1.2.0 installer\MuslimStudio.iss
;
;  Girdi: dist\MuslimStudio\  (PyInstaller tek klasör çıktısı, _internal dahil)
;  Çıktı: installer\out\MuslimStudio-Setup-<sürüm>.exe
;
;  Tasarım kararları:
;   * PrivilegesRequired=lowest  → yönetici izni istemez (kullanıcı kurulumu)
;   * Varsayılan klasör          → {localappdata}\Programs\MuslimStudio
;     (Program Files yazılamayabilir; uygulama veriyi %APPDATA%'da tutar)
;   * Sıkıştırma lzma2/ultra     → tek dosyada küçük kurulum
;   * Türkçe + İngilizce arayüz, kaldırıcı dahil
;   * Eski "Shorts Studio" kurulumu (varsa) kaldırılır, kısayolları temizlenir
; ===========================================================================

#ifndef AppVersion
  #define AppVersion "1.2.0"
#endif

#define AppName        "Muslim Studio"
#define AppPublisher   "Muslim Studio (açık kaynak)"
#define AppExeName     "MuslimStudio.exe"
#define AppId          "{{7C4F2E4B-8B1D-4C0E-9E5F-3D6A1C2B9F10}}"
; NOT: GUID v1.0.x ile aynıdır (güncelleme yolu korunur); eski "Shorts Studio"
; kurulumu [Code] bölümünde ada göre bulunup sessizce kaldırılır.
#define SourceDir      "..\dist\MuslimStudio"
#define OutputDir      "out"

[Setup]
AppId={#AppId}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL=https://github.com/buraksungr/muslim
AppSupportURL=https://github.com/buraksungr/muslim/issues
AppUpdatesURL=https://github.com/buraksungr/muslim/releases
VersionInfoVersion={#AppVersion}
VersionInfoDescription={#AppName} Kurulum
VersionInfoProductName={#AppName}
VersionInfoProductVersion={#AppVersion}

; --- Kurulum yeri: kullanıcı klasörü, yönetici gerekmez ---
DefaultDirName={localappdata}\Programs\MuslimStudio
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
AllowNoIcons=yes
UsePreviousAppDir=yes

; --- Çıktı ---
OutputDir={#OutputDir}
OutputBaseFilename=MuslimStudio-Setup-{#AppVersion}
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppName} {#AppVersion}

; --- Sıkıştırma ---
Compression=lzma2/ultra64
SolidCompression=yes
LZMAUseSeparateProcess=yes

; --- Görünüm / uyumluluk ---
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "turkish"; MessagesFile: "compiler:Languages\Turkish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: checkedonce
Name: "startmenuicon"; Description: "{cm:CreateQuickLaunchIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: checkedonce

[Files]
; PyInstaller çıktısının TAMAMI (assets, _internal, FFmpeg dahil)
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon
Name: "{userprograms}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; Tasks: startmenuicon

[Run]
; Kurulum sonunda başlat (varsayılan işaretli). /VERYSILENT kurulumda çalışmaz.
Filename: "{app}\{#AppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(AppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

; --- Eski kurulumun kalıntıları (v1.1.0 marka değişikliği) ---
[InstallDelete]
Type: files; Name: "{group}\Shorts Studio.lnk"
Type: files; Name: "{autodesktop}\Shorts Studio.lnk"
Type: files; Name: "{userprograms}\Shorts Studio.lnk"
Type: files; Name: "{userappdata}\Microsoft\Windows\Start Menu\Programs\Shorts Studio.lnk"
Type: files; Name: "{app}\ShortsStudio.exe"
Type: dirifempty; Name: "{autodesktop}\Shorts Studio"

[UninstallDelete]
; Kaldırma sırasında uygulama klasöründe kalan izler
Type: filesandordirs; Name: "{app}\_internal"
Type: dirifempty; Name: "{app}"

[Code]
// Kaldırıcı testlerde sessiz çalışabilsin diye ek bir şey gerekmiyor;
// ancak kurulum sürümünü doğrulamak için küçük bir yardımcı.
function GetAppVersion(Param: String): String;
begin
  Result := '{#AppVersion}';
end;

// Eski "Shorts Studio" kurulumu varsa sessizce kaldırır.
// Kullanıcı verisi (%APPDATA%\ShortsStudio) SİLİNMEZ; uygulama ilk açılışta
// yeni klasöre kopyalar (logging_setup.migrate_legacy_data).
procedure UninstallLegacyKey(Root: Integer; const SubKey: String);
var
  ResultCode: Integer;
  DisplayName: String;
  UninstallString: String;
  TargetDir: String;
begin
  if not RegQueryStringValue(Root, SubKey, 'DisplayName', DisplayName) then exit;
  if (Pos('Shorts Studio', DisplayName) = 0) and
     (Pos('ShortsStudio', DisplayName) = 0) then exit;
  if RegQueryStringValue(Root, SubKey, 'UninstallString', UninstallString) then begin
    // Tırnakları temizle ve sessiz bayrakları ekle
    UninstallString := RemoveQuotes(UninstallString);
    if Exec(UninstallString, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '',
            SW_HIDE, ewWaitUntilTerminated, ResultCode) then
      Log('Eski Shorts Studio kaldirildi: ' + DisplayName
          + ' (kod ' + IntToStr(ResultCode) + ')')
    else
      Log('Eski kurulum calistirilamadi: ' + UninstallString);
  end;
  if RegQueryStringValue(Root, SubKey, 'InstallLocation', TargetDir) then
    Log('Eski kurulum klasoru: ' + TargetDir);
end;

// Yetki yoksa sessizce geç (kurulum asla burada durmamalı)
procedure SafeDelTree(const Directory: String);
begin
  try
    if DirExists(Directory) then
      DelTree(Directory, True, True, True);
  except
    Log('Silinemedi (yetki): ' + Directory);
  end;
end;

procedure RemoveLegacyInstall();
var
  Names: TArrayOfString;
  I: Integer;
  Base: String;
begin
  // 1) Kayıt defterindeki eski kaldırıcıları bul ve çalıştır
  //    (AppId bilinmediği için ada göre aranır — sürümden bağımsız).
  if RegGetSubkeyNames(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall', Names) then
    for I := 0 to GetArrayLength(Names) - 1 do
      UninstallLegacyKey(HKCU,
        'Software\Microsoft\Windows\CurrentVersion\Uninstall\' + Names[I]);
  if IsAdminInstallMode then
    if RegGetSubkeyNames(HKLM, 'Software\Microsoft\Windows\CurrentVersion\Uninstall', Names) then
      for I := 0 to GetArrayLength(Names) - 1 do
        UninstallLegacyKey(HKLM,
          'Software\Microsoft\Windows\CurrentVersion\Uninstall\' + Names[I]);

  // 2) Kaldırıcı silinmişse kalan klasörleri temizle
  Base := ExpandConstant('{localappdata}\Programs\');
  SafeDelTree(Base + 'ShortsStudio');
  SafeDelTree(Base + 'Shorts Studio');
  SafeDelTree(ExpandConstant('{pf}\ShortsStudio'));
  SafeDelTree(ExpandConstant('{pf}\Shorts Studio'));

  // 3) Eski kısayollar
  DeleteFile(ExpandConstant('{userappdata}\Microsoft\Windows\Start Menu\Programs\Shorts Studio.lnk'));
  DeleteFile(ExpandConstant('{userappdata}\Microsoft\Windows\Start Menu\Programs\ShortsStudio.lnk'));
  DeleteFile(ExpandConstant('{autodesktop}\Shorts Studio.lnk'));
  DeleteFile(ExpandConstant('{autodesktop}\ShortsStudio.lnk'));
  DeleteFile(ExpandConstant('{group}\Shorts Studio.lnk'));
  RemoveDir(ExpandConstant('{userappdata}\Microsoft\Windows\Start Menu\Programs\Shorts Studio'));
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then
    RemoveLegacyInstall();
end;
