import re
from pathlib import Path

import pdfplumber
from openpyxl import Workbook, load_workbook


OUTPUT_FIELDS = [
    "REC_NO",
    "REFERENCE_NO",
    "REMOVED_METER_DATE",
    "INSTALLATION_DATE",
    "LOCATION_ID",
    "ERROR_CODE",
    "REMOVE_METER_ID",
    "Set-1 read",
    "Set-2 read",
    "Set-3 read",
    "Set-4 read",
    "INSTALL_METER_ID",
    "INSTALL_METER_SERIAL",
    "REMOVE_METER_SERIAL",
    "AMR_SIM_ID",
    "AMR_SIM_NO",
    "INSTALL_METER_TYPE",
    "REMOVED_METER_TYPE",
    "MULT_FACT",
    "POSTING_STATUS",
    "SOURCE_FILE",
    "MATCH_STATUS",
    "MATCH_METHOD",
]

REF_NO_RE = re.compile(r"^\d{14}$")
DATE_RE = re.compile(r"^\d{1,2}/\d{1,2}/\d{4}$")
LOC_ID_RE = re.compile(r"^L\d{8,12}$", re.I)
METER_ID_RE = re.compile(r"^\d{10}$")
SIM_ID_RE = re.compile(r"^\d{16,20}$")
SIM_NO_RE = re.compile(r"^0\d{9,10}$")
SERIAL_RE = re.compile(r"^\d{8,10}$")


def norm(value):
    if value is None:
        return ""
    return re.sub(r"[^A-Za-z0-9]", "", str(value)).upper()


def _group_lines(words, y_tolerance=3):
    """Group pdfplumber words into visual lines sorted top-to-bottom, left-to-right."""
    if not words:
        return []
    sorted_words = sorted(words, key=lambda w: (w["top"], w["x0"]))
    lines = []
    current_line = [sorted_words[0]]
    current_top = sorted_words[0]["top"]
    for w in sorted_words[1:]:
        if abs(w["top"] - current_top) <= y_tolerance:
            current_line.append(w)
        else:
            lines.append(sorted(current_line, key=lambda x: x["x0"]))
            current_line = [w]
            current_top = w["top"]
    if current_line:
        lines.append(sorted(current_line, key=lambda x: x["x0"]))
    return lines


def _parse_mco_record(block_words, source_file, page_no):
    lines = _group_lines(block_words)
    if not lines:
        return None

    first_line = lines[0]
    first_texts = [w["text"].strip() for w in first_line]
    rec_no = first_texts[0] if first_texts and first_texts[0].isdigit() else ""
    ref_no = next((t for t in first_texts if REF_NO_RE.match(t)), "")
    dates = [t for t in first_texts if DATE_RE.match(t)]
    removed_date = dates[0] if len(dates) >= 1 else ""
    install_date = dates[1] if len(dates) >= 2 else (dates[0] if len(dates) == 1 else "")
    location_id = next((t for t in first_texts if LOC_ID_RE.match(t)), "")

    error_code = ""
    for w in first_line:
        t = w["text"].strip()
        if w["x0"] > 650 and t and not LOC_ID_RE.match(t) and not DATE_RE.match(t):
            error_code = t

    remove_meter_id = ""
    set_reads = {"1": "", "2": "", "3": "", "4": ""}
    in_remove_block = False
    in_install_block = False
    install_meter_id = ""
    mult_fact = ""
    install_meter_serial = ""
    remove_meter_serial = ""
    amr_sim_id = ""
    amr_sim_no = ""
    install_meter_type = ""
    removed_meter_type = ""
    posting_status = ""

    for line in lines[1:]:
        texts = [w["text"].strip() for w in line]
        if not texts:
            continue
        if texts[0] == "REMOVE":
            in_remove_block = True
            for t in texts[1:]:
                if METER_ID_RE.match(t):
                    remove_meter_id = t
                    break
            # Extract Set-1 reading on the REMOVE line itself (e.g. REMOVE <METER_ID> 1 <READING>)
            after_id = [t for t in texts[1:] if not METER_ID_RE.match(t)]
            if len(after_id) >= 2 and after_id[0] in set_reads and re.fullmatch(r"\d+(?:\.\d+)?", after_id[1]):
                set_reads[after_id[0]] = after_id[1]
        elif texts[0] == "INSTALL":
            in_remove_block = False
            in_install_block = True
            for t in texts[1:]:
                if METER_ID_RE.match(t):
                    install_meter_id = t
                    break
            # Extract MULT_FACT if on the INSTALL line itself
            after_id = [t for t in texts[1:] if not METER_ID_RE.match(t)]
            if len(after_id) >= 3 and after_id[0] == "1" and re.fullmatch(r"\d+(?:\.\d+)?", after_id[-2]):
                mult_fact = after_id[-2]
        else:
            if in_remove_block and len(texts) == 2 and texts[0] in set_reads and re.fullmatch(r"\d+(?:\.\d+)?", texts[1]):
                set_reads[texts[0]] = texts[1]
                continue
            if in_install_block and texts[0] in {"1", "2", "3", "4"}:
                if not mult_fact and len(texts) >= 2:
                    candidate = texts[-2] if (len(texts) >= 3 and texts[-1] == "0") else texts[-1]
                    if re.fullmatch(r"\d+(?:\.\d+)?", candidate):
                        mult_fact = candidate
                continue
            in_install_block = False
            # Check for bottom summary/status line or dashed separator
            joined = " ".join(texts)
            if set(joined.replace(" ", "")) <= {"-"}:
                continue
            if any(t in {"NRFP", "RFP", "POSTED", "NOT"} for t in texts) and len(texts) <= 2:
                posting_status = joined
                continue
            # Bottom detail line: INSTALL_METER_SERIAL, REMOVE_METER_SERIAL, AMR_SIM_ID, AMR_SIM_NO, types
            for w in line:
                t = w["text"].strip()
                x = w["x0"]
                if SIM_ID_RE.match(t):
                    amr_sim_id = t
                elif SIM_NO_RE.match(t):
                    amr_sim_no = t
                elif SERIAL_RE.match(t):
                    if x < 120 and not install_meter_serial:
                        install_meter_serial = t
                    elif 120 <= x < 260 and not remove_meter_serial:
                        remove_meter_serial = t
                elif t in {"APMS", "AMI", "AMR", "TOU", "3P", "1P"} or (400 <= x <= 680 and t.isalpha()):
                    if 400 <= x < 540 and not install_meter_type:
                        install_meter_type = t
                    elif 540 <= x <= 700 and not removed_meter_type:
                        removed_meter_type = t
                elif x > 680 and t.isalpha():
                    posting_status = t

    if not ref_no:
        return None

    return {
        "REC_NO": rec_no,
        "REFERENCE_NO": ref_no,
        "REMOVED_METER_DATE": removed_date,
        "INSTALLATION_DATE": install_date,
        "LOCATION_ID": location_id,
        "ERROR_CODE": error_code,
        "REMOVE_METER_ID": remove_meter_id,
        "Set-1 read": set_reads["1"],
        "Set-2 read": set_reads["2"],
        "Set-3 read": set_reads["3"],
        "Set-4 read": set_reads["4"],
        "INSTALL_METER_ID": install_meter_id,
        "INSTALL_METER_SERIAL": install_meter_serial,
        "REMOVE_METER_SERIAL": remove_meter_serial,
        "AMR_SIM_ID": amr_sim_id,
        "AMR_SIM_NO": amr_sim_no,
        "INSTALL_METER_TYPE": install_meter_type,
        "REMOVED_METER_TYPE": removed_meter_type,
        "MULT_FACT": mult_fact,
        "POSTING_STATUS": posting_status,
        "SOURCE_FILE": source_file,
        "_page": page_no,
    }


def extract_mco_pdf(pdf_path):
    records = []
    source_name = Path(pdf_path).name
    with pdfplumber.open(pdf_path) as pdf:
        for page_no, page in enumerate(pdf.pages, 1):
            words = page.extract_words(x_tolerance=2, y_tolerance=2, keep_blank_chars=False)
            # Find record start positions by locating 14-digit REFERENCE_NO values
            ref_words = [w for w in words if REF_NO_RE.match(w["text"].strip())]
            if not ref_words:
                continue
            ref_words.sort(key=lambda w: w["top"])
            for idx, rw in enumerate(ref_words):
                top_bound = rw["top"] - 6
                bottom_bound = ref_words[idx + 1]["top"] - 6 if idx + 1 < len(ref_words) else float("inf")
                block_words = [w for w in words if top_bound <= w["top"] < bottom_bound]
                rec = _parse_mco_record(block_words, source_name, page_no)
                if rec:
                    records.append(rec)
    return records


def _to_number(val):
    if isinstance(val, (int, float)):
        return val
    s = str(val).strip()
    if not s:
        return ""
    if s.isdigit():
        return int(s)
    try:
        return float(s)
    except ValueError:
        return val


INT_FIELDS = {
    "Set-1 read",
    "Set-2 read",
    "Set-3 read",
    "Set-4 read",
    "INSTALL_METER_SERIAL",
    "REMOVE_METER_SERIAL",
    "MULT_FACT",
}


def run_mco_check(xlsx_path, pdf_paths, log):
    all_records = []
    for pdf in pdf_paths:
        log(f"Reading {Path(pdf).name}...")
        all_records.extend(extract_mco_pdf(pdf))
    if not all_records:
        raise ValueError("No CP22T (MCO) records were found in the selected PDFs.")

    by_ref = {}
    by_serial = {}
    for r in all_records:
        ref = norm(r["REFERENCE_NO"])
        if ref:
            by_ref.setdefault(ref, r)
        for key in ("INSTALL_METER_SERIAL", "INSTALL_METER_ID", "REMOVE_METER_ID"):
            val = norm(r.get(key))
            if val:
                by_serial.setdefault(val, r)

    if xlsx_path:
        wb = load_workbook(xlsx_path)
        ws = wb.active
        output = Path(xlsx_path).with_name(Path(xlsx_path).stem + "_mco_checked.xlsx")
        input_start_col = 3
    else:
        wb = Workbook()
        ws = wb.active
        ws.title = "CP22T MCO Records"
        output = Path(pdf_paths[0]).with_name("CP22T_MCO_PDF_Records.xlsx")
        input_start_col = 1

    for col, field in enumerate(OUTPUT_FIELDS, input_start_col):
        ws.cell(1, col).value = field
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{ws.cell(1, input_start_col - 1 + len(OUTPUT_FIELDS)).coordinate}"

    counts = {"FOUND": 0, "NOT FOUND": 0}
    if not xlsx_path:
        for row, found in enumerate(all_records, 2):
            for col, field in enumerate(OUTPUT_FIELDS, input_start_col):
                if field == "MATCH_STATUS":
                    value = found["POSTING_STATUS"] or "FOUND"
                elif field == "MATCH_METHOD":
                    value = "PDF RECORD"
                else:
                    value = found.get(field, "")
                if field in INT_FIELDS:
                    value = _to_number(value)
                ws.cell(row, col).value = value
            counts["FOUND"] += 1
    else:
        for row in range(2, ws.max_row + 1):
            ref = norm(ws.cell(row, 1).value)
            serial = norm(ws.cell(row, 2).value)
            found = by_ref.get(ref) if ref else None
            match_method = "FOUND BY REFERENCE_NO" if found else ""
            if not found and serial:
                found = by_serial.get(serial)
                if found:
                    match_method = "FOUND BY METER_SERIAL/ID"
            if found:
                for col, field in enumerate(OUTPUT_FIELDS, input_start_col):
                    if field == "MATCH_STATUS":
                        value = found["POSTING_STATUS"] or "FOUND"
                    elif field == "MATCH_METHOD":
                        value = match_method
                    else:
                        value = found.get(field, "")
                    if field in INT_FIELDS:
                        value = _to_number(value)
                    ws.cell(row, col).value = value
                counts["FOUND"] += 1
            else:
                for col in range(input_start_col, input_start_col + len(OUTPUT_FIELDS)):
                    ws.cell(row, col).value = "NOT FOUND" if col == input_start_col + OUTPUT_FIELDS.index("MATCH_STATUS") else ""
                counts["NOT FOUND"] += 1

    for cell in ws[1]:
        cell.font = cell.font.copy(bold=True)
    for col in range(1, input_start_col + len(OUTPUT_FIELDS)):
        letter = ws.cell(1, col).column_letter
        if ws.column_dimensions[letter].width is None or ws.column_dimensions[letter].width < 14:
            ws.column_dimensions[letter].width = 18
    wb.save(output)
    log(f"Done: {sum(counts.values())} rows; FOUND={counts['FOUND']}, NOT FOUND={counts['NOT FOUND']}")
    return output
