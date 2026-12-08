; ===========================================================================
;  Shorts Studio — Inno Setup kurulum betiği
;
;  Derleme (CI veya yerel):
;    ISCC.exe /DAppVersion=1.0.3 installer\ShortsStudio.iss
;
;  Girdi: dist\ShortsStudio\  (PyInstaller tek klasör çıktısı, _internal dahil)
;  Çıktı: installer\out\ShortsStudio-Setup-<sürüm>.exe
;
;  Tasarım kararları:
;   * PrivilegesRequired=lowest  → yönetici izni istemez (kullanıcı kurulumu)
;   * Varsayılan klasör          → {localappdata}\Programs\ShortsStudio
;     (Program Files yazılamayabilir; uygulama veriyi %APPDATA%'da tutar)
;   * Sıkıştırma lzma2/ultra     → tek dosyada küçük kurulum
;   * Türkçe + İngilizce arayüz, kaldırıcı dahil
; ===========================================================================

#ifndef AppVersion
  #define AppVersion "1.0.3"
#endif

#define AppName        "Shorts Studio"
#define AppPublisher   "Shorts Studio (açık kaynak)"
#define AppExeName     "ShortsStudio.exe"
#define AppId          "{{7C4F2E4B-8B1D-4C0E-9E5F-3D6A1C2B9F10}"
#define SourceDir      "..\dist\ShortsStudio"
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
DefaultDirName={localappdata}\Programs\ShortsStudio
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
AllowNoIcons=yes
UsePreviousAppDir=yes

; --- Çıktı ---
OutputDir={#OutputDir}
OutputBaseFilename=ShortsStudio-Setup-{#AppVersion}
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
