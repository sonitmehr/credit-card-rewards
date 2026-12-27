"""
Reads HDFC Bank credit card statements.
Checked against real Swiggy card statements from May 2025 to December 2026, in all three of HDFC's layouts.
"""
import re
from datetime import date, datetime, timedelta

MONEY = r'-?[\d,]+\.\d\d'

# A row looks like one of these. The C is how HDFC's rupee sign comes out as text, and the l is a coloured dot.
#   21/08/2026| 22:10 EMI PAY*WWW DINEOUT CO INGURGAON C 2,875.00 l     since August 2025. EMI means it could be turned into one.
#   24/08/2026| 00:00 10% Swiggy CashBack + C 287.50 l
#   25/06/2025 PYU*Swiggy Food Bangalore 913.00                         before that, and on duplicate statements
#   13/06/2025 10% Swiggy Cashback (Ref# ST000000000000000000000) 28.40Cr
ROW = re.compile(rf'^(\d\d/\d\d/\d{{4}})(?:\| ?\d\d:\d\d)? (?:EMI )?(.+?) (\+ )?(?:C )?({MONEY}) ?(Cr)?(?: l)?$', re.M)

# "10% Swiggy CashBack", "5% Swiggy ORNGE CB", "10% Swiggy Cashback_Reversal", "ADJ_5% Swiggy Cashback"
CASHBACK = re.compile(r'^(?:ADJ_)?(\d+)% .*(?:cash ?back|\bCB\b)', re.I)

# Cashback used to come once a month, at the start of the next statement. Since this day each purchase gets it separately.
PAID_DAILY_SINCE = date(2026, 4, 19)
PAID_AFTER = range(2, 6)  # days between a purchase and its cashback. Statements show 2 to 4.
LEAST = 100  # rupees. Smaller purchases never earn anything.
MOST_COMBINATIONS = 20_000


def is_hdfc_statement(text):
    return 'HDFC Bank Credit Card' in text


def hdfc_card_name(text):
    """
    The name of the card, as printed at the top. None on statements from before August 2025, which don't have it.
    """
    heading = re.search(r'^(?:DUPLICATE STATEMENT )?(.+ HDFC Bank Credit Card) Statement$', text, re.M)
    return re.sub(r'\d', '', heading[1]) if heading else None  # duplicates have a stray digit inside the name


def day_of(row):
    return datetime.strptime(row['Transaction date'], '%d %b %y').date()


def paise(row):
    return round(float(row['Amount']) * 100)


def rows_that_earned(rows, percent, target):
    """
    The rows whose cashback adds up to exactly target, in paise. None if no combination does.
    """
    combinations = {0: []}
    for row in rows:
        cashback = (paise(row) * percent + 50) // 100
        for total, used in list(combinations.items()):
            if total + cashback <= target:
                combinations.setdefault(total + cashback, used + [row])
        if target in combinations or len(combinations) > MOST_COMBINATIONS:
            break
    return combinations.get(target)


def match_cashback(rows, credits, first_day, last_day):
    """
    Work out which purchases each cashback row paid for, because the statement doesn't say.
    Each row in rows gets "Cashback percent" and "Cashback date", or "Waiting" if its cashback belongs on the next statement.
    Each row in credits gets "Earlier" if it paid for purchases on the previous statement.
    """
    if last_day < PAID_DAILY_SINCE:
        for credit in credits:
            credit['Earlier'] = True
        for row in rows:
            row['Waiting'] = True
        return

    for credit in credits:
        paid_on = day_of(credit)
        # Cashback is a credit for purchases, and a debit that takes it back for refunds
        nearby = [row for row in rows if row['Type'] != credit['Type'] and 'Cashback date' not in row
                  and paise(row) >= LEAST * 100 and (paid_on - day_of(row)).days in PAID_AFTER]
        matched = rows_that_earned(nearby, credit['Percent'], paise(credit))
        for row in matched or []:
            row['Cashback percent'], row['Cashback date'] = credit['Percent'], credit['Transaction date']
        credit['Earlier'] = not matched and paid_on < first_day + timedelta(days=PAID_AFTER.stop - 1)
    for row in rows:
        row['Waiting'] = 'Cashback date' not in row and (last_day - day_of(row)).days < PAID_AFTER.stop - 1


def parse_hdfc_statement(text):
    """
    Parse HDFC Bank statement text. Returns the same fields as parse_statement, and three more:
    "Cashback credits", because HDFC prints every cashback payment as its own row where SBI Card prints one total,
    "Paid monthly", which is True if those payments were all for the statement before this one,
    and "Complete", which is False if the rows don't add up to the totals printed on the statement.
    """
    def find(pattern):
        match = re.search(pattern, text, re.M)
        return [group.strip() for group in match.groups() if group] if match else []

    result = {}
    if name := find(r'^Name : (.+?) Statement for|^(.+?) Credit Card No\. \d'):
        result['Customer name'] = name[0]
    if day := find(r'Statement Date (\d\d \w{3}, \d{4})'):
        last_day = datetime.strptime(day[0], '%d %b, %Y').date()
    elif day := find(r'Date:(\d\d/\d\d/\d{4})'):
        last_day = datetime.strptime(day[0], '%d/%m/%Y').date()
    else:
        return {'Transactions Details': []}  # not a statement
    result['Statement Date'] = f'{last_day:%d %b %Y}'
    result['Statement Month'] = f'{last_day:%b}'
    if period := find(r'Billing Period (\d\d \w{3}, \d{4}) -'):
        first_day = datetime.strptime(period[0], '%d %b, %Y').date()
    else:
        first_day = last_day - timedelta(days=30)

    if amount := find(rf'^_ C({MONEY})$'):
        result['Total amount due'] = amount[0]
    if due := find(rf'^C({MONEY}) (\d\d \w{{3}}, \d{{4}}|Nil)$'):
        result['Minimum amount due'] = due[0]
        if due[1] != 'Nil':  # nothing to pay
            result['Payment Due Date'] = due[1].replace(',', '')
    elif due := find(rf'(\d\d/\d\d/\d{{4}}) ({MONEY}) ({MONEY})$'):  # older statements
        result['Payment Due Date'] = f"{datetime.strptime(due[0], '%d/%m/%Y'):%d %b %Y}"
        result['Total amount due'], result['Minimum amount due'] = due[1:]

    rows, credits, total = [], [], {'C': 0, 'D': 0}
    for day, name, plus, amount, cr in ROW.findall(text):
        row = {
            'Transaction date': f"{datetime.strptime(day, '%d/%m/%Y'):%d %b %y}",
            'Transaction Name': name,
            'Amount': amount.replace(',', ''),
            'Type': 'C' if plus or cr else 'D',
        }
        total[row['Type']] += paise(row)
        if cashback := CASHBACK.match(name):
            credits.append({**row, 'Percent': int(cashback[1])})
        elif row['Type'] == 'D' or '(Ref#' not in name:  # credits with a reference number are bill payments, not refunds
            rows.append(row)

    # Previous dues, credits, debits and finance charges. Older statements print the total due after them.
    summary = find(rf'^C({MONEY}) C({MONEY}) \+ C({MONEY}) \+ C({MONEY}) =$') or find(rf'^({MONEY}) ({MONEY}) ({MONEY}) ({MONEY}) {MONEY}$')
    if summary:
        _, paid, spent, charges = (round(float(amount.replace(',', '')) * 100) for amount in summary)
        result['Complete'] = total['C'] == paid and total['D'] in (spent, spent + charges)

    match_cashback(rows, credits, first_day, last_day)
    result['Paid monthly'] = last_day < PAID_DAILY_SINCE
    result['Cashback amount'] = f"{sum(paise(row) * (1 if row['Type'] == 'C' else -1) for row in credits) / 100:.2f}"
    result['Cashback credits'] = credits
    result['Transactions Details'] = rows
    return result
