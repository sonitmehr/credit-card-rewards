from flask import Flask, request, jsonify, render_template, send_file, session, redirect, url_for
import csv
import gzip
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
from datetime import datetime
from functools import lru_cache
from urllib.parse import urljoin
from openpyxl import Workbook
from openpyxl.worksheet.table import Table, TableStyleInfo
from io import BytesIO
from helpers.utils import PasswordError, read_pdf_as_string, resolve_mode_from_csv, parse_statement, load_merchants_csv, get_mode_for_merchant, convert_display_mode_to_internal, is_usable_pattern
try:
    from config import (
        get_merchants_from_db, get_mccs_from_db, save_merchant_for_approval, get_pending_approvals,
        approve_merchant, reject_merchant, initialize_merchants_from_csv, ADMIN_PASSWORD
    )
    print("Using cloud MongoDB configuration")
except Exception as e:
    print(f"Cloud MongoDB config failed: {e}")
    print("Falling back to local MongoDB configuration")
    from config_local import (
        get_merchants_from_db, get_mccs_from_db, save_merchant_for_approval, get_pending_approvals,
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

# True on Google Cloud and Render, where the site is always HTTPS
IS_HOSTED = bool(os.environ.get('K_SERVICE') or os.environ.get('RENDER')) and not os.environ.get('FUNCTIONS_EMULATOR')

# Configuration
ALLOWED_EXTENSIONS = {'pdf'}
VALID_MODES = {'ON', 'OFF', 'NO'}
MAX_CHANGES_PER_REQUEST = 200
MAX_MERCHANT_NAME_LENGTH = 120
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


def load_json(filename):
    with open(os.path.join(app.static_folder, 'data', filename), encoding='utf-8') as f:
        return json.load(f)


# Reference data shipped with the app: what each MCC means, and what the card pays
MCC_CODES = load_json('mcc-codes.json')
CARD = load_json('sbi-cashback.json')
app.jinja_env.globals.update(card=CARD, site_url=SITE_URL)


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
    (Re)load the approved merchants and their known MCCs.
    """
    global merchants_map, mcc_map
    merchants_map = get_merchants_from_db()
    mcc_map = {name: list(codes) for name, codes in REPORTED_MCCS.items()}
    for name, codes in get_mccs_from_db().items():
        mcc_map[name.lower()] = sorted({*mcc_map.get(name.lower(), []), *codes})


load_merchants()


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


@app.route('/')
def index():
    return render_template('index.html', merchant_count=len(merchants_map))


@app.route('/get-merchants-map')
def get_merchants_map():
    """
    Return the merchants mapping for prefilling modes in the UI, and the MCCs known for each merchant.
    """
    if not merchants_map:
        load_merchants()  # the database was out of reach when the app started
    return jsonify({'merchants_map': merchants_map, 'mcc_map': mcc_map})


@app.route('/api/merchants/all')
def api_get_all_merchants():
    """
    Return all merchants (both approved in DB and pending in admin approvals)
    for the searchable merchant directory and modification system.
    """
    try:
        from config import merchants_collection, admin_collection
        
        merchants_dict = {}
        
        # 1. Approved merchants from database
        if merchants_collection is not None:
            for doc in merchants_collection.find():
                name = doc.get("name", "").strip()
                mode = doc.get("mode", "").strip().upper()
                if name:
                    merchants_dict[name.lower()] = {
                        "name": name,
                        "mode": mode,
                        "status": "approved",
                        "updated_at": doc.get("updated_at")
                    }
        
        # Fallback to in-memory/csv map if merchants_collection has no data
        if not merchants_dict and merchants_map:
            for name, mode in merchants_map.items():
                merchants_dict[name.lower()] = {
                    "name": name,
                    "mode": mode.upper(),
                    "status": "approved"
                }

        # 2. Pending approvals
        if admin_collection is not None:
            for doc in admin_collection.find({"status": "pending"}):
                name = doc.get("merchant_name", "").strip()
                mode = doc.get("mode", "").strip().upper()
                action_type = doc.get("action_type", "new")
                if name:
                    key = name.lower()
                    if key in merchants_dict:
                        # Existing approved merchant with a pending modification
                        merchants_dict[key]["pending_mode"] = mode
                        merchants_dict[key]["has_pending_update"] = True
                    else:
                        # Brand new merchant pending initial approval
                        merchants_dict[key] = {
                            "name": name,
                            "mode": mode,
                            "status": "pending",
                            "action_type": action_type,
                            "submitted_at": doc.get("submitted_at")
                        }

        for key, merchant in merchants_dict.items():
            merchant['mcc'] = mcc_map.get(key, [])
        merchants_list = list(merchants_dict.values())
        merchants_list.sort(key=lambda x: x["name"].lower())

        return jsonify({
            "success": True,
            "merchants": merchants_list,
            "total": len(merchants_list)
        })
    except Exception as e:
        return jsonify({"error": f"Error fetching merchants: {str(e)}"}), 500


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
            parsed_data = parse_statement(pdf_text)
            logger.info('Parsed a statement with %d transactions', len(parsed_data['Transactions Details']))
            if not parsed_data['Transactions Details']:
                return jsonify({'error': f"No transactions found in this PDF. Is it a {CARD['name']} statement?"}), 422
            
            return jsonify({
                'success': True,
                'data': parsed_data
            })
        except PasswordError as e:
            return jsonify({'error': str(e)}), 400
        except Exception as e:
            return jsonify({'error': f'Error parsing PDF: {str(e)}'}), 500
    
    return jsonify({'error': 'Invalid file type. Please upload a PDF.'}), 400


@app.route('/generate-excel', methods=['POST'])
def generate_excel():
    try:
        data = request.json
        transactions = data.get('transactions', [])
        cashback = data.get('cashback', 0)
        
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
        
        month_map = {
            "Jan": "01", "Feb": "02", "Mar": "03",
            "Apr": "04", "May": "05", "Jun": "06",
            "Jul": "07", "Aug": "08", "Sep": "09",
            "Oct": "10", "Nov": "11", "Dec": "12"
        }
        
        rows = []
        
        for txn in transactions:
            txn_date = txn.get('Transaction date', '')
            merchant = txn.get('Transaction Name', '')
            amount = float(txn.get('Amount', 0))
            txn_type = txn.get('Type', 'D')
            done_by = txn.get('done_by', 'User')
            display_mode = txn.get('mode', '')
            
            # Parse date
            parts = txn_date.split()
            if len(parts) >= 3:
                day, month, year = parts[0], parts[1], parts[2]
                date = f"20{year[-2:]}-{month_map.get(month, '01')}-{day}"
            else:
                date = txn_date
            
            # Convert display mode (Online/Offline/Not Eligible) to internal mode (ON/OFF/NO)
            mode = convert_display_mode_to_internal(display_mode) if display_mode else None
            
            # If mode is still None, try to resolve from CSV as fallback
            if not mode:
                mode = resolve_mode_from_csv(merchant, None, merchants_map)
            
            # Credit -> negative
            if txn_type == 'C':
                amount = -abs(amount)
                txn_type = "Credit"
            else:
                amount = abs(amount)
                txn_type = "Debit"
            
            rows.append([
                date,
                merchant.strip(),
                amount,
                txn_type,
                mode,
                done_by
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
            ws.cell(
                i, 6,
                (
                    f'=IF(ABS(C{i})<{CARD["minimum"]},0,'
                    f'FLOOR('
                    f'ABS(C{i})*IF(E{i}="ON",{CARD["rates"]["ON"] / 100},IF(E{i}="OFF",{CARD["rates"]["OFF"] / 100},0)),'
                    f'1'
                    f')*SIGN(C{i})'
                    f')'
                )
            )
            
            ws.cell(i, 7, f"=C{i}-F{i}")
            ws.cell(i, 8, r[5])
        
        # Create Table
        end_row = ws.max_row
        table = Table(displayName="TransactionTable", ref=f"A1:H{end_row}")
        style = TableStyleInfo(name="TableStyleMedium9", showRowStripes=True)
        table.tableStyleInfo = style
        ws.add_table(table)
        
        # Summary
        summary_row = end_row + 2
        
        ws.cell(summary_row, 2, "Total Transaction Amount")
        ws.cell(summary_row, 3, f"=SUM(C2:C{end_row})")
        
        ws.cell(summary_row + 1, 2, "Total Cashback Expected")
        # The card pays up to a set amount for each mode per statement. Dates look like 2026-04-01, so they compare as text.
        caps = CARD['caps']
        if max(str(r[0]) for r in rows) >= caps['from']:
            expected = '+'.join(f'MIN({caps[mode]},SUMIF(E2:E{end_row},"{mode}",F2:F{end_row}))' for mode in ('ON', 'OFF'))
        else:
            expected = f'SUM(F2:F{end_row})'
        ws.cell(summary_row + 1, 3, f'={expected}')
        
        ws.cell(summary_row + 2, 2, "Cashback Received")
        ws.cell(summary_row + 2, 3, cashback)
        
        ws.cell(summary_row + 3, 2, "Cashback Difference")
        ws.cell(summary_row + 3, 3, f"=C{summary_row + 1}-C{summary_row + 2}")
        
        # Payment Pending Per User
        users = sorted(set(r[5] for r in rows if r[5]))
        
        start_col = 10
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
            f"=SUM(K3:K{2 + len(users)})"
        )
        
        ws.cell(recon_start_row + 1, recon_col, "Cashback Received")
        ws.cell(
            recon_start_row + 1,
            recon_col + 1,
            f"=C{summary_row + 2}"
        )
        
        ws.cell(recon_start_row + 2, recon_col, "Reconciliation Status")
        ws.cell(
            recon_start_row + 2,
            recon_col + 1,
            (
                f'=IF('
                f'C{summary_row}=('
                f'K{recon_start_row}+K{recon_start_row + 1}'
                f'),'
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
        user_ip = request.remote_addr
        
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
            if is_usable_pattern(merchant_name) and len(merchant_name) <= MAX_MERCHANT_NAME_LENGTH and mode in VALID_MODES:
                valid_changes.append((merchant_name, mode, action_type, user_ip, mcc))
        if not valid_changes:
            return jsonify({'error': 'No valid merchant changes to save'}), 400
        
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
    for doc in get_pending_approvals():
        name, mcc, sent = doc.get('merchant_name', ''), doc.get('mcc', ''), doc.get('submitted_at')
        approvals.append({
            'id': str(doc['_id']),
            'name': name,
            'mode': doc.get('mode', ''),
            'current': merchants_map.get(name),
            'kind': 'update' if doc.get('action_type') == 'update' else 'new',
            'mcc': mcc,
            'covers': MCC_CODES[mcc][0] if mcc in MCC_CODES else '',
            'by': doc.get('submitted_by') or '',
            'at': f'{sent:%Y-%m-%dT%H:%M:%S}Z' if isinstance(sent, datetime) else '',  # saved in UTC
        })
    return render_template('admin_dashboard.html', approvals=approvals)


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
