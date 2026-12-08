# Shorts Studio — Ücretsiz YouTube Shorts Video Üretici (Windows)

Sıcak, loş, kehribar tonlu sinematik arka planlar üzerine **daktilo efektiyle**
başlık + ayet listesi yazan, **1080×1920 / 9:16 / 30 FPS / MP4 (H.264)** videolar
üreten masaüstü uygulaması.

<p align="center">
  <img src="docs/ornek-1-orta.png" width="300" alt="Örnek çıktı — İnşirah Suresi">
  <img src="docs/ornek-2-baslangic.png" width="300" alt="Örnek çıktı — video başlangıcı">
</p>

**Her şey ücretsiz:** ücretli API, lisanslı kütüphane veya abonelik yoktur.
Yapay zekâ arka planı isterse Cloudflare Workers AI'ın **ücretsiz** katmanı,
başlık/açıklama önerisi isterse Gemini'nin **ücretsiz** anahtarı kullanılır —
ikisi de tamamen opsiyoneldir. Anahtar yoksa uygulama internetsiz **prosedürel**
arka planla çalışmaya devam eder.

---

## İndir (en kolay yol)

Hazır Windows sürümü — **Python kurmanız gerekmez**, FFmpeg ve fontlar pakete dahildir:

1. **[ShortsStudio-windows-x64.zip](https://github.com/buraksungr/muslim/releases/latest/download/ShortsStudio-windows-x64.zip)** dosyasını indirin
   (tüm sürümler: [Releases](https://github.com/buraksungr/muslim/releases)).
2. Zip'i **bir klasöre çıkarın** (tüm dosyalar birlikte kalmalı — exe tek başına taşınmaz).
3. **`ShortsStudio.exe`** dosyasına çift tıklayın.

> Windows SmartScreen "bilinmeyen yayımcı" uyarısı verirse: **Ek bilgi → Yine de çalıştır**.
> Dosyaları taşımadan önce çıkarmanız yeterlidir.

Doğrulama (isteğe bağlı):

```bat
ShortsStudio.exe --selftest --with-gui --log selftest.log
```

`selftest.log` içinde `SELFTEST_RESULT=PASS` satırı varsa her şey hazırdır
(`Sonuç: TÜM KONTROLLER GEÇTİ`). Exe konsolsuz derlendiği için sonucu `--log`
ile dosyaya yazdırmak en güvenilir yoldur.

---

## İçindekiler

1. [Özellikler](#1-özellikler)
2. [Kurulum (Windows)](#2-kurulum-windows)
3. [Hızlı başlangıç](#3-hızlı-başlangıç)
4. [API anahtarları (opsiyonel)](#4-api-anahtarları-opsiyonel)
5. [Arayüz rehberi](#5-arayüz-rehberi)
6. [Video tasarımı ve efektler](#6-video-tasarımı-ve-efektler)
7. [Proje dosyası ve çıktılar](#7-proje-dosyası-ve-çıktılar)
8. [.exe paketleme](#8-exe-paketleme)
9. [Mimari](#9-mimari)
10. [Testler](#10-testler)
11. [Sorun giderme](#11-sorun-giderme)
12. [Yasal / dini notlar ve lisanslar](#12-yasal--dini-notlar-ve-lisanslar)

---

## 1. Özellikler

| Alan | Destek |
|---|---|
| Çıktı | MP4 · H.264 (libx264, `yuv420p`, CRF 18, `+faststart`) · 1080×1920 · 30 FPS · 15–20 sn |
| Arka plan | (a) Cloudflare Workers AI `@cf/black-forest-labs/flux-1-schnell` <br> (b) kullanıcı görseli <br> (c) internetsiz prosedürel resim |
| Hareket | Ken Burns (1.00 → 1.07, ease-in-out, çok hafif kayma), fener ışıması, toz parçacıkları, vinyet, film grain |
| Yazı | Daktilo efekti (harf başına ~0,15 sn fade-in), süs çizgileri, yarı saydam panel, gölge, imleç |
| Font | Gömülü OFL serif: **EB Garamond**, **Cormorant Garamond** — Türkçe `İ ı ş ğ ç ö ü â î û` tam destek |
| Ses | Opsiyonel ambiyans/müzik, 1 sn fade-in/out, döngü, ses düzeyi |
| İçerik | `api.alquran.cloud` üzerinden **anahtarsız** Türkçe meal (kutsal metin asla LLM'e üretilmez) |
| Meta veri | Opsiyonel Gemini ile başlık/açıklama/hashtag ve arka plan prompt varyasyonu |
| Üretim | Kuyruk (toplu render), iptal, canlı önizleme, ilerleme çubuğu, günlük |
| Proje | JSON kaydet/aç, çıktı klasörü seçimi, her videonun yanına `.txt` |

---

## 2. Kurulum (Windows)

> Hazır `.exe` paketini kullanacaksanız yukarıdaki [İndir](#i̇ndir-en-kolay-yol)
> bölümü yeterlidir; bu bölüm kaynaktan çalıştırmak/derlemek içindir.

### 2.0 Gereksinimler

* **Windows 10/11 (64-bit)**
* **Python 3.11+** — [python.org/downloads](https://www.python.org/downloads/) (kurulumda
  *“Add python.exe to PATH”* işaretleyin)
* İnternet yalnızca **ilk kurulumda** (pip paketleri + FFmpeg ikilisi) ve opsiyonel
  AI/meal özellikleri için gerekir. Render tamamen çevrimdışı çalışır.

### 2.1 Kaynaktan çalıştırma

```bat
git clone <bu-depo>
cd muslim
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m shorts_studio
```

İlk çalıştırmada `imageio-ffmpeg` paketi FFmpeg ikilisini (libx264 + aac) kendisi
indirir; **kullanıcı ayrıca FFmpeg kurmak zorunda değildir**.

### 2.2 Ortamı doğrula

```bat
python -m shorts_studio --selftest
```

Çıktıda fontlar, FFmpeg, klasörler ve paketler kontrol edilir:

```
Shorts Studio — kendi kendini test
====================================================
 ✓ Font: EB Garamond / regular → EBGaramond-Regular.ttf
 ✓ Türkçe glif testi (İnşirah) genişlik: 187.4px
 ✓ FFmpeg: ...\imageio_ffmpeg\binaries\ffmpeg-win-x86_64-....exe
 ✓ Veri klasörü: C:\Users\<kullanıcı>\AppData\Roaming\ShortsStudio
...
Sonuç: TÜM KONTROLLER GEÇTİ
```

### 2.3 Veri klasörleri

| Ne | Yer |
|---|---|
| Ayarlar (API anahtarları dahil) | `%APPDATA%\ShortsStudio\config.json` |
| Arka plan kütüphanesi | `%APPDATA%\ShortsStudio\backgrounds\` |
| Varsayılan çıktı | `%APPDATA%\ShortsStudio\output\` |

Depodan çalıştırırken bu klasörler `userdata/` altında oluşur
(`SHORTS_STUDIO_HOME` ortam değişkeniyle değiştirilebilir).

---

## 3. Hızlı başlangıç

1. Uygulamayı açın → **1 · İçerik** sekmesi gelir.
2. Başlık: `İnşirah Suresi` · Alt başlık: `(94. Sure)` · Metin: ayet satırları.
3. **Sure/ayet getir…** ile meali API'den çekebilir, düzenleyebilirsiniz.
4. **2 · Arka Plan** → mod seçin. Anahtar yoksa *c) Prosedürel* ile devam edin.
5. Sağdaki önizlemeye tıklayarak **fener ışıma noktaları** ekleyin.
6. **Bu videoyu üret** → `output/` klasöründe `.mp4` + `.txt`.

Örnek üretim (GUI olmadan, hat testi için):

```bat
python tools\make_demo.py --out demo_output
```

Tipik süreler (4 çekirdekli bir dizüstünde): 17 sn'lik video ≈ **25–45 sn** render.

---

## 4. API anahtarları (opsiyonel)

Hiçbir anahtar kodda **sabit değildir**. Hepsi **Araçlar → Ayarlar / API anahtarları**
ekranından girilir ve yalnızca yerel `config.json` dosyasında saklanır.

### 4.1 Cloudflare Workers AI (yapay zekâ arka planı)

1. [dash.cloudflare.com](https://dash.cloudflare.com) → ücretsiz hesap açın
   (kredi kartı gerekmez).
2. Sağ paneldeki **Account ID**'yi kopyalayın → Ayarlar → *Hesap kimliği*.
3. **My Profile → API Tokens → Create Token** → **Workers AI** şablonunu seçin
   (izin: *Account → Workers AI → Read*) → token'ı kopyalayın.
4. Token'ı *API token* alanına yapıştırın → **Bağlantıyı test et**.

Model: `@cf/black-forest-labs/flux-1-schnell` (4 adım, hızlı, ücretsiz günlük kota).
Model **1024×1024 kare** üretir; 9:16 için uygulama blur'lı yansıtma ile genişletir ve
bunu arayüzde bildirir. Prompt'a `vertical composition` eklerseniz kompozisyon daha
iyi olur.

> Hata, kota (429) veya internet yoksa uygulama **otomatik olarak prosedürel yedeğe**
> düşer, günlüğe ve ekrana uyarı yazar. Render hiçbir zaman anahtar yüzünden durmaz.

### 4.2 Gemini (yalnızca meta veri — opsiyonel)

1. [aistudio.google.com/app/apikey](https://aistudio.google.com/app/apikey) →
   **Create API key** (ücretsiz).
2. Ayarlar → *Gemini API anahtarı* → **Bağlantıyı test et**.

Kullanım alanları: YouTube **başlık / açıklama / hashtag** önerisi ve **arka plan prompt
varyasyonları**. **Kutsal metin üretmez**; ayetler yalnızca `api.alquran.cloud`'dan gelir.

### 4.3 api.alquran.cloud (anahtarsız)

Sure/ayet diyaloğu sure numarası (1–114), Türkçe meal sürümü ve ayet aralığı seçtirir;
meali indirip düzenlemenize izin verir. Hiçbir anahtar gerekmez.

---

## 5. Arayüz rehberi

```
┌──────────────────────────────┬───────────────────────────────────────┐
│ Video 1/3            ◀  ▶    │  Önizleme                             │
│ [1·İçerik][2·Arka Plan][3·Yazı]   (tuvale tıkla → fener noktası)     │
│  Başlık / Alt başlık / Metin │  [Önizle]  An: ─────●──  80%          │
│  Süre 15–20 sn               ├───────────────────────────────────────┤
│  Sure/ayet getir…            │  Render ve kuyruk                     │
│  Yayın metni (.txt)          │  [Kuyruğa ekle][Çoğalt][Sil]          │
│                              │  • 1. İnşirah Suresi · 17 sn           │
│                              │  Çıktı: C:\...\output      [Klasör][Aç]│
│                              │  [Bu videoyu üret][Kuyruğu üret][İptal]│
│                              │  ▓▓▓▓▓▓▓░░░░  ilerleme / günlük        │
└──────────────────────────────┴───────────────────────────────────────┘
```

* **Önizleme tuvali**: sol tık = ışıma noktası, sol tık + sürükle = çoklu nokta,
  sağ tık = son noktayı sil, orta tık = tümünü sil. Noktalar normalize (0–1)
  koordinattır, çözünürlükten bağımsızdır.
* **An kaydırıcısı**: videonun %'si — daktilonun herhangi bir anını kontrol edin.
* **Kuyruk**: “Kuyruğa ekle/Çoğalt” ile birden fazla video; **Kuyruğu üret** hepsini
  sırayla üretir. Çift tık = düzenlemek için aç.
* Kısayollar: `Ctrl+P` önizle, `Ctrl+R` üret, `Ctrl+S` kaydet, `Ctrl+,` ayarlar,
  `Ctrl+Q` sure getir.

### 2 · Arka Plan

* **Mod**: (a) yapay zekâ / (b) kendi görseli / (c) prosedürel.
* **Prompt**: varsayılan sinematik prompt hazır; “Varsayılana dön” ile geri alınır.
* **Arka planı üret**: görsel üretir, `backgrounds/` klasörüne kaydeder.
* **Kütüphane**: üretilen/içe aktarılan tüm arka planlar küçük resimleriyle listelenir,
  tekrar tekrar kullanılabilir, silinebilir.
* **Prosedürel**: 3 sahne (`archway`, `lanterns`, `night`) + `seed` (tohum).
* **Hareket/efekt**: Ken Burns aç/kapa, zoom bitişi, dikey kayma, toz parçacığı sayısı.
* **Ses**: dosya seç, ses düzeyi kaydırıcısı (1 sn fade-in/out otomatik).

### 3 · Yazı

Font, ağırlık, metin ve süs renkleri, başlık/alt başlık/metin boyutları, konum
(sağ/orta/sol) ve hizalama, panel/gölge/süs/imleç anahtarları, panel yoğunluğu ve
“yazı bitiş anı” (%50–90, varsayılan %75).

---

## 6. Video tasarımı ve efektler

<p align="center"><em>Yukarıdaki iki kare, uygulamanın ürettiği gerçek çıktılardır
(prosedürel arka plan + daktilo efekti).</em></p>

### Hareket (çok yavaş, neredeyse fark edilmez)

* **Ken Burns**: `zoom 1.00 → 1.07`, `ease-in-out` (0,5 − 0,5·cos(πt)),
  yatay %0,6 / dikey −%1,0 kayma. Arka plan, en büyük zoom + kaymayı karşılayacak
  kadar **oversize** hazırlanır → kenar boşluğu oluşmaz.
* **Fener ışıması**: işaretlediğiniz her noktada toplamalı (additive) radial sprite;
  her fenerin kendi fazı ve frekansıyla yavaş sinüs titreşimi (alev hissi).
  Metin panelinin üzerine denk gelen noktalar otomatik olarak sönümlenir.
* **Toz**: 26 (ayarlanabilir) bulanık zerre, yukarı doğru çok yavaş süzülür + salınım.
* **Vinyet** + yumuşak **film grain** (hazır gürültü kareleri döndürülür).

### Yazı ve daktilo

* Başlık/alt başlık 0,25 sn'den itibaren 0,8 sn'de belirir (smoothstep).
* Gövde satırları harf harf yazılır: her karakter ~0,15 sn'de fade-in,
  satırlar arasında 0,35 sn duraklama, isteğe bağlı yanıp sönen imleç.
* **Hız otomatik**: toplam yazma süresi = `done_ratio` (varsayılan 17 sn × %75 =
  12,75 sn) − başlangıç; karakter sayısına bölünür. Sonra bekler ve **son 1 sn**'de
  yumuşakça kararır.
* Panel: kenarları yumuşatılmış (feather) koyu gradyan + ince kehribar çizgi.
* Süs: incelen çizgi + merkezde elmas (Pillow ile çizilir; `accent_color`).
* Uzun metin otomatik sığdırılır: gövde fontu küçülür, gerekirse satırlar kırpılıp `…`.

### Prosedürel arka plan (internetsiz)

Tamamı kodla çizilir (Pillow + NumPy + OpenCV), deterministik (`seed`):

1. Düzensiz taş blok duvar (derz, çatlak, çok ölçekli gürültü)
2. İki merkezli **sivri kemer** geometrisi (matematiksel olarak doğru yaylar) +
   taş çerçeve (voussoir) ve derzler
3. Kemerden taşan sıcak kehribar ışık, ahşap kapı kanadı (çiviler, demir kuşak, kenar ışığı)
4. Işık huzmeleri, zemin taşları ve zemine düşen ışık havuzu
5. Fener sprite'ları + hale, bloom, vinyet, filmik S eğrisi, grain

Üç sahne: `archway` (taş kemerli kapı), `lanterns` (fenerli koridor),
`night` (hilal, kubbe ve minare silueti).

---

## 7. Proje dosyası ve çıktılar

```
output/
  insirah-suresi-1a2b3c.mp4     # 1080x1920, 30 fps, H.264 + faststart
  insirah-suresi-1a2b3c.txt     # YouTube başlık / açıklama / hashtag
```

* Dosya adı: başlığın Türkçe-güvenli slug'ı + kısa kimlik (`insirah-suresi-1a2b3c`).
* `.txt` içeriği: başlık, boş satır, açıklama, boş satır, hashtagler.
* **Proje (JSON)**: `Proje → Kaydet`. Şema sürümlüdür (`schema: 1`); eksik/bilinmeyen
  alanlar uygulamayı bozmaz. Kuyruktaki tüm videolar, tüm ayarlarıyla saklanır.

---

## 8. .exe paketleme

### 8.1 GitHub Actions ile otomatik sürüm (önerilen)

`.github/workflows/release.yml` üç iş yapar:

| Tetikleyici | Sonuç |
|---|---|
| `v*` biçiminde **tag push** (örn. `v1.0.0`) | Testler → derleme → **GitHub Release** + `ShortsStudio-windows-x64.zip` + artifact |
| **workflow_dispatch** (elle) | Testler → derleme → zip **artifact** olarak yüklenir |

Akış: `windows-latest` + Python 3.11 → `checkout` → `setup-python` (pip cache) →
`pip install -r requirements.txt` + `pytest`/`pyinstaller` → **`pytest -m "not slow"`** →
`build_windows.bat /ci` (spec ile derleme) → içerik doğrulama (exe, FFmpeg, fontlar,
`qwindows.dll`) → **smoke test: `ShortsStudio.exe --selftest --with-gui` çıkışı 0** →
`Compress-Archive` → artifact → tag ise `softprops/action-gh-release`
(`generate_release_notes: true`, `permissions: contents: write`).

Yeni sürüm çıkarmak için:

```bat
git tag v1.0.1
git push origin v1.0.1
```

### 8.2 Yerelde paketleme

```bat
build_windows.bat            REM etkileşimli (sonunda pause)
build_windows.bat /ci        REM CI modu: pause yok, hata kodlarıyla çıkar
```

Betik: sanal ortam → `requirements-dev.txt` → FFmpeg ikilisini önceden indir →
`--selftest` → `pyinstaller shorts_studio.spec` → paketi test et.

Sonuç: **`dist\ShortsStudio\ShortsStudio.exe`** (tek klasör; tüm DLL'ler yanında).
Klasörün tamamını kopyalayarak başka makineye taşıyabilirsiniz (Python gerekmez).

* Fontlar (`assets/fonts`) ve FFmpeg ikilisi pakete dahildir.
* `console=False` → konsol penceresi açılmaz.
* Elle: `pyinstaller shorts_studio.spec --noconfirm --clean`
* Tek dosya (.exe) isterseniz `shorts_studio.spec` içindeki notu izleyin
  (açılış yavaşlar, FFmpeg her açılışta geçici klasöre çıkarılır).

---

## 9. Mimari

```
shorts_studio/
├── __main__.py            # giriş noktası + --selftest
├── config.py              # yollar, ayar dosyası (API anahtarları burada saklanır)
├── core/
│   ├── models.py          # VideoSpec/TextSpec/... + JSON (proje) şeması, slug
│   ├── runner.py          # JobContext: ilerleme + iptal
│   ├── fonts.py           # gömülü fontlar, Türkçe satır sarma, sığdırma
│   ├── text.py            # düzen (layout), panel/süs, daktilo birleştirme
│   ├── effects.py         # Ken Burns, glow, toz, vinyet, grain, blur-fill
│   ├── renderer.py        # render hattı + önizleme karesi
│   ├── writer.py          # FFmpeg süreç yönetimi (stdin'e RGB pipe)
│   └── audio.py           # ses filtresi + doğrulama
├── backgrounds/
│   ├── procedural.py      # internetsiz arka plan ressamı
│   └── store.py           # backgrounds/ kütüphanesi (kaydet/listele/sil)
├── services/
│   ├── cloudflare.py      # Workers AI (FLUX schnell) istemcisi
│   ├── quran.py           # api.alquran.cloud Türkçe meal
│   └── gemini.py          # yalnızca meta veri / prompt varyasyonu
└── ui/
    ├── theme.py           # koyu kehribar QSS teması
    ├── workers.py         # QThread: RenderWorker, QueueWorker, FunctionWorker
    ├── preview.py         # 9:16 tuval + ışıma noktası işaretleme
    ├── dialogs.py         # Ayarlar, Sure getir, Yayın metni, Hakkında
    └── main_window.py     # ana pencere
assets/fonts/              # EB Garamond, Cormorant Garamond + OFL lisansları
tests/                     # pytest (hızlı + gerçek kodlama testleri)
tools/make_demo.py         # GUI'siz örnek üretim
```

**Performans stratejisi** — pahalı işler kare döngüsünden önce bir kez yapılır:

| Katman | Ne zaman | Karede maliyet |
|---|---|---|
| Oversize arka plan (LANCZOS) | 1 kez | `warpAffine` ~2 ms |
| Panel + süs maskeleri | 1 kez | 1 alfa birleştirme |
| Satır glif maskeleri | karakter sayısı değişince (önbellek) | satır başına 1 birleştirme |
| Vinyet / grain kareleri / glow sprite / toz | 1 kez | çarpma/toplama |
| FFmpeg | — | ham RGB → stdin (pipe) |

Ölçülen değerler (1080×1920): warp 2,2 ms · ışıma 0,6 ms · toz 0,3 ms ·
metin ~8 ms · vinyet 0,8 ms · grain 0,9 ms → **~13–20 ms/kare**.

---

## 10. Testler

```bat
pip install -r requirements-dev.txt
python -m pytest -m "not slow"    # hızlı: model, düzen, font, efektler (~15 sn)
python -m pytest                  # tümü: gerçek MP4 kodlama, iptal, ses (~35 sn)
```

Kapsananlar: Türkçe slug/glifler (`İnşirah`, `İıŞşĞğÇçÖöÜüÂâÎû`), satır sarma,
daktilo zamanlamasının %75'te bitmesi, JSON gidiş-dönüş, FFmpeg çıktısı
(H.264/yuv420p/1080×1920/30 fps), iptalde yarım dosya bırakmama, ses fade'leri
(RMS ölçümü), AI anahtarı yokken prosedürel yedeğe düşme.

---

## 11. Sorun giderme

| Belirti | Çözüm |
|---|---|
| `FFmpeg bulunamadı` | `pip install imageio-ffmpeg`; kurumsal proxy varsa `SHORTS_STUDIO_FFMPEG=C:\yol\ffmpeg.exe` ayarlayın. |
| `Cloudflare: API token geçersiz (401)` | Token'da *Workers AI → Read* izni olmalı; Hesap kimliği 32 karakter hex olmalı. |
| `429 kota aşıldı` | Ücretsiz günlük kota doldu; yarın tekrar deneyin veya prosedürel modu kullanın. |
| Arka plan üretilmiyor, video yine çıkıyor | Beklenen davranış: otomatik **prosedürel yedek** devreye girer (uyarı gösterilir). |
| Türkçe harfler kutu görünüyor | `python -m shorts_studio --selftest` ile font kontrolü yapın; `assets/fonts` klasörü eksik olmamalı. |
| Render çok yavaş | Ayarlar → Kodlayıcı hızı `veryfast`, CRF 20–22, önizleme kalitesi `low`. |
| Önizleme boş | `Ctrl+P`; önizleme ilk seferde ~3 sn, sonra ~0,3 sn (önbellek). |
| `.exe` başlamıyor | Zip'i **çıkararak** çalıştırın (zip içinden çalıştırmayın). Sessiz kaldıysa `ShortsStudio.exe --selftest --with-gui > log.txt 2>&1` ile günlüğe bakın (exe konsolsuz derlenmiştir). Antivirüs karantinası da olabilir. |
| SmartScreen uyarısı | İmzasız açık kaynak derlemesi olduğu için normaldir: **Ek bilgi → Yine de çalıştır**. |
| Ses eklenmiyor | `.mp3/.wav/.m4a/.aac/.ogg/.opus/.flac` desteklenir; dosya bozuksa uyarı verilip sessiz devam edilir. |

---

## 12. Yasal / dini notlar ve lisanslar

* **Kutsal metin asla yapay zekâ ile üretilmez.** Meal `api.alquran.cloud` üzerinden
  indirilir, kullanıcı düzenler ve onaylar. Gemini'ye yalnızca başlık/konu bilgisi
  gider; ayet metni gönderilmez ve model sistem talimatıyla ayet/hadis yazmaktan
  men edilir.
* **Fontlar**: EB Garamond (Octavio Pardo) ve Cormorant Garamond (Christian Thalmann),
  **SIL Open Font License 1.1** — gömülü ve yeniden dağıtılabilir.
  Lisans metinleri: `assets/fonts/OFL-EBGaramond.txt`, `assets/fonts/OFL-Cormorant.txt`.
* **Yazılım**: PySide6 (LGPLv3), Pillow, NumPy, OpenCV, imageio-ffmpeg, requests —
  hepsi ücretsiz/açık kaynak. FFmpeg ikilisi `imageio-ffmpeg` ile gelir.
* Üretilen videoların telif/hakları ve yayın sorumluluğu kullanıcıya aittir;
  üçüncü taraf müzik/ambiyans dosyalarının lisansını kontrol edin.
