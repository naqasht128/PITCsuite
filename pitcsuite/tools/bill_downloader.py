import os
import re
import time
import base64
import threading
import configparser
import gc

from PySide6.QtWidgets import (
    QApplication, QWidget, QLabel, QPushButton,
    QLineEdit, QFileDialog, QCheckBox, QTextEdit, QProgressBar,
    QVBoxLayout, QHBoxLayout, QGroupBox, QMessageBox, QComboBox,
    QSpinBox, QGridLayout
)
from PySide6.QtCore import Signal, QObject, QThread, QSettings

from pitcsuite.ui_helpers import lbl, hline, START_BTN, STOP_BTN, notify, get_status_style
from pitcsuite.templates import download_template
from pitcsuite.config import config_path as _config_path
from pitcsuite.tools.bill_scraper_logic import is_header_text, is_ac_header, is_sr_header

_ocr_instance = None
_ocr_error = None

def get_ocr():
    """Return a ddddocr OCR instance, or None if unavailable.

    The real initialization error is stored in :data:`_ocr_error` so callers can
    surface it in the UI log instead of a generic "not installed" message.
    """
    global _ocr_instance, _ocr_error
    if _ocr_instance is None:
        error = None
        try:
            import contextlib
            import io
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                import ddddocr
                try:
                    _ocr_instance = ddddocr.DdddOcr(show_ad=False)
                except Exception as e_old:
                    # Fallback to beta model if common_old.onnx is missing or fails
                    try:
                        _ocr_instance = ddddocr.DdddOcr(beta=True, show_ad=False)
                    except Exception as e_beta:
                        error = f"default model: {e_old}; beta model: {e_beta}"
                        _ocr_instance = False
        except Exception as exc:
            error = str(exc)
            _ocr_instance = False
        _ocr_error = error
    return _ocr_instance if _ocr_instance else None


def get_ocr_error():
    return _ocr_error

class BillWorkerSignals(QObject):
    log      = Signal(str)
    progress = Signal(int, int)
    finished = Signal()


def detect_downloader_rows(sh):
    """Detect header row, column indices (ac, sr, status), and valid data row indices."""
    ac_col = 1
    sr_col = 2
    status_col = 3
    header_row = None
    start_row = 1

    for r_check in range(1, min(sh.max_row + 1, 4)):
        r_vals = [sh.cell(r_check, c).value for c in range(1, min(sh.max_column + 1, 15))]
        for col_idx, v in enumerate(r_vals, 1):
            if is_ac_header(v):
                header_row = r_check
                start_row = r_check + 1
                ac_col = col_idx
                break
        if header_row is not None:
            for col_idx, v in enumerate(r_vals, 1):
                if is_sr_header(v):
                    sr_col = col_idx
                elif str(v or "").strip().lower() in ("status", "remarks", "remark", "result"):
                    status_col = col_idx
            break
        if r_check < sh.max_row:
            next_row_vals = [sh.cell(r_check + 1, c).value for c in range(1, min(sh.max_column + 1, 15))]
            if any(is_ac_header(nv) for nv in next_row_vals):
                continue
        first_val = sh.cell(r_check, 1).value
        if is_header_text(first_val):
            header_row = r_check
            start_row = r_check + 1
            for col_idx, v in enumerate(r_vals, 1):
                if is_sr_header(v):
                    sr_col = col_idx
                elif str(v or "").strip().lower() in ("status", "remarks", "remark", "result"):
                    status_col = col_idx
            break

    row_indices = []
    for r in range(start_row, sh.max_row + 1):
        val = sh.cell(r, ac_col).value
        if val is None or not str(val).strip():
            continue
        if is_header_text(val):
            continue
        row_indices.append(r)

    return header_row, ac_col, sr_col, status_col, row_indices


class BillSoftPanel(QWidget):
    PDF_SCALE_X = 0.90
    PDF_SCALE_Y = 0.96
    PDF_IGNORED_CROP_TEXT = (
        "snap service temporarily unavailable",
        "sr. no.",
    )

    def __init__(self):
        super().__init__()
        self.stop_flag = False; self.pause_flag = False
        self.signals = BillWorkerSignals()
        self.signals.log.connect(lambda m: self.log_box.append(m))
        self.signals.progress.connect(self.update_progress)
        self.signals.finished.connect(self.on_finished)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(lbl("E/Bills Downloader", bold=True, color="#7eb8f7"))
        layout.addWidget(hline())

        g = QGroupBox("Inputs")
        iv = QGridLayout(g)
        iv.setHorizontalSpacing(10)
        iv.setVerticalSpacing(8)

        # Row 0: Excel File
        iv.addWidget(QLabel("Excel File:"), 0, 0)
        self.ed_excel = QLineEdit()
        self.ed_excel.setReadOnly(True)
        self.ed_excel.setPlaceholderText("Select Excel file (*.xlsx)...")
        iv.addWidget(self.ed_excel, 0, 1)
        b_excel = QPushButton("Browse")
        b_excel.clicked.connect(lambda: (p := QFileDialog.getOpenFileName(self,"Excel","","Excel (*.xlsx)")[0]) and self.ed_excel.setText(p))
        iv.addWidget(b_excel, 0, 2)

        # Row 1: Bills URL
        iv.addWidget(QLabel("Bills URL:"), 1, 0)
        self.ed_url = QLineEdit(self._load_saved_url())
        self.ed_url.setReadOnly(True)
        self.ed_url.returnPressed.connect(lambda: self.toggle_url() if self.btn_url.text() == "Save" else None)
        iv.addWidget(self.ed_url, 1, 1)
        self.btn_url = QPushButton("Edit")
        self.btn_url.clicked.connect(self.toggle_url)
        iv.addWidget(self.btn_url, 1, 2)

        # Row 2: Output Folder
        iv.addWidget(QLabel("Output Folder:"), 2, 0)
        self.ed_out = QLineEdit("D:\\BillsPDF")
        self.ed_out.setReadOnly(True)
        iv.addWidget(self.ed_out, 2, 1)

        out_btns = QHBoxLayout()
        out_btns.setSpacing(6)
        c_btn = QPushButton("Browse")
        c_btn.clicked.connect(lambda: (p := QFileDialog.getExistingDirectory(self,"Output")) and self.ed_out.setText(p))
        out_btns.addWidget(c_btn)
        o_btn = QPushButton("Open")
        o_btn.clicked.connect(lambda: os.startfile(self.ed_out.text()) if os.path.exists(self.ed_out.text()) else None)
        out_btns.addWidget(o_btn)
        iv.addLayout(out_btns, 2, 2)

        iv.setColumnStretch(1, 1)
        layout.addWidget(g)

        og = QGroupBox("Options")
        oh = QGridLayout(og)
        oh.setHorizontalSpacing(10)
        oh.setVerticalSpacing(6)
        self.chk_sr       = QCheckBox("Add Sr. No. on Bill")
        self.chk_sep      = QCheckBox("Separate PDFs")
        self.chk_headless = QCheckBox("Headless (background)"); self.chk_headless.setChecked(True)
        oh.addWidget(self.chk_sr, 0, 0)
        oh.addWidget(self.chk_sep, 0, 1)
        oh.addWidget(self.chk_headless, 1, 0, 1, 2)
        layout.addWidget(og)

        bh = QHBoxLayout()
        self.btn_start = QPushButton("▶  START"); self.btn_start.setStyleSheet(START_BTN)
        self.btn_pause = QPushButton("PAUSE")
        self.btn_pause.setProperty("role", "secondary")
        self.btn_start.clicked.connect(self.start_stop); self.btn_pause.clicked.connect(self.pause_resume)
        bh.addWidget(self.btn_start); bh.addWidget(self.btn_pause); bh.addStretch()
        layout.addLayout(bh)

        ph = QHBoxLayout()
        self.lbl_prog = QLabel("0 / 0 bills"); self.lbl_prog.setObjectName("statusLabel"); self.lbl_prog.setProperty("role", "status"); self.lbl_prog.setStyleSheet(get_status_style()); ph.addWidget(self.lbl_prog); ph.addStretch()
        layout.addLayout(ph)
        self.bar = QProgressBar(); layout.addWidget(self.bar)

        lg = QGroupBox("Logs")
        lv = QVBoxLayout(lg)
        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMinimumHeight(65)
        lv.addWidget(self.log_box)
        layout.addWidget(lg, 1)

    def _excel_row(self):
        r = QHBoxLayout(); r.addWidget(QLabel("Excel File:"))
        self.ed_excel = QLineEdit(); self.ed_excel.setReadOnly(True); self.ed_excel.setProperty("preferred_width", 280); r.addWidget(self.ed_excel, 1)
        b = QPushButton("Browse"); b.clicked.connect(lambda: (p := QFileDialog.getOpenFileName(self,"Excel","","Excel (*.xlsx)")[0]) and self.ed_excel.setText(p)); r.addWidget(b)
        return r

    def _load_saved_url(self):
        url = None
        try:
            settings = QSettings("TNDevelopers", "PITCSuite")
            if settings.contains("bill_downloader_url"):
                val = str(settings.value("bill_downloader_url")).strip()
                if val:
                    url = val
        except Exception:
            pass

        if not url:
            try:
                cfg = configparser.ConfigParser()
                path = _config_path()
                if os.path.exists(path):
                    cfg.read(path)
                    val = cfg.get("bill_downloader", "url", fallback="").strip()
                    if val:
                        url = val
            except Exception:
                pass

        return url or "https://bill.pitc.com.pk/pescobill"

    def _save_url(self, url):
        url = (url or "").strip()
        if not url:
            return
        try:
            settings = QSettings("TNDevelopers", "PITCSuite")
            settings.setValue("bill_downloader_url", url)
        except Exception:
            pass

        try:
            path = _config_path()
            cfg = configparser.ConfigParser()
            if os.path.exists(path):
                cfg.read(path)
            if not cfg.has_section("bill_downloader"):
                cfg.add_section("bill_downloader")
            cfg.set("bill_downloader", "url", url)
            with open(path, "w", encoding="utf-8") as f:
                cfg.write(f)
        except Exception:
            pass

    def _url_row(self):
        r = QHBoxLayout(); r.addWidget(QLabel("Bills URL:"))
        self.ed_url = QLineEdit(self._load_saved_url()); self.ed_url.setReadOnly(True); self.ed_url.setProperty("preferred_width", 310); r.addWidget(self.ed_url, 1)
        self.ed_url.returnPressed.connect(lambda: self.toggle_url() if self.btn_url.text() == "Save" else None)
        self.btn_url = QPushButton("Edit"); self.btn_url.clicked.connect(self.toggle_url); r.addWidget(self.btn_url)
        return r

    def _out_row(self):
        r = QHBoxLayout(); r.addWidget(QLabel("Output Folder:"))
        self.ed_out = QLineEdit("D:\\BillsPDF"); self.ed_out.setReadOnly(True); r.addWidget(self.ed_out, 1)
        o = QPushButton("Open");  o.clicked.connect(lambda: os.startfile(self.ed_out.text())); r.addWidget(o)
        c = QPushButton("Change"); c.clicked.connect(lambda: (p := QFileDialog.getExistingDirectory(self,"Output")) and self.ed_out.setText(p)); r.addWidget(c)
        return r

    def toggle_url(self):
        if self.btn_url.text() == "Edit":
            self.ed_url.setReadOnly(False); self.btn_url.setText("Save")
            self.ed_url.setFocus()
        else:
            self.ed_url.setReadOnly(True); self.btn_url.setText("Edit")
            self._save_url(self.ed_url.text().strip())

    def start_stop(self):
        if self.btn_start.text().endswith("START"):
            if not self.ed_excel.text():
                QMessageBox.warning(self, "Error", "Select Excel file first"); return
            self._save_url(self.ed_url.text().strip())
            if self.btn_url.text() == "Save":
                self.ed_url.setReadOnly(True)
                self.btn_url.setText("Edit")
            self.stop_flag = False; self.pause_flag = False
            self.btn_start.setText("■  STOP"); self.btn_start.setStyleSheet(STOP_BTN)
            job = (self.ed_excel.text(), self.ed_out.text(), self.ed_url.text(),
                   self.chk_headless.isChecked(), self.chk_sr.isChecked(), self.chk_sep.isChecked())
            threading.Thread(target=self.run_worker, args=(job,), daemon=True).start()
        else:
            self.stop_flag = True; self.btn_start.setText("▶  START"); self.btn_start.setStyleSheet(START_BTN)

    def pause_resume(self):
        self.pause_flag = not self.pause_flag
        self.btn_pause.setText("RESUME" if self.pause_flag else "PAUSE")

    def update_progress(self, cur, total):
        self.bar.setMaximum(total); self.bar.setValue(cur)
        self.lbl_prog.setText(f"{cur} / {total} bills")

    def on_finished(self):
        self.btn_start.setText("▶  START"); self.btn_start.setStyleSheet(START_BTN)
        self.btn_pause.setText("PAUSE")

        notify(self, "Done", "E-Bills Downloader completed.", folder_path=self.ed_out.text())

    def _unique_pdf(self, folder, base):
        p = os.path.join(folder, f"{base}.pdf")
        if not os.path.exists(p): return p
        i = 1
        while True:
            p2 = os.path.join(folder, f"{base} ({i}).pdf"); 
            if not os.path.exists(p2): return p2
            i += 1

    def _inject_sr(self, driver, sr):
        driver.execute_script(f"""
        let d=document.getElementById('sr-overlay'); if(d) d.remove();
        d=document.createElement('div'); d.id='sr-overlay'; d.innerText='Sr. No. {sr}';
        d.style.cssText='position:fixed;top:10px;right:20px;font-size:20px;font-weight:bold;text-decoration:underline;z-index:99999;';
        document.body.appendChild(d);""")

    def _fit_pdf_to_a4(self, pdf_path, sr=None):
        import sys
        sys.modules.setdefault("pymupdf.layout", None)
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz

        src = fitz.open(pdf_path)
        if not src.page_count:
            src.close()
            return

        src_page = src[0]
        content_rect = None

        for block in src_page.get_text("blocks"):
            if len(block) >= 5 and str(block[4]).strip():
                text = str(block[4]).strip().lower()
                if any(ignored in text for ignored in self.PDF_IGNORED_CROP_TEXT):
                    continue
                rect = fitz.Rect(block[:4])
                content_rect = rect if content_rect is None else content_rect | rect

        if content_rect is None or content_rect.is_empty:
            content_rect = src_page.rect
        else:
            content_rect = content_rect + (-8, -8, 8, 8)
            content_rect &= src_page.rect

        out = fitz.open()
        a4 = fitz.paper_rect("a4")
        page = out.new_page(width=a4.width, height=a4.height)

        if sr:
            stamp = f"Sr. No. {sr}"
            text_width = fitz.get_text_length(stamp, fontname="helv", fontsize=14)
            page.insert_text(
                fitz.Point(a4.width - text_width - 24, 24),
                stamp,
                fontsize=14,
                fontname="helv",
                color=(0, 0, 0),
            )
            usable = fitz.Rect(0, 36, a4.width, a4.height)
        else:
            usable = a4

        target_width = usable.width * self.PDF_SCALE_X
        target_height = usable.height * self.PDF_SCALE_Y
        target = fitz.Rect(
            usable.x0 + (usable.width - target_width) / 2,
            usable.y0 + (usable.height - target_height) / 2,
            usable.x0 + (usable.width + target_width) / 2,
            usable.y0 + (usable.height + target_height) / 2,
        )

        page.show_pdf_page(target, src, 0, clip=content_rect, keep_proportion=False)

        base, ext = os.path.splitext(pdf_path)
        tmp_path = f"{base}_tmp{ext}"
        out.save(tmp_path, garbage=4, deflate=True)
        out.close()
        src.close()
        del out, src
        gc.collect()

        for attempt in range(5):
            try:
                os.replace(tmp_path, pdf_path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.2)

    def run_worker(self, job):
        try:
            self._run_worker_impl(job)
        except Exception as e:
            import traceback as _tb, os as _os
            with open(_os.path.join(_os.environ['USERPROFILE'], 'Desktop', 'bill_crash.txt'), 'w', encoding='utf-8', errors='replace') as f: f.write(_tb.format_exc())
            self.signals.log.emit(f"CRASH: {e}"); self.signals.finished.emit()

    def _run_worker_impl(self, job):
        try:
            from selenium import webdriver
            from selenium.webdriver.common.by import By
            from selenium.webdriver.chrome.service import Service
            from selenium.webdriver.support.ui import WebDriverWait
            from selenium.webdriver.support import expected_conditions as EC
            from selenium.common.exceptions import TimeoutException
            from webdriver_manager.chrome import ChromeDriverManager
            from openpyxl import load_workbook
            from pypdf import PdfReader, PdfWriter
        except Exception as e:
            import traceback as _tb, os as _os
            with open(_os.path.join(_os.environ['USERPROFILE'], 'Desktop', 'bill_crash.txt'), 'w', encoding='utf-8', errors='replace') as f: f.write(_tb.format_exc())
            self.signals.log.emit(f"ERROR: {e}"); self.signals.finished.emit(); return

        excel, out, url, headless, add_sr, separate = job
        os.makedirs(out, exist_ok=True)
        wb = load_workbook(excel); sh = wb.active

        # Header and column detection
        header_row, ac_col, sr_col, status_col, row_indices = detect_downloader_rows(sh)

        if header_row is not None:
            if not sh.cell(header_row, status_col).value:
                sh.cell(header_row, status_col).value = "Status"
                try:
                    wb.save(excel)
                except Exception:
                    pass

        total = len(row_indices); done = 0; collected = []

        if not row_indices:
            self.signals.log.emit("No valid account rows found to process.")
            self.signals.progress.emit(0, 0)
            self.signals.finished.emit()
            return

        opts = webdriver.ChromeOptions()
        opts.add_argument("--window-size=1920,1080")
        opts.add_argument("--disable-gpu")
        opts.add_argument("--no-sandbox")
        opts.add_argument("--disable-dev-shm-usage")
        if headless: opts.add_argument("--headless=new")
        driver = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=opts)
        try:
            driver.set_window_size(1920, 1080)
        except Exception:
            pass
        WAIT = 12; MAX_ATTEMPTS = 5; MIN_RENDER_WAIT = 5

        def visible_search_boxes():
            return [el for el in driver.find_elements(By.ID, "searchTextBox") if el.is_displayed()]

        def page_text():
            try:
                return driver.find_element(By.TAG_NAME, "body").text
            except Exception:
                return ""

        def bill_state(ac_no):
            text = page_text()
            text_l = text.lower()
            if "invalid captcha" in text_l or "captcha code" in text_l:
                return "captcha_invalid"
            if "bill not found" in text_l:
                return "not_found"
            if "does not belongs" in text_l:
                return "wrong_ac"

            has_old_print_button = bool(driver.find_elements(By.CSS_SELECTOR, ".auto-center.btn.btn-secondary"))
            has_print_command = bool(driver.find_elements(
                By.XPATH,
                "//*[self::button or self::a or self::input][contains("
                "translate(normalize-space(.), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'print') "
                "or contains(translate(@value, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'print') "
                "or contains(translate(@onclick, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'print')]"
            ))

            bill_keywords = [
                "reference", "consumer", "billing month", "due date",
                "payable", "amount", "pesco"
            ]
            keyword_hits = sum(1 for keyword in bill_keywords if keyword in text_l)
            ac_visible = ac_no in re.sub(r"\s+", "", text)

            if has_old_print_button or has_print_command:
                return "loaded"
            if ac_visible and keyword_hits >= 2:
                return "loaded"
            if not visible_search_boxes() and keyword_hits >= 2:
                return "loaded"
            return "loading"

        def wait_until_render_ready(clicked_at):
            remaining = MIN_RENDER_WAIT - (time.time() - clicked_at)
            if remaining > 0:
                time.sleep(remaining)

            try:
                WebDriverWait(driver, 5).until(lambda d: d.execute_script("""
                    const ready = document.readyState === 'complete';
                    const imagesReady = Array.from(document.images || []).every(img => img.complete);
                    return ready && imagesReady;
                """))
            except Exception:
                pass

        for idx, r in enumerate(row_indices, 1):
            if self.stop_flag:
                sh.cell(r, status_col).value = "Stopped"; wb.save(excel); break
            while self.pause_flag: time.sleep(0.3)
            ac = sh.cell(r, ac_col).value; sr = sh.cell(r, sr_col).value
            if not ac or is_header_text(ac): continue
            ac = str(ac).strip(); self.signals.log.emit(f"{idx}/{total}: Processing {ac}")
            status = None; bill_loaded = False

            for attempt in range(1, MAX_ATTEMPTS + 1):
                driver.get(url); time.sleep(2)
                try:
                    wait = WebDriverWait(driver, 20)
                    box = wait.until(EC.element_to_be_clickable((By.ID, "searchTextBox")))
                    box.clear(); box.send_keys(ac)

                    # Solve CAPTCHA if present on page
                    try:
                        captcha_imgs = driver.find_elements(By.CSS_SELECTOR, "img[src*='CaptchaImageHandler'], img#captchaImage, img#Image1")
                        captcha_inputs = driver.find_elements(By.CSS_SELECTOR, "input#captchaInput, input[name*='captcha' i]")
                        if captcha_imgs and captcha_inputs:
                            driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", captcha_imgs[0])
                            time.sleep(0.3)
                            ocr = get_ocr()
                            if ocr:
                                img_bytes = captcha_imgs[0].screenshot_as_png
                                code = ocr.classification(img_bytes).strip()
                                captcha_inputs[0].clear()
                                captcha_inputs[0].send_keys(code)
                                self.signals.log.emit(f"Solved CAPTCHA: {code}")
                                time.sleep(0.3)
                            else:
                                err = get_ocr_error()
                                detail = f" ({err})" if err else ""
                                self.signals.log.emit(f"Warning: ddddocr is not available{detail}. Please install ddddocr.")
                    except Exception as e:
                        self.signals.log.emit(f"CAPTCHA solver error: {e}")

                    search_btn = driver.find_element(By.ID, "btnSearch")
                    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", search_btn)
                    time.sleep(0.3)
                    clicked_at = time.time()
                    try:
                        search_btn.click()
                    except Exception:
                        driver.execute_script("arguments[0].click();", search_btn)

                    end = clicked_at + WAIT
                    state = "loading"
                    while time.time() < end:
                        state = bill_state(ac)
                        if state == "loaded" and time.time() - clicked_at < MIN_RENDER_WAIT:
                            state = "loading"
                        if state != "loading":
                            break
                        time.sleep(0.5)

                    if state == "captcha_invalid":
                        self.signals.log.emit(f"[{ac}] Portal reported invalid CAPTCHA on attempt {attempt}/{MAX_ATTEMPTS}. Retrying...")
                        continue
                except TimeoutException:
                    state = "loading"

                if state == "not_found":
                    status = "Bill not Found"; break
                if state == "wrong_ac":
                    status = "Wrong AC No."; break
                if state == "loaded":
                    wait_until_render_ready(clicked_at)
                    bill_loaded = True; status = "Saved"; break
                self.signals.log.emit(f"Attempt {attempt}/{MAX_ATTEMPTS}: bill page still loading")

            if status is None: status = "Bill not loaded (timeout/site changed)"

            if not bill_loaded:
                sh.cell(r, status_col).value = status; wb.save(excel); done += 1
                self.signals.progress.emit(done, total); self.signals.log.emit(f"→ {status}"); continue

            pdf = driver.execute_cdp_cmd("Page.printToPDF", {
                "printBackground": True, "paperWidth": 8.27, "paperHeight": 11.69,
                "marginTop": 0, "marginBottom": 0, "marginLeft": 0, "marginRight": 0, "scale": self.PDF_SCALE_X
            })
            pdf_name = str(sr).strip() if (sr and not is_header_text(sr)) else ac
            p = self._unique_pdf(out, pdf_name)
            with open(p, "wb") as f: f.write(base64.b64decode(pdf["data"]))
            try:
                self._fit_pdf_to_a4(p, sr if add_sr and sr and not is_header_text(sr) else None)
            except Exception as e:
                self.signals.log.emit(f"⚠️ A4 format warning ({ac}): {e}")
            collected.append((int(sr) if sr and str(sr).isdigit() else 999999, p))
            sh.cell(r, status_col).value = "Saved"; self.signals.log.emit("→ PDF created"); wb.save(excel)
            done += 1; self.signals.progress.emit(done, total)

        driver.quit()
        if not separate and collected:
            if add_sr: collected.sort(key=lambda x: x[0])
            merged = self._unique_pdf(out, os.path.splitext(os.path.basename(excel))[0])
            from pypdf import PdfWriter, PdfReader
            writer = PdfWriter()
            for _, pp in collected:
                for pg in PdfReader(pp).pages: writer.add_page(pg)
            with open(merged, "wb") as f: writer.write(f)
            for _, pp in collected: os.remove(pp)

        self.signals.finished.emit()


# ──────────────────────────────────────────────────────────────
#  TOOL 3 — Sub-Division Extractor (extractSd.py)
# ──────────────────────────────────────────────────────────────


