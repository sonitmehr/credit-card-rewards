"""
Checks for bugs this app has had before.
Run from the project root: pip install -r requirements-dev.txt, then pytest
Uses an in-memory database, so the real one is never touched.
"""
import gzip
import io
import os
import re
import struct
import sys
from datetime import datetime

import mongomock
import openpyxl
import pymongo
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, 'web'), ROOT]


@pytest.fixture
def load_app(monkeypatch):
    """Returns a function that starts a fresh copy of the app with the given settings."""
    def load(database=True, prefix='', password='test-password', site_url=''):
        client = mongomock.MongoClient()
        monkeypatch.setattr(pymongo, 'MongoClient', lambda *args, **kwargs: client)
        monkeypatch.setenv('MONGODB_URI', 'mongodb://test.invalid' if database else '')
        monkeypatch.setenv('DATABASE_NAME', 'test')
        monkeypatch.setenv('ADMIN_PASSWORD', password)
        monkeypatch.setenv('SECRET_KEY', 'test-key')
        monkeypatch.setenv('URL_PREFIX', prefix)
        monkeypatch.setenv('SITE_URL', site_url)
        for name in ('app', 'config', 'sync_excel_merchants', 'cleanup_db'):
            sys.modules.pop(name, None)
        import app
        return app, client['test']
    return load


def save(client, name, mode):
    return client.post('/save-merchant-changes', json={'changes': [{'merchant_name': name, 'mode': mode}]})


def test_rows_after_the_statement_date_keep_their_own_date():
    from helpers.utils import parse_statement
    text = 'Statement dated 22 Feb 26\n07 Feb 26 MEESHO BANGALORE IN 125.00 C\n08 Feb 26 SWIGGY IN 1,250.50 D\n'
    rows = parse_statement(text)['Transactions Details']
    assert [(r['Transaction date'], r['Transaction Name'], r['Amount'], r['Type']) for r in rows] == [
        ('07 Feb 26', 'MEESHO BANGALORE IN', '125.00', 'C'),
        ('08 Feb 26', 'SWIGGY IN', '1250.50', 'D'),
    ]


def test_excel_uses_the_year_on_the_statement(load_app):
    app, _ = load_app()
    rows = [{'Transaction date': date, 'Transaction Name': 'SWIGGY IN', 'Amount': '500', 'Type': 'D', 'mode': 'Online'}
            for date in ('28 Dec 26', '05 Jan 27')]
    response = app.app.test_client().post('/generate-excel', json={'transactions': rows, 'cashback': '50'})
    sheet = openpyxl.load_workbook(io.BytesIO(response.data)).active
    assert [sheet['A2'].value, sheet['A3'].value] == ['2026-12-28', '2027-01-05']


@pytest.mark.parametrize('date, formula', [
    ('31 Mar 26', '=SUM(F2:F2)'),
    ('01 Apr 26', '=MIN(2000,SUMIF(E2:E2,"ON",F2:F2))+MIN(2000,SUMIF(E2:E2,"OFF",F2:F2))'),
])
def test_excel_applies_the_cashback_limit_from_april_2026(load_app, date, formula):
    app, _ = load_app()
    rows = [{'Transaction date': date, 'Transaction Name': 'SWIGGY IN', 'Amount': '50000', 'Type': 'D', 'mode': 'Online'}]
    response = app.app.test_client().post('/generate-excel', json={'transactions': rows, 'cashback': '2000'})
    sheet = openpyxl.load_workbook(io.BytesIO(response.data)).active
    assert sheet['F2'].value == '=IF(ABS(C2)<100,0,FLOOR(ABS(C2)*IF(E2="ON",0.05,IF(E2="OFF",0.01,0)),1)*SIGN(C2))'
    assert [sheet.cell(cell.row, 3).value for cell in sheet['B'] if cell.value == 'Total Cashback Expected'] == [formula]


def test_uploading_a_statement(load_app):
    app, _ = load_app()

    def upload(password):
        with open(os.path.join(ROOT, 'tests', 'sample-statement.pdf'), 'rb') as pdf:
            return app.app.test_client().post('/upload', data={'file': (pdf, 'statement.pdf'), 'password': password})

    assert 'Enter its password' in upload('').json['error']
    assert "didn't open" in upload('wrong').json['error']
    statement = upload('demo1234').json['data']
    assert statement['Cashback amount'] == '1537', 'printed as 1,537'
    assert len(statement['Transactions Details']) == 25


def test_a_pdf_that_is_not_a_statement_is_refused(load_app, monkeypatch):
    app, _ = load_app()
    monkeypatch.setattr(app, 'read_pdf_as_string', lambda *args: 'An electricity bill')
    response = app.app.test_client().post('/upload', data={'file': (io.BytesIO(b''), 'bill.pdf')})
    assert response.status_code == 422
    assert 'No transactions' in response.json['error']


def test_the_most_specific_merchant_wins():
    from helpers.utils import resolve_mode_from_csv
    merchants = {'-': 'NO', 'w': 'NO', 'RELIANCE': 'NO', 'RELIANCE DIGITAL': 'ON'}
    assert resolve_mode_from_csv('RELIANCE DIGITAL MUMBAI IN', None, merchants) == 'ON'
    assert resolve_mode_from_csv('RELIANCE FRESH IN', None, merchants) == 'NO'
    assert resolve_mode_from_csv('WOW-SHOP IN', None, merchants) is None


def test_extra_spaces_in_a_merchant_name_are_ignored():
    from helpers.utils import resolve_mode_from_csv
    merchants = {'FLIPKART               BANGLORE      IN': 'ON', 'PAYTM                  NOIDA         IN': 'ON', 'PAYTM NOIDA IN': 'NO'}
    assert resolve_mode_from_csv('Flipkart Banglore IN', None, merchants) == 'ON'
    assert resolve_mode_from_csv('PAYTM NOIDA IN', None, merchants) == 'NO'


def test_a_failed_save_is_not_reported_as_success(load_app):
    app, _ = load_app(database=False)
    response = save(app.app.test_client(), 'SWIGGY IN', 'ON')
    assert response.status_code == 503
    assert 'success' not in response.json


@pytest.mark.parametrize('name, mode', [('-', 'ON'), ('SWIGGY IN', 'FREE'), ('A' * 500, 'ON')])
def test_junk_changes_are_refused(load_app, name, mode):
    app, db = load_app()
    assert save(app.app.test_client(), name, mode).status_code == 400
    assert db.admin_approvals.count_documents({}) == 0


def test_admin_login_needs_a_password_set_on_the_server(load_app):
    app, _ = load_app(password='')
    assert app.app.test_client().post('/admin/login', data={'password': ''}).status_code == 503
    app, _ = load_app(password='right')
    client = app.app.test_client()
    assert 'Invalid password' in client.post('/admin/login', data={'password': 'wrong'}).text
    assert client.post('/admin/login', data={'password': 'right'}).status_code == 302


def test_an_approved_correction_takes_effect(load_app):
    app, db = load_app()
    client = app.app.test_client()
    client.post('/admin/login', data={'password': 'test-password'})
    save(client, 'PTM*MEESHO BANGALORE IN', 'OFF')  # merchants.csv already has MEESHO BANGALORE IN as ON
    url = f"/admin/approve/{db.admin_approvals.find_one()['_id']}"
    assert client.get(url).status_code == 405, 'a plain link must not be able to approve anything'
    assert app.app.test_client().post(url).status_code == 401
    assert client.post(url).json['success']
    assert app.resolve_mode_from_csv('PTM*MEESHO BANGALORE IN', None, app.merchants_map) == 'OFF'


def test_a_suggested_mcc_is_reviewed_and_then_shown(load_app):
    app, db = load_app()
    client = app.app.test_client()
    client.post('/admin/login', data={'password': 'test-password'})

    def suggest(mcc):
        return client.post('/save-merchant-changes', json={'changes': [{'merchant_name': 'NEW CAFE IN', 'mode': 'OFF', 'mcc': mcc}]})

    assert suggest('0000').status_code == 400, 'not a real code'
    assert suggest('5814').json['success']
    assert 'Fast food restaurants' in client.get('/admin/dashboard').text
    waiting = str(db.admin_approvals.find_one()['_id'])
    reply = client.post('/admin/bulk-action', json={'ids': [waiting, 'not-an-id'], 'action': 'approve'})
    assert reply.json['failed'] == ['not-an-id']
    assert client.get('/get-merchants-map').json['mcc_map']['new cafe in'] == ['5814']
    assert [m['mcc'] for m in client.get('/api/merchants/all').json['merchants'] if m['name'] == 'NEW CAFE IN'] == [['5814']]


def test_every_mcc_in_our_data_is_a_real_code(load_app):
    app, _ = load_app()
    excluded = [code for group in app.CARD['excluded'] for code in group['codes']]
    reported = [code for codes in app.REPORTED_MCCS.values() for code in codes]
    assert len(excluded) == len(set(excluded))
    assert {*excluded, *reported} <= app.MCC_CODES.keys()
    assert all(re.fullmatch(r'\d{4}', code) and covers for code, (covers, *_) in app.MCC_CODES.items())


def test_rejected_sync_changes_are_not_proposed_again(load_app):
    _, db = load_app()
    import cleanup_db
    import sync_excel_merchants
    assert sync_excel_merchants.sync_with_mongodb({'NEW SHOP IN': 'ON'}) == 1
    db.admin_approvals.update_many({}, {'$set': {'status': 'rejected'}})
    cleanup_db.cleanup_rejected_approvals()
    assert sync_excel_merchants.sync_with_mongodb({'NEW SHOP IN': 'ON'}) == 0


def test_sync_uses_the_newest_report_of_a_merchant(load_app, tmp_path):
    load_app()
    import sync_excel_merchants
    book = openpyxl.Workbook()
    book.active.title = 'SBI Cashback'
    for row in (['Merchant name on statement', 'Cashback received', 'Date', 'Last Tried Date'],
                ['SHOP MUMBAI IN', 0, datetime(2024, 5, 1), '7-Sept-2025,\n1-Jan-26'],
                ['Shop Mumbai IN', 0.05, datetime(2025, 11, 12), None]):
        book.active.append(row)
    book.save(tmp_path / 'sheet.xlsx')
    assert sync_excel_merchants.parse_merchants_from_excel(str(tmp_path / 'sheet.xlsx')) == {'SHOP MUMBAI IN': 'NO'}


@pytest.mark.parametrize('count', [9, 201])
def test_sync_submits_nothing_from_a_damaged_sheet(load_app, monkeypatch, count):
    monkeypatch.setenv('MIN_MERCHANTS', '10')
    _, db = load_app()
    db.merchants.insert_one({'name': 'SWIGGY', 'mode': 'ON'})
    import sync_excel_merchants
    monkeypatch.setattr(sync_excel_merchants, 'parse_merchants_from_excel', lambda *args: {f'SHOP {n} IN': 'ON' for n in range(count)})
    with pytest.raises(SystemExit):
        sync_excel_merchants.main()
    assert db.admin_approvals.count_documents({}) == 0


def test_works_under_a_path(load_app):
    app, _ = load_app(prefix='/credit-card-rewards')
    client = app.app.test_client()
    assert 'const BASE = "/credit-card-rewards";' in client.get('/credit-card-rewards').text
    login = client.post('/credit-card-rewards/admin/login', data={'password': 'test-password'})
    assert login.headers['Location'] == '/credit-card-rewards/admin/dashboard'
    assert login.headers['Set-Cookie'].startswith('__session=')
    assert 'Path=/credit-card-rewards' in login.headers['Set-Cookie']
    assert client.get('/credit-card-rewards/admin/dashboard').status_code == 200


def test_free_addresses_forward_to_the_real_one(load_app):
    app, _ = load_app(prefix='/credit-card-rewards', site_url='https://cards.example.com/credit-card-rewards')

    def visit(host, path='', accept='text/html,*/*;q=0.8'):
        response = app.app.test_client().get('/credit-card-rewards' + path, headers={'X-Forwarded-Host': host, 'Accept': accept})
        return response.headers.get('Location') if response.status_code == 301 else response.status_code

    assert visit('my-project.web.app') == 'https://cards.example.com/credit-card-rewards'
    assert visit('my-project.firebaseapp.com', '/admin?from=mail') == 'https://cards.example.com/credit-card-rewards/admin?from=mail'
    assert visit('cards.example.com') == 200  # forwarding from here would never end
    assert visit('my-project--try-this-1a2b.web.app') == 200
    assert visit('my-project.web.app', '/get-merchants-map', '*/*') == 200  # a page already open there keeps working


def test_shared_links_show_a_picture(load_app):
    app, _ = load_app(prefix='/credit-card-rewards', site_url='https://cards.example.com/credit-card-rewards')
    client = app.app.test_client()
    image = re.search(r'<meta property="og:image" content="([^"]+)">', client.get('/credit-card-rewards').text)[1]
    assert image.startswith('https://cards.example.com/credit-card-rewards/static/preview.png?v=')
    picture = client.get(image.removeprefix('https://cards.example.com')).data
    assert struct.unpack('>II', picture[16:24]) == (1200, 630)  # the size we tell other sites
    assert 'og:image' not in load_app()[0].app.test_client().get('/').text  # no address to give when run locally


def test_page_files_can_be_cached_because_their_address_changes_with_them(load_app):
    app, _ = load_app(prefix='/credit-card-rewards')
    client = app.app.test_client()
    page = client.get('/credit-card-rewards').text
    for name in ('app.css', 'app.js', 'data/mcc-codes.json'):
        address = re.search(rf'/credit-card-rewards/static/{re.escape(name)}\?v=\w+', page).group()
        response = client.get(address)
        assert response.status_code == 200
        assert response.cache_control.public and response.cache_control.max_age > 30 * 24 * 3600
        small = client.get(address, headers={'Accept-Encoding': 'gzip'})
        assert len(small.data) < len(response.data) / 2
        assert gzip.decompress(small.data) == response.data
        assert client.get(address, headers={'Accept-Encoding': 'gzip', 'If-None-Match': small.headers['ETag']}).status_code == 304
