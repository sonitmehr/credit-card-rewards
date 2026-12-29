#!/usr/bin/env python3
"""
Refreshes what the Chrome extension carries inside it, so that it never has to ask a website:
- extension/list.js: the merchants approved on the site, each with the date of its newest report
- extension/merchants.js: the site's own code for comparing names

The rates only come from the site, where an admin approved them. Anyone can edit the community's sheet, so that only gives the dates.

Usage: python update_extension.py
It isn't in the extension's folder because Python may leave a __pycache__ next to it, and Chrome refuses folders with such names.
"""
import io
import json
import os
import shutil
import sys
from datetime import date, datetime
from urllib.request import urlopen

import openpyxl

from sync_excel_merchants import map_cashback_to_mode, newest_date

ROOT = os.path.dirname(os.path.abspath(__file__))
EXTENSION = os.path.join(ROOT, 'extension')
SITE_LIST = 'https://projects.sonitmehrotra.com/credit-card-rewards/api/merchants/all'
SHEET = 'https://docs.google.com/spreadsheets/d/1LEw12SuubMCJ-6u_4PZtRSD8FI1B5uecbeyCvCApQtk/export?format=xlsx'  # the same as in the daily job
MIN_MERCHANTS = 500  # the site had 709 in December 2026, so with far fewer something is wrong


def tidy(name):
    return ' '.join(str(name or '').lower().split())


def newest_reports(rows):
    """
    When each rate of each merchant was last reported: {(name, mode): 'YYYY-MM-DD'}. Leaves out reports without a date, or with one in the future.
    """
    rows = iter(rows)
    titles = next(titles for titles in ([str(cell or '').strip() for cell in row] for row in rows) if 'Merchant name on statement' in titles)
    name_at, rate_at = titles.index('Merchant name on statement'), titles.index('Cashback received')
    dates_at = [i for i, title in enumerate(titles) if title in ('Date', 'Last Tried Date')]
    newest = {}
    for row in rows:
        key, reported = (tidy(row[name_at]), map_cashback_to_mode(row[rate_at])), newest_date([row[i] for i in dates_at])
        if all(key) and datetime.min < reported <= datetime.now():
            newest[key] = max(newest.get(key, ''), f'{reported:%Y-%m-%d}')
    return newest


def main():
    with urlopen(SITE_LIST, timeout=60) as reply:
        merchants = [merchant for merchant in json.load(reply)['merchants'] if merchant.get('status') == 'approved']
    if len(merchants) < MIN_MERCHANTS:
        sys.exit(f'The site only gave {len(merchants)} merchants, so nothing was changed.')
    with urlopen(SHEET, timeout=60) as reply:
        sheet = openpyxl.load_workbook(io.BytesIO(reply.read()), read_only=True, data_only=True)['SBI Cashback']
    dates = newest_reports(sheet.iter_rows(values_only=True))

    entries = [[merchant['name'], merchant['mode'], dates.get((tidy(merchant['name']), merchant['mode']), '')] for merchant in merchants]
    entries.sort(key=lambda entry: (entry[0].lower(), entry[0]))
    with open(os.path.join(EXTENSION, 'list.js'), 'w', encoding='utf-8', newline='\n') as file:
        file.write('// Written by update_extension.py. Each entry: the name on statements, the rate (ON 5%, OFF 1%, NO nothing), and the date of the newest report of that rate.\n')
        file.write(f"const LIST_DATE = '{date.today()}';\nconst LIST = [\n")
        file.writelines(f'    {json.dumps(entry)},\n' for entry in entries)
        file.write('];\n')
    shutil.copyfile(os.path.join(ROOT, 'web', 'static', 'merchants.js'), os.path.join(EXTENSION, 'merchants.js'))
    print(f"{len(entries)} merchants, {sum(bool(entry[2]) for entry in entries)} with a date.")


if __name__ == '__main__':
    main()
