import os
import re
import shutil
import threading
import configparser
from pathlib import Path

from PySide6.QtCore import QThread, Signal, QSettings, Qt
from PySide6.QtWidgets import (
    QFileDialog, QComboBox, QCheckBox, QDoubleSpinBox, QGroupBox, QHBoxLayout, QGridLayout, QLabel, QLineEdit,
    QListWidget, QMessageBox, QPushButton, QTextEdit, QProgressBar, QVBoxLayout, QWidget,
)

from pitcsuite.templates import download_template
from pitcsuite.ui_helpers import START_BTN, STOP_BTN, hline, lbl, notify, get_status_style
from pitcsuite.config import config_path as _config_path


class CP22TWorker(QThread):
    log = Signal(str)
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, xlsx_path, pdf_paths):
        super().__init__()
        self.xlsx_path = xlsx_path or None
        self.pdf_paths = pdf_paths

    def run(self):
        try:
            from pitcsuite.tools.cp22t_posting_checker import run_check
            output = run_check(self.xlsx_path, self.pdf_paths, self.log.emit)
            self.done.emit(str(output))
        except Exception as exc:
            self.failed.emit(str(exc))


class CP22TCheckerPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.worker = None
        self.pdf_paths = []
        layout = QVBoxLayout(self); layout.setSpacing(10)
        layout.addWidget(lbl("CP 22T (Ch) Posting", bold=True, color="#7eb8f7"))
        layout.addWidget(lbl("Match CP22T PDF transaction records against an optional Excel list.", color="#556"))
        layout.addWidget(hline())

        group = QGroupBox("Inputs")
        form = QVBoxLayout(group)
        row = QHBoxLayout(); row.addWidget(QLabel("Excel (optional):"))
        self.xlsx_ed = QLineEdit(); self.xlsx_ed.setReadOnly(True); self.xlsx_ed.setProperty("preferred_width", 245)
        row.addWidget(self.xlsx_ed, 1)
        browse = QPushButton("Browse"); browse.clicked.connect(self._browse_excel); row.addWidget(browse)
        form.addLayout(row)
        form.addWidget(QLabel("CP22T PDFs:"))
        self.pdf_list = QListWidget(); self.pdf_list.setMinimumHeight(110); form.addWidget(self.pdf_list)
        buttons = QHBoxLayout()
        add = QPushButton("Add PDFs"); add.clicked.connect(self._add_pdfs); buttons.addWidget(add)
        clear = QPushButton("Clear"); clear.clicked.connect(self._clear_pdfs); buttons.addWidget(clear); buttons.addStretch()
        form.addLayout(buttons)
        layout.addWidget(group)

        actions = QHBoxLayout()
        self.start_btn = QPushButton("▶  START"); self.start_btn.setStyleSheet(START_BTN); self.start_btn.clicked.connect(self._start)
        self.stop_btn = QPushButton("■  STOP"); self.stop_btn.setStyleSheet(STOP_BTN); self.stop_btn.setEnabled(False); self.stop_btn.clicked.connect(self._stop)
        actions.addWidget(self.start_btn); actions.addWidget(self.stop_btn); actions.addStretch(); layout.addLayout(actions)
        self.status = QLabel("Status: Idle"); self.status.setObjectName("statusLabel"); self.status.setProperty("role", "status"); self.status.setStyleSheet(get_status_style()); layout.addWidget(self.status)
        self.log_box = QTextEdit(); self.log_box.setReadOnly(True); layout.addWidget(self.log_box)

    def _browse_excel(self):
        path, _ = QFileDialog.getOpenFileName(self, "Excel input", "", "Excel files (*.xlsx *.xlsm);;All files (*.*)")
        if path: self.xlsx_ed.setText(path)

    def _add_pdfs(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "CP22T PDFs", "", "PDF files (*.pdf);;All files (*.*)")
        for path in paths:
            if path not in self.pdf_paths:
                self.pdf_paths.append(path); self.pdf_list.addItem(path)

    def _clear_pdfs(self):
        self.pdf_paths.clear(); self.pdf_list.clear()

    def _start(self):
        if not self.pdf_paths:
            QMessageBox.warning(self, "Missing PDFs", "Please select at least one CP22T PDF."); return
        self.log_box.clear(); self.status.setText("Status: Working...")
        self.start_btn.setEnabled(False); self.stop_btn.setEnabled(True)
        self.worker = CP22TWorker(self.xlsx_ed.text().strip(), list(self.pdf_paths))
        self.worker.log.connect(self._log); self.worker.done.connect(self._done); self.worker.failed.connect(self._failed)
        self.worker.finished.connect(lambda: (self.start_btn.setEnabled(True), self.stop_btn.setEnabled(False)))
        self.worker.start()

    def _stop(self):
        if self.worker and self.worker.isRunning():
            self.worker.requestInterruption(); self.status.setText("Status: Finishing current operation...")

    def _log(self, message): self.log_box.append(message)
    def _done(self, output):
        self.status.setText("Status: Completed"); notify(self, "Completed", f"Output saved to:\n{output}", file_path=output)
    def _failed(self, message):
        self.status.setText("Status: Failed"); notify(self, "Error", message, critical=True)


class CP22TMCOWorker(QThread):
    log = Signal(str)
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, xlsx_path, pdf_paths):
        super().__init__()
        self.xlsx_path = xlsx_path or None
        self.pdf_paths = pdf_paths

    def run(self):
        try:
            from pitcsuite.tools.cp22t_mco_posting_checker import run_mco_check
            output = run_mco_check(self.xlsx_path, self.pdf_paths, self.log.emit)
            self.done.emit(str(output))
        except Exception as exc:
            self.failed.emit(str(exc))


class CP22TMCOCheckerPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.worker = None
        self.pdf_paths = []
        layout = QVBoxLayout(self); layout.setSpacing(10)
        layout.addWidget(lbl("CP 22T (MCO) Posting", bold=True, color="#7eb8f7"))
        layout.addWidget(lbl("Match CP22T (MCO) PDF replacement records against an optional Excel list.", color="#556"))
        layout.addWidget(hline())

        group = QGroupBox("Inputs")
        form = QVBoxLayout(group)
        row = QHBoxLayout(); row.addWidget(QLabel("Excel (optional):"))
        self.xlsx_ed = QLineEdit(); self.xlsx_ed.setReadOnly(True); self.xlsx_ed.setProperty("preferred_width", 245)
        row.addWidget(self.xlsx_ed, 1)
        browse = QPushButton("Browse"); browse.clicked.connect(self._browse_excel); row.addWidget(browse)
        form.addLayout(row)
        form.addWidget(QLabel("CP22T (MCO) PDFs:"))
        self.pdf_list = QListWidget(); self.pdf_list.setMinimumHeight(110); form.addWidget(self.pdf_list)
        buttons = QHBoxLayout()
        add = QPushButton("Add PDFs"); add.clicked.connect(self._add_pdfs); buttons.addWidget(add)
        clear = QPushButton("Clear"); clear.clicked.connect(self._clear_pdfs); buttons.addWidget(clear); buttons.addStretch()
        form.addLayout(buttons)
        layout.addWidget(group)

        actions = QHBoxLayout()
        self.start_btn = QPushButton("▶  START"); self.start_btn.setStyleSheet(START_BTN); self.start_btn.clicked.connect(self._start)
        self.stop_btn = QPushButton("■  STOP"); self.stop_btn.setStyleSheet(STOP_BTN); self.stop_btn.setEnabled(False); self.stop_btn.clicked.connect(self._stop)
        actions.addWidget(self.start_btn); actions.addWidget(self.stop_btn); actions.addStretch(); layout.addLayout(actions)
        self.status = QLabel("Status: Idle"); self.status.setObjectName("statusLabel"); self.status.setProperty("role", "status"); self.status.setStyleSheet(get_status_style()); layout.addWidget(self.status)
        self.log_box = QTextEdit(); self.log_box.setReadOnly(True); layout.addWidget(self.log_box)

    def _browse_excel(self):
        path, _ = QFileDialog.getOpenFileName(self, "Excel input", "", "Excel files (*.xlsx *.xlsm);;All files (*.*)")
        if path: self.xlsx_ed.setText(path)

    def _add_pdfs(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "CP22T (MCO) PDFs", "", "PDF files (*.pdf);;All files (*.*)")
        for path in paths:
            if path not in self.pdf_paths:
                self.pdf_paths.append(path); self.pdf_list.addItem(path)

    def _clear_pdfs(self):
        self.pdf_paths.clear(); self.pdf_list.clear()

    def _start(self):
        if not self.pdf_paths:
            QMessageBox.warning(self, "Missing PDFs", "Please select at least one CP22T (MCO) PDF."); return
        self.log_box.clear(); self.status.setText("Status: Working...")
        self.start_btn.setEnabled(False); self.stop_btn.setEnabled(True)
        self.worker = CP22TMCOWorker(self.xlsx_ed.text().strip(), list(self.pdf_paths))
        self.worker.log.connect(self._log); self.worker.done.connect(self._done); self.worker.failed.connect(self._failed)
        self.worker.finished.connect(lambda: (self.start_btn.setEnabled(True), self.stop_btn.setEnabled(False)))
        self.worker.start()

    def _stop(self):
        if self.worker and self.worker.isRunning():
            self.worker.requestInterruption(); self.status.setText("Status: Finishing current operation...")

    def _log(self, message): self.log_box.append(message)
    def _done(self, output):
        self.status.setText("Status: Completed"); notify(self, "Completed", f"Output saved to:\n{output}", file_path=output)
    def _failed(self, message):
        self.status.setText("Status: Failed"); notify(self, "Error", message, critical=True)


class BillScraperWorker(QThread):
    progress = Signal(int, int, str, str)
    log_msg = Signal(str)
    done = Signal(str, bool)
    failed = Signal(str)

    def __init__(self, path, delay, stop_event, history_mode=None, url=None):
        super().__init__()
        self.path = Path(path)
        self.delay = delay
        self.stop_event = stop_event
        self.history_mode = history_mode
        self.url = url

    def run(self):
        try:
            from pitcsuite.tools.bill_scraper_logic import PITCBillScraper
            def progress(done, total, row):
                raw_status = row.get("Remarks") or row.get("scrape_status", "")
                if str(raw_status).strip().lower() in ("ok", "done", "processed", "fetched"):
                    status_text = "Fetched"
                else:
                    status_text = "Bill Not Found"
                self.progress.emit(done, total, row.get("_account", ""), status_text)

            def log_callback(msg):
                self.log_msg.emit(msg)

            PITCBillScraper(delay=self.delay, history_mode=self.history_mode, url=self.url).update_workbook(self.path, progress, self.stop_event, log_callback=log_callback)
            self.done.emit(str(self.path), self.stop_event.is_set())
        except Exception as exc:
            self.failed.emit(str(exc))


class BillScraperPanel(QWidget):
    def __init__(self):
        super().__init__(); self.worker = None; self.stop_event = threading.Event()
        layout = QVBoxLayout(self); layout.setSpacing(10)
        layout.addWidget(lbl("PITC Bill Scrapper", bold=True, color="#7eb8f7"))
        layout.addWidget(lbl("Update an Excel workbook with live PITC bill details.", color="#556")); layout.addWidget(hline())
        group = QGroupBox("Workbook and Source")
        form = QGridLayout(group)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)

        # Row 0: Excel file
        form.addWidget(QLabel("Excel file:"), 0, 0)
        self.xlsx_ed = QLineEdit()
        self.xlsx_ed.setReadOnly(True)
        self.xlsx_ed.setPlaceholderText("Select Excel workbook (*.xlsx)...")
        form.addWidget(self.xlsx_ed, 0, 1)
        browse = QPushButton("Browse")
        browse.clicked.connect(self._browse)
        form.addWidget(browse, 0, 2)

        # Row 1: Bills URL
        form.addWidget(QLabel("Bills URL:"), 1, 0)
        self.ed_url = QLineEdit(self._load_url())
        self.ed_url.setReadOnly(True)
        self.ed_url.returnPressed.connect(lambda: self._toggle_url() if self.btn_url.text() == "Save" else None)
        form.addWidget(self.ed_url, 1, 1)
        self.btn_url = QPushButton("Edit")
        self.btn_url.clicked.connect(self._toggle_url)
        form.addWidget(self.btn_url, 1, 2)

        # Row 2: Delay
        form.addWidget(QLabel("Delay (seconds):"), 2, 0)
        delay_layout = QHBoxLayout()
        self.delay = QDoubleSpinBox()
        self.delay.setRange(0.1, 30)
        self.delay.setSingleStep(0.5)
        self.delay.setValue(3.0)
        self.delay.setFixedWidth(80)
        delay_layout.addWidget(self.delay)
        lbl_hint = QLabel("(Default 3.0s prevents PITC blocking & CAPTCHA rate-limits)")
        lbl_hint.setStyleSheet("color: #64748b; font-style: italic; font-size: 11px;")
        delay_layout.addWidget(lbl_hint)
        delay_layout.addStretch()
        form.addLayout(delay_layout, 2, 1, 1, 2)

        # Rows 3 & 4: History checkboxes
        self.chk_history_1yr = QCheckBox("Billing/Payment History (1 year)")
        self.chk_history_6mo = QCheckBox("Billing Payment History (6 months)")
        self.chk_history_1yr.toggled.connect(self._toggle_1yr)
        self.chk_history_6mo.toggled.connect(self._toggle_6mo)
        form.addWidget(self.chk_history_1yr, 3, 1, 1, 2)
        form.addWidget(self.chk_history_6mo, 4, 1, 1, 2)

        form.setColumnStretch(1, 1)
        self.summary_chk = QCheckBox("Ref No, Total Units Billed & Feeder Code Only")
        self.summary_chk.setChecked(True)
        form.addWidget(self.summary_chk, 2, 0, 1, 3)
        layout.addWidget(group)
        actions = QHBoxLayout(); self.start_btn = QPushButton("▶  START"); self.start_btn.setStyleSheet(START_BTN); self.start_btn.clicked.connect(self._start)
        self.stop_btn = QPushButton("■  STOP"); self.stop_btn.setStyleSheet(STOP_BTN); self.stop_btn.setEnabled(False); self.stop_btn.clicked.connect(self._stop)
        actions.addWidget(self.start_btn); actions.addWidget(self.stop_btn); actions.addStretch(); layout.addLayout(actions)
        self.progress = QLabel("Fetched: 0"); self.progress.setObjectName("statusLabel"); self.progress.setProperty("role", "status"); self.progress.setStyleSheet(get_status_style()); layout.addWidget(self.progress)
        self.progress_bar = QProgressBar(); self.progress_bar.setRange(0, 1); self.progress_bar.setValue(0)
        layout.addWidget(self.progress_bar)
        self.log_box = QTextEdit(); self.log_box.setReadOnly(True); layout.addWidget(self.log_box)

    def _load_url(self):
        url = None
        try:
            settings = QSettings("TNDevelopers", "PITCSuite")
            if settings.contains("bill_scraper_url"):
                val = str(settings.value("bill_scraper_url")).strip()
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
                    val = cfg.get("bill_scraper", "url", fallback="").strip()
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
            settings.setValue("bill_scraper_url", url)
        except Exception:
            pass

        try:
            path = _config_path()
            cfg = configparser.ConfigParser()
            if os.path.exists(path):
                cfg.read(path)
            if not cfg.has_section("bill_scraper"):
                cfg.add_section("bill_scraper")
            cfg.set("bill_scraper", "url", url)
            with open(path, "w", encoding="utf-8") as f:
                cfg.write(f)
        except Exception:
            pass

    def _toggle_url(self):
        if self.btn_url.text() == "Edit":
            self.ed_url.setReadOnly(False)
            self.btn_url.setText("Save")
            self.ed_url.setFocus()
        else:
            self.ed_url.setReadOnly(True)
            self.btn_url.setText("Edit")
            self._save_url(self.ed_url.text().strip())

    def _toggle_1yr(self, checked):
        if checked:
            self.chk_history_6mo.setChecked(False)

    def _toggle_6mo(self, checked):
        if checked:
            self.chk_history_1yr.setChecked(False)

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose workbook", "", "Supported Spreadsheets (*.xlsx *.ods);;Excel workbook (*.xlsx);;OpenDocument Spreadsheet (*.ods);;All files (*.*)")
        if path: self.xlsx_ed.setText(path)

    def _start(self):
        path = Path(self.xlsx_ed.text().strip())
        if not path.is_file(): QMessageBox.warning(self, "Input required", "Choose an existing workbook first."); return
        if not QMessageBox.question(self, "Update workbook", "The workbook will be updated in place. Continue?", QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes: return
        url = self.ed_url.text().strip()
        self._save_url(url)
        if self.btn_url.text() == "Save":
            self.ed_url.setReadOnly(True)
            self.btn_url.setText("Edit")
        self.stop_event.clear(); self.log_box.clear(); self.start_btn.setEnabled(False); self.stop_btn.setEnabled(True)
        self.chk_history_1yr.setEnabled(False); self.chk_history_6mo.setEnabled(False)
        self.progress_bar.setRange(0, 1); self.progress_bar.setValue(0)

        history_mode = None
        if self.chk_history_1yr.isChecked():
            history_mode = "1yr"
        elif self.chk_history_6mo.isChecked():
            history_mode = "6mo"

        self.worker = BillScraperWorker(path, self.delay.value(), self.stop_event, history_mode=history_mode, url=url)
        self.worker.progress.connect(self._progress); self.worker.log_msg.connect(self._log); self.worker.done.connect(self._done); self.worker.failed.connect(self._failed); self.worker.start()

    def _stop(self):
        self.stop_event.set()
        self.progress.setText("Stopping... Saving all fetched records...")
        self.log_box.append("⏹ Stop requested. Saving all progress fetched so far...")

    def _log(self, msg):
        self.log_box.append(msg)

    def _progress(self, done, total, account, status):
        self.progress_bar.setRange(0, max(total, 1)); self.progress_bar.setValue(done)
        display_status = "Fetched" if str(status).strip().lower() in ("ok", "done", "processed", "fetched") else "Bill Not Found"
        self.progress.setText(f"Fetched {done} of {total} | {account}: {display_status}")
        self.log_box.append(f"→ {display_status}")

    def _done(self, path, cancelled):
        self.start_btn.setEnabled(True); self.stop_btn.setEnabled(False)
        self.chk_history_1yr.setEnabled(True); self.chk_history_6mo.setEnabled(True)
        if cancelled:
            self.progress.setText("Stopped (All progress saved)")
            self.log_box.append(f"✔ Stopped. All progress up to the last bill has been saved to:\n{path}")
            notify(self, "Stopped", f"Processing stopped. All progress up to the last bill has been saved to:\n{path}", file_path=path)
        else:
            self.progress.setText("Completed")
            self.log_box.append(f"✔ Completed. Workbook updated:\n{path}")
            notify(self, "Completed", f"Workbook updated:\n{path}", file_path=path)

    def _failed(self, message):
        self.start_btn.setEnabled(True); self.stop_btn.setEnabled(False)
        self.chk_history_1yr.setEnabled(True); self.chk_history_6mo.setEnabled(True)
        notify(self, "Error", message, critical=True)


class FileMoverWorker(QThread):
    progress = Signal(str)
    done = Signal(int, list)
    failed = Signal(str)

    def __init__(self, excel, source, destination):
        super().__init__()
        self.excel = excel
        self.source = source
        self.destination = destination

    def run(self):
        try:
            if not os.path.isfile(self.excel):
                raise FileNotFoundError(f"Excel file not found: {self.excel}")
            if not os.path.isdir(self.source):
                raise FileNotFoundError(f"Source folder not found: {self.source}")
            os.makedirs(self.destination, exist_ok=True)

            # Pre-check Excel file writability before moving any files
            try:
                with open(self.excel, "r+b"):
                    pass
            except PermissionError:
                raise PermissionError(
                    f"The Excel file '{os.path.basename(self.excel)}' is currently open in Microsoft Excel or another program.\n"
                    "Please close it and try again so the tool can update Column B."
                )

            from openpyxl import load_workbook
            try:
                wb = load_workbook(self.excel)
            except Exception as e:
                if str(self.excel).lower().endswith(".xls"):
                    raise ValueError(
                        f"Legacy .xls files are not supported: '{os.path.basename(self.excel)}'. "
                        "Please save or convert the file to .xlsx and try again."
                    ) from e
                raise

            ws = wb.active

            # Index available files in source directory
            exact_name = {}
            lower_name = {}
            exact_stem = {}
            lower_stem = {}
            for fname in os.listdir(self.source):
                fpath = os.path.join(self.source, fname)
                if os.path.isfile(fpath):
                    exact_name[fname] = fname
                    lower_name[fname.lower()] = fname
                    stem = os.path.splitext(fname)[0].strip()
                    exact_stem[stem] = fname
                    lower_stem[stem.lower()] = fname

            def _resolve_file(key):
                if not key:
                    return None
                if key in exact_name:
                    return exact_name[key]
                if key in exact_stem:
                    return exact_stem[key]
                key_stem = os.path.splitext(key)[0].strip()
                if key_stem in exact_stem:
                    return exact_stem[key_stem]
                k_low = key.lower()
                if k_low in lower_name:
                    return lower_name[k_low]
                if k_low in lower_stem:
                    return lower_stem[k_low]
                ks_low = key_stem.lower()
                if ks_low in lower_stem:
                    return lower_stem[ks_low]
                return None

            def _remove_from_index(fname):
                exact_name.pop(fname, None)
                lower_name.pop(fname.lower(), None)
                stem = os.path.splitext(fname)[0].strip()
                exact_stem.pop(stem, None)
                lower_stem.pop(stem.lower(), None)

            def _clean_str(val):
                if val is None:
                    return ""
                if isinstance(val, float) and val.is_integer():
                    return str(int(val))
                s = str(val).strip()
                if s.endswith(".0"):
                    try:
                        f = float(s)
                        if f.is_integer():
                            return str(int(f))
                    except ValueError:
                        pass
                return s

            val_a1 = ws.cell(1, 1).value
            val_b1 = ws.cell(1, 2).value
            str_a1 = _clean_str(val_a1)
            str_b1 = _clean_str(val_b1).lower()

            header_keywords = {
                "sr", "srno", "serial", "serialno", "file", "filename", "filelist",
                "files", "pdf", "pdfs", "name", "account", "accountno", "acc", "accno",
                "reference", "ref", "refno", "id", "input", "code", "record", "item",
                "title", "document", "documents"
            }
            norm_a1 = re.sub(r'[\s_\.\-#]+', '', str_a1).lower()
            is_header = False

            if str_b1 in {"status", "remark", "remarks", "result", "state", "action", "outcome"}:
                is_header = True
            elif norm_a1 in header_keywords:
                if not _resolve_file(str_a1):
                    is_header = True
            elif ws.max_row >= 2:
                str_a2 = _clean_str(ws.cell(2, 1).value)
                if str_a1 and not str_a1.replace('.', '', 1).isdigit() and str_a2.replace('.', '', 1).isdigit():
                    if not _resolve_file(str_a1):
                        is_header = True

            if is_header:
                if not val_b1 or str_b1 == "":
                    ws.cell(1, 2).value = "Status"
                    if ws.cell(1, 1).font and ws.cell(1, 1).font.bold:
                        ws.cell(1, 2).font = ws.cell(1, 1).font.copy(bold=True)
                start_row = 2
            else:
                start_row = 1

            moved = 0
            missing = []
            moved_files = set()

            total_rows = ws.max_row
            for r in range(start_row, total_rows + 1):
                cell_val = ws.cell(r, 1).value
                sr = _clean_str(cell_val)
                if not sr:
                    continue

                self.progress.emit(f"Status: Checking {sr} ({r}/{total_rows})...")

                matched_file = _resolve_file(sr)
                if matched_file:
                    src_file = os.path.join(self.source, matched_file)
                    dst_file = os.path.join(self.destination, matched_file)
                    try:
                        shutil.move(src_file, dst_file)
                        _remove_from_index(matched_file)
                        moved_files.add(matched_file.lower())
                        moved_files.add(os.path.splitext(matched_file)[0].strip().lower())
                        ws.cell(r, 2).value = "Moved"
                        moved += 1
                    except Exception as move_err:
                        ws.cell(r, 2).value = f"Error: {move_err}"
                elif sr.lower() in moved_files or os.path.splitext(sr)[0].strip().lower() in moved_files:
                    ws.cell(r, 2).value = "Moved"
                else:
                    ws.cell(r, 2).value = "Not Found"
                    missing.append(sr)

            wb.save(self.excel)
            wb.close()
            self.done.emit(moved, missing)
        except Exception as exc:
            self.failed.emit(str(exc))


class FileMoverPanel(QWidget):
    def __init__(self):
        super().__init__(); self.worker = None
        layout = QVBoxLayout(self); layout.setSpacing(10); layout.addWidget(lbl("PDF / File Mover", bold=True, color="#7eb8f7")); layout.addWidget(hline())
        group = QGroupBox("Inputs")
        form = QGridLayout(group)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        self.excel_ed = QLineEdit()
        self.source_ed = QLineEdit()
        self.destination_ed = QLineEdit()
        items = (
            ("Excel file:", self.excel_ed, "excel"),
            ("Source folder:", self.source_ed, "source"),
            ("Destination folder:", self.destination_ed, "destination")
        )
        for i, (label, edit, kind) in enumerate(items):
            form.addWidget(QLabel(label), i, 0)
            edit.setReadOnly(True)
            edit.setPlaceholderText(f"Select {label.lower().replace(':', '')}...")
            form.addWidget(edit, i, 1)
            button = QPushButton("Browse")
            button.clicked.connect(lambda _, e=edit, k=kind: self._browse(e, k))
            form.addWidget(button, i, 2)
        form.setColumnStretch(1, 1)
        self.summary_chk = QCheckBox("Ref No, Total Units Billed & Feeder Code Only")
        self.summary_chk.setChecked(True)
        form.addWidget(self.summary_chk, 2, 0, 1, 3)
        layout.addWidget(group)
        act_row = QHBoxLayout()
        self.start_btn = QPushButton("▶  MOVE FILES")
        self.start_btn.setStyleSheet(START_BTN)
        self.start_btn.clicked.connect(self._start)
        act_row.addWidget(self.start_btn)
        act_row.addStretch()
        layout.addLayout(act_row)
        self.status = QLabel("Status: Idle")
        self.status.setObjectName("statusLabel")
        self.status.setProperty("role", "status")
        self.status.setStyleSheet(get_status_style())
        layout.addWidget(self.status)
        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMinimumHeight(65)
        layout.addWidget(self.log_box, 1)

    def _browse(self, edit, kind):
        path = QFileDialog.getOpenFileName(self, "Excel file", "", "Excel files (*.xlsx *.xls)")[0] if kind == "excel" else QFileDialog.getExistingDirectory(self, "Select folder")
        if path: edit.setText(path)

    def _start(self):
        if not all((self.excel_ed.text(), self.source_ed.text(), self.destination_ed.text())):
            QMessageBox.warning(self, "Missing input", "Select the Excel file, source folder, and destination folder."); return
        self.log_box.clear(); self.start_btn.setEnabled(False); self.status.setText("Status: Moving files...")
        self.worker = FileMoverWorker(self.excel_ed.text(), self.source_ed.text(), self.destination_ed.text())
        self.worker.progress.connect(self.status.setText)
        self.worker.done.connect(self._done); self.worker.failed.connect(self._failed); self.worker.finished.connect(lambda: self.start_btn.setEnabled(True)); self.worker.start()

    def _done(self, moved, missing):
        if missing:
            for item in missing:
                self.log_box.append(f"⚠️ Not Found: {item}")
            if moved > 0:
                self.status.setText(f"Status: Completed — moved {moved} file(s), {len(missing)} not found")
            else:
                self.status.setText(f"Status: Completed with issues — 0 files moved, {len(missing)} not found")
            message = f"Moved {moved} file(s) with {len(missing)} not found.\nStatus updated in Column B of Excel file."
            details = "Missing files:\n" + "\n".join(missing)
        else:
            self.status.setText(f"Status: Completed — moved {moved} file(s) successfully")
            message = f"Moved {moved} file(s) successfully.\nStatus updated in Column B of Excel file."
            details = None

        notify(self, "File Mover", message, file_path=self.excel_ed.text(), folder_path=self.destination_ed.text(), details=details)

    def _failed(self, message):
        self.status.setText("Status: Failed")
        self.log_box.append(f"❌ Error: {message}")
        notify(self, "File Mover Error", message, critical=True)


class CP52Worker(QThread):
    log = Signal(str)
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, source_dir, workbook, output_dir, code_filter):
        super().__init__(); self.source_dir = Path(source_dir); self.workbook = Path(workbook); self.output_dir = Path(output_dir); self.code_filter = code_filter

    def run(self):
        try:
            # Reload during development so a long-running VS Code session
            # does not keep using an older CP-52 renderer after the source
            # file has been edited.
            import importlib
            from pitcsuite.tools import cp52_posting_checker_logic
            logic = importlib.reload(cp52_posting_checker_logic)
            result = logic.process_workbook(self.source_dir, self.workbook, self.output_dir, self.log.emit, self.code_filter)
            self.done.emit(str(result))
        except Exception as exc:
            self.failed.emit(str(exc))


class CP52PostingCheckerPanel(QWidget):
    def __init__(self):
        super().__init__(); self.worker = None
        layout = QVBoxLayout(self); layout.setSpacing(10)
        layout.addWidget(lbl("CP 52 Posting to PDF", bold=True, color="#7eb8f7"))
        layout.addWidget(lbl("Match CP-52 posting records from TXT/PDF files and create highlighted PDFs.", color="#556")); layout.addWidget(hline())
        group = QGroupBox("Inputs")
        form = QGridLayout(group)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        self.source_ed, self.workbook_ed, self.output_ed = QLineEdit(), QLineEdit(), QLineEdit()
        items = (
            ("Posting folder:", self.source_ed, "folder"),
            ("Excel input:", self.workbook_ed, "excel"),
            ("Output folder:", self.output_ed, "folder")
        )
        for i, (label, edit, kind) in enumerate(items):
            form.addWidget(QLabel(label), i, 0)
            edit.setPlaceholderText(f"Select {label.lower().replace(':', '')}...")
            form.addWidget(edit, i, 1)
            button = QPushButton("Browse")
            button.clicked.connect(lambda _, e=edit, k=kind: self._browse(e, k))
            form.addWidget(button, i, 2)

        form.addWidget(QLabel("Find Posting of:"), 3, 0)
        self.code_filter = QComboBox()
        self.code_filter.addItem("Code-C", "C")
        self.code_filter.addItem("Code-B", "B")
        self.code_filter.addItem("Code-F", "F")
        self.code_filter.addItem("All Codes", "ALL")
        self.code_filter.setCurrentIndex(3)
        form.addWidget(self.code_filter, 3, 1, 1, 2, Qt.AlignLeft)
        form.setColumnStretch(1, 1)
        self.summary_chk = QCheckBox("Ref No, Total Units Billed & Feeder Code Only")
        self.summary_chk.setChecked(True)
        form.addWidget(self.summary_chk, 2, 0, 1, 3)
        layout.addWidget(group)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.start_btn = QPushButton("▶  CHECK POSTING")
        self.start_btn.setStyleSheet(START_BTN)
        self.start_btn.clicked.connect(self._start)
        actions.addWidget(self.start_btn)

        template_btn = QPushButton("Template")
        template_btn.clicked.connect(self._download_template)
        actions.addWidget(template_btn)

        open_btn = QPushButton("Open Folder")
        open_btn.clicked.connect(self._open_output)
        actions.addWidget(open_btn)

        actions.addStretch()
        layout.addLayout(actions)
        self.status = QLabel("Status: Ready"); self.status.setObjectName("statusLabel"); self.status.setProperty("role", "status"); self.status.setStyleSheet(get_status_style()); layout.addWidget(self.status)
        self.log_box = QTextEdit(); self.log_box.setReadOnly(True); layout.addWidget(self.log_box)

    def _browse(self, edit, kind):
        if kind == "excel":
            path = QFileDialog.getOpenFileName(self, "Excel input", "", "Excel files (*.xlsx);;All files (*.*)")[0]
        else:
            path = QFileDialog.getExistingDirectory(self, "Select folder")
        if path: edit.setText(path)

    def _start(self):
        source, workbook = Path(self.source_ed.text().strip()), Path(self.workbook_ed.text().strip())
        if not source.is_dir() or not workbook.is_file():
            QMessageBox.warning(self, "Invalid input", "Select an existing posting folder and Excel workbook first."); return
        output = Path(self.output_ed.text().strip()) if self.output_ed.text().strip() else source / "output"
        self.output_ed.setText(str(output)); self.log_box.clear(); self.status.setText("Status: Processing..."); self.start_btn.setEnabled(False)
        self.worker = CP52Worker(source, workbook, output, self.code_filter.currentData())
        self.worker.log.connect(self._log); self.worker.done.connect(self._done); self.worker.failed.connect(self._failed); self.worker.finished.connect(lambda: self.start_btn.setEnabled(True)); self.worker.start()

    def _open_output(self):
        path = Path(self.output_ed.text().strip()) if self.output_ed.text().strip() else Path.cwd() / "output"
        path.mkdir(parents=True, exist_ok=True); os.startfile(str(path))

    def _download_template(self):
        download_template(
            self,
            ["AC No", "Amount", "Sr. No.", "Debit Code", "Found Amount", "Remarks"],
            "CP52_Posting_Checker_Template.xlsx",
        )

    def _log(self, message):
        self.log_box.append(message)
        self.status.setText(f"Status: {message}")
    def _done(self, result):
        self.status.setText(f"Status: Completed — {result}")
        folder = self.output_ed.text().strip() or str(Path(self.source_ed.text()) / "output")
        notify(self, "Completed", f"Excel updated:\n{result}", file_path=result, folder_path=folder)
    def _failed(self, message):
        self.status.setText("Status: Failed"); notify(self, "Processing error", message, critical=True)


class CP136Worker(QThread):
    log = Signal(str)
    done = Signal(str, dict)
    failed = Signal(str)

    def __init__(self, file_paths, output_path, deduplicate, dedup_mode, only_present, include_status, include_filename):
        super().__init__()
        self.file_paths = file_paths
        self.output_path = output_path
        self.deduplicate = deduplicate
        self.dedup_mode = dedup_mode
        self.only_present = only_present
        self.include_status = include_status
        self.include_filename = include_filename

    def run(self):
        try:
            from pitcsuite.tools.cp136_posting_checker import run_cp136_check
            saved_path, stats = run_cp136_check(
                file_paths=self.file_paths,
                output_path=self.output_path,
                deduplicate=self.deduplicate,
                dedup_mode=self.dedup_mode,
                only_present=self.only_present,
                include_status=self.include_status,
                include_filename=self.include_filename,
                log_fn=self.log.emit
            )
            self.done.emit(saved_path, stats)
        except Exception as exc:
            self.failed.emit(str(exc))


class CP136PostingCheckerPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.worker = None
        self.file_paths = []
        self.last_output = ""

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(lbl("CP 136/137 Posting", bold=True, color="#7eb8f7"))
        layout.addWidget(lbl("Extract 14-figure Ref Nos, single postings, and field modifications from WAPDA RCP-136 & CP-137 reports into structured Excel.", color="#556"))
        layout.addWidget(hline())

        # Inputs Group
        group_in = QGroupBox("Source Reports (.txt / .pdf)")
        form_in = QVBoxLayout(group_in)
        self.file_list = QListWidget()
        self.file_list.setMaximumHeight(70)
        self.file_list.setMinimumHeight(50)
        form_in.addWidget(self.file_list)

        btn_grid = QGridLayout()
        btn_grid.setHorizontalSpacing(8)
        btn_grid.setVerticalSpacing(6)
        add_files_btn = QPushButton("Add File(s)")
        add_files_btn.clicked.connect(self._add_files)
        btn_grid.addWidget(add_files_btn, 0, 0)

        add_dir_btn = QPushButton("Add Folder")
        add_dir_btn.clicked.connect(self._add_folder)
        btn_grid.addWidget(add_dir_btn, 0, 1)

        remove_btn = QPushButton("Remove Selected")
        remove_btn.clicked.connect(self._remove_selected)
        btn_grid.addWidget(remove_btn, 1, 0)

        clear_btn = QPushButton("Clear All")
        clear_btn.clicked.connect(self._clear_files)
        btn_grid.addWidget(clear_btn, 1, 1)
        form_in.addLayout(btn_grid)
        layout.addWidget(group_in)

        # Output & Settings Group
        group_out = QGroupBox("Output Settings")
        form_out = QVBoxLayout(group_out)

        out_grid = QGridLayout()
        out_grid.setHorizontalSpacing(8)
        out_grid.setVerticalSpacing(6)
        out_grid.addWidget(QLabel("Output destination:"), 0, 0)
        self.out_ed = QLineEdit()
        self.out_ed.setPlaceholderText("Auto-generated alongside source files if left blank")
        out_grid.addWidget(self.out_ed, 0, 1)

        browse_file_btn = QPushButton("File...")
        browse_file_btn.clicked.connect(self._browse_file)
        out_grid.addWidget(browse_file_btn, 0, 2)

        browse_folder_btn = QPushButton("Folder...")
        browse_folder_btn.clicked.connect(self._browse_folder)
        out_grid.addWidget(browse_folder_btn, 0, 3)
        out_grid.setColumnStretch(1, 1)
        form_out.addLayout(out_grid)

        # Strategy controls
        strategy_row = QHBoxLayout()
        strategy_row.addWidget(QLabel("Strategy:"))
        self.dedup_mode = QComboBox()
        self.dedup_mode.addItem("Prioritize POSTED", "prefer_posted")
        self.dedup_mode.addItem("Strictly Keep 1st Finding", "first")
        self.dedup_mode.addItem("Keep Last Finding", "last")
        strategy_row.addWidget(self.dedup_mode, 1)
        strategy_row.addStretch()
        form_out.addLayout(strategy_row)

        # Extra options
        opts_grid = QGridLayout()
        opts_grid.setHorizontalSpacing(10)
        opts_grid.setVerticalSpacing(6)
        self.single_chk = QCheckBox("Single Postings only")
        self.single_chk.setChecked(True)
        self.single_chk.toggled.connect(self._on_dedup_toggled)
        opts_grid.addWidget(self.single_chk, 0, 0)

        self.present_chk = QCheckBox("Non-empty columns only")
        self.present_chk.setChecked(True)
        opts_grid.addWidget(self.present_chk, 0, 1)

        self.status_chk = QCheckBox("Include status column")
        self.status_chk.setChecked(True)
        opts_grid.addWidget(self.status_chk, 1, 0)

        self.file_chk = QCheckBox("Include source file")
        opts_grid.addWidget(self.file_chk, 1, 1)
        form_out.addLayout(opts_grid)

        layout.addWidget(group_out)

        # Actions Row
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.start_btn = QPushButton("▶  START PROCESSING")
        self.start_btn.setStyleSheet(START_BTN)
        self.start_btn.clicked.connect(self._start)
        actions.addWidget(self.start_btn)

        self.stop_btn = QPushButton("■  STOP")
        self.stop_btn.setStyleSheet(STOP_BTN)
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._stop)
        actions.addWidget(self.stop_btn)

        self.open_excel_btn = QPushButton("Open Excel")
        self.open_excel_btn.setEnabled(False)
        self.open_excel_btn.clicked.connect(self._open_excel)
        actions.addWidget(self.open_excel_btn)

        self.open_folder_btn = QPushButton("Open Folder")
        self.open_folder_btn.setEnabled(False)
        self.open_folder_btn.clicked.connect(self._open_folder)
        actions.addWidget(self.open_folder_btn)

        actions.addStretch()
        layout.addLayout(actions)

        self.status = QLabel("Status: Ready. Add CP-136 / CP-137 file(s) or folder to begin.")
        self.status.setObjectName("statusLabel")
        self.status.setProperty("role", "status")
        self.status.setStyleSheet(get_status_style())
        layout.addWidget(self.status)

        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        layout.addWidget(self.log_box)

    def _on_dedup_toggled(self, checked):
        self.dedup_mode.setEnabled(checked)

    def _add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Select CP-136 / CP-137 Reports", "", "Supported Reports (*.txt *.pdf);;Text Files (*.txt);;PDF Files (*.pdf);;All files (*.*)")
        for p in paths:
            norm_p = os.path.normpath(p)
            if norm_p not in self.file_paths:
                self.file_paths.append(norm_p)
                self.file_list.addItem(f"📄 {os.path.basename(norm_p)}  ({norm_p})")
        self._update_default_output()

    def _add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Folder Containing CP-136 / CP-137 Files")
        if folder:
            import glob
            files = sorted(glob.glob(os.path.join(folder, "*.txt")) + glob.glob(os.path.join(folder, "*.pdf")))
            for tf in files:
                norm_p = os.path.normpath(tf)
                if norm_p not in self.file_paths:
                    self.file_paths.append(norm_p)
                    self.file_list.addItem(f"📄 {os.path.basename(norm_p)}  ({norm_p})")
            self._update_default_output()

    def _remove_selected(self):
        for item in self.file_list.selectedItems():
            row = self.file_list.row(item)
            self.file_list.takeItem(row)
            if row < len(self.file_paths):
                del self.file_paths[row]
        self._update_default_output()

    def _clear_files(self):
        self.file_paths.clear()
        self.file_list.clear()
        self.out_ed.clear()
        self.status.setText("Status: Cleared all files.")

    def _update_default_output(self):
        if self.file_paths and not self.out_ed.text().strip():
            first_dir = os.path.dirname(self.file_paths[0])
            first_base = os.path.splitext(os.path.basename(self.file_paths[0]))[0]
            suffix = "_Single_Postings.xlsx" if self.single_chk.isChecked() else "_Extracted.xlsx"
            self.out_ed.setText(os.path.normpath(os.path.join(first_dir, f"{first_base}{suffix}")))
        if len(self.file_paths) > 1:
            self.file_chk.setChecked(True)

    def _browse_file(self):
        curr = self.out_ed.text().strip()
        init_dir = os.path.dirname(curr) if curr and os.path.isdir(os.path.dirname(curr)) else ""
        path, _ = QFileDialog.getSaveFileName(self, "Save Output Excel As", init_dir, "Excel Workbook (*.xlsx)")
        if path:
            if not path.lower().endswith('.xlsx'):
                path += '.xlsx'
            self.out_ed.setText(os.path.normpath(path))

    def _browse_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Output Folder")
        if folder:
            curr = self.out_ed.text().strip()
            name = os.path.basename(curr) if curr and curr.lower().endswith('.xlsx') else "CP136_137_Posting_Results.xlsx"
            self.out_ed.setText(os.path.normpath(os.path.join(folder, name)))

    def _start(self):
        if not self.file_paths:
            QMessageBox.warning(self, "No Files", "Please add at least one CP-136 or CP-137 report file (.txt or .pdf).")
            return

        out_path = self.out_ed.text().strip()
        self.log_box.clear()
        self.status.setText("Status: Processing CP-136 / CP-137 reports...")
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)

        self.worker = CP136Worker(
            file_paths=list(self.file_paths),
            output_path=out_path,
            deduplicate=self.single_chk.isChecked(),
            dedup_mode=self.dedup_mode.currentData(),
            only_present=self.present_chk.isChecked(),
            include_status=self.status_chk.isChecked(),
            include_filename=self.file_chk.isChecked()
        )
        self.worker.log.connect(self._log)
        self.worker.done.connect(self._done)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(lambda: (self.start_btn.setEnabled(True), self.stop_btn.setEnabled(False)))
        self.worker.start()

    def _stop(self):
        if self.worker and self.worker.isRunning():
            self.worker.requestInterruption()
            self.status.setText("Status: Stopping worker...")

    def _log(self, msg):
        self.log_box.append(msg)

    def _done(self, saved_path, stats):
        self.last_output = saved_path
        self.open_excel_btn.setEnabled(True)
        self.open_folder_btn.setEnabled(True)

        total = stats.get('total_records', 0)
        dups = stats.get('duplicates_removed', 0)
        posted = stats.get('posted_records', 0)
        unposted = stats.get('not_posted_records', 0)

        dup_msg = f" ({dups} duplicates removed)" if dups > 0 else ""
        self.status.setText(f"Status: Completed — {total} single postings exported{dup_msg}")

        msg_body = (
            f"Successfully processed {stats.get('total_files', 1)} file(s)!\n\n"
            f"• Single Postings: {total}\n"
            f"• Duplicates Removed: {dups}\n"
            f"• Posted: {posted}\n"
            f"• Not Posted: {unposted}\n\n"
            f"Excel file created at:\n{saved_path}"
        )
        notify(self, "CP136 & 137 Extraction Complete", msg_body, file_path=saved_path, folder_path=os.path.dirname(saved_path))

    def _failed(self, error_msg):
        self.status.setText("Status: Failed")
        notify(self, "CP136 & 137 Error", error_msg, critical=True)

    def _open_excel(self):
        if self.last_output and os.path.exists(self.last_output):
            os.startfile(self.last_output)

    def _open_folder(self):
        if self.last_output:
            folder = os.path.dirname(os.path.abspath(self.last_output))
            if os.path.exists(folder):
                os.startfile(folder)

class CP21cWorker(QThread):
    log = Signal(str)
    progress = Signal(int, int, str)
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, pdf_path, excel_path, summary_only=False):
        super().__init__()
        self.pdf_path = pdf_path
        self.excel_path = excel_path
        self.summary_only = summary_only

    def run(self):
        try:
            from pitcsuite.tools.cp21c_converter import convert_cp21c_pdf
            
            def progress_cb(current, total, msg):
                self.progress.emit(current, total, msg)

            stats = convert_cp21c_pdf(
                self.pdf_path, 
                self.excel_path, 
                progress_callback=progress_cb, 
                log_callback=self.log.emit,
                summary_only=self.summary_only
            )
            self.done.emit(self.excel_path)
        except Exception as exc:
            self.failed.emit(str(exc))

class CP21cConverterPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.worker = None

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(lbl("CP-21C Converter", bold=True, color="#7eb8f7"))
        layout.addWidget(lbl("Extract CP-21C electricity meter reading data from PDF to structured Excel.", color="#556"))
        layout.addWidget(hline())

        group = QGroupBox("Inputs")
        form = QGridLayout(group)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)

        form.addWidget(QLabel("Source CP-21C PDF:"), 0, 0)
        self.pdf_ed = QLineEdit()
        self.pdf_ed.setReadOnly(True)
        self.pdf_ed.setPlaceholderText("Select CP-21C PDF...")
        form.addWidget(self.pdf_ed, 0, 1)
        b1 = QPushButton("Browse")
        b1.clicked.connect(self._browse_pdf)
        form.addWidget(b1, 0, 2)

        form.addWidget(QLabel("Target Excel File:"), 1, 0)
        self.excel_ed = QLineEdit()
        self.excel_ed.setPlaceholderText("Select target Excel file (*.xlsx)...")
        form.addWidget(self.excel_ed, 1, 1)
        b2 = QPushButton("Browse")
        b2.clicked.connect(self._browse_excel)
        form.addWidget(b2, 1, 2)

        form.setColumnStretch(1, 1)
        self.summary_chk = QCheckBox("Ref No, Total Units Billed & Feeder Code Only")
        self.summary_chk.setChecked(True)
        form.addWidget(self.summary_chk, 2, 0, 1, 3)
        layout.addWidget(group)

        actions = QHBoxLayout()
        self.start_btn = QPushButton("▶  START CONVERSION")
        self.start_btn.setStyleSheet(START_BTN)
        self.start_btn.clicked.connect(self._start)
        actions.addWidget(self.start_btn)
        
        actions.addStretch()
        layout.addLayout(actions)

        self.status = QLabel("Status: Ready")
        self.status.setObjectName("statusLabel")
        self.status.setProperty("role", "status")
        self.status.setStyleSheet(get_status_style())
        layout.addWidget(self.status)
        
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        layout.addWidget(self.progress_bar)

        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        layout.addWidget(self.log_box)

    def _browse_pdf(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select CP-21C PDF", "", "PDF Files (*.pdf);;All files (*.*)")
        if path:
            self.pdf_ed.setText(path)
            if not self.excel_ed.text():
                base = os.path.splitext(path)[0]
                self.excel_ed.setText(f"{base}.xlsx")

    def _browse_excel(self):
        path, _ = QFileDialog.getSaveFileName(self, "Select Excel Output", "", "Excel Workbook (*.xlsx)")
        if path:
            if not path.lower().endswith('.xlsx'):
                path += '.xlsx'
            self.excel_ed.setText(path)

    def _start(self):
        pdf_path = self.pdf_ed.text().strip()
        excel_path = self.excel_ed.text().strip()
        
        if not pdf_path or not os.path.exists(pdf_path):
            QMessageBox.warning(self, "Missing input", "Select a valid CP-21C PDF file.")
            return
        if not excel_path:
            QMessageBox.warning(self, "Missing input", "Specify a target Excel file.")
            return

        self.log_box.clear()
        self.status.setText("Status: Converting...")
        self.progress_bar.setValue(0)
        self.start_btn.setEnabled(False)

        self.worker = CP21cWorker(pdf_path, excel_path, summary_only=self.summary_chk.isChecked())
        self.worker.log.connect(self.log_box.append)
        self.worker.progress.connect(self._progress)
        self.worker.done.connect(self._done)
        self.worker.failed.connect(self._failed)
        self.worker.start()

    def _progress(self, current, total, msg):
        pct = int((current / total) * 100)
        self.progress_bar.setValue(pct)
        self.status.setText(f"Status: {msg}")

    def _done(self, excel_path):
        self.start_btn.setEnabled(True)
        self.progress_bar.setValue(100)
        self.status.setText("Status: Completed")
        notify(self, "Completed", "CP-21C conversion finished successfully.", file_path=excel_path)

    def _failed(self, msg):
        self.start_btn.setEnabled(True)
        self.status.setText("Status: Failed")
        notify(self, "Error", msg, critical=True)


from pitcsuite.tools.cp139_posting_checker import CP139PostingCheckerPanel, CP139Worker
from pitcsuite.tools.assessment_realization import AssessmentRealizationPanel, AssessmentRealizationWorker

