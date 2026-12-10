"""Diyaloglar: Ayarlar (API anahtarları), Sure/ayet getir, Hakkında, Metin önerisi."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox, QFrame, QScrollArea, QSizePolicy, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from .. import APP_NAME, APP_VERSION
from ..config import config_path, save_settings
from ..services.cloudflare import MODEL_FLUX, SUGGESTED_IMAGE_MODELS
from ..services.quran import TURKISH_EDITIONS, Surah, fetch_surah
from .dialog_layout import DialogScaffold, fit_dialog
from .workers import FunctionWorker


# --------------------------------------------------------------------------- #
def _short_summary(message: str, limit: int = 160) -> str:
    """Uzun hata metninin ilk satırını/ilk cümlesini kısa özete indirger."""
    text = (message or "").strip()
    if not text:
        return "Bilinmeyen hata."
    first_line = text.splitlines()[0].strip()
    if len(first_line) > limit:
        first_line = first_line[:limit - 1].rstrip() + "…"
    return first_line


def _copyable_error(parent, title: str, summary: str, detail: str = "") -> None:
    """Kısa özet + “Ayrıntıyı göster” (metin seçilebilir/kopyalanabilir) kutusu."""
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setIcon(QMessageBox.Warning)
    box.setText(summary)
    box.setTextInteractionFlags(Qt.TextSelectableByMouse)
    if detail:
        box.setDetailedText(detail)
    box.setStandardButtons(QMessageBox.Ok)
    box.exec()


class SettingsDialog(QDialog):
    """API anahtarları + çıktı/kodlama ayarları. Anahtarlar yerel config dosyasına yazılır."""

    def __init__(self, settings: dict, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Ayarlar")
        self.settings = dict(settings)
        self._workers: list[FunctionWorker] = []

        # Kaydırılan içerik + SABİT alt çubuk (Kaydet/İptal her zaman görünür)
        self.scaffold = DialogScaffold(self, preferred=(720, 700),
                                       minimum=(440, 340))
        tabs = self.tabs = QTabWidget()
        tabs.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.scaffold.add_content(tabs, 1)

        # ---------------- API ----------------
        api_tab = QWidget()
        api_layout = QVBoxLayout(api_tab)

        cf_box = QGroupBox("Cloudflare Workers AI — yapay zekâ arka planı (ücretsiz katman)")
        cf_form = QFormLayout(cf_box)
        self.account_id = QLineEdit(self.settings.get("cloudflare_account_id", ""))
        self.account_id.setPlaceholderText("Hesap kimliği (32 karakter hex)")
        self.api_token = QLineEdit(self.settings.get("cloudflare_api_token", ""))
        self.api_token.setEchoMode(QLineEdit.Password)
        self.api_token.setPlaceholderText("Workers AI izinli API token")
        show_token = QCheckBox("Göster")
        show_token.toggled.connect(
            lambda on: self.api_token.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
        cf_form.addRow("Hesap kimliği:", self.account_id)
        token_row = QWidget()
        token_layout = QHBoxLayout(token_row)
        token_layout.setContentsMargins(0, 0, 0, 0)
        token_layout.addWidget(self.api_token, 1)
        token_layout.addWidget(show_token)
        cf_form.addRow("API token:", token_row)
        self.cf_model = QComboBox()
        self.cf_model.setEditable(True)          # serbest yazılabilir: yeni modeller eklenebilir
        for name in SUGGESTED_IMAGE_MODELS:
            self.cf_model.addItem(name)
        saved_cf_model = (self.settings.get("cloudflare_model") or MODEL_FLUX).strip()
        idx = self.cf_model.findText(saved_cf_model)
        if idx >= 0:
            self.cf_model.setCurrentIndex(idx)
        else:
            self.cf_model.setEditText(saved_cf_model)
        self.cf_model.setToolTip(
            "Workers AI görsel modeli. Model kaldırılırsa buradan değiştirin "
            "(Cloudflare panosundaki model kimliğini yazabilirsiniz).")
        cf_form.addRow("Görsel modeli:", self.cf_model)
        cf_help = QLabel(
            'Anahtar yok: <a href="https://dash.cloudflare.com/profile/api-tokens">'
            "dash.cloudflare.com → My Profile → API Tokens</a> → "
            "“Create Token” → <b>Workers AI</b> şablonu. Hesap kimliği sağ panelde görünür.<br>"
            "Anahtar kodda saklanmaz; model adı burada değiştirilebilir."
        )
        cf_help.setWordWrap(True)
        cf_help.setOpenExternalLinks(True)
        cf_help.setProperty("role", "hint")
        cf_form.addRow(cf_help)
        self.cf_status = QLabel("")
        self.cf_status.setProperty("role", "hint")
        cf_form.addRow(self.cf_status)
        cf_test = QPushButton("Bağlantıyı test et (görsel üretir)")
        cf_test.clicked.connect(self._test_cloudflare)
        cf_form.addRow(cf_test)
        api_layout.addWidget(cf_box)

        gem_box = QGroupBox("Gemini — başlık/açıklama önerisi ve seslendirme (opsiyonel)")
        gem_form = QFormLayout(gem_box)

        # --- Birden fazla anahtar: liste + ekle/sil/sırala/test --------------- #
        from ..services.keys import ApiKey, load_keys, mask

        self._gemini_keys: list[ApiKey] = load_keys(self.settings)
        gem_form.addRow(QLabel("API anahtarları (sıra = öncelik; kota dolan soğumaya alınır)"))
        self.keys_list = QListWidget()
        self.keys_list.setMinimumHeight(96)
        self.keys_list.setSelectionMode(QListWidget.SingleSelection)
        gem_form.addRow(self.keys_list)

        add_row = QHBoxLayout()
        add_row.setContentsMargins(0, 0, 0, 0)
        self.new_key_edit = QLineEdit()
        self.new_key_edit.setEchoMode(QLineEdit.Password)
        self.new_key_edit.setPlaceholderText("Yeni anahtar (AIza…)")
        self.new_key_label = QLineEdit()
        self.new_key_label.setPlaceholderText("Etiket (ops.)")
        self.new_key_label.setMaximumWidth(120)
        add_key_btn = QPushButton("Ekle")
        add_key_btn.clicked.connect(self._add_key)
        add_row.addWidget(self.new_key_edit, 1)
        add_row.addWidget(self.new_key_label)
        add_row.addWidget(add_key_btn)
        gem_form.addRow(self._wrap(add_row))

        key_ops = QHBoxLayout()
        key_ops.setContentsMargins(0, 0, 0, 0)
        for label, slot in (("Yukarı", lambda: self._move_key(-1)),
                            ("Aşağı", lambda: self._move_key(1)),
                            ("Test et", self._test_selected_key),
                            ("Tümünü test et", self._test_all_keys),
                            ("Sil", self._remove_key)):
            op = QPushButton(label)
            op.clicked.connect(slot)
            key_ops.addWidget(op)
        gem_form.addRow(self._wrap(key_ops))
        # --- Toplu ekleme: çok satırlı kutu (Ctrl+V doğrudan buraya) ------- #
        self.bulk_edit = QPlainTextEdit()
        self.bulk_edit.setPlaceholderText(
            "Toplu ekle: her satıra bir anahtar (virgül/boşluk da ayırır). "
            "Ctrl+V ile yapıştırın.")
        self.bulk_edit.setMinimumHeight(74)
        self.bulk_edit.setTabChangesFocus(True)
        self.bulk_edit.setAccessibleName("Toplu anahtar kutusu")
        gem_form.addRow("Toplu ekle:", self.bulk_edit)
        bulk_row = QHBoxLayout()
        bulk_row.setContentsMargins(0, 0, 0, 0)
        self.bulk_add_btn = QPushButton("Toplu ekle")
        self.bulk_add_btn.setToolTip("Kutudaki tüm anahtarları listeye ekler")
        self.bulk_add_btn.clicked.connect(self._add_bulk_keys)
        self.bulk_clear_btn = QPushButton("Kutuyu temizle")
        self.bulk_clear_btn.clicked.connect(self._clear_bulk_box)
        bulk_row.addWidget(self.bulk_add_btn)
        bulk_row.addWidget(self.bulk_clear_btn)
        bulk_row.addStretch(1)
        gem_form.addRow(self._wrap(bulk_row))

        self.keys_status = QLabel("")
        self.keys_status.setProperty("role", "hint")
        self.keys_status.setWordWrap(True)
        gem_form.addRow(self.keys_status)
        gem_form.addRow(QLabel("Anahtarlar maskelenir; tam anahtar yalnızca bu bilgisayarda "
                               "config.json içinde tutulur."))
        self._refresh_keys_list()

        # --- Freesound (telifsiz müzik araması için, opsiyonel) -------------- #
        self.freesound_key = QLineEdit(self.settings.get("freesound_api_key", ""))
        self.freesound_key.setEchoMode(QLineEdit.Password)
        self.freesound_key.setPlaceholderText("Freesound API anahtarı (ücretsiz, opsiyonel)")
        show_fs = QCheckBox("Göster")
        show_fs.toggled.connect(
            lambda on: self.freesound_key.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
        fs_row = QHBoxLayout()
        fs_row.setContentsMargins(0, 0, 0, 0)
        fs_row.addWidget(self.freesound_key, 1)
        fs_row.addWidget(show_fs)
        gem_form.addRow("Freesound anahtarı:", self._wrap(fs_row))
        gem_form.addRow(QLabel(
            'Freesound: <a href="https://freesound.org/apiv2/apply/">'
            "freesound.org/apiv2/apply</a> (ücretsiz). Boş bırakılırsa yalnızca "
            "Openverse (anahtarsız) kullanılır."))

        # --- Model: API'den seçilir; koda sabitlenmez ---
        self.gemini_model_manual = QCheckBox("Modeli elle değiştir")
        self.gemini_model_manual.toggled.connect(self._on_model_manual_toggled)
        self.gemini_model_readonly = QLineEdit()
        self.gemini_model_readonly.setReadOnly(True)
        self.gemini_model_readonly.setPlaceholderText(
            "Bağlantı test edilince modeller listelenip otomatik seçilir")
        self.gemini_model_readonly.setText(self.settings.get("gemini_model", "") or "otomatik")
        self.gemini_model_combo = QComboBox()
        self.gemini_model_combo.setEditable(True)
        self.gemini_model_combo.setEnabled(False)
        self.gemini_model_combo.setToolTip(
            "API'den gelen generateContent destekli modeller. Boş bırakılırsa otomatik seçilir.")
        model_row = QHBoxLayout()
        model_row.addWidget(self.gemini_model_readonly, 1)
        model_row.addWidget(self.gemini_model_manual)
        gem_form.addRow("Seçili model:", self._wrap(model_row))
        combo_row = QHBoxLayout()
        combo_row.addWidget(self.gemini_model_combo, 1)
        refresh_models = QPushButton("Modelleri getir")
        refresh_models.clicked.connect(self._refresh_gemini_models)
        combo_row.addWidget(refresh_models)
        gem_form.addRow("Model listesi:", self._wrap(combo_row))
        gem_help = QLabel(
            'Anahtar: <a href="https://aistudio.google.com/app/apikey">aistudio.google.com/app/apikey</a> '
            "(ücretsiz).<br><b>Kutsal metin üretmek için kullanılmaz</b>; ayetler yalnızca "
            "api.alquran.cloud üzerinden alınır."
        )
        gem_help.setWordWrap(True)
        gem_help.setOpenExternalLinks(True)
        gem_help.setProperty("role", "hint")
        gem_form.addRow(gem_help)
        self.gem_status = QLabel("")
        self.gem_status.setProperty("role", "hint")
        gem_form.addRow(self.gem_status)
        api_layout.addWidget(gem_box)

        note = QLabel(
            "Anahtarlar yalnızca bu bilgisayarda tutulur:<br>"
            f"<code>{config_path()}</code>"
        )
        note.setProperty("role", "hint")
        note.setWordWrap(True)
        api_layout.addWidget(note)
        api_layout.addStretch(1)
        api_scroll = self._scroll_wrap_tab(api_tab)
        tabs.addTab(api_scroll, "API Anahtarları")

        # ---------------- Çıktı / kodlama ----------------
        out_tab = QWidget()
        out_layout = QVBoxLayout(out_tab)
        out_box = QGroupBox("Çıktı ve kodlama")
        out_form = QFormLayout(out_box)
        dir_row = QHBoxLayout()
        self.output_dir = QLineEdit(self.settings.get("output_dir", ""))
        browse = QPushButton("Gözat…")
        browse.clicked.connect(self._pick_output_dir)
        dir_row.addWidget(self.output_dir, 1)
        dir_row.addWidget(browse)
        out_form.addRow("Çıktı klasörü:", self._wrap(dir_row))

        self.crf = QSpinBox()
        self.crf.setRange(12, 30)
        self.crf.setValue(int(self.settings.get("crf", 18)))
        self.crf.setToolTip("Düşük değer = daha yüksek kalite/dosya boyutu (önerilen: 18)")
        out_form.addRow("Kalite (CRF):", self.crf)

        self.encoder_preset = QComboBox()
        for key, label in (("ultrafast", "ultrafast (en hızlı)"), ("veryfast", "veryfast"),
                           ("fast", "fast (önerilen)"), ("medium", "medium"),
                           ("slow", "slow (en küçük dosya)")):
            self.encoder_preset.addItem(label, key)
        idx = self.encoder_preset.findData(self.settings.get("encoder_preset", "fast"))
        self.encoder_preset.setCurrentIndex(max(0, idx))
        out_form.addRow("Kodlayıcı hızı:", self.encoder_preset)

        self.preview_quality = QComboBox()
        for key, label in (("low", "Hızlı (540p)"), ("medium", "Dengeli (720p)"),
                           ("high", "Yüksek (1080p)")):
            self.preview_quality.addItem(label, key)
        idx = self.preview_quality.findData(self.settings.get("preview_quality", "medium"))
        self.preview_quality.setCurrentIndex(max(0, idx))
        out_form.addRow("Önizleme kalitesi:", self.preview_quality)

        self.auto_open = QCheckBox("Render bitince çıktı klasörünü aç")
        self.auto_open.setChecked(bool(self.settings.get("auto_open_output", False)))
        out_form.addRow(self.auto_open)

        self.write_txt = QCheckBox("Her videonun yanına .txt (başlık/açıklama/hashtag) yaz")
        self.write_txt.setChecked(bool(self.settings.get("write_sidecar", True)))
        out_form.addRow(self.write_txt)
        out_layout.addWidget(out_box)
        out_layout.addStretch(1)
        tabs.addTab(self._scroll_wrap_tab(out_tab), "Çıktı")

        # Sabit alt çubuk: Enter = Kaydet, Esc = İptal
        self.btn_save = self.scaffold.add_primary("Kaydet", self._save)
        self.btn_cancel = self.scaffold.add_secondary("İptal", self.reject)
        self.scaffold.finish()

    @staticmethod
    def _scroll_wrap_tab(page: QWidget) -> QScrollArea:
        """Sekme içeriğini dikey kaydırılabilir yapar (uzun ayar listeleri)."""
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        area.setWidget(page)
        return area

    # ------------------------------------------------------------------ #
    @staticmethod
    def _wrap(layout) -> QWidget:
        w = QWidget()
        layout.setContentsMargins(0, 0, 0, 0)
        w.setLayout(layout)
        return w

    def _pick_output_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Çıktı klasörü seç", self.output_dir.text() or "")
        if path:
            self.output_dir.setText(path)

    def _test_cloudflare(self) -> None:
        account = self.account_id.text().strip()
        token = self.api_token.text().strip()
        if not account or not token:
            self._set_status(self.cf_status, "Önce hesap kimliği ve token girin.", error=True)
            return
        from ..services.cloudflare import CloudflareClient

        client = CloudflareClient(account, token)
        self._set_status(self.cf_status, "Test ediliyor…")
        worker = FunctionWorker(
            lambda ctx: client.generate(
                "cinematic warm amber stone archway, vertical composition, no text", steps=4, ctx=ctx
            ),
            parent=self,
        )
        worker.finished_ok.connect(
            lambda img: self._set_status(self.cf_status,
                                         f"Başarılı ✓ ({len(img.data) // 1024} KB görsel üretildi)."))
        worker.failed.connect(
            lambda msg: self._set_status(self.cf_status, msg.splitlines()[0], error=True))
        self._workers.append(worker)
        worker.start()

    # ------------------------------------------------------------------ #
    # Çoklu anahtar yönetimi
    # ------------------------------------------------------------------ #
    def _first_key(self) -> str:
        for entry in self._gemini_keys:
            if entry.key:
                return entry.key
        return ""

    def _refresh_keys_list(self) -> None:
        import time

        from ..services.keys import mask

        now = time.time()
        self.keys_list.clear()
        for entry in self._gemini_keys:
            label = entry.label.strip() or "anahtar"
            cooldown = ""
            if entry.cooldown_until > now:
                remaining = int(entry.cooldown_until - now)
                cooldown = f" · soğuma {remaining // 60} dk"
            self.keys_list.addItem(f"{label} · {mask(entry.key)} · "
                                   f"{entry.status_label()}{cooldown}")

    def _add_key(self) -> None:
        from ..services.keys import ApiKey, apply_status

        raw = self.new_key_edit.text().strip()
        if not raw:
            self.keys_status.setText("Önce bir anahtar yazın.")
            return
        if any(entry.key == raw for entry in self._gemini_keys):
            self.keys_status.setText("Bu anahtar zaten listede.")
            return
        entry = ApiKey(key=raw, label=self.new_key_label.text().strip())
        apply_status([entry], raw, "unknown")
        self._gemini_keys.append(entry)
        self.new_key_edit.clear()
        self.new_key_label.clear()
        self.keys_status.setText("Anahtar eklendi (kaydetmeyi unutmayın).")
        self._refresh_keys_list()

    def _clear_bulk_box(self) -> None:
        self.bulk_edit.clear()
        self.bulk_edit.setFocus()

    def _add_bulk_keys(self) -> None:
        """Çok satırlı kutudaki anahtarları **tek seferde** ekler.

        Özet: "9 eklendi, 1 tekrar, 0 geçersiz". Anahtarlar maskelenir; tam
        metin yalnızca yerel config dosyasına yazılır (log'a **asla**).
        """
        from ..services.keys import add_bulk, apply_status

        result = add_bulk(self.bulk_edit.toPlainText(), self._gemini_keys)
        for entry in result.added:
            apply_status([entry], entry.key, "unknown")
            self._gemini_keys.append(entry)
        if result.added:
            # Kutu yalnızca eklenecek bir şey kaldıysa temizlenir; geçersizler
            # kullanıcının düzeltmesi için kutuda bırakılır.
            self.bulk_edit.clear()
        parts = [result.summary]
        if result.invalid:
            parts.append(result.invalid_note())
        if not result.added and not result.invalid and not result.duplicates:
            parts.append("Kutu boş — önce anahtarları yapıştırın.")
        self.keys_status.setText(" · ".join(parts))
        self._refresh_keys_list()

    def _remove_key(self) -> None:
        row = self.keys_list.currentRow()
        if 0 <= row < len(self._gemini_keys):
            removed = self._gemini_keys.pop(row)
            self.keys_status.setText(f"Anahtar silindi: {removed.label or 'anahtar'}")
            self._refresh_keys_list()

    def _move_key(self, delta: int) -> None:
        from ..services.keys import move

        row = self.keys_list.currentRow()
        if row < 0:
            return
        move(self._gemini_keys, row, delta)
        self._refresh_keys_list()
        self.keys_list.setCurrentRow(max(0, min(len(self._gemini_keys) - 1, row + delta)))

    def _test_selected_key(self) -> None:
        row = self.keys_list.currentRow()
        if not (0 <= row < len(self._gemini_keys)):
            self.keys_status.setText("Test için listeden bir anahtar seçin.")
            return
        self._run_key_test([self._gemini_keys[row]])

    def _test_all_keys(self) -> None:
        if not self._gemini_keys:
            self.keys_status.setText("Liste boş — önce anahtar ekleyin.")
            return
        self._run_key_test(list(self._gemini_keys))

    def _run_key_test(self, entries: list) -> None:
        from ..services.gemini import GeminiClient, GeminiError, GeminiQuotaError
        from ..services.keys import apply_status

        self.keys_status.setText("Test ediliyor…")

        def job(_ctx):
            results = []
            for entry in entries:
                client = GeminiClient(entry.key)
                try:
                    client.test_connection()
                    results.append((entry.key, "ok", ""))
                except GeminiQuotaError as exc:
                    results.append((entry.key, "quota", str(exc).splitlines()[0]))
                except GeminiError as exc:
                    results.append((entry.key, "invalid" if exc.kind == "auth" else "quota",
                                    str(exc).splitlines()[0]))
                except Exception as exc:          # noqa: BLE001
                    results.append((entry.key, "unknown", f"{type(exc).__name__}: {exc}"))
            return results

        worker = FunctionWorker(job, parent=self)
        worker.finished_ok.connect(lambda results: self._on_key_test(results, apply_status))
        worker.failed.connect(lambda msg: self.keys_status.setText(msg.splitlines()[0]))
        self._workers.append(worker)
        worker.start()

    def _on_key_test(self, results: list, apply_status) -> None:
        quota_kind = ""
        for key, status, note in results:
            apply_status(self._gemini_keys, key, status, quota_kind=quota_kind, note=note)
        summary = " · ".join(f"{status}" for _key, status, _note in results)
        self.keys_status.setText("Test bitti: " + summary)
        self._refresh_keys_list()

    # ------------------------------------------------------------------ #
    def _save_gemini_model(self) -> str:
        """Kaydedilecek model: elle seçim → otomatikse testte bulunan → yoksa ''."""
        manual = self._chosen_gemini_model()
        if manual:
            return manual
        shown = self.gemini_model_readonly.text().strip()
        return "" if shown in ("", "otomatik") else shown

    def _chosen_gemini_model(self) -> str:
        """Kullanıcının elle seçtiği model; boşsa '' (= otomatik)."""
        if not self.gemini_model_manual.isChecked():
            return ""
        text = self.gemini_model_combo.currentText().strip()
        return "" if text in ("", "otomatik") else text

    def _on_model_manual_toggled(self, on: bool) -> None:
        self.gemini_model_combo.setEnabled(on)
        self.gemini_model_readonly.setEnabled(not on)
        if on and self.gemini_model_combo.count() == 0:
            # liste henüz yok: bilinen seçim/elle aday
            current = self.settings.get("gemini_model", "")
            if current:
                self.gemini_model_combo.addItem(current)
            self.gemini_model_combo.setEditText(current or "")

    def _fill_model_combo(self, names: list[str], selected: str = "") -> None:
        self.gemini_model_combo.clear()
        self.gemini_model_combo.addItem("otomatik")
        if selected and selected not in names:
            self.gemini_model_combo.addItem(selected)
        for name in names:
            self.gemini_model_combo.addItem(name)
        target = selected or "otomatik"
        idx = self.gemini_model_combo.findText(target)
        self.gemini_model_combo.setCurrentIndex(max(0, idx))

    def _refresh_gemini_models(self) -> None:
        """Anahtarla modeller listesini getirir (generateContent destekleyenler)."""
        key = self._first_key()
        if not key:
            self._set_status(self.gem_status, "Önce Gemini anahtarını girin.", error=True)
            return
        from ..services.gemini import GeminiClient

        client = GeminiClient(key, preferred_model=self._chosen_gemini_model())
        self._set_status(self.gem_status, "Modeller listeleniyor…")

        def job(ctx):
            client.resolve_model()
            return client

        worker = FunctionWorker(job, parent=self)
        worker.finished_ok.connect(self._on_models_listed)
        worker.failed.connect(
            lambda msg: self._set_status(self.gem_status, msg.splitlines()[0], error=True))
        self._workers.append(worker)
        worker.start()

    def _on_models_listed(self, client) -> None:
        choices = client.model_choices()
        self._fill_model_combo(choices, self._chosen_gemini_model())
        if not self.gemini_model_manual.isChecked():
            self.gemini_model_readonly.setText(client.model)
        self._set_status(
            self.gem_status,
            f"{len(choices)} model bulundu · seçili: {client.model}"
            + (" · " + " ".join(client.notices) if client.notices else ""))

    def _test_gemini(self) -> None:
        key = self._first_key()
        if not key:
            self._set_status(self.gem_status, "Önce Gemini anahtarını girin.", error=True)
            return
        from ..services.gemini import GeminiClient

        client = GeminiClient(key, preferred_model=self._chosen_gemini_model())
        self._set_status(self.gem_status, "Test ediliyor (model listesi alınıyor)…")

        def job(ctx):
            used_model, notices = client.test_connection()
            suggestion = client.suggest_metadata(
                "İnşirah Suresi", "(94. Sure)", "sabır ve kolaylık")
            return used_model, notices, suggestion, client.model_choices()

        worker = FunctionWorker(job, parent=self)
        worker.finished_ok.connect(self._on_gemini_test_ok)
        worker.failed.connect(self._on_gemini_test_failed)
        self._workers.append(worker)
        worker.start()

    def _on_gemini_test_ok(self, result) -> None:
        used_model, notices, suggestion, choices = result
        self._fill_model_combo(choices or [], used_model)
        self.gemini_model_readonly.setText(used_model)
        message = f"Başarılı ✓ — kullanılan model: {used_model} · örnek başlık: {suggestion.title[:40]}"
        if notices:
            message += " — " + " ".join(notices)
        self._set_status(self.gem_status, message)

    def _on_gemini_test_failed(self, message: str) -> None:
        # Mesaj servis katmanında Türkçe ve kopyalanabilir; özet + ayrıntı gösterilir.
        self._set_status(self.gem_status, _short_summary(message), error=True)
        _copyable_error(self, "Gemini testi", _short_summary(message), message)

    @staticmethod
    def _set_status(label: QLabel, text: str, error: bool = False) -> None:
        label.setText(text)
        label.setProperty("role", "error" if error else "ok")
        label.style().unpolish(label)
        label.style().polish(label)

    def _save(self) -> None:
        from ..services.keys import save_keys

        save_keys(self.settings, self._gemini_keys)         # eski tek anahtar da taşınır
        self.settings.update({
            "cloudflare_account_id": self.account_id.text().strip(),
            "cloudflare_api_token": self.api_token.text().strip(),
            "cloudflare_model": self.cf_model.currentText().strip(),
            "freesound_api_key": self.freesound_key.text().strip(),
            "gemini_model": self._save_gemini_model(),
            "output_dir": self.output_dir.text().strip(),
            "crf": int(self.crf.value()),
            "encoder_preset": self.encoder_preset.currentData(),
            "preview_quality": self.preview_quality.currentData(),
            "auto_open_output": self.auto_open.isChecked(),
            "write_sidecar": self.write_txt.isChecked(),
        })
        try:
            save_settings(self.settings)
        except OSError as exc:
            QMessageBox.critical(self, "Ayarlar", f"Ayarlar kaydedilemedi:\n{exc}")
            return
        self.accept()


# --------------------------------------------------------------------------- #
class QuranDialog(QDialog):
    """api.alquran.cloud üzerinden Türkçe meal getirir; kullanıcı onaylar."""

    def __init__(self, parent: QWidget | None = None, default_surah: int = 94):
        super().__init__(parent)
        self.setWindowTitle("Sure / ayet getir — api.alquran.cloud (anahtarsız)")
        self.surah: Surah | None = None
        self._worker: FunctionWorker | None = None
        self.result_title = ""
        self.result_subtitle = ""
        self.result_body = ""

        # Kaydırılan içerik + sabit alt çubuk (butonlar ekran dışında kalmaz)
        self.scaffold = DialogScaffold(self, preferred=(680, 700), minimum=(460, 380))
        layout = self.scaffold.content_layout
        info = QLabel(
            "Türkçe meal ücretsiz <b>api.alquran.cloud</b> servisinden indirilir. "
            "Ayetler hiçbir zaman yapay zekâ ile üretilmez; indirdikten sonra düzenleyebilirsiniz."
        )
        info.setWordWrap(True)
        info.setProperty("role", "hint")
        layout.addWidget(info)

        form = QFormLayout()
        self.surah_spin = QSpinBox()
        self.surah_spin.setRange(1, 114)
        self.surah_spin.setValue(max(1, min(114, default_surah)))
        self.edition_combo = QComboBox()
        for key, label in TURKISH_EDITIONS.items():
            self.edition_combo.addItem(label, key)
        form.addRow("Sure numarası:", self.surah_spin)
        form.addRow("Meal:", self.edition_combo)

        range_row = QHBoxLayout()
        self.from_spin = QSpinBox()
        self.from_spin.setRange(1, 286)
        self.from_spin.setValue(1)
        self.to_spin = QSpinBox()
        self.to_spin.setRange(1, 286)
        self.to_spin.setValue(286)
        self.numbered = QCheckBox("Ayet numaralarını ekle")
        range_row.addWidget(QLabel("Ayet aralığı:"))
        range_row.addWidget(self.from_spin)
        range_row.addWidget(QLabel("–"))
        range_row.addWidget(self.to_spin)
        range_row.addWidget(self.numbered, 1)
        range_widget = QWidget()
        range_row.setContentsMargins(0, 0, 0, 0)
        range_widget.setLayout(range_row)
        form.addRow(range_widget)
        layout.addLayout(form)

        fetch_row = QHBoxLayout()
        self.fetch_btn = QPushButton("Meali getir")
        self.fetch_btn.setProperty("accent", True)
        self.fetch_btn.clicked.connect(self._fetch)
        self.status = QLabel("")
        self.status.setProperty("role", "hint")
        fetch_row.addWidget(self.fetch_btn)
        fetch_row.addWidget(self.status, 1)
        layout.addLayout(fetch_row)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setVisible(False)
        layout.addWidget(self.progress)

        self.preview = QPlainTextEdit()
        self.preview.setPlaceholderText("Meal burada görünecek…")
        self.preview.setFont(QFont("EB Garamond", 12))
        self.preview.setMinimumHeight(220)
        layout.addWidget(self.preview, 1)

        self.title_label = QLabel("—")
        self.title_label.setProperty("role", "section")
        layout.addWidget(self.title_label)

        ok_button = self.scaffold.add_primary("Metne uygula", self._apply)
        self.scaffold.add_secondary("İptal", self.reject)
        ok_button.setEnabled(False)
        self._ok_button = ok_button
        self.scaffold.finish()

    # ------------------------------------------------------------------ #
    def _fetch(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        number = self.surah_spin.value()
        edition = self.edition_combo.currentData()
        self.fetch_btn.setEnabled(False)
        self.progress.setVisible(True)
        self.status.setText("İndiriliyor…")
        self.status.setProperty("role", "hint")
        worker = FunctionWorker(lambda ctx: fetch_surah(number, edition), parent=self)
        worker.finished_ok.connect(self._on_loaded)
        worker.failed.connect(self._on_failed)
        self._worker = worker
        worker.start()

    def _on_loaded(self, surah: Surah) -> None:
        self.surah = surah
        self.progress.setVisible(False)
        self.fetch_btn.setEnabled(True)
        self.status.setText(f"{len(surah.ayahs)} ayet indirildi ({TURKISH_EDITIONS.get(surah.edition, surah.edition)})")
        self.status.setProperty("role", "ok")
        self.title_label.setText(f"{surah.title} {surah.subtitle} · {surah.revelation}")
        self.to_spin.setMaximum(max(1, len(surah.ayahs)))
        self.to_spin.setValue(len(surah.ayahs))
        self._update_preview()
        self._ok_button.setEnabled(True)

    def _on_failed(self, message: str) -> None:
        self.progress.setVisible(False)
        self.fetch_btn.setEnabled(True)
        self.status.setText(message.splitlines()[0])
        self.status.setProperty("role", "error")
        _copyable_error(self, "Meal indirilemedi", _short_summary(message), message)

    def _update_preview(self) -> None:
        if self.surah is None:
            return
        start = self.from_spin.value()
        end = min(self.to_spin.value(), len(self.surah.ayahs))
        if end < start:
            end = start
        lines = []
        for ayah in self.surah.ayahs:
            if start <= ayah.number <= end:
                prefix = f"{ayah.number}. " if self.numbered.isChecked() else ""
                lines.append(prefix + ayah.text.strip())
        self.preview.setPlainText("\n".join(lines))

    def _apply(self) -> None:
        if self.surah is None:
            return
        self.result_title = self.surah.title
        self.result_subtitle = self.surah.subtitle
        self.result_body = self.preview.toPlainText().strip()
        self.accept()


# --------------------------------------------------------------------------- #
class TextSuggestionDialog(QDialog):
    """Gemini'nin ürettiği başlık/açıklama/hashtag önerisini düzenleme."""

    def __init__(self, suggestion, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Yayın metni — Gemini önerisi")
        self.scaffold = DialogScaffold(self, preferred=(620, 520), minimum=(420, 320))
        layout = self.scaffold.content_layout
        note = QLabel(
            "Bu metin yalnızca .txt dosyasına ve YouTube açıklamasına yazılır; "
            "video içindeki ayet metni değiştirilmez."
        )
        note.setWordWrap(True)
        note.setProperty("role", "hint")
        layout.addWidget(note)

        form = QFormLayout()
        self.title_edit = QLineEdit(suggestion.title)
        self.desc_edit = QPlainTextEdit(suggestion.description)
        self.desc_edit.setFixedHeight(110)
        self.tags_edit = QLineEdit(" ".join(suggestion.hashtags))
        form.addRow("Başlık:", self.title_edit)
        form.addRow("Açıklama:", self.desc_edit)
        form.addRow("Hashtag:", self.tags_edit)
        layout.addLayout(form)

        self.scaffold.add_primary("Kullan", self.accept)
        self.scaffold.add_secondary("İptal", self.reject)
        self.scaffold.finish()

    def values(self) -> tuple[str, str, list[str]]:
        tags = [t for t in self.tags_edit.text().replace(",", " ").split() if t]
        return self.title_edit.text().strip(), self.desc_edit.toPlainText().strip(), tags


# --------------------------------------------------------------------------- #
class AboutDialog(QDialog):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(f"{APP_NAME} Hakkında")
        self.scaffold = DialogScaffold(self, preferred=(600, 520), minimum=(400, 300))
        layout = self.scaffold.content_layout
        title = QLabel(f"<h2 style='color:#C9A227'>{APP_NAME}</h2>"
                       f"<p style='color:#A2957F'>Sürüm {APP_VERSION} — tamamen ücretsiz araçlarla "
                       "YouTube Shorts (1080×1920, 30 FPS) üretir.</p>")
        title.setWordWrap(True)
        layout.addWidget(title)
        body = QLabel(
            "<b>Bileşenler:</b> Python 3.11+, PySide6, Pillow, NumPy, OpenCV, FFmpeg (libx264).<br>"
            "<b>Ücretsiz servisler:</b> Cloudflare Workers AI (FLUX.1 schnell) — opsiyonel; "
            "Gemini — opsiyonel meta veri; api.alquran.cloud — anahtarsız Türkçe meal.<br>"
            "<b>Fontlar:</b> EB Garamond ve Cormorant Garamond, SIL OFL 1.1 lisanslı "
            "(assets/fonts/OFL-*.txt).<br><br>"
            "API anahtarları kodda tutulmaz; yalnızca yerel ayar dosyasında saklanır.<br>"
            "Hiçbir ücretli API, kütüphane veya servis kullanılmaz."
        )
        body.setWordWrap(True)
        layout.addWidget(body)
        self.scaffold.add_primary("Kapat", self.accept)
        self.scaffold.finish()
