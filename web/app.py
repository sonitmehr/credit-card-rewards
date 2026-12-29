from flask import Flask, abort, g, request, jsonify, render_template, send_file, session, redirect, url_for
import csv
import gzip
import hashlib
import hmac
import json
import logging
import mimetypes
import os
import re
import secrets
from datetime import date, datetime, timedelta
from functools import lru_cache
from urllib.parse import urljoin
from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo
from io import BytesIO
from helpers.hdfc import hdfc_card_name, is_hdfc_statement, parse_hdfc_statement
from helpers.utils import PasswordError, read_pdf_as_string, resolve_mode_from_csv, parse_statement, is_usable_pattern
try:
    from config import (
        get_merchants_from_db, get_mccs_from_db, save_merchant_for_approval, count_suggestions_since, get_pending_approvals,
        approve_merchant, reject_merchant, initialize_merchants_from_csv, ADMIN_PASSWORD
    )
    print("Using cloud MongoDB configuration")
except Exception as e:
    print(f"Cloud MongoDB config failed: {e}")
    print("Falling back to local MongoDB configuration")
    from config_local import (
        get_merchants_from_db, get_mccs_from_db, save_merchant_for_approval, count_suggestions_since, get_pending_approvals,
        approve_merchant, reject_merchant, initialize_merchants_from_csv, ADMIN_PASSWORD
    )

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

try:
    from dotenv import load_dotenv
    load_dotenv()
    parent_env = os.path.join(os.path.dirname(os.path.dirname(__file__)), '.env')
    if os.path.exists(parent_env):
        load_dotenv(parent_env)
except ImportError:
    pass

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', '').strip()
if not app.secret_key:
    app.secret_key = secrets.token_hex(32)
    logger.warning('SECRET_KEY is not set, so admins are logged out whenever the app restarts')

# Path the app is served under, e.g. /credit-card-rewards. Empty means the site root.
URL_PREFIX = os.environ.get('URL_PREFIX', '').strip().strip('/')
URL_PREFIX = f'/{URL_PREFIX}' if URL_PREFIX else ''

# The site's public address, e.g. https://cards.example.com/credit-card-rewards. Empty when it runs locally.
SITE_URL = os.environ.get('SITE_URL', '').strip().rstrip('/')

# The extension's pages in the Chrome Web Store and in Microsoft Edge Add-ons. Until one is set, the site says that the extension is coming.
EXTENSION_STORES = [(browser, os.environ[name].strip()) for browser, name in (('Chrome', 'EXTENSION_URL'), ('Edge', 'EDGE_EXTENSION_URL')) if os.environ.get(name, '').strip()]

# True on Google Cloud and Render, where the site is always HTTPS
IS_HOSTED = bool(os.environ.get('K_SERVICE') or os.environ.get('RENDER')) and not os.environ.get('FUNCTIONS_EMULATOR')

# Configuration
ALLOWED_EXTENSIONS = {'pdf'}
NEXT_STATEMENT = 'Next statement'  # in the Excel file, when a purchase's cashback is still to come
MAX_CHANGES_PER_REQUEST = 200
MAX_SUGGESTIONS_PER_DAY = 1000  # from everyone together, so nobody can fill up the database
MAX_MERCHANT_NAME_LENGTH = 120
RATE_SOURCES = {'bank', 'list', 'you'}  # how the sender knew a rate: the bank paid it, the list has it for the same merchant, or they picked it
mimetypes.add_type('text/javascript', '.mjs')  # Windows may not know it, and browsers only run modules sent as JavaScript
COMPRESSIBLE = {'text/html', 'text/css', 'text/javascript', 'application/javascript', 'application/json', 'image/svg+xml'}
app.config.update(
    MAX_CONTENT_LENGTH=16 * 1024 * 1024,  # 16MB max file size
    SESSION_COOKIE_NAME='__session',  # Firebase Hosting drops every other cookie
    SESSION_COOKIE_PATH=URL_PREFIX or '/',
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=IS_HOSTED,
    SEND_FILE_MAX_AGE_DEFAULT=365 * 24 * 3600,  # Lets Firebase's CDN serve these files. asset() renames them when they change.
)


class PrefixMiddleware:
    """
    Serves the app under URL_PREFIX, so routes can be written as if at the site root.
    """
    def __init__(self, wsgi_app, prefix):
        self.wsgi_app = wsgi_app
        self.prefix = prefix

    def __call__(self, environ, start_response):
        path = environ.get('PATH_INFO', '')
        if path == self.prefix or path.startswith(self.prefix + '/'):
            environ['SCRIPT_NAME'] = environ.get('SCRIPT_NAME', '') + self.prefix
            environ['PATH_INFO'] = path[len(self.prefix):] or '/'
        return self.wsgi_app(environ, start_response)


if URL_PREFIX:
    app.wsgi_app = PrefixMiddleware(app.wsgi_app, URL_PREFIX)


@app.before_request
def forward_to_site_url():
    """
    Firebase also serves the site at free addresses such as my-project.web.app.
    Send anyone who opens a page there to SITE_URL, so the site has one address.
    """
    host = request.headers.get('X-Forwarded-Host', '')
    is_free_address = re.fullmatch(r'[a-z0-9-]+\.(web\.app|firebaseapp\.com)', host) and '--' not in host  # "--" marks a test channel
    opens_a_page = request.method == 'GET' and 'text/html' in request.headers.get('Accept', '')
    if SITE_URL and is_free_address and opens_a_page:
        query = f'?{request.query_string.decode()}' if request.query_string else ''
        return redirect(SITE_URL + request.path.rstrip('/') + query, 301)


@app.after_request
def compress(response):
    """
    Compress text, because Firebase passes on what the app sends as it is.
    """
    if response.status_code == 200 and response.mimetype in COMPRESSIBLE:
        response.vary.add('Accept-Encoding')
        if 'gzip' in request.accept_encodings:
            response.direct_passthrough = False
            response.set_data(gzip.compress(response.get_data(), 6))
            response.headers['Content-Encoding'] = 'gzip'
            if etag := response.get_etag()[0]:
                response.set_etag(etag, weak=True)  # weak: same content, different bytes
    return response


# What the browser lets the Contribute page do. It may only talk to this site, so what it says about statements can be checked.
CONTRIBUTE_POLICY = ("default-src 'none'; script-src 'self' 'nonce-{}'; worker-src 'self'; connect-src 'self'; font-src 'self'; img-src 'self' data:; "
                     "style-src 'self' 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


@app.after_request
def restrict(response):
    """
    Stop the page that opens statements from sending them elsewhere, and the PDF reader it runs from sending anything at all.
    """
    if 'nonce' in g:
        response.headers['Content-Security-Policy'] = CONTRIBUTE_POLICY.format(g.nonce)
    elif request.path.startswith('/static/pdfjs/'):
        response.headers['Content-Security-Policy'] = "default-src 'none'"
    return response


@lru_cache(maxsize=None)
def file_hash(path, modified):
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()[:10]


@app.template_global()
def asset(filename):
    """
    URL of a file in static/ that changes whenever the file does, so browsers never use an old copy.
    """
    path = os.path.join(app.static_folder, filename)
    return url_for('static', filename=filename, v=file_hash(path, os.path.getmtime(path)))


@app.template_global()
def full_url(path):
    """
    Address including the domain, which other sites need to show a link preview.
    """
    return urljoin(SITE_URL, path)


def load_json(*path):
    with open(os.path.join(app.root_path, *path), encoding='utf-8') as f:
        return json.load(f)


# The cards to choose from. Each has its rules in cards/ and its own page, and the first one is the home page.
CARD_IDS = ['sbi-cashback', 'hdfc-swiggy', 'hdfc-swiggy-ornge']

# What turns each bank's statements into data. A card's file names the one to use.
READERS = {'sbi': parse_statement, 'hdfc': parse_hdfc_statement}


def load_card(card_id):
    card = {'id': card_id, **load_json('cards', f'{card_id}.json')}
    percents = {rate['percent'] for rate in card['rates'].values() if rate['percent']}
    card['best'] = max(percents)
    for rate in card['rates'].values():  # how its label looks
        percent = rate['percent']
        rate['style'] = 'none' if not percent else 'best' if percent == max(percents) else 'low' if percent == min(percents) else 'good'
    return card


# Reference data shipped with the app: what each MCC means, and what each card pays
MCC_CODES = load_json('static', 'data', 'mcc-codes.json')
CARDS = {card_id: load_card(card_id) for card_id in CARD_IDS}
MAIN_CARD = CARDS[CARD_IDS[0]]
app.jinja_env.globals.update(card=MAIN_CARD, main_card=MAIN_CARD, site_url=SITE_URL, extension_stores=EXTENSION_STORES)
app.jinja_env.policies['json.dumps_kwargs'] = {'sort_keys': False}  # pages list a card's rates as its file does, from high to low


def chosen_card(card_id):
    """
    The card a request is about. Pages opened before there was a choice don't say, and are about the main one.
    """
    return CARDS.get(card_id, MAIN_CARD)


@app.template_global()
def on_day(rule, day=None):
    """
    A card's rule on a day such as '2026-05-01', or today. If a rule has changed, the file says from which day each value counts.
    """
    if not isinstance(rule, dict):
        return rule
    day = day or date.today().isoformat()
    return next((value for since, value in sorted(rule.items(), reverse=True) if since <= day), None)


def load_names(bank):
    """
    How a bank's statements print the names of well-known brands, if there is a file about that.
    """
    path = os.path.join(app.root_path, 'data', f'names-{bank}.csv')
    if not os.path.exists(path):
        return []
    with open(path, newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


NAMES = {reader: load_names(reader) for reader in READERS}


def load_reported_mccs():
    """
    MCCs that contributors noted in the shared Excel sheet, by merchant name.
    """
    reported = {}
    with open(os.path.join(app.root_path, 'data', 'merchant_mccs.csv'), newline='', encoding='utf-8') as f:
        for row in csv.DictReader(f):
            reported.setdefault(row['merchant'].lower(), []).append(row['mcc'])
    return reported


REPORTED_MCCS = load_reported_mccs()

# Initialize merchants from CSV to MongoDB (one-time setup)
merchants_csv_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'merchants.csv')
initialize_merchants_from_csv(merchants_csv_path)


def load_merchants():
    """
    (Re)load the approved merchants and their known MCCs, for each merchant list.
    """
    global merchants_map, mcc_map
    approved, approved_mccs = get_merchants_from_db(), get_mccs_from_db()
    merchants, mccs = {}, {}
    for name in {card['list'] for card in CARDS.values()}:
        merchants[name] = approved.get(name, {})
        reported = REPORTED_MCCS if name == MAIN_CARD['list'] else {}
        mccs[name] = {merchant: list(codes) for merchant, codes in reported.items()}
        for merchant, codes in approved_mccs.get(name, {}).items():
            mccs[name][merchant.lower()] = sorted({*mccs[name].get(merchant.lower(), []), *codes})
    merchants_map, mcc_map = merchants, mccs


load_merchants()


def names_for(card):
    """
    The names in the bank's file that belong to a brand this card pays for. Those with nothing under "Seen on" aren't whole names:
    they give the brand away wherever they show up, in any name that isn't on the list yet.
    """
    return [row for row in NAMES[card['reader']] if row['Brand'] in card.get('brands', {})]


def brand_parts(card):
    """
    The parts that give a brand away, such as INSTAMART for Swiggy.
    """
    return {row['Merchant Name']: row['Brand'] for row in names_for(card) if not row['Seen on']}


def count_merchants(card):
    return len({row['Merchant Name'] for row in names_for(card) if row['Seen on']} | merchants_map[card['list']].keys())


def merchants_on(card):
    """
    What each merchant earns on a card. '' means that the bank doesn't always pay the same under that name.
    """
    named = {row['Merchant Name']: card['brands'][row['Brand']] for row in names_for(card)}
    return {**{name: '' if isinstance(mode, list) else mode for name, mode in named.items()}, **merchants_map[card['list']]}


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


# /sbi-cashback shows the home page too. Redirecting it there would use the server's own address, not the site's.
app.url_map.redirect_defaults = False


@app.route('/', defaults={'card_id': MAIN_CARD['id']})
@app.route('/<card_id>', strict_slashes=False)
def index(card_id):
    if card_id not in CARDS:
        abort(404)
    card = CARDS[card_id]
    return render_template('index.html', card=card, cards=CARDS.values(), merchant_count=count_merchants(card))


@app.route('/contribute')
def contribute():
    """
    Where people share the merchant names on their statement. Their browser reads the PDF, so nothing here receives it.
    """
    g.nonce = secrets.token_urlsafe(16)  # lets only this page's own scripts run
    return render_template('contribute.html', cards=CARDS.values(), rules=CARDS, counts={card_id: count_merchants(card) for card_id, card in CARDS.items()})


@app.route('/extension')
def extension():
    """
    What the browser extension does, and where to get it. It only works for the main card.
    """
    return render_template('extension.html', cards=CARDS.values())


@app.route('/extension/privacy')
def extension_privacy():
    """
    The extension's privacy policy. The browsers' stores link to it, so its address has to stay the same.
    """
    return render_template('extension_privacy.html', cards=CARDS.values())


@app.route('/get-merchants-map')
def get_merchants_map():
    """
    Return the merchants mapping for prefilling modes in the UI, which of those are only parts of names, and the MCCs known for each merchant.
    """
    if not merchants_map[MAIN_CARD['list']]:
        load_merchants()  # the database was out of reach when the app started
    card = chosen_card(request.args.get('card'))
    return jsonify({'merchants_map': merchants_on(card), 'brand_parts': brand_parts(card), 'mcc_map': mcc_map[card['list']]})


@app.route('/api/merchants/all')
def api_get_all_merchants():
    """
    Return all approved merchants for the searchable merchant directory and modification system.
    New names wait for an admin before anyone sees them, because they come from people's statements.
    """
    try:
        from config import merchants_collection, admin_collection
        
        card = chosen_card(request.args.get('card'))
        merchant_list = card['list']
        brands = card.get('brands', {})
        merchants_dict = {}
        
        # 1. Names as the bank prints them, with what the card pays for their brand
        for row in names_for(card):
            if row['Seen on']:
                merchants_dict[row['Merchant Name'].lower()] = {"name": row['Merchant Name'], "mode": brands[row['Brand']], "status": "approved", "seen_on": row['Seen on']}

        # 2. Approved merchants. The database may have some that were approved since this app loaded its own copy.
        for name, mode in merchants_map[merchant_list].items():
            merchants_dict[name.lower()] = {"name": name, "mode": mode.upper(), "status": "approved"}
        if merchants_collection is not None:
            for doc in merchants_collection.find({"list": merchant_list}):
                name = doc.get("name", "").strip()
                mode = doc.get("mode", "").strip().upper()
                if name:
                    merchants_dict[name.lower()] = {
                        "name": name,
                        "mode": mode,
                        "status": "approved",
                        "updated_at": doc.get("updated_at")
                    }
        
        # 3. Changes to them that are waiting for approval
        if admin_collection is not None:
            for doc in admin_collection.find({"status": "pending", "list": merchant_list}):
                key = doc.get("merchant_name", "").strip().lower()
                if key in merchants_dict:
                    merchants_dict[key]["has_pending_update"] = True

        # 4. The brand each name belongs to, and what any other name of that brand has in it
        parts = brand_parts(card)
        for key, merchant in merchants_dict.items():
            merchant['mcc'] = mcc_map[merchant_list].get(key, [])
            if brand := resolve_mode_from_csv(merchant['name'], None, parts):
                merchant['brand'] = brand
        merchants_list = list(merchants_dict.values())
        for brand, mode in brands.items():
            if others := [part for part in parts if parts[part] == brand and part not in merchants_map[merchant_list]]:
                merchants_list.append({"name": "", "parts": others, "mode": mode, "mcc": [], "brand": brand})

        # Brands as the card's file lists them, and names from the bank's own statements first
        place = {brand: i for i, brand in enumerate(brands)}
        merchants_list.sort(key=lambda x: (place.get(x.get("brand"), len(place)), "parts" in x, x.get("seen_on", card["bank"]) != card["bank"], x["name"].lower()))

        return jsonify({
            "success": True,
            "merchants": merchants_list,
            "total": len(merchants_dict)
        })
    except Exception as e:
        return jsonify({"error": f"Error fetching merchants: {str(e)}"}), 500


class WrongStatement(Exception):
    """The PDF isn't a statement this site can check."""


def read_statement(text, chosen):
    """
    Returns the card a statement is for, and what's on it. That may not be the card chosen on the page.
    """
    card = chosen
    if is_hdfc_statement(text):
        if name := hdfc_card_name(text):
            card = next((known for known in CARDS.values() if known['name'] == name), None)
            if not card:
                raise WrongStatement(f"This is a statement for the {name}, which isn't on this site yet.")
        elif chosen['reader'] != 'hdfc':
            raise WrongStatement('This is an HDFC Bank statement. Choose your HDFC Bank card at the top of the page, then try again.')
    elif chosen['reader'] == 'hdfc':
        card = MAIN_CARD
    statement = READERS[card['reader']](text)
    if not statement['Transactions Details']:
        if statement.get('Complete'):
            raise WrongStatement('This statement has no purchases on it, so there is no cashback to check.')
        raise WrongStatement(f"No transactions found in this PDF. Is it a {chosen['name']} statement?")
    return card, statement


@app.route('/upload', methods=['POST'])
def upload_file():
    if 'file' not in request.files:
        return jsonify({'error': 'No file part'}), 400
    
    file = request.files['file']
    password = request.form.get('password', None)
    
    if file.filename == '':
        return jsonify({'error': 'No selected file'}), 400
    
    if file and allowed_file(file.filename):
        try:
            # Parse in memory, with password if provided, so statements never touch the disk or the logs
            pdf_text = read_pdf_as_string(BytesIO(file.read()), password)
            card, parsed_data = read_statement(pdf_text, chosen_card(request.form.get('card')))
            logger.info('Parsed a statement with %d transactions', len(parsed_data['Transactions Details']))
            
            return jsonify({
                'success': True,
                'card': card['id'],
                'data': parsed_data
            })
        except PasswordError as e:
            return jsonify({'error': str(e)}), 400
        except WrongStatement as e:
            return jsonify({'error': str(e)}), 422
        except Exception as e:
            return jsonify({'error': f'Error parsing PDF: {str(e)}'}), 500
    
    return jsonify({'error': 'Invalid file type. Please upload a PDF.'}), 400


def iso_date(text):
    """
    '05 Jan 27' as '2027-01-05'. Anything else is returned as it is.
    """
    try:
        return f"{datetime.strptime(text, '%d %b %y'):%Y-%m-%d}"
    except ValueError:
        return text


def pick(cell, values):
    """
    Excel formula for the value that goes with the mode in a cell: IF(E2="ON",0.05,IF(E2="OFF",0.01,0))
    """
    formula = '0'
    for mode, value in reversed(values.items()):
        formula = f'IF({cell}="{mode}",{value},{formula})'
    return formula


@app.route('/generate-excel', methods=['POST'])
def generate_excel():
    try:
        data = request.json
        card = chosen_card(data.get('card'))
        transactions = data.get('transactions', [])
        cashback = data.get('cashback', 0)
        payments = data.get('payments')  # HDFC Bank only: each cashback payment on the statement
        
        if not transactions:
            return jsonify({'error': 'No transactions provided'}), 400
        
        # Get month from first transaction
        first_txn = transactions[0]
        txn_date = first_txn.get('Transaction date', '')
        if txn_date:
            parts = txn_date.split()
            if len(parts) >= 2:
                month_label = parts[1]
            else:
                month_label = 'Unknown'
        else:
            month_label = 'Unknown'
        
        SHEET_NAME = "Transactions"
        
        headers = [
            "Date",
            "Merchant Name",
            "Amount",
            "Type",
            "Mode",
            "Cashback Expected",
            "Net Payment",
            "Done By"
        ]
        if payments is not None:
            headers.append("Cashback Paid")
        last_column = get_column_letter(len(headers))
        
        mode_named = {rate['name']: mode for mode, rate in card['rates'].items()}
        rows = []
        
        for txn in transactions:
            txn_date = txn.get('Transaction date', '')
            merchant = txn.get('Transaction Name', '')
            amount = float(txn.get('Amount', 0))
            txn_type = txn.get('Type', 'D')
            done_by = txn.get('done_by', 'User')
            display_mode = txn.get('mode', '')
            
            day = iso_date(txn_date)
            
            # Convert display mode (Online/Offline/Not Eligible) to internal mode (ON/OFF/NO)
            mode = mode_named.get(display_mode)
            
            # If mode is still None, try to resolve from CSV as fallback
            if not mode:
                mode = resolve_mode_from_csv(merchant, None, merchants_on(card)) or None

            paid = iso_date(txn.get('Cashback date') or '') or (NEXT_STATEMENT if txn.get('Waiting') and mode != 'NO' else '')
            
            # Credit -> negative
            if txn_type == 'C':
                amount = -abs(amount)
                txn_type = "Credit"
            else:
                amount = abs(amount)
                txn_type = "Debit"
            
            rows.append([
                day,
                merchant.strip(),
                amount,
                txn_type,
                mode,
                done_by,
                paid
            ])
        
        # Create Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = SHEET_NAME
        ws.append(headers)
        
        # Write Data
        for i, r in enumerate(rows, start=2):
            ws.cell(i, 1, r[0])
            ws.cell(i, 2, r[1])
            ws.cell(i, 3, r[2])
            ws.cell(i, 4, r[3])
            ws.cell(i, 5, r[4])
            
            # Cashback rule
            earning = {mode: rate for mode, rate in card['rates'].items() if rate['percent']}
            minimums = {mode: on_day(rate['minimum'], r[0]) for mode, rate in earning.items()}
            minimum = pick(f'E{i}', minimums) if len(set(minimums.values())) > 1 else next(iter(minimums.values()))
            cashback_rule = f"ABS(C{i})*{pick(f'E{i}', {mode: rate['percent'] / 100 for mode, rate in earning.items()})}"
            rounded = f'FLOOR({cashback_rule},1)' if card.get('whole_rupees') else f'ROUND({cashback_rule},2)'
            ws.cell(i, 6, f'=IF(ABS(C{i})<{minimum},0,{rounded}*SIGN(C{i}))')
            
            ws.cell(i, 7, f"=C{i}-F{i}")
            ws.cell(i, 8, r[5])
            if payments is not None:
                ws.cell(i, 9, r[6])
        
        # Create Table
        end_row = ws.max_row
        table = Table(displayName="TransactionTable", ref=f"A1:{last_column}{end_row}")
        style = TableStyleInfo(name="TableStyleMedium9", showRowStripes=True)
        table.tableStyleInfo = style
        ws.add_table(table)
        
        # Summary
        summary_row = end_row + 2
        
        ws.cell(summary_row, 2, "Total Transaction Amount")
        ws.cell(summary_row, 3, f"=SUM(C2:C{end_row})")
        
        def paid_total(earlier, percents=None):
            """
            Adds up the statement's cashback payments: those for the previous statement's purchases, or those for this one's.
            """
            chosen = [p for p in payments or [] if bool(p.get('Earlier')) == earlier and (percents is None or p['Percent'] in percents)]
            return round(sum(float(p['Amount']) * (1 if p['Type'] == 'C' else -1) for p in chosen), 2)

        def expected(paid=None):
            """
            Formula for what the purchases should earn, within the card's limits. paid narrows it to some of column I.
            """
            total = []
            for limit in card['limits']:
                most = on_day(limit['most'], max(str(r[0]) for r in rows))  # Dates look like 2026-04-01, so they compare as text
                if most is None:
                    return f'SUM(F2:F{end_row})'
                if paid != NEXT_STATEMENT:  # payments for the previous statement's purchases count towards this statement's limit
                    most = round(most - paid_total(True, {card['rates'][mode]['percent'] for mode in limit['rates']}), 2) if payments else most
                sums = [f'SUMIFS(F2:F{end_row},E2:E{end_row},"{mode}",I2:I{end_row},"{paid}")' if paid
                        else f'SUMIF(E2:E{end_row},"{mode}",F2:F{end_row})' for mode in limit['rates']]
                total.append(f'MIN({most},{"+".join(sums)})')
            return '+'.join(total)

        ws.cell(summary_row + 1, 2, "Total Cashback Expected")
        ws.cell(summary_row + 1, 3, f'={expected()}' if payments is None else f'={expected("<>" + NEXT_STATEMENT)}')
        if payments is not None:
            cashback = paid_total(False)
            ws.cell(summary_row + 4, 2, "Cashback On Next Statement")
            ws.cell(summary_row + 4, 3, f'={expected(NEXT_STATEMENT)}')
        
        ws.cell(summary_row + 2, 2, "Cashback Received")
        ws.cell(summary_row + 2, 3, cashback)
        
        ws.cell(summary_row + 3, 2, "Cashback Difference")
        ws.cell(summary_row + 3, 3, f"=C{summary_row + 1}-C{summary_row + 2}")
        
        # Payment Pending Per User
        users = sorted(set(r[5] for r in rows if r[5]))
        
        start_col = len(headers) + 2
        amounts = get_column_letter(start_col + 1)
        ws.cell(2, start_col, "Payment Pending From")
        
        for idx, user in enumerate(users, start=1):
            row = 2 + idx
            ws.cell(row, start_col, user)
            ws.cell(
                row,
                start_col + 1,
                f'=SUMIF(H2:H{end_row},"{user}",G2:G{end_row})'
            )
        
        # Totals & Reconciliation
        recon_start_row = 2 + len(users) + 2
        recon_col = start_col
        
        ws.cell(recon_start_row, recon_col, "Total Pending Payments")
        ws.cell(
            recon_start_row,
            recon_col + 1,
            f"=SUM({amounts}3:{amounts}{2 + len(users)})"
        )
        
        ws.cell(recon_start_row + 1, recon_col, "Cashback Received" if payments is None else "Cashback Received And Coming")
        ws.cell(
            recon_start_row + 1,
            recon_col + 1,
            f"=C{summary_row + 2}" + ('' if payments is None else f"+C{summary_row + 4}")
        )
        
        status_row = recon_start_row + 2
        if payments is not None:
            # The payments above assume every purchase earned its cashback. This is the part the card's limits cut off.
            ws.cell(status_row, recon_col, "Cashback Over The Limit")
            ws.cell(status_row, recon_col + 1, f"=SUM(F2:F{end_row})-C{summary_row + 1}-C{summary_row + 4}")
            status_row += 1

        ws.cell(status_row, recon_col, "Reconciliation Status")
        ws.cell(
            status_row,
            recon_col + 1,
            (
                f'=IF('
                f'ROUND(C{summary_row},2)=ROUND('
                f'SUM({amounts}{recon_start_row}:{amounts}{status_row - 1})'
                f',2),'
                f'"Everything adds up",'
                f'"Something is not adding up"'
                f')'
            )
        )
        
        # Save to BytesIO for in-memory download
        output = BytesIO()
        wb.save(output)
        output.seek(0)
        
        # Send file directly to browser
        return send_file(
            output,
            as_attachment=True,
            download_name='statement.xlsx',
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        
    except Exception as e:
        return jsonify({'error': f'Error generating Excel: {str(e)}'}), 500


@app.route('/save-merchant-changes', methods=['POST'])
def save_merchant_changes():
    """
    Save merchant changes for admin approval.
    """
    try:
        data = request.get_json(silent=True)
        changes = data.get('changes') if isinstance(data, dict) else None
        if not isinstance(changes, list) or len(changes) > MAX_CHANGES_PER_REQUEST:
            return jsonify({'error': 'Invalid request'}), 400
        card = chosen_card(data.get('card'))
        known_names = {*merchants_on(card), *card.get('brands', {})}
        
        # Anyone can call this, so only accept changes that make sense
        valid_changes = []
        for change in changes:
            if not isinstance(change, dict):
                continue
            merchant_name = str(change.get('merchant_name') or '').strip()
            mode = str(change.get('mode') or '').strip().upper()
            action_type = 'update' if change.get('action_type') == 'update' else 'new'
            mcc = str(change.get('mcc') or '').strip()
            if mcc and mcc not in MCC_CODES:
                continue
            # Hints for the admin, from the Contribute page: the listed merchant it looks like, and how the sender knew the rate
            hints = {'like': change.get('like'), 'rate_from': change.get('rate_from')}
            hints = {key: value for key, value in hints.items() if isinstance(value, str) and value in (known_names if key == 'like' else RATE_SOURCES)}
            if is_usable_pattern(merchant_name) and len(merchant_name) <= MAX_MERCHANT_NAME_LENGTH and mode in card['rates']:
                valid_changes.append((merchant_name, mode, action_type, mcc, card['list'], hints))
        if not valid_changes:
            return jsonify({'error': 'No valid merchant changes to save'}), 400
        if count_suggestions_since(datetime.utcnow() - timedelta(days=1)) + len(valid_changes) > MAX_SUGGESTIONS_PER_DAY:
            return jsonify({'error': 'This site has had all the suggestions it takes in a day. Please try again tomorrow.'}), 429
        
        saved_count = sum(save_merchant_for_approval(*change) for change in valid_changes)
        if saved_count == 0:
            return jsonify({'error': 'The merchant database is unavailable, so nothing was saved. Please try again later.'}), 503
        
        skipped = len(changes) - saved_count
        return jsonify({
            'success': True,
            'message': f'{saved_count} merchant changes saved for admin approval' + (f' ({skipped} could not be saved)' if skipped else '')
        })
    
    except Exception as e:
        return jsonify({'error': f'Error saving merchant changes: {str(e)}'}), 500


@app.route('/admin')
def admin_login():
    """
    Admin login page.
    """
    if 'admin_logged_in' in session:
        return redirect(url_for('admin_dashboard'))
    return render_template('admin_login.html')


@app.route('/admin/login', methods=['POST'])
def admin_authenticate():
    """
    Authenticate admin user.
    """
    if not ADMIN_PASSWORD:
        return render_template('admin_login.html', error='Admin login is off because ADMIN_PASSWORD is not set on the server'), 503
    password = request.form.get('password') or ''
    if hmac.compare_digest(password.encode(), ADMIN_PASSWORD.encode()):
        session['admin_logged_in'] = True
        return redirect(url_for('admin_dashboard'))
    else:
        return render_template('admin_login.html', error='Invalid password')


@app.route('/admin/dashboard')
def admin_dashboard():
    """
    Admin dashboard for approving merchant changes.
    """
    if 'admin_logged_in' not in session:
        return redirect(url_for('admin_login'))
    
    approvals = []
    card_with = {card['list']: card for card in reversed(CARDS.values())}  # the first card that uses each merchant list
    for doc in get_pending_approvals():
        name, mcc, sent = doc.get('merchant_name', ''), doc.get('mcc', ''), doc.get('submitted_at')
        card = card_with.get(doc.get('list'))
        if not card:
            continue
        approvals.append({
            'id': str(doc['_id']),
            'card': card['id'],
            'name': name,
            'mode': doc.get('mode', ''),
            'current': merchants_on(card).get(name),
            'kind': 'update' if doc.get('action_type') == 'update' else 'new',
            'mcc': mcc,
            'covers': MCC_CODES[mcc][0] if mcc in MCC_CODES else '',
            'like': doc.get('like', ''),
            'rate_from': doc.get('rate_from', ''),
            'times': 1 + doc.get('sent_again', 0),
            'by': doc.get('submitted_by') or '',
            'at': f'{sent:%Y-%m-%dT%H:%M:%S}Z' if isinstance(sent, datetime) else '',  # saved in UTC
        })
    return render_template('admin_dashboard.html', approvals=approvals, cards=CARDS)


@app.route('/admin/approve/<approval_id>', methods=['POST'])
def admin_approve(approval_id):
    """
    Approve a merchant change.
    """
    if 'admin_logged_in' not in session:
        return jsonify({'error': 'You are logged out. Log in again.'}), 401
    
    from bson import ObjectId
    if approve_merchant(ObjectId(approval_id)):
        load_merchants()
        return jsonify({'success': True, 'message': 'Merchant approved successfully'})
    else:
        return jsonify({'error': 'Failed to approve merchant'}), 500


@app.route('/admin/reject/<approval_id>', methods=['POST'])
def admin_reject(approval_id):
    """
    Reject a merchant change.
    """
    if 'admin_logged_in' not in session:
        return jsonify({'error': 'You are logged out. Log in again.'}), 401
    
    from bson import ObjectId
    if reject_merchant(ObjectId(approval_id)):
        return jsonify({'success': True, 'message': 'Merchant rejected successfully'})
    else:
        return jsonify({'error': 'Failed to reject merchant'}), 500


@app.route('/admin/bulk-action', methods=['POST'])
def admin_bulk_action():
    """
    Perform bulk approve or reject on multiple approvals.
    """
    if 'admin_logged_in' not in session:
        return jsonify({'error': 'You are logged out. Log in again.'}), 401
    
    data = request.get_json() or {}
    approval_ids = data.get('ids', [])
    action = data.get('action')  # 'approve' or 'reject'
    
    if not approval_ids or action not in ['approve', 'reject']:
        return jsonify({'error': 'Invalid request parameters'}), 400
    
    from bson import ObjectId
    decide = approve_merchant if action == 'approve' else reject_merchant
    failed = [aid for aid in approval_ids if not (ObjectId.is_valid(aid) and decide(ObjectId(aid)))]
    if action == 'approve' and len(failed) < len(approval_ids):
        load_merchants()
    return jsonify({'success': True, 'failed': failed})


@app.route('/admin/logout')
def admin_logout():
    """
    Logout admin user.
    """
    session.pop('admin_logged_in', None)
    return redirect(url_for('admin_login'))


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    debug = os.environ.get('FLASK_DEBUG', 'false').lower() == 'true'
    app.run(host='0.0.0.0', port=port, debug=debug)
