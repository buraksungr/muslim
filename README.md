# Muslim Studio — Ücretsiz YouTube Shorts Video Üretici (Windows)

Sıcak, loş, kehribar tonlu sinematik arka planlar üzerine **akıcı maskeyle**
(yumuşak kenarlı soldan sağa açılma) başlık + ayet listesi yazan,
**1080×1920 / 9:16 / 30 FPS / MP4 (H.264)** videolar üreten masaüstü uygulaması.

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

Hazır Windows kurulumu — **Python kurmanız gerekmez**, FFmpeg ve fontlar pakete dahildir:

1. **[MuslimStudio-Setup-1.3.1.exe](https://github.com/buraksungr/muslim/releases/latest/download/MuslimStudio-Setup-1.3.1.exe)**
   dosyasını indirin (tüm sürümler: [Releases](https://github.com/buraksungr/muslim/releases)).
2. Kurulumu **çalıştırın** — yönetici izni istemez, kişisel klasöre kurulur
   (`%LOCALAPPDATA%\Programs\MuslimStudio`).
3. Kurulumun sonunda **"Muslim Studio'yu başlat"** işaretli gelir; bırakırsanız
   uygulama hemen açılır. Sonrasında Başlat menüsü / masaüstü kısayolundan açabilirsiniz.

> **SmartScreen uyarısı:** Kurulum imzasız açık kaynak derlemesidir; Windows
> "bilinmeyen yayımcı" diyebilir → **Ek bilgi → Yine de çalıştır**.
> Kaldırmak için: **Ayarlar → Uygulamalar** veya Başlat menüsündeki *Muslim Studio'yu kaldır*.

Sorun mu var? Günlük dosyası: `%APPDATA%\MuslimStudio\logs\app.log`

---

## İçindekiler

1. [Özellikler](#1-özellikler)
2. [Kurulum (Windows)](#2-kurulum-windows)
3. [Hızlı başlangıç](#3-hızlı-başlangıç)
4. [API anahtarları (opsiyonel)](#4-api-anahtarları-opsiyonel)
5. [Arayüz rehberi](#5-arayüz-rehberi)
6. [Video tasarımı ve efektler](#6-video-tasarımı-ve-efektler)
7. [Proje dosyası ve çıktılar](#7-proje-dosyası-ve-çıktılar)
8. [Kurulum paketi ve yayın](#8-kurulum-paketi-ve-yayın)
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
| Font | Video için gömülü OFL serif: **EB Garamond**, **Cormorant Garamond**; arayüz için **Inter** — Türkçe `İ ı ş ğ ç ö ü â î û` tam destek |
| Ses | Opsiyonel ambiyans + müzik + **seslendirme** kanalı (AAC 192k/48 kHz), 1 sn fade-in / 1,5 sn fade-out, ses düzeyi |
| Müzik | (a) **telifsiz müzik bul** — Openverse (anahtarsız) + Freesound (ücretsiz anahtar), yalnızca CC0/kamu malı/CC BY <br> (b) **yerleşik üretici** (offline, telifsiz, 6 makam, sözsüz) <br> (c) **Lyria RealTime** (deneysel, mevcut Gemini anahtarı) <br> (d) kütüphane / kendi dosyanız <br> (e) müzik yok — hepsi video süresine tam oturur |
| Seslendirme | **Gemini 3.8 Flash TTS** ile Türkçe anlatım — **yalnızca “Fola”** sesi; sakin/derin belgesel anlatıcı stili, **%35 yankı**, müzikte **−7 dB ducking**; süre otomatik uzar (anlatım + 1,5 sn giriş + 2,5 sn kuyruk). Anahtar/kota yoksa video **müzikle** üretilir ve neden açıkça yazılır |
| İçerik | `api.alquran.cloud` üzerinden **anahtarsız** Türkçe meal (kutsal metin asla LLM'e üretilmez) |
| Meta veri | Opsiyonel Gemini ile başlık/açıklama/hashtag ve arka plan prompt varyasyonu |
| Önizleme | **Sesli video önizleme** (540×960, 24 fps, ultrafast): 17 sn için ~5 sn'de hazır, içerik değişmediyse **önbellekten anında**; oynat/duraklat, sarma, döngü, sesi kapat, 1×/1,5× |
| Üretim | **Tek Render** düğmesi, ilerleme + iptal, “Klasörde göster”, canlı önizleme, günlük |
| Proje | JSON kaydet/aç, çıktı klasörü seçimi, her videonun yanına `.txt` |
| Taslak | Her değişiklik **otomatik** taslak olur (başlık, küçük resim, tarih, özet, “✓ Tamamlandı”); aç / sil / yeniden adlandır / çoğalt |
| Şablon | Görünümü tek `.mstemplate` dosyasıyla taşı (yazı stili + konum, hareket, müzik, efektler, isteğe bağlı görsel) — **metin değişmez** |
| Arayüz | Çerçevesiz pencere, solda macOS trafik ışıkları, gömülü **Inter**, tek altın vurgu, 125 %/150 % ölçek uyumlu; **çoklu Gemini anahtarı** (kota dolan soğumaya alınır), **metni otomatik yerleştir**, scrim/panel anahtarları |

---

## 2. Kurulum (Windows)

> Hazır kurulumu kullanacaksanız yukarıdaki [İndir](#i̇ndir-en-kolay-yol)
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
python -m muslim_studio
```

İlk çalıştırmada `imageio-ffmpeg` paketi FFmpeg ikilisini (libx264 + aac) kendisi
indirir; **kullanıcı ayrıca FFmpeg kurmak zorunda değildir**.

### 2.2 Ortamı doğrula

```bat
python -m muslim_studio --selftest
```

Çıktıda fontlar, FFmpeg, klasörler ve paketler kontrol edilir:

```
Muslim Studio — kendi kendini test
====================================================
 ✓ Font: EB Garamond / regular → EBGaramond-Regular.ttf
 ✓ Türkçe glif testi (İnşirah) genişlik: 187.4px
 ✓ FFmpeg: ...\imageio_ffmpeg\binaries\ffmpeg-win-x86_64-....exe
 ✓ Veri klasörü: C:\Users\<kullanıcı>\AppData\Roaming\MuslimStudio
...
Sonuç: TÜM KONTROLLER GEÇTİ
```

### 2.3 Veri klasörleri

| Ne | Yer |
|---|---|
| Ayarlar (API anahtarları dahil) | `%APPDATA%\MuslimStudio\config.json` |
| Arka plan kütüphanesi | `%APPDATA%\MuslimStudio\backgrounds\` |
| Müzik kütüphanesi | `%APPDATA%\MuslimStudio\music\` |
| Taslaklar | `%APPDATA%\MuslimStudio\drafts\` |
| Şablonlar | `%APPDATA%\MuslimStudio\templates\` |
| Varsayılan çıktı | `%APPDATA%\MuslimStudio\output\` |
| **Günlükler** | `%APPDATA%\MuslimStudio\logs\app.log` (döner: 2 MB × 4) |

Program klasörüne **hiçbir şey yazılmaz** (kurulum klasörü salt okunur olabilir).
Depodan çalıştırırken de aynı `%APPDATA%` yolu kullanılır; `MUSLIM_STUDIO_HOME`
ortam değişkeni tüm kullanıcı verisi yolunu değiştirir (testler/CI kullanır).

> **Shorts Studio'dan geçiş (v1.1.0):** uygulamanın adı değişti. İlk açılışta
> `%APPDATA%\ShortsStudio` klasöründeki her şey (API anahtarları, arka plan ve müzik
> kütüphanesi) **kopyalanır**; mevcut ayarların üzerine yazılmaz, eski klasör
> silinmez. Kurulum da eski “Shorts Studio” kurulumunu bulup sessizce kaldırır ve
> eski kısayolları temizler.

---

## 3. Hızlı başlangıç

1. Uygulamayı açın → **İçerik** bölümü gelir (son taslak otomatik açılır).
2. Başlık: `İnşirah Suresi` · Alt başlık: `(94. Sure)` · Metin: ayet satırları.
3. **Sure/ayet getir…** ile meali API'den çekebilir, düzenleyebilirsiniz.
4. **Görünüm** → mod seçin. Anahtar yoksa *Prosedürel* ile devam edin
   (fener noktaları arka plandan **otomatik** bulunur).
5. Önizlemede **yazı bloğunu sürükleyerek** konumlandırın (merkeze yaklaşınca yapışır).
6. **Müzik** → “Müzik üret” → **▶ Oynat** ile dinleyin.
7. **Render** → `output/` klasöründe `.mp4` + `.txt`; proje kendiliğinden taslaklara
   kaydedilir, bitince **Klasörde göster**.

Örnek üretim (GUI olmadan, hat testi için):

```bat
python tools\make_demo.py --out demo_output
```

Tipik süreler (4 çekirdekli bir dizüstünde): 17 sn'lik video ≈ **25–45 sn** render.

---

## 4. API anahtarları (opsiyonel)

Hiçbir anahtar kodda **sabit değildir**. Hepsi **Ayarlar → “Anahtarları ve modeli düzenle…”**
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

### 4.2 Gemini (meta veri **ve seslendirme** — opsiyonel)

1. [aistudio.google.com/app/apikey](https://aistudio.google.com/app/apikey) →
   **Create API key** (ücretsiz).
2. Ayarlar → *API Anahtarları* → **Ekle** → **Test et** / **Tümünü test et**.

Kullanım alanları: YouTube **başlık / açıklama / hashtag** önerisi, **arka plan prompt
varyasyonları** ve **Türkçe seslendirme** (`gemini-3.8-flash-tts`).
**Kutsal metin üretmez**; ayetler yalnızca `api.alquran.cloud`'dan gelir.

**Birden fazla anahtar:** listedeki sıra önceliktir; günlük kota dolan anahtar
otomatik **soğumaya** alınır (durum sütununda görünür) ve sıradaki denenir.
Anahtarlar arayüzde `AIzaSy…xyz9` biçiminde **maskelenir**; tam değer yalnızca
`%APPDATA%\MuslimStudio\config.json` içinde tutulur.

**Seslendirme (yeni):** model sabittir (`gemini-3.8-flash-tts`), ses **yalnızca
“Fola”**dır (genişletilmiş ses kütüphanesinden; bulunamazsa en yakın ses ve uyarı).
Okunan metin **birebir**dir — ayet/sure numaraları, Arapça yazı ve süsleme
işaretleri temizlenir; stil istemde değil `speech_metadata.style` alanında verilir.
Tek istekte en çok 32k çıktı token'ı ≈ 21 dk ses; sınır aşılırsa metin cümle
sınırlarından bölünüp parçalar birleştirilir.

### 4.3 Freesound (telifsiz müzik araması — opsiyonel)

Telifsiz müzik araması **anahtarsız** Openverse ile çalışır; Freesound katmanı için
[freesound.org/apiv2/apply](https://freesound.org/apiv2/apply) adresinden ücretsiz
anahtar alıp Ayarlar → *Freesound anahtarı* alanına girin. Yalnızca **CC0, kamu malı
(PDM) ve CC BY** lisanslı, **sözsüz** kayıtlar listelenir; NC/ND lisanslar ve vokal
türü işaretli sonuçlar elenir. CC BY sonuçlarında indirilen dosyanın yanına
**atıf `.txt`** yazılır ve videonun açıklamasına atıf eklemeniz için uyarı gösterilir.

**Model adı artık sabit değil:** uygulama `models` uç noktasından anahtarınızın
erişebildiği modelleri listeler, en uygun **kararlı `flash`** modelini otomatik seçer
ve Ayarlar'da “Seçili model” olarak gösterir. Google bir modeli emekliye ayırırsa
(“Model bulunamadı”) uygulama listeyi yeniler ve **sıradaki uygun modele geçer**;
429'da iki durumu **ayırır**: sağlayıcı bir modeli anahtarınıza hiç açmamışsa
(`limit: 0`) beklemek anlamsızdır → o modeli atlayıp **sıradaki modeli** (flash-lite
dahil) kendisi dener; gerçek hız/günlük sınırında ise “yaklaşık N sn sonra yeniden
deneyin” diyen anlaşılır bir mesaj verir (tüm ayrıntı kopyalanabilir). İsterseniz *Modeli elle değiştir*
ile listeden başka bir model seçebilirsiniz (`config.json` → `gemini_model`).
Aynı şekilde Cloudflare görsel modeli de Ayarlar'dan değiştirilebilir
(`cloudflare_model`).

### 4.4 api.alquran.cloud (anahtarsız)

Sure/ayet diyaloğu sure numarası (1–114), Türkçe meal sürümü ve ayet aralığı seçtirir;
meali indirip düzenlemenize izin verir. Hiçbir anahtar gerekmez.

---

## 5. Arayüz rehberi

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ ●  ●  ●   Muslim Studio                                            v1.3.1    │
├────────────┬──────────────────────────────────────────┬──────────────────────┤
│  İçerik    │  İnşirah Suresi · 17 sn      ♪ [Önizle]  │  İçerik              │
│  Görünüm   │  [ Kare ] [ Video ]                      │  ─────────────       │
│  Müzik     │            ╭──────────────╮              │  Video metni         │
│  Seslen…   │            │   ▶  video    │              │   Başlık  [……]       │
│  Taslaklar │            │    9:16      │              │   Alt     [……]       │
│  Şablonlar │            │  telefon     │              │   Metin   [……]       │
│  Ayarlar   │            │  çerçevesi   │              │   Süre    ──●── 17 sn│
│            │            ╰──────────────╯              │  Sure/ayet getir…    │
│            │  ▶ ──────●────── 0:04/0:17 ⟳ 🔊 1×      │  Yayın metni (.txt)  │
│            │  ┌────────────────────────────────────┐  │  Gemini (opsiyonel)  │
│            │  │        [      Render      ][İptal] │  │                      │
│            │  │ ▓▓▓▓▓▓▓▓░░░░░░  %42                │  │                      │
│            │  └────────────────────────────────────┘  │                      │
└────────────┴──────────────────────────────────────────┴──────────────────────┘
```

Tek ekran, üç sütun. Soldaki kenar çubuğu **7 bölüm**; ortada **9:16 önizleme**
(pencere yüksekliğini doldurur) — iki sekme: **Kare** (anlık, still) ve
**Video** (sesli proxy, otomatik oynar); sağda seçili bölümün sade ayarları.
Nadiren gereken ayarlar **Gelişmiş** açılır grubunun altında.

* **Önizleme**: yazı bloğunu **fareyle sürükleyin**. Merkeze ~8 px yaklaşınca
  ince pembe kılavuz belirir ve blok mıknatıs gibi yapışır (kenar boşlukları için
  de kılavuzlar vardır). Konum projeye normalize (0–1) yazılır; **render birebir
  aynı yeri kullanır** — önizleme ile çıktı arasında kayma olmaz.
* **Fener noktaları artık işaretlenmez**: arka plandan **otomatik** bulunur
  (sıcak/parlak bölge eşiği → bağlı bileşenler → yazı paneli hariç → en fazla 8
  nokta). Arka plan değişince yeniden hesaplanır. Hata ayıklama için
  **Görünüm → Gelişmiş → “Noktaları göster”**.
* **Önizle = video**: **Önizle** düğmesi (ve `Ctrl+P`) **sesli önizleme videosu**
  üretir: 540×960 (düşük kalitede 360×640), 24 fps, `ultrafast`; 17 sn'lik video
  bu makinede **~5 sn**'de hazır. Hazır olunca **Video** sekmesi açılır ve video
  **otomatik oynar**; oynat/duraklat, sarma, döngü, sesi kapat ve 1×/1,5× var.
  İçerik (metin/arka plan/hareket/ses) değişmediyse **önbellekten anında** açılır
  (`%APPDATA%\MuslimStudio\cache\preview\`). Qt Multimedia arka ucu yoksa
  önizleme **sistem oynatıcısıyla** açılır ve nedeni yazılır.
* **Kalite ve önbellek**: *Ayarlar → Önizleme ve önbellek* → **Hızlı (360×640)** /
  **Dengeli (540×960)** / **Keskin (720×1280)** ve **önbelleği temizle**.
* **An kaydırıcısı**: **Kare** sekmesindeki karenin videonun %'si.
* **♪ düğmesi**: müziği ayrıca çalar (müzik bölümünün ön dinlemesi).
* **Render**: tek düğme. İlerleme çubuğu + **İptal**; bitince **Klasörde göster**.
  Kuyruk, “1/1” okları, çoğalt/sil düğmeleri **yoktur**.
* Kısayollar: `Ctrl+P` önizle, `Ctrl+R` render, `Ctrl+N` yeni proje,
  `Ctrl+V` panodan görsel, `Ctrl+,` ayarlar, `Ctrl+Q` sure getir.

### 1 · İçerik

Başlık, alt başlık, metin (her satır ayrı yazılır), süre (15–60 sn; seslendirme
eklendiğinde **otomatik uzar**),
**Sure/ayet getir…** (anahtarsız api.alquran.cloud; kutsal metin yapay zekâya
yazdırılmaz), yayın metni (`.txt` için başlık/açıklama/hashtag) ve opsiyonel
Gemini önerileri.

### 2 · Görünüm

* **Mod**: yapay zekâ / kendi görseliniz / prosedürel (internetsiz).
* **Görsel yerleşimi**: kare veya yatay bir fotoğraf 9:16'ya sığmıyorsa
  **“Doldur (kırp, sürükle)”** (odak noktası seçilebilir) ya da
  **“Blur'lı genişlet”** (görselin bulanık kopyası arka planda, net görsel ortada).
* Görsel eklemenin üç yolu: **sürükle-bırak**, **Ctrl+V** (panodan) ve
  **Görsel seç…** düğmesi.
* **Güvenli alan** göstergesi: YouTube Shorts arayüzünün kapatacağı bölgeyi gösterir.
* **Yazı paneli** (aç/kapat + yoğunluk) ve **karartma (scrim)** anahtarları:
  parlak arka planda metin okunurluğu.
* **Metni otomatik yerleştir**: arka planın parlama/detay haritasına bakıp yazı
  bloğunu ışık noktalarından uzak, güvenli alana koyar (elle sürüklemek de geçerli).
* Metin panele sığmazsa son satır **“…”** ile kısaltılır ve Görünüm panelinde
  **kırmızı uyarı** çıkar (sessiz kırpma yok).
* Hareket (Ken Burns, zoom, kayma, toz), yazı biçimi (font, ağırlık, boyut,
  hizalama, konum ön ayarı) ve “Konumu ortala”.
* **Gelişmiş**: zoom başlangıcı, yatay kayma, ışıma gücü, noktaları göster,
  ışık noktalarını yeniden bul.

### 3 · Müzik

Her video için ayrı müzik. Beş mod, **bu sırayla**:

| Mod | Ne yapar | Not |
|---|---|---|
| **Telifsiz müzik bul** | Openverse (anahtarsız) + Freesound (ücretsiz anahtar) araması; sonuç **Dinle** ile ön dinlenir, **Kullan** ile kütüphaneye indirilir | Yalnızca **CC0 / kamu malı / CC BY** ve **sözsüz** kayıtlar; NC/ND elenir. CC BY'da atıf `.txt` yazılır |  
| **Yerleşik üretici** | NumPy ile sentez: ney benzeri solo + drone (karar & beşli) + hafif def/bendir + uzun yumuşak yankı | **İnternetsiz**, telifsiz; 6 makam, karar seçilebilir, seed ile tekrarlanabilir. Çıkış **−20 LUFS**, tepe ≤ −3 dBFS |
| **Lyria RealTime** | Google'ın gerçek zamanlı müzik modeli; ağırlıklı prompt ile üretir | **Deneysel**; mevcut Gemini anahtarını kullanır, ek anahtar/ücret gerekmez; erişim yoksa otomatik yerleşik üreticiye düşer |
| **Kütüphane / kendi dosyanız** | `%APPDATA%\MuslimStudio\music\` altındaki müzikler (mp3, wav, ogg, m4a) | Kütüphaneye kopyalanır, kırpılır/döngüye alınır |
| **Müzik yok** | Sessiz video | — |

* **Makamlar**: Hicaz, Rast, Hüseyni, Uşşak, Nihavend, Segâh — perdeler **cent**
  cinsinden tanımlıdır; dörtte bir sesler (koma) korunur, 12-TET'e yuvarlanmaz.
* **Duygu**: Sakin / Hüzünlü / Aydınlık — tempo, nota yoğunluğu ve oktavı değiştirir.
* **Tohum (seed)**: aynı tohum = aynı müzik. “Rastgele” ile yeni varyasyon.
* **Katmanlar** (ayrı ayrı sentezlenir, sonra harmanlanır):
  * **Ney (solo)** — cümleler halinde; her cümlenin sonunda **asma kalış/karar**,
    nefes boşlukları, 5–6 Hz **vibrato**, hafif “üfleme” gürültüsü, kalış
    notalarında küçük pes sapma (çalgı hissi). Bir parçada **≥8 farklı perde**;
    Hicaz gibi makamlarda **seyir** yükselip karara iner.
  * **Drone** — karar + beşli (701,9 cent) + oktav, yavaş nefes alan harmonik pad;
    parça içinde **ara sıra beşliye kayar ve karara döner** (kısa videolarda yok).
  * **Def/bendir** — isteğe bağlı, tempo ile ~50–60 BPM.
  * **Seviye dengesi**: ney, drone'un **~12 dB üstünde**; çıkış **−20 LUFS**
    (BS.1770, gerçek tepe ≤ −3 dBTP) — yazıyı ve atmosferi bastırmaz.
  * **Denge ölçümü** (3 tohum × 3 duygu ortalaması): enerjinin **%0'ı 20–55 Hz**de,
    **%5'i 90–300 Hz**de, **%35–40'ı 1,5–5 kHz**de; sessizlik oranı **%6–12**
    (nefes cümleleri duyulur), **≥8 farklı perde**, perde aralığı **≥8 yarım ton**.
* **Ön dinleme**: **▶ Oynat / ❚❚ Durdur**, geçen süre ve ilerleme çubuğu (oynatıcı
  Qt Multimedia; yoksa `winsound` yedeği). Ses aygıtı/oynatıcı yoksa
  **“Ses çalınamadı: neden”** açıkça yazılır — sessiz başarısızlık olmaz.
* **Ses düzeyi**: varsayılan **%22** — yazıyı ve atmosferi bastırmaz. FFmpeg
  tarafında AAC **192 kbps / 48 kHz** olarak mevcut ambiyansla aynı kanala harmanlanır
  (yumuşak limiter; kırpma yok).
* Süre her zaman **tam video süresi**: 1 sn fade-in, 1,5 sn fade-out; kısa
  dosyalarda eşit güçte olmayan (doğrusal) çapraz geçişle **duyulmayan dikiş**.
* Video yanındaki `.txt` dosyasına `Müzik: yerleşik üretim (telifsiz) — Hicaz, seed 42`
  gibi kaynak satırı yazılır.
* Müzik **tamamen enstrümantaldir** (sözsüz). Kendi dosyanızı kullanırsanız **telif
  sorumluluğu size aittir**; yalnızca hakkına sahip olduğunuz kayıtları ekleyin.

> Lyria isteğe bağlıdır: `pip install google-genai`. Kurulmazsa uygulama sorunsuz
> çalışır, yalnızca yerleşik üretici görünür.

### 4 · Seslendirme

Türkçe anlatım, **`gemini-3.8-flash-tts`** ile — başka TTS servisi, yerel TTS ya da
yedek seslendirici **yoktur** (tek istisna: model kapalıysa video **müzikle**
üretilir, nedeni yazılır).

| Ayar | Varsayılan | Not |
|---|---|---|
| Ses | **Fola** | Sabit; “Sesleri getir” `GET /v1beta/voices` listesinden **büyük/küçük harf duyarsız** doğrular. Listede yoksa **başka sese geçilmez**, uyarı gösterilir |
| Stil | sakin, huşu dolu, yavaş, derin, sıcak belgesel anlatıcı | Metin **birebir** okunur; stil `speech_metadata.style` alanında verilir (uzun istem sesi bozar) |
| Yankı | **%35** | Sentetik oda yankısı (RT60 ≈ 2,1 sn) + 220 ms gecikme; yalnızca anlatıma |
| Giriş / kuyruk | **1,5 / 2,5 sn** | Video süresi = anlatım + bu paylar (kilitlenebilir) |
| Ducking | **−7 dB** | Müzik, konuşma sırasında yumuşakça alçalır (300 ms rampa, 800 ms bırakma) |

* **Yalnızca Türkçe** metin okunur: ayet/sure numaraları (`5.`, `94:5 -`), parantezli
  numaralar `(94. Sure)`, Arapça/Hintçe yazı ve süsleme işaretleri temizlenir.
* Tek istek sınırı 32k çıktı token'ı (≈ 21 dk); aşılırsa metin **cümle sınırından**
  parçalanır, parçalar **tek WAV** olarak birleştirilir (dikiş duyulmaz).
* Yanıt **tam WAV** gelir (44 baytlık RIFF başlığı); yeniden sarmalanmaz.
* Final karışım: **≈ −14 LUFS / −1,5 dBTP** (FFmpeg `loudnorm`, iki geçiş).
* Üretilen anlatımlar `%APPDATA%\MuslimStudio\narration\` altında önbelleğe alınır
  (metin + ses + stil anahtarı), aynı metin ikinci kez üretilmez.

---

## 6. Video tasarımı ve efektler

<p align="center"><em>Yukarıdaki iki kare, uygulamanın ürettiği gerçek çıktılardır
(prosedürel arka plan + akıcı maske).</em></p>

### Hareket (çok yavaş, neredeyse fark edilmez)

* **Ken Burns**: `zoom 1.00 → 1.07`, `ease-in-out` (0,5 − 0,5·cos(πt)),
  yatay %0,6 / dikey −%1,0 kayma. Arka plan, en büyük zoom + kaymayı karşılayacak
  kadar **oversize** hazırlanır → kenar boşluğu oluşmaz.
* **Fener ışıması**: arka plandan **otomatik bulunan** sıcak/parlak bölgelerde
  toplamalı (additive) radial sprite; her fenerin kendi fazı ve frekansıyla yavaş
  sinüs titreşimi (alev hissi). Bulucu: eşik → bağlı bileşenler → parlaklık/alan
  sıralaması → **en fazla 8 nokta**; **yazı panelinin üzerine denk gelenler
  elenir**, arka plan değişince yeniden hesaplanır. (Elle işaretleme yok.)
* **Toz**: 26 (ayarlanabilir) bulanık zerre, yukarı doğru çok yavaş süzülür + salınım.
* **Vinyet** + yumuşak **film grain** (hazır gürültü kareleri döndürülür).

### Yazı akışı

> **Sürüm notu (v1.2.1):** imleç (`|`) ve harf harf daktilo efekti **tamamen
> kaldırıldı**. Yerine iki biçim geldi (Görünüm → *Yazı akışı*):

| Biçim | Davranış |
|---|---|
| **Akıcı** (varsayılan) | Her satır soldan sağa **yumuşak kenarlı bir maske** ile açılır (gradyan kenar); hafif yukarı kayma + kararma eşlik eder. **Yarım harf görünmez** — maske glifleri yumuşakça keser, opaklık kademesi yoktur. |
| **Kelime kelime** | Her kelime **250 ms**'de belirir (smoothstep), aynı yukarı kayma ile. |

* Başlık/alt başlık 0,25 sn'den itibaren 0,8 sn'de belirir (smoothstep).
* **Zamanlama anlatıma hizalıdır:** anlatım varsa FFmpeg `silencedetect` (yoksa
  numpy enerji analizi) ile **konuşma segmentleri** bulunur; cümleler segmentlere
  eşlenir, kelimeler segment içine **hece sayısına göre** dağıtılır (Türkçede hece =
  sesli harf sayısı), noktalama sonrası kısa duraklama eklenir. Her kelime sesinin
  **~120 ms önünde** belirir ve konuşma anında tamamen görünür.
* Anlatım yoksa metin videonun **~%70'inde** akar (`body_start_ratio` → `done_ratio`);
  önizleme ve render **aynı** zamanlamayı (`core/text_timing.py`) kullanır.
* Sonda bekler ve **son 1 sn**'de yumuşakça kararır.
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
* **Proje (JSON)**: şema sürümlüdür (`schema: 2`); eksik/bilinmeyen alanlar
  uygulamayı bozmaz (v1.0.x projeleri de açılır).
* **Taslaklar** (kenar çubuğu): her değişiklik ~1,2 sn sonra **otomatik** kaydedilir —
  başlık, küçük resim (180×320 PNG), tarih, kısa özet (süre · sahne · müzik) ve
  render bitince **“✓ Tamamlandı”**. Aç / **sil (onaylı)** / yeniden adlandır /
  **çoğalt** tek tıkla. Dosyalar: `%APPDATA%\MuslimStudio\drafts\`
  (`index.json` + `<id>.json` + `<id>.png`), atomik yazılır — çökme olsa bile
  yarım dosya kalmaz.
* **Şablonlar** (`.mstemplate`): görünümü tek dosyada taşır — yazı stili ve konumu,
  hareket, müzik ayarları, efektler, isteğe bağlı gömülü arka plan görseli.
  **Uygulandığında metniniz ve süreniz ASLA değişmez**; başka bir yapay zekâdan
  alınan görseli arkaya koyup ışık/müzik/hareket düzenini bir çırpıda uygulamak
  için tasarlandı. Bir yerleşik şablon gelir; dışa aktar/içe aktar serbesttir.

---

## 8. Kurulum paketi ve yayın

### 8.1 GitHub Actions ile otomatik sürüm (önerilen)

`.github/workflows/release.yml`:

| Tetikleyici | Sonuç |
|---|---|
| `v*` biçiminde **tag push** (örn. `v1.3.1`) | Testler → derleme → **kurulum testi** → GitHub Release'e **sadece `MuslimStudio-Setup-<sürüm>.exe`** |
| **workflow_dispatch** (elle) | Aynı hat; Setup exe **artifact** olarak yüklenir (Release oluşmaz) |

Akış: `windows-latest` + Python 3.11 → `pytest -m "not slow"` → sürüm = tag kontrolü →
`build_windows.bat /ci` (PyInstaller `dist\MuslimStudio`) → içerik doğrulama →
**gerçek kullanıcı senaryosu** (argümansız açılış: 15 sn sonra süreç ayakta,
`MainWindowHandle != 0`, günlükte `Traceback` yok) → `--selftest` →
`choco install innosetup` → `ISCC.exe /DAppVersion=<sürüm>` →
**kurulum testi**: `/VERYSILENT /DIR=...` ile geçici klasöre kur → kurulu exe'yi
aynı şekilde test et → kaldırıcıyı sessiz çalıştır → temizlendiğini doğrula →
`softprops/action-gh-release` (yalnızca setup exe).

Yeni sürüm çıkarmak için (sürüm numarası iki yerde aynı olmalı):

```bat
REM muslim_studio/__init__.py içinde APP_VERSION = "1.3.1"
git tag v1.3.1
git push origin v1.3.1
```

CI, `APP_VERSION` ile tag'i karşılaştırır; uyuşmazsa erken hata verir.

### 8.2 Yerelde paketleme (geliştirici)

```bat
build_windows.bat            REM etkileşimli (sonunda pause)
build_windows.bat /ci        REM CI modu: pause yok, hata kodlarıyla çıkar
```

Sonuç: **`dist\MuslimStudio\MuslimStudio.exe`** (tek klasör; tüm DLL'ler ve `_internal` yanında).

### 8.3 Yerelde kurulum exe'si (Inno Setup)

```bat
REM 1) PyInstaller paketi
build_windows.bat /ci

REM 2) Kurulum (Inno Setup 6 kurulu olmalı: https://jrsoftware.org/isdl.php)
"C:\Program Files (x86)\Inno Setup 6\ISCC.exe" /DAppVersion=1.3.1 installer\MuslimStudio.iss
```

Çıktı: `installer\out\MuslimStudio-Setup-1.3.1.exe`

Kurulum betiği (`installer/MuslimStudio.iss`) özellikleri: yönetici izni gerekmez
(`PrivilegesRequired=lowest`), varsayılan klasör `{localappdata}\Programs\MuslimStudio`,
`lzma2/ultra64` sıkıştırma, Türkçe + İngilizce arayüz, Başlat menüsü kısayolu,
isteğe bağlı masaüstü kısayolu (varsayılan işaretli), kurulum sonunda
"Muslim Studio'yu başlat" ve kaldırıcı.

Marka değişikliği (v1.1.0) için: kurulum eski **Shorts Studio** kaydını kayıt
defterinde **ada göre** arar (AppId'yi bilmek zorunda değil), kaldırıcısını
`/VERYSILENT` ile çalıştırır, kalan klasör ve kısayolları temizler. Kullanıcı
verisi (`%APPDATA%\ShortsStudio`) **silinmez**; uygulama ilk açılışta kopyalar.

Paket doğrulama (`tools/verify_bundle.py`) artık **Qt Multimedia** modülünü ve
`multimedia/` eklentisini de arar: v1.0.3'te bu dosyalar dışlanmış olduğu için
"Ön dinle" sessizce başarısız oluyordu. Eksikse CI derlemeyi kırmızı işaretler.

## 9. Mimari

```
muslim_studio/
├── __main__.py            # giriş noktası + --selftest
├── config.py              # yollar, ayar dosyası (API anahtarları burada saklanır)
├── core/
│   ├── models.py          # VideoSpec/TextSpec/... + JSON (proje) şeması, slug
│   ├── runner.py          # JobContext: ilerleme + iptal
│   ├── fonts.py           # gömülü fontlar, Türkçe satır sarma, sığdırma
│   ├── text.py            # düzen (layout), panel/süs, maske ile metin açma
│   ├── text_timing.py     # konuşma segmentleri + kelime zamanlaması (v1.2.1)
│   ├── effects.py         # Ken Burns, glow, toz, vinyet, grain, blur-fill
│   ├── renderer.py        # render hattı + önizleme karesi
│   ├── writer.py          # FFmpeg süreç yönetimi (stdin'e RGB pipe) + ses harmanı
│   ├── subproc.py         # TÜM alt süreçlerin tek geçiş noktası (konsolsuz, v1.2.1)
│   ├── audio.py           # ses filtresi + doğrulama
│   ├── music_model.py     # makam/perde (cent), duygu, MusicSpec
│   ├── music_builtin.py   # yerleşik müzik sentezi (NumPy, offline)
│   ├── music_library.py   # müzik kütüphanesi + WAV yazımı
│   ├── music_audio.py     # fade / süreye uydurma / döngü dikişi
│   ├── light_points.py    # otomatik fener/ışık noktası bulucu (eşik + bileşen)
│   ├── placement.py       # metni ışıklardan uzak/güvenli alana otomatik koyma
│   ├── loudness.py        # BS.1770-4 LUFS / gerçek tepe / bant & sessizlik oranı
│   ├── pitch.py           # YIN perde izleme (müzik kalite ölçümleri)
│   ├── mix.py             # anlatım + müzik: yankı, ducking, loudnorm
│   ├── narration_audio.py # anlatım WAV okuma/yerleştirme yardımcıları
│   ├── preview_video.py   # sesli video proxy'si + içerik imzalı önbellek
│   ├── text_wrap.py       # dengeli satır sarma yardımcıları
│   ├── drafts.py          # otomatik taslaklar (index + proje + küçük resim)
│   └── templates.py       # .mstemplate dışa/içe aktarma (metin değişmez)
├── backgrounds/
│   ├── procedural.py      # internetsiz arka plan ressamı
│   └── store.py           # backgrounds/ kütüphanesi (kaydet/listele/sil)
├── services/
│   ├── cloudflare.py      # Workers AI (FLUX schnell) istemcisi
│   ├── quran.py           # api.alquran.cloud Türkçe meal
│   ├── gemini.py          # model keşfi + meta veri / prompt varyasyonu
│   ├── gemini_tts.py      # Gemini 3.8 Flash TTS (tek WAV yanıtı, parçalı birleştirme)
│   ├── narration_model.py # NarrationSpec + Türkçe metin temizleme
│   ├── narration_service.py # Seslendirme TEK sözleşme noktası (v1.2.1)
│   ├── keys.py            # çoklu Gemini anahtarı: sıra, maskeleme, kota soğuması
│   ├── music_search.py    # Openverse + Freesound (lisans filtresi, indirme, atıf)
│   └── lyria.py           # Lyria RealTime (deneysel, opsiyonel SDK)
└── ui/
    ├── theme.py           # Apple tarzı koyu tema (Inter, tek altın vurgu)
    ├── icons.py           # gömülü SVG simgeler → QIcon (v1.2.1)
    ├── dialog_layout.py   # kaydırılan içerik + sabit alt çubuk (v1.2.1)
    ├── frameless.py       # çerçevesiz pencere + trafik ışıkları (kapat/küçült/büyüt)
    ├── sidebar.py         # 7 bölümlü kenar çubuğu
    ├── panels.py          # İçerik / Görünüm / Müzik / Seslendirme / Taslaklar / Şablonlar / Ayarlar
    ├── preview.py         # 9:16 telefon çerçevesi + yazı sürükleme/mıknatıs
    ├── video_player.py    # sesli video önizleme oynatıcısı (Qt Multimedia + yedek)
    ├── audio_player.py    # Qt Multimedia + winsound yedeği (neden çalınamadı?)
    ├── player_widget.py   # oynat/durdur + süre + ilerleme (ortak bileşen)
    ├── workers.py         # QThread: RenderWorker, FunctionWorker
    ├── dialogs.py         # Ayarlar, Sure getir, Hakkında (hepsi kaydırılabilir)
    └── main_window.py     # ana pencere (kenar çubuğu + önizleme + ayarlar)
assets/fonts/              # EB/Cormorant Garamond, Inter + OFL lisansları
assets/icons/              # 33 tek renkli SVG simge (glif/emoji yok)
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
python -m pytest                  # tümü: gerçek MP4 kodlama, iptal, ses, müzik (~50 sn)
```

Kapsananlar: Türkçe slug/glifler (`İnşirah`, `İıŞşĞğÇçÖöÜüÂâÎû`), satır sarma,
metin akışının %75'te bitmesi, JSON gidiş-dönüş, FFmpeg çıktısı
(H.264/yuv420p/1080×1920/30 fps), iptalde yarım dosya bırakmama, ses fade'leri
(RMS ölçümü), AI anahtarı yokken prosedürel yedeğe düşme.

Müzik ve model testleri (v1.1.0): üretilen müziğin **tam süre**, stereo, NaN/kırpma
içermemesi; aynı seed → bit düzeyinde aynı çıktı; **altı makamın** hepsi; perdelerin
12-TET'e yuvarlanmamış olması (ör. Segâh 113,2 cent); fade uçlarının sessizliği ve
döngü dikişinde sıçrama olmaması; **gerçek MP4'te** ffprobe ile `Audio: aac, 48000 Hz,
stereo ≈192 kb/s` ve `Duration: 00:00:XX.00` doğrulaması; müzik yoksa ses akışı
oluşmaması; ambiyans + müzik harmanının tek AAC kanalında birleşmesi; eski (şema 1)
projelerin `music` alanı olmadan açılması. Gemini tarafında sahte API yanıtlarıyla
model sıralaması, sayfalama, **emekli modelde 404 → sıradaki modele geçiş**, 429 kota
ve 401 anahtar mesajları test edilir.

v1.1.0'da eklenen testler:

* **Taslaklar** (`tests/test_drafts_templates.py`): kaydet/yükle gidiş-dönüş,
  aynı kimlikte güncelleme, “Tamamlandı” işareti, yeniden adlandır, **çoğalt**
  (bağımsız kopya), sil (küçük resim de gider), **bozuk `index.json` çökertmez**.
* **Şablonlar**: dışa/içe aktarma, **metnin asla değişmemesi**, gömülü görselin
  çıkarılması, yabancı dosyanın reddedilmesi, uzantının kendiliğinden eklenmesi.
* **Arayüz** (`tests/test_ui.py`, başsız/offscreen): 9:16 ve yüksekliği doldurma,
  sürüklemede merkez mıknatısı + kılavuz, çerçeve içinde kalma, **sürüklenen
  konumun render düzeniyle aynı olması**, **7 bölüm** ve **kuyruk düğmesi olmaması**,
  metin değişince taslak oluşması.
* **Müzik**: ney ve drone'un ayrı katman olması, ney'in drone'un ~12 dB üstünde
  olması, ≥5 perde + oktav aralığı, cümleler arası nefes boşlukları,
  duygu → tempo/yoğunluk/oktav, drone'un beşliye kayması (spektrumda ölçüm).
* **Gemini 429**: `limit: 0` ile gerçek hız sınırının ayrılması, limit 0'da
  otomatik model değişimi, hepsi kapalıysa denenen modellerin listelenmesi,
  hız sınırında “23 sn sonra” ipucuyla hemen hata.
* **Paket**: `tools/verify_bundle.py` Qt Multimedia + Inter fontunu da denetler
  (eksikse CI kırmızı; “Ön dinle” sessiz kalmasın).

v1.2.0'da eklenen testler (`tests/test_v120.py`, **ağ kullanmaz** — sahte oturumlar):

* **Ses yüksekliği** (`loudness`): BS.1770 K-ağırlık eğrisi referansla ±0,2 dB
  (1 kHz +0,65 dB, 3 kHz +3,75 dB, 100 Hz −1,2 dB), stereo −20 dBFS sinüs → **−20
  LUFS**, tek kanal → −23 LUFS, normalize hedefi ve gerçek tepe tavanı, sessiz
  girdide güvenli davranış, bant oranı ve sessizlik oranı.
* **Perde** (`pitch`): YIN 150/300/440/587 Hz'de **%2 hata içinde**; iki notalı
  sinyalde ≥8 yarım ton aralık, medyan perde, MIDI dönüşümü.
* **Telifsiz müzik** (`music_search`): NC/ND **elenir**, vokal türü elenir,
  CC0/PDM/CC BY etiketleri ve **atıf zorunluluğu**, sahte oturumla arama,
  40 MB üstü indirmenin **iptal + kısmi dosya silme**, CC BY atıf `.txt`.
* **Seslendirme modeli**: `narration_text` metindeki ayet/sure numaralarını
  temizler, `clean_for_speech("94:5 - Sabret") == "Sabret"`, süre = anlatım +
  1,5 + 2,5 sn, akış oranları.
* **Karışım** (`mix`): anlatım + müzik dosyasında **ducking** (konuşma bölgesi
  müzik-only bölgeden belirgin yüksek), anlatımsız müzik korunur, `build_render_mix`
  gerçek WAV üretir ve seslendirme yoksa **eski (sessiz) davranış** korunur.
* **Önizleme proxy'si** (`preview_video`): içerik imzası **kararlı** ve metin
  değişince değişir; proxy gerçekten **360×640 + AAC ses** üretir, süre doğru;
  aynı içerikte **önbellekten** döner; önbellek budama en yeni N dosyayı tutar.
* **Anahtarlar** (`keys`): çoklu anahtar gidiş-dönüşü, **maskeleme**, sıralama
  (yukarı/aşağı), kota → **soğuma** ve sıradaki anahtara geçiş, tek anahtarlı eski
  ayarın **taşınması**.

### v1.3.1 — seslendirme düzeltmesi, toplu anahtarlar, daha iyi müzik

Bildirilen **dört hatanın** tamamı giderildi; hepsi için test eklendi.

**1. Müzik "Kullan (kütüphaneye indir)" çökmesi**

`TypeError: native Qt signal instance 'request_music_use' is not callable` —
sinyal `.emit()` yerine doğrudan çağrılıyordu. Tüm kod tarandı, kalıcı koruma
eklendi:

* `tests/test_ui_smoke.py` — CI'da **her sekme** açılır ve görünür **tüm**
  düğmelere programatik tıklanır; slot içindeki tek bir yakalanmamış istisna bile
  testi düşürür (Qt slotları hatayı yutar → `sys.excepthook` kancası kullanılır).
* AST testi: `Signal` olarak tanımlı her özniteliğin doğrudan çağrılması hata.

**2. Seslendirme: HTTP 400 `Unknown name 'response_format'`**

İstek gövdesine `generateContent` şemasında **olmayan** alanlar ekleniyordu.
Gövde artık belgelenmiş şemayla **birebir**:

| Alan | Değer |
|---|---|
| `contents[0].parts[0].text` | Metin (birebir okunur) |
| `generationConfig.responseModalities` | `["AUDIO"]` |
| `generationConfig.speechConfig.voiceConfig.prebuiltVoiceConfig.voiceName` | `Fola` |

* `response_format` (Interactions API'ye ait) ve üst düzey `speech_metadata`
  kaldırıldı; mime türü **istenmez**, varsayılan çıktı **WAV (RIFF)**.
* `validate_payload()` şema dışı alan varsa isteği **göndermez**.
* 400'de hata gövdesinin **tamamı** gösterilir ve loglanır: `status`, `message`
  ve `error.details[].fieldViolations` (reddedilen alanlar adıyla listelenir).
  API anahtarı hata metinlerinde ve loglarda **maskelenir**.
* Testler gönderilen JSON anahtarlarını izinli küme ile karşılaştırır
  (`:generateContent` ve `GET /v1beta/voices` için).

**3. Ayarlar → toplu Gemini anahtarı ekleme**

* Çok satırlı **"Toplu ekle"** kutusu; satır sonu / virgül / noktalı virgül /
  boşlukla ayırır, kırpar, boşları atar, tekrarları atar.
* 20 karakterden kısa anahtarlar **geçersiz** sayılır (ön ek kısıtı yok);
  özet: **"9 eklendi, 1 tekrar, 0 geçersiz"**, geçersizler **maskeli** gösterilir.
* Etiketler otomatik: `Anahtar 1, Anahtar 2…` (mevcutların ardından devam).
* "Tümünü test et" arka planda çalışır; ekleme düğmesini bloklamaz.
* Anahtarlar arayüzde maskelenir, tam metin yalnızca yerel `config.json`'dadır;
  **log/hata mesajına sızmadığı** testle doğrulanır.
* Kaydet/İptal düğmeleri her zaman görünür (CI regresyon testi).

**4. Müzik arama kalitesi**

* **Elenen** sonuçlar (başlık/etiket/açıklama): ezan, adhan, azan, call to
  prayer, konuşma/ders/sohbet/vaaz/podcast/röportaj, kıraat/Kur'an/dua,
  vokal/ses/şarkı/neşid/ilahi, sfx/ses efekti, zamanlayıcı/alarm.
* **Süre:** 30 sn altı ve süresi **bilinmeyen (0:00)** sonuçlar elenir;
  30 sn–15 dk tercih edilir, kısa dosyalar döngüyle uzatılır.
* **Sorgu önceliği:** ney, sufi, ambient, meditation, oud, handpan, drone,
  "middle eastern instrumental", "spiritual instrumental".
* **Sıralama:** lisans (CC0/PD önce) → alaka → süre uygunluğu. Lisans süzgeci
  korunur: CC0, kamu malı, CC-BY; **NC/ND yok**.

**Ayrıca:** duman testinin bulduğu iki gerçek hata düzeltildi — önizleme
önbelleği temizliği Windows'ta kilitli `.part.mp4` dosyasında çöküyordu ve
"Günlükleri aç" düğmesi `TypeError: 'WindowsPath' object is not callable` ile
başarısız oluyordu.

### v1.3.0 — anlık önizleme, sesle dinleme, tuvalde yazı düzenleme

Bu sürümde proxy video **varsayılan akıştan çıktı**: önizleme artık kareleri
**anında** üretiyor. (Tam video yalnızca "Tam kalite" düğmesinde.)

**1. Anlık önizleme (proxy yerine)**

| Ne | Nasıl | Ölçülen |
|---|---|---|
| Kare üretimi | Aynı `renderer.Scene`, 540×960 (Hızlı) / 720×1280 (Keskin) | **9,4 ms**/kare (bütçe 20 ms) |
| Katman önbelleği | Arka plan ve yazı **ayrı** anahtarlarla; yazı değişince duvar yeniden üretilmez | yazı düzenlemesi **41 ms** (önce 232 ms) |
| Canlı oynatma | `AudioClock` + halka tampon (1,5 sn ileri), yetişemezse kare atlar | **24+ FPS** |
| Ayar değişikliği | 80 ms debounce + uçuştaki işin iptali | uçtan uca **83 ms** |
| Tam video | Yalnızca **"Tam kalite"** düğmesi; ayar değişikliği proxy üretmez | proxy isteği **0** (testle) |

**Önizleme = render birebir.** Yazı yerleşimi (satır kırma, font boyutu, konum)
**her zaman 1080×1920'de** hesaplanır, önizleme yalnızca ölçekler; glif maskeleri
de kanonik ölçekte çizilip indirgenir. Satır başına glif maskesi örtüşmesi
(IoU) **1,0000** (önce 0,37).

**2. Videodan bağımsız ses dinleme** (Seslendirme ve Müzik sekmeleri)

* **"Sesi dinle" / "Müziği dinle" / "Karışımı dinle"** — video üretmeden,
  proxy üretmeden yalnızca ses (WAV) çalar; oynat/durdur, süre, ilerleme çubuğu.
* **Yankı kaydırıcısı Gemini'yi çağırmaz**: ham TTS sesi diskte saklanır, yankı
  ve ducking **yerelde** uygulanır (**70–115 ms**, bütçe 1 sn). Test, Gemini
  fonksiyonlarının çağrılmadığını doğrular.
* Metin değişince otomatik üretim **yok** → **"Ses güncel değil"** rozeti
  gösterilir, kota boşa gitmez.
* Çalma başarısızsa **nedeni** yazılır (`Qt Multimedia` → `winsound` yedeği).

**3. Tuvalde yazı düzenleme**

* Başlık / alt başlık / metin bloklarına **tıkla-seç**, **sürükle-taşı**,
  **köşe tutamaçlarıyla boyutlandır**.
* **Ok tuşları 1 px**, **Shift+ok 10 px**, **Esc** seçimi kaldırır,
  **Ctrl+Z / Ctrl+Y** geri al/yinele.
* **8 px mıknatıs**: merkez ve kenar kılavuzları ince sarı çizgi olarak belirir,
  bırakınca kaybolur.
* Konumlar tuvalden **1080×1920**'ye haritalanır ve render ile **aynı** yere düşer;
  kenar çubuğu alanları senkron kalır.
* **Çift tıkla** satır içi düzenleme.

**4. Test ve CI**

* Yeni **Qt başsız** iş akışı (`.github/workflows/test.yml`): Windows + Python
  3.11 + `QT_QPA_PLATFORM=offscreen`, tüm arayüz testleri PR'da koşar.
* **F821/F811 kapısı** (`tools/lint_names.py`): tanımsız ad veya kopyala-yapıştır
  yeniden tanımı build'i kırar (stil uyarıları kırmaz).
* Performans bütçeleri CI'da donanım toleransıyla ölçülür; yerel değerler
  yukarıdaki tabloda.

### v1.2.1 — yalnızca hata düzeltmeleri (önceki sürüm)

v1.3.0'dan önceki sürüm. Kapanan beş hata ve test ayrıntıları:

<details>
<summary>v1.2.1 ayrıntıları (beş hata + testler)</summary>


Bu sürümde **yeni özellik yok**; bildirilen beş hata kapatıldı:

| # | Bildirim | Kök neden | Düzeltme |
|---|---|---|---|
| 1 | **Ayarlar kaydırılamıyor**, Kaydet/İptal ekranın dışında (`1366×768`) | `SettingsDialog` düz `QVBoxLayout` + `QTabWidget`; yükseklik sınırı yok, `QDialogButtonBox` en altta | `ui/dialog_layout.py`: içerik **`QScrollArea`** içinde + **sabit alt çubuk**; pencere `availableGeometry`nin **≤ %85'i**, ortalı, yeniden boyutlandırılabilir; Enter = Kaydet, Esc = İptal. Aynı iskelet Sure/Ayet, Yayın metni ve Hakkında diyaloglarına da uygulandı. Grup başlığındaki ham `**` işaretleri temizlendi; metin modeli listesinden `image`/`tts`/`live`/`embedding` modelleri çıkarıldı (TTS ayrı seçilir). |
| 2 | **Seslendirme çalışmıyor**: `module … has no attribute 'list_voices' / 'synthesize'` | Arayüz, var olmayan fonksiyonları çağırıyordu (yarım refactor) | `services/narration_service.py`: UI → `list_voices` / `synthesize` / `prepare_for_render` → `KeyRotator` → `GeminiTtsClient` → önbellek → karışım → render. Ses **`speech_metadata`** ile istenir, seçim `speechConfig.voiceConfig`; `GET /v1beta/voices` “Fola”yı **büyük/küçük harf duyarsız** arar. **Başka sese/servise geçiş yok**; hata/kota → video müzikle üretilir ve nedeni yazılır. Tüm hata metinleri Türkçe; ham ayrıntı **“Ayrıntıyı göster”** altında. |
| 3 | **Yazı animasyonu** istenen gibi değil (imleç/harf harf) | `TextLine.char_times` + `_state_for` + `_draw_cursor` (karakter kademesi) | **İmleç ve daktilo tamamen kaldırıldı.** Varsayılan **Akıcı**: soldan sağa yumuşak (gradyan) kenarlı maske + hafif yukarı kayma, yarım harf yok. Seçenek **Kelime kelime** (250 ms). `core/text_timing.py`: anlatım varsa `silencedetect` (yoksa numpy enerji) segmentleri, cümle→segment eşleme, kelimeleri **hece sayısına** göre dağıtma, noktalama sonrası duraklama; her kelime sesinin ~120 ms önünde görünür. Anlatım yoksa metin videonun ~%70'inde akar. Önizleme ve render aynı fonksiyonu kullanır. |
| 4 | **İki düğmenin simgesi bazen boş** | Simgeler glif/emoji karakteriydi (`♪`, `▶`, `◫`, `🔊`); Windows fontlarında yok | `assets/icons/*.svg` (**33 tek renkli SVG**) + `ui/icons.py` (`QSvgRenderer`, normal/hover/basılı/pasif hâlleri). Tüm glif simgeler kaldırıldı. PyInstaller paketine `assets/icons` + `imageformats`/`iconengines` eklentileri eklendi; `tools/verify_bundle.py` bunları denetler. |
| 5 | **Render sırasında ortada konsol penceresi** | Alt süreçler (`ffmpeg`, kabuk) Windows'ta konsol açıyordu | `core/subproc.py` tek geçiş noktası: `CREATE_NO_WINDOW` + `STARTUPINFO(STARTF_USESHOWWINDOW, SW_HIDE)`, `QProcess` için `CreateNoWindow`. **Tüm** `subprocess` çağrıları taşındı; AST tabanlı test (`tests/test_no_direct_subprocess.py`) doğrudan çağrıda kırmızı olur. Windows CI'da kurulu exe ile gerçek render sırasında görünür konsol penceresi sayılır (`tools/check_no_console_windows.ps1`, `EnumWindows`) ve **0** olmalıdır. |

v1.2.1 testleri (ağ kullanmaz; seslendirme testleri **HTTP taşıma katmanında**
gerçek soketli sahte sunucu ile çalışır — fonksiyon taklidi yok, böylece
“module has no attribute” türü kablo hataları yakalanır):

* `tests/test_narration_transport.py` — `/v1beta/voices` (Fola var/yok, büyük-küçük
  harf), `generateContent` → **WAV/RIFF**, istek gövdesinde `speech_metadata` +
  `responseModalities: ["AUDIO"]`, önbellek, **429 limit-0** → sıradaki anahtar,
  tüm anahtarlar tükendi, hız sınırı, **geçersiz anahtar** (Türkçe mesaj + ayrıntı),
  `prepare_for_render` (başarı → yol, hata → **sessiz devam + neden**).
* `tests/test_render_narration_e2e.py` — sahte sunucuyla **gerçek MP4** üretilir;
  ffprobe ile **ses akışı** doğrulanır; video süresi anlatıma uyar; geçersiz
  anahtarda video yine üretilir ve uyarı ham Python metni içermez.
* `tests/test_text_timing.py` — hece = sesli harf, **monoton** kelime zamanları,
  süre taşmaması, **son kelime konuşma bitiminde/önünde**, kelime sesin 100–150 ms
  önünde, anlatımsız akış ~%70, `silencedetect` ayrıştırma, gerçek WAV'dan segment
  bulma, maske/kelime alfa eğrileri.
* `tests/test_text.py` — imleç/`char_times` **yok**, akıcı maske yumuşak kenar
  üretir (0 < alfa < 255), kelime modu çalışır.
* `tests/test_dialog_layout.py` — **1366×768** ve **1920×1080** × `QT_SCALE_FACTOR`
  **100/125/150 %**: Kaydet/İptal **pencere ve ekran içinde**, içerik kaydırılabilir
  (`maximum() > 0`), pencere ≤ %85, ham `**` yok, model filtresi doğru, diğer
  diyaloğlar da ekrana sığar.
* `tests/test_icons.py` — 33 simgenin **hiçbiri** `isNull()` değil ve **piksel
  üretiyor**; hover/pasif farklı; oynat→durdur sonrası simge korunur; kaynakta
  **glif/emoji simge yok** (AST/grep).
* `tests/test_no_direct_subprocess.py` — `subproc.py` dışında `subprocess`/`os.system`
  çağrısı yok; bayraklar doğru; Windows CI betiği ve workflow bağlantısı mevcut.

---


</details>

## 11. Sorun giderme

| Belirti | Çözüm |
|---|---|
| `FFmpeg bulunamadı` | `pip install imageio-ffmpeg`; kurumsal proxy varsa `MUSLIM_STUDIO_FFMPEG=C:\yol\ffmpeg.exe` ayarlayın. |
| `Cloudflare: API token geçersiz (401)` | Token'da *Workers AI → Read* izni olmalı; Hesap kimliği 32 karakter hex olmalı. |
| Gemini `429` · “günlük limit = 0” | Sağlayıcı o modeli ücretsiz anahtarınıza hiç açmamış; beklemek işe yaramaz — uygulama sıradaki modeli kendisi dener. Hâlâ olmuyorsa **Ayarlar → Gemini modelini** elle değiştirin. |
| Gemini `429` · “hız sınırı” | Dakika/saniye sınırı; mesajda kaç saniye sonra deneyeceğiniz yazar. Kotanız bittiyse yarın tekrar deneyin veya Gemini'siz devam edin (opsiyonel). |
| “Ses çalınamadı” | Ön dinleme için Qt Multimedia (kurulum paketinde gelir) veya `winsound` gerekir. **Ayarlar → Ses oynatıcıyı sına** nedenini yazar. Ses aygıtı yoksa (sanal sunucu) müzik yine de videoya eklenir. |
| Arka plan üretilmiyor, video yine çıkıyor | Beklenen davranış: otomatik **prosedürel yedek** devreye girer (uyarı gösterilir). |
| Türkçe harfler kutu görünüyor | `python -m muslim_studio --selftest` ile font kontrolü yapın; `assets/fonts` klasörü eksik olmamalı. |
| Render çok yavaş | Ayarlar → Kodlayıcı hızı `veryfast`, CRF 20–22, önizleme kalitesi `low`. |
| Önizleme boş | `Ctrl+P`; önizleme ilk seferde ~3 sn, sonra ~0,3 sn (önbellek). Yazı görünmüyorsa metin alanının boş olmadığını kontrol edin. |
| Yazı sürüklenmiyor | Yazı bloğunun üzerine gelin (imleç el olur) ve sürükleyin; merkeze ~8 px yaklaşınca mıknatıs yapışır. |
| `.exe` başlamıyor | Önce **`%APPDATA%\MuslimStudio\logs\app.log`** dosyasına bakın. Yoksa kurulumu onarın (kurulumu yeniden çalıştırın) veya `MuslimStudio.exe --selftest --with-gui --log selftest.log` çalıştırın. Antivirüs karantinası da olabilir. |
| SmartScreen uyarısı | İmzasız açık kaynak derlemesi olduğu için normaldir: **Ek bilgi → Yine de çalıştır**. |
| Başlatınca hata penceresi çıkıyor | Pencere günlük dosyasının yolunu gösterir; o dosyayı [issue](https://github.com/buraksungr/muslim/issues) olarak paylaşın. |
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
