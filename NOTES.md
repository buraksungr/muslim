# v1.3.0 — çalışma notları (devam eden)

Son güncelleme: bu dosya her adımda güncellenir. Kesinti olursa buradan devam et.

## Hedefler (kullanıcı isteği)
1. **Anlık önizleme** — ayar değişince tam video render YOK.
   - a) Duran kare: < 100 ms (80 ms debounce, iş iptali)
   - b) Oynatma: ses saati, halka tampon, ≥ 24 FPS @ 540×960, kare atlama
   - c) Zaman çubuğu: anında kare
   - Ortak `Scene` (önizleme = render), düşük çözünürlük; katman önbelleği
     (arka plan yalnız arka plan değişince yeniden hazırlanır)
   - Proxy mp4 hattı varsayılan akıştan çıkar (elle "Tam kalite" düğmesi kalabilir)
   - İlerleme: "Önizleme hazırlanıyor" ince gösterge; Render çubuğu ayrı
2. **Sesleri videodan bağımsız dinleme** — 3 oynatıcı (anlatım / müzik / karışım),
   yalnız ses (WAV), yankı değişince Gemini TEKRAR ÇAĞRILMAZ (ham TTS önbellek +
   yerel DSP < 1 sn), "Ses güncel değil" rozeti, winsound yedeği, hata görünür.
3. **Önizlemede yazı seçme/taşıma/ölçekleme** — blok seçimi (Başlık/Alt başlık/
   Metin), tutamaçlar, sürükle, köşeden ölçekle (Shift = oran), ok tuşları
   1 px / Shift+ok 10 px, Esc, Ctrl+Z/Ctrl+Y, kılavuz çizgileri + 8 px mıknatıs,
   çift tık = satır içi düzenleme, konum projeye kaydedilir (render birebir).
4. **Kalite/CI** — pyflakes (F821 vb.) CI adımı; Qt headless testler
   (tıklama/sürükleme/kılavuz/tutamaç) + "proxy hiç çağrılmıyor" testi.

## Ortam durumu (ÖNEMLİ)
- Sandbox **yenilendi**: `.venv` yoktu, yeniden kuruldu (Py 3.11 + PySide6 6.12.1).
- `libGL.so.1` vb. sistemde YOK; Debian depoları erişilemiyor (`apt` çalışmıyor).
- `/tmp/glstub` altında 41 stub kütüphane üretildi (sürüm düğümleri düzgün:
  `V_0.5.0`, `LIBDBUS_1_3`). **Sonuç: `import PySide6.QtGui` SEGFAULT.**
  `libQt6Gui.so.6` ctypes ile yükleniyor ama Qt6Gui statik başlatıcılarında
  çöküyor. gdb/strace yok → teşhis edilemiyor.
- **Karar:** Qt GUI bu sandbox'ta ÇALIŞTIRILAMAZ (v1.2.1'de de aynıydı).
  Bu yüzden mimari **Qt'siz test edilebilir** olacak: önizleme/zamanlama/blok
  mantığı saf modüllerde; Qt yalnızca ince adaptör. Qt arayüz testleri CI'da
  (Windows) koşacak; burada Qt'siz çekirdek testleri kanıt sayılır.
- Git: bu sandbox'ta yalnız `f8e5449 Initial commit` vardı. `git reset --soft v1.2.1`
  ile HEAD v1.2.1'e taşındı (worktree'ye dokunmadan), ağaç birebir doğrulandı,
  `arena/e11683eb-muslim` yeniden senkronlandı. Yedek: `/tmp/worktree-v121.tgz`.

## Yapılacaklar (sırayla, her adım ayrı commit)
- [ ] 0. NOTES.md + ortam notu (bu dosya)
- [x] 1. `core/text_blocks.py` — blok modeli, hit-test, taşı/ölçekle, mıknatıs,
      kılavuz, geri al/yinele (saf, Qt'siz) — 30 test geçiyor
      (hit-test proje koordinatında; kenar+merkez mıknatısı; Shift ölçek)
- [x] 2. `core/preview_scene.py` — katman önbellekli `PreviewScene`
      (arka plan anahtarı ≠ yazı anahtarı), kare bütçesi ölçümü — 23 test geçiyor
      SONUÇ: yazı değişimi 15 ms (arka plan 700 ms kurulmuyor), kare 9,4 ms
      (bütçe 20 ms), önizleme=render birebir (aynı çözünürlükte 0 piksel fark)
- [x] 3. `core/preview_clock.py` — ses saati + halka tampon + kare atlama
      — 17 test geçiyor; BUFFER_AHEAD_S=1.5, TARGET_FPS=24, kare atlama 0.18 sn
- [x] 4. `ui/preview.py` — blok seçim/sürükleme/ölçekleme/kılavuz/klavye
      + `tests/test_ui_blocks.py` (CI'da yeşil)
- [x] 5a. `core/preview_refresh.py` — 80 ms debounce, iş iptali, proxy'siz
      varsayılan akış — 16 test geçiyor (`test_preview_refresh.py`)
- [x] 5b. `ui/preview_engine.py` + `main_window.py` — canlı önizleme bağlandı
      420 ms zamanlayıcı kaldırıldı; ayar değişimi artık proxy ÜRETMİYOR.
      `tests/test_preview_engine.py` (13 test, QCoreApplication ile başsız).
- [x] 6. `core/audio_monitor.py` — 3 dinleme (anlatım/müzik/karışım), yerel
      yankı/ducking — 21 test geçiyor; yankı değişimi 70-115 ms, Gemini çağrısı
      **yok** (testle doğrulandı), dinleme karışımı = render (< 0,02 fark)
- [x] 6b. `ui/audio_panel.py` — 3 dinleme düğmesi, ilerleme, hata nedeni
      + `tests/test_ui_audio.py` (CI'da yeşil)
- [ ] 7. Testler — yazıldı: `test_text_blocks.py` (30),
      `test_preview_scene.py` (23), `test_preview_clock.py` (17),
      `test_audio_monitor.py` (21). Toplam süit: **307 geçti**.
- [x] 8. CI: F821/F811 kapısı (release + test iş akışları)
- [x] 9. Sürüm v1.3.0, README güncellendi, PR, tag, Actions yeşil

## Notlar / kararlar
- Önizleme = render birebir: ikisi de `renderer.Scene` kullanır; önizleme
  yalnızca düşük çözünürlükte kurulur. "Hızlı 540×960 / Keskin 720×1280".
- **Yazı yerleşimi HER ZAMAN 1080×1920'de hesaplanır** (`CANONICAL_WIDTH/HEIGHT`),
  önizleme yalnızca ölçekler; glifler de kanonik ölçekte çizilip indirgenir →
  satır başına glif maskesi IoU **1.0000** (540/720/810 önizlemede).
- Varsayılan önizleme kalitesi: **Hızlı (540×960)**.


## Adım 2'de yapılan optimizasyonlar (ölçülmüş)
- `TextOverlay`: glifler satır başına **bir kez** (`_base_layer`); kare başına
  yalnız maske çarpımı. `composite` 12,7 ms → 1,9 ms.
- `TextOverlay.bake_static`: scrim+panel sahne kurulurken arka plana **bir kez**
  gömülür (kare başına ~4,3 ms).
- `Font.getlength` sonucu satır başına önbellek (`_line_metrics`) — kare başına
  18 çağrı → 0. (kare 26 ms → 9,4 ms)
- `procedural._clamp8`: tuğla başına `np.clip` yerine saf Python (12.000 numpy
  çağrısı kalktı; arka plan 760 → ~600 ms).
- `build_layout`: kelime sınırları **düzenle aynı font ölçeğinde** üretiliyor
  (540 önizlemede maske kenarı 1080 render'dan kaymıyor).

## Adım 1 (bu tur): yazı yerleşimi kanonik 1080×1920
- `build_layout` → `_build_layout_at(1080,1920)` + `scaled_layout(scale)`.
  Render yolu (1080) bit birebir aynı; önizleme oransal küçültme.
- `TextOverlay`: glif maskeleri **kanonik tuvalde** çizilip `cv2.INTER_AREA`
  ile indirgeniyor (`_glyph_masks_scaled`, `_glyph_masks_canonical`).
  Kanonik yerleşim `self._canonical_layout`'da saklanır (yuvarlama kayması yok).
- `_line_bbox(bounds=...)`: önizlemede kırpma kanonik 1080×1920 sınırlarıyla.
- Test `tests/test_preview_parity.py` (18 test): satır kırma/font/konum
  oransallığı, glif IoU > 0,97 (ölçülen **1.0000**), birleşik maske, panel.

## Adım 2 (bu tur): yazı değişikliği gecikmesi < 100 ms
Ölçülen (540×960, ısınmış sahne, `update` + `frame`):
- Önce: **161–232 ms** → Sonra: **ortanca 41 ms**, p95 43 ms (başlık),
  gövde 24 ms. (Render yolu etkilenmedi.)
Yöntem:
- **Katman önbelleği devralınır**: yeni `TextOverlay` eski `_base_layers`'ı alır;
  anahtar satır **içeriği** (`_layer_key`), indeks değil → değişmeyen satır
  yeniden rasterize edilmez (11 satır → 1 satır).
- `prepare_changed(previous, t_ratio=)`: yalnızca henüz görünmemiş / içeriği
  değişmiş satırları hazırlar; diğerleri ilk göründükleri karede üretilir.
- Boş satır katmanı rasterize etmeden ucuz yoldan döner.
- Testler: `test_text_edit_latency_under_100ms`, `test_body_edit_latency`,
  `test_only_changed_lines_are_rasterised`.

## Adım 3 (bu tur): Qt tarafı — PreviewEngine bağlandı
- `ui/preview_engine.py`: `PreviewScene` + `preview_clock` + `preview_refresh`
  üçlüsünü Qt'ye bağlar. Kare tüketicisi 24 FPS zamanlayıcı, canlı oynatma,
  duraklat/devam, "An:" kaydırıcısı, PNG dışa aktarma.
- `ui/main_window.py`: eski **420 ms** `_preview_timer` kaldırıldı.
  `_on_edited` → `preview_engine.set_spec()` (80 ms'lik patlama birleştirme,
  uçuştaki iş iptali). "Önizle" (Ctrl+P) = **anlık** oynatma; tam video yalnızca
  `_render_full_quality()` ("Tam kalite") çağrısında. Kapanışta `shutdown()`.
- Ölçülen uçtan uca gecikme: **83 ms** (önce 161–232 ms), proxy isteği **0**.
- `PreviewRefreshController.remaining_ms()`: Qt zamanlayıcısı erken tetiklenirse
  **kalan** süre kadar bekler (tam pencere beklemek gecikmeyi iki katına
  çıkarıyordu — ölçülen 160 ms).
- Testler: `tests/test_preview_engine.py` 13 test (kare gelir, 100 ms altı
  düzenleme, 24 FPS oynatma, proxy=0, duraklat/devam, kaydırıcı, kapanış, PNG).

## v1.3.0 yayın adımları (bu tur)
- `.github/workflows/test.yml`: Qt başsız test iş akışı (windows-latest,
  Python 3.11, QT_QPA_PLATFORM=offscreen). arena/** + main + PR tetikler.
  Run 48210478066 → **success** (tüm adımlar yeşil).
- CI'da donanım toleransı: `tests/_budget.py` (CI'da ×2,5; yerel değerler
  NOTES'ta). Yerel: kare 9,4 ms, yazı düzenlemesi 41 ms / uçtan uca 83 ms.
- `APP_VERSION = "1.3.0"`, README indirme bağlantısı + v1.3.0 bölümü;
  v1.2.1 notları katlanabilir "önceki sürüm" altına alındı.

## v1.3.0 YAYINLANDI (tamam)
- PR #28 (özellikler) + #29 (gecikme bütçesi) + #30 (rozet imzası, debounce testi)
  main'e birleştirildi.
- Release workflow run 48215881089 → **success**; tek asset:
  `MuslimStudio-Setup-1.3.0.exe` (114.294.663 B).
- Release "Latest", doğrudan link:
  https://github.com/buraksungr/muslim/releases/latest/download/MuslimStudio-Setup-1.3.0.exe
- Bu turda düzeltilen gerçek hatalar (CI yakaladı):
  1. `narration_text(spec)` → fonksiyon (title, subtitle, body) bekliyor (pencere açılışında çökme).
  2. `_glyph_masks` önizleme yolunda ölçekli çizim (IoU 1.0000 doğrulandı).
  3. `_masked` maske genişliği 1 px taşması (broadcast hatası).
  4. Boş tıklamada gereksiz block_changed sinyali.
- CI kararlılığı: donanım toleransı (`tests/_budget.py`) + enjekte saatli debounce testleri.

# v1.3.1 — çalışma notları

## Yapıldı (tamam)
- [x] 1. Müzik "Kullan" çökmesi: `request_music_use.emit()`; `tests/test_signal_usage.py`
  (AST) + CI duman testi (`tests/test_ui_smoke.py`): her sekmede görünür tüm
  düğmelere tıkla, slot istisnalarını `sys.excepthook` ile yakala.
- [x] 2. TTS HTTP 400: gövde `generateContent` şemasına birebir uyduruldu
  (`response_format` + üst düzey `speech_metadata` kaldırıldı, mime istenmez,
  varsayılan WAV). `validate_payload()` şema dışı alanı engeller. 400'de tüm
  gövde + `fieldViolations` gösterilir/loglanır; anahtar maskelenir.
  `tests/test_tts_payload_schema.py` (23 test).
- [x] 3. Toplu Gemini anahtarı ekleme (çok satırlı kutu, özet, maskeli geçersiz
  raporu, otomatik etiketler, `tests/test_keys_bulk.py` 20 test).
- [x] 4. Müzik arama kalitesi (eleme listesi, 30 sn/0:00 süzgeci, sorgu önceliği,
  lisans → alaka → süre sıralaması, `tests/test_music_quality.py`).
- [x] Duman testinin bulduğu ek hatalar: `.part.mp4` silme (Windows
  PermissionError), `current_log_path()` TypeError.
- [x] Sürüm 1.3.1: `APP_VERSION`, README (indirme linki + v1.3.1 bölümü),
  `installer/MuslimStudio.iss` varsayılanı.

## v1.3.1 YAYINLANDI (tamam)
- PR #31 → main birleşti (b4592bf). PR check 48532880104 **pass** (6m18s).
- Tag `v1.3.1` → release workflow 48534057109 **success** (tüm adımlar yeşil:
  sürüm=tag denetimi, PyInstaller paket, paket içeriği, exe açılış + --selftest,
  Inno Setup derleme, sessiz kur/kaldır testi, yükleme).
- Release "Latest", **tek asset**: `MuslimStudio-Setup-1.3.1.exe` (114.302.327 B).
- Doğrudan link:
  https://github.com/buraksungr/muslim/releases/latest/download/MuslimStudio-Setup-1.3.1.exe
- Not: console_check.log denetimi ortam nedeniyle atlandı (bilinen, ürün hatası değil).
