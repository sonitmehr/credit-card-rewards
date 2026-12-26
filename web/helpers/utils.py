import pdfplumber
import re
import csv
import os


# Entries with fewer letters or digits than this (such as "-") would match almost any merchant
MIN_PATTERN_CHARS = 3


class PasswordError(Exception):
    """The PDF needs a password, or the one given is wrong."""


def is_usable_pattern(name):
    return sum(ch.isalnum() for ch in name) >= MIN_PATTERN_CHARS


def read_pdf_as_string(pdf_file, password=None):
    """
    Read a PDF (path or file object) and return text as a single string.
    Supports password-protected PDFs.
    """
    text = ""
    try:
        if password:
            with pdfplumber.open(pdf_file, password=password) as pdf:
                for page in pdf.pages:
                    text += (page.extract_text() or "") + "\n"
        else:
            with pdfplumber.open(pdf_file) as pdf:
                for page in pdf.pages:
                    text += (page.extract_text() or "") + "\n"
    except Exception as e:
        if 'PDFPasswordIncorrect' in repr(e):
            raise PasswordError("That password didn't open this PDF. Check it and try again." if password
                                else 'This PDF is locked. Enter its password and try again.')
        raise Exception(f"Failed to open PDF: {str(e)}")
    return text


def tidy(name):
    """
    Lower case with single spaces, for comparing names.
    Names copied from bank records can have extra spaces that statements don't.
    """
    return ' '.join(name.lower().split())


def resolve_mode_from_csv(merchant_name, current_mode, merchant_mode_map):
    """
    Returns updated mode based on CSV mapping.
    The longest matching entry wins, so a specific merchant beats a shorter, more general one.
    If two names differ only in spaces, the one without extra spaces wins.
    """
    name = tidy(merchant_name)
    best_entry, best_mode = "", current_mode
    for csv_merchant, csv_mode in sorted(merchant_mode_map.items(), key=lambda item: len(item[0])):
        entry = tidy(csv_merchant)
        if len(entry) > len(best_entry) and entry in name and is_usable_pattern(entry):
            best_entry, best_mode = entry, csv_mode
    return best_mode


def parse_statement(text):
    """
    Parse SBI card statement text and extract structured data.
    Returns a dictionary with customer info, amounts, and transactions.
    """
    result = {}

    # Customer Name
    name_match = re.search(r'([A-Z ]+)\s+Credit Card Number', text)
    if name_match:
        result["Customer name"] = name_match.group(1).strip()

    # Total Amount Due
    total_match = re.search(r'Total Amount Due.*?([\d,]+\.\d{2})', text, re.S)
    if total_match:
        result["Total amount due"] = total_match.group(1)

    # Minimum Amount Due
    min_match = re.search(r'Minimum Amount Due.*?([\d,]+\.\d{2})', text, re.S)
    if min_match:
        result["Minimum amount due"] = min_match.group(1)

    # Statement Date - try multiple patterns
    statement_date_match = re.search(r'Statement Date\s*[:\-]?\s*([\d]{1,2}\s+\w+\s+\d{4})', text)
    if not statement_date_match:
        statement_date_match = re.search(r'Statement dated\s*[:\-]?\s*([\d]{1,2}\s+\w+\s+\d{4})', text)
    if not statement_date_match:
        statement_date_match = re.search(r'Statement Date is\s+([\d]{1,2}\w+\s+of\s+\w+\s+Month)', text)
    if not statement_date_match:
        # Look for date pattern near "Statement" in the text
        statement_date_match = re.search(r'Statement.*?(\d{1,2}\s+\w{3}\s+\d{2,4})', text, re.IGNORECASE)
    
    if statement_date_match:
        result["Statement Date"] = statement_date_match.group(1)
        # Extract month from statement date
        date_parts = statement_date_match.group(1).split()
        if len(date_parts) >= 2:
            month = date_parts[1]
            # Clean up month name (remove "of" if present)
            month = month.replace("of", "").strip()
            result["Statement Month"] = month
    
    # Fallback: extract month from first transaction if statement date not found
    if "Statement Month" not in result:
        first_txn_match = re.search(r'(\d{2}\s\w{3}\s\d{2})', text)
        if first_txn_match:
            date_parts = first_txn_match.group(1).split()
            if len(date_parts) >= 2:
                result["Statement Month"] = date_parts[1]
            # Use first transaction date as statement date fallback
            result["Statement Date"] = first_txn_match.group(1)

    # Payment Due Date
    due_match = re.search(r'Payment Due Date\s*([\d]{1,2}\s+\w+\s+\d{4})', text)
    if due_match:
        result["Payment Due Date"] = due_match.group(1)

    # Cashback
    cashback_match = re.search(r'CARD CASHBACK SUMMARY.*?(\d[\d,]*)', text, re.S)
    if cashback_match:
        result["Cashback amount"] = cashback_match.group(1).replace(",", "")

    # Transactions
    transactions = []
    pattern = re.compile(r'(\d{2}\s\w{3}\s\d{2})\s+(.+?)\s+([\d,]+\.\d{2})\s+([CD])')

    for match in pattern.finditer(text):
        date = match.group(1)
        name = match.group(2).strip()
        amount = match.group(3).replace(",", "")
        ttype = match.group(4)

        # A date just before the row (such as the statement date) gets matched first,
        # which leaves the real transaction date at the start of the name
        while own_date := re.match(r'(\d{2}\s\w{3}\s\d{2})\s+(.+)', name):
            date, name = own_date.groups()

        # Clean up merchant name - remove EMI indicators and other suffixes
        name = re.sub(r'\s*\(?\s*Pay\s+in\s+EMI[s]?\s*\)?', '', name, flags=re.IGNORECASE)
        name = re.sub(r'\s*\(?\s*EMI\s*\)?', '', name, flags=re.IGNORECASE)
        name = name.strip()

        # Filter out PAYMENT RECEIVED entries
        if "PAYMENT RECEIVED" not in name.upper():
            transactions.append({
                "Transaction date": date,
                "Transaction Name": name,
                "Amount": amount,
                "Type": ttype
            })

    result["Transactions Details"] = transactions
    return result


def load_merchants_csv(csv_path):
    """
    Load merchants CSV file and return a dictionary mapping merchant names to modes.
    """
    merchants_map = {}
    if os.path.exists(csv_path):
        with open(csv_path, newline="", encoding="utf-8") as csvfile:
            reader = csv.DictReader(csvfile)
            for row in reader:
                merchants_map[row["Merchant Name"].strip()] = row["Mode"].strip().upper()
    return merchants_map


def get_mode_for_merchant(merchant_name, merchants_map):
    """
    Get the display mode (Online/Offline/Not Eligible) for a merchant based on CSV mapping.
    Returns None if merchant not found in CSV.
    """
    mode = resolve_mode_from_csv(merchant_name, None, merchants_map)
    if mode == "ON":
        return "Online"
    elif mode == "OFF":
        return "Offline"
    elif mode == "NO":
        return "Not Eligible"
    return None


def convert_display_mode_to_internal(display_mode):
    """
    Convert display mode (Online/Offline/Not Eligible) to internal mode (ON/OFF/NO).
    """
    mode_map = {
        "Online": "ON",
        "Offline": "OFF",
        "Not Eligible": "NO"
    }
    return mode_map.get(display_mode, None)
