---
trigger: always_on
---

# PITC Suite Project Overview & Procedures

- **Workspace**: `d:\Projects\PitcSuite`
- **Tech Stack**: Python (PySide6 / PyQt-style desktop GUI), PyInstaller (`pitcsuite.spec`), Inno Setup (`installer.iss`), Nuitka (`scripts/compile_nuitka.py`), and a Node.js/Vercel license server (`license_server/`).
- **Entry Point**: `pitcsuite.py` -> `pitcsuite/app.py` -> `pitcsuite/main_window.py`.

## Core Architecture
- `pitcsuite/`:
  - `app.py`, `main_window.py`, `config.py`, `ui_helpers.py`, `icons.py`, `templates.py`: Main application shell, theming, UI helpers, and templates.
  - `license_manager.py`, `auto_updater.py`: Licensing and auto-update logic.
  - `tools/`:
    - `integrated_tools.py`: Houses UI tabs/widgets for multiple integrated tools (Bill Scraper, File Mover, CP52 Posting to PDF, CP21c Converter, etc.).
    - Individual tool modules: `bill_scraper_logic.py`, `bill_downloader.py`, `pitc_downloader.py`, `file_checker.py`, `file_renamer.py`, `pdf_merger.py`, `assessment_realization.py`, `payment_extract_88l.py`, `cp21c_converter.py`, `cp52_posting_checker_logic.py`, `cp136_posting_checker.py`, `cp139_posting_checker.py`, `cp22t_posting_checker.py`, `cp22t_mco_posting_checker.py`, `settings.py`.
- `tests/`: Unit tests (`pytest`) covering `test_bill_scraper.py`, `test_file_mover.py`, `test_pdf_merger.py`, `test_license_manager.py`, `test_ui_improvements.py`, `test_cp136_parser.py`, `test_cp139_parser.py`, `test_assessment_realization.py`, `test_pitc_downloader_filtering.py`, `test_notification_dialog.py`.
- `release.py` / `release.ps1` / `installer.iss`: Build & release automation.
- `license_server/`: Node.js API (`server.js`, `api/index.js`, `schema.sql`, `vercel.json`).
