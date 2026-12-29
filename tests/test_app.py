"""
Checks for bugs this app has had before.
Run from the project root: pip install -r requirements-dev.txt, then pytest
Uses an in-memory database, so the real one is never touched.
"""
import gzip
import io
import json
import os
import re
import struct
from datetime import datetime

import openpyxl
import pytest

from conftest import ROOT

# A made-up statement, as pdfplumber reads HDFC Bank's real ones
with open(os.path.join(ROOT, 'tests', 'hdfc-statement.txt'), encoding='utf-8') as f:
    HDFC_STATEMENT = f.read()

# The layout HDFC used until July 2025, and still uses for duplicates
OLDER_HDFC_STATEMENT = '''Name : Asha Rao Statement for HDFC Bank Credit Card
0 Address : 1 Sample Street, Statement Date:12/07/2025 AAN : 0000000000000000000
Payment Due Date Total Dues Minimum Amount Due
In case you wish to update the personal details,please write a letter to 01/08/2025 885.00 210.00
Balance Credits Debits Charges
512.40 540.40 913.00 0.00 885.00
13/06/2025 10% Swiggy Cashback (Ref# ST000000000000000000000) 28.40Cr
20/06/2025 CC PAYMENT 0000000 PayZapp (Ref# 0000000) 512.00 Cr
25/06/2025 PYU*Swiggy Food Bangalore 913.00
'''


def save(client, name, mode, card=None):
    return client.post('/save-merchant-changes', json={'card': card, 'changes': [{'merchant_name': name, 'mode': mode}]})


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
    assert app.resolve_mode_from_csv('PTM*MEESHO BANGALORE IN', None, client.get('/get-merchants-map').json['merchants_map']) == 'OFF'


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
    for card in app.CARDS.values():
        excluded = [code for group in card.get('excluded', []) for code in group['codes']]
        selected = {code for group in card.get('selected', []) for code in group['codes']}
        assert len(excluded) == len(set(excluded))
        assert {*excluded, *selected} <= app.MCC_CODES.keys()
        assert not selected & {*excluded}, 'a code either earns nothing or can earn the best rate'
    assert {code for codes in app.REPORTED_MCCS.values() for code in codes} <= app.MCC_CODES.keys()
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


# ---------- More than one card ----------

def test_every_card_has_a_page_with_links_to_the_others(load_app):
    app, _ = load_app(prefix='/credit-card-rewards', site_url='https://cards.example.com/credit-card-rewards')
    client = app.app.test_client()
    pages = {'sbi-cashback': '/credit-card-rewards/', 'hdfc-swiggy': '/credit-card-rewards/hdfc-swiggy', 'hdfc-swiggy-ornge': '/credit-card-rewards/hdfc-swiggy-ornge'}
    assert list(app.CARDS) == list(pages)
    for card_id, address in pages.items():
        page = client.get(address)
        assert page.status_code == 200
        assert app.CARDS[card_id]['name'] in re.search('<title>(.*)</title>', page.text)[1]
        assert set(re.findall(r'<a href="([^"#]+)" data-card', page.text)) == {*pages.values()} - {address}
        assert f'<link rel="canonical" href="https://cards.example.com{address.rstrip("/")}">' in page.text
        assert ('og:image' in page.text) == (card_id == 'sbi-cashback'), 'the picture is of the main card'
        assert list(json.loads(re.search('const CARD = (.*);', page.text)[1])['rates']) == list(app.CARDS[card_id]['rates']), 'choices go from high to low'
    assert client.get('/credit-card-rewards/hdfc-swiggy/').status_code == 200
    assert client.get('/credit-card-rewards/sbi-cashback').status_code == 200, 'a redirect from here would leave the site'
    assert client.get('/credit-card-rewards/no-such-card').status_code == 404


def test_card_files_have_everything_the_site_needs(load_app):
    app, _ = load_app()
    assert len({card['name'] for card in app.CARDS.values()}) == len(app.CARDS)
    for card in app.CARDS.values():
        paying = {mode for mode, rate in card['rates'].items() if rate['percent']}
        assert card['reader'] in app.READERS
        assert re.fullmatch('#[0-9a-f]{6}', card['color'])
        assert card['short'] and card['bank'] and card['search']
        assert len({rate['name'] for rate in card['rates'].values()}) == len(card['rates']), 'saved files tell rates apart by name'
        assert card['rates']['NO']['percent'] == 0
        assert all(card['rates'][mode]['where'] and app.on_day(card['rates'][mode]['minimum']) for mode in paying)
        assert sorted(mode for limit in card['limits'] for mode in limit['rates']) == sorted(paying), 'every rate counts towards one limit'
        for limit in card['limits']:
            assert limit['name'] and app.on_day(limit['most'])
            assert len({card['rates'][mode]['percent'] for mode in limit['rates']}) == 1
        assert set(app.merchants_on(card).values()) <= {*card['rates'], ''}
        for brand, earns in card.get('brands', {}).items():
            assert set([earns] if isinstance(earns, str) else earns) <= card['rates'].keys()
            assert any(row['Brand'] == brand and not row['Seen on'] for row in app.NAMES[card['reader']]), 'something has to give the brand away'
        if 'excluded' in card:
            assert card['also_excluded'] and card['checked'] and card['sources']
        if 'selected' in card:
            assert 'excluded' in card and len(card['always']) > 1


def test_only_cards_with_a_list_of_mccs_have_an_mcc_search(load_app):
    app, _ = load_app()
    for card_id, card in app.CARDS.items():
        page = app.app.test_client().get(f'/{card_id}').text
        groups = card.get('excluded', []) + card.get('selected', [])
        assert re.findall(r'data-code="(\d+)"', page) == [code for group in groups for code in group['codes']]
        assert ('or MCC earns' in page) == bool(groups)
        assert all(name in page for group in groups for name in (group['category'], *group.get('sites', [])))
    assert not app.CARDS['hdfc-swiggy'].get('excluded'), 'its own terms are not the same as those for Ornge'


def test_a_rule_that_changed_depends_on_the_day(load_app):
    app, _ = load_app()
    rule = app.CARDS['hdfc-swiggy']['rates']['SWIGGY']['minimum']
    assert [app.on_day(rule, day) for day in ('2023-06-30', '2026-04-20', '2026-04-21', '2027-01-01')] == [None, 100, 249, 249]
    assert app.on_day(100, '2026-04-21') == 100


def test_each_merchant_list_is_separate(load_app):
    app, db = load_app()
    client = app.app.test_client()
    client.post('/admin/login', data={'password': 'test-password'})

    def listed(card):
        merchants = client.get(f'/api/merchants/all?card={card}').json['merchants']
        return {merchant['name']: merchant['mode'] for merchant in merchants}

    db.merchants.insert_one({'name': 'FLIPKART', 'mode': 'ON', 'status': 'approved'})  # on the SBI list, which has no name
    assert save(client, 'FLIPKART', 'SWIGGY').status_code == 400, 'not a rate of the SBI card'
    assert save(client, 'FLIPKART', 'OFF', 'hdfc-swiggy').json['success']
    assert 'FLIPKART' not in listed('hdfc-swiggy'), 'waiting for review'
    assert listed('sbi-cashback')['FLIPKART'] == 'ON'
    assert '"card": "hdfc-swiggy"' in client.get('/admin/dashboard').text

    client.post(f"/admin/approve/{db.admin_approvals.find_one()['_id']}")
    assert sorted((doc.get('list'), doc['mode']) for doc in db.merchants.find({'name': 'FLIPKART'}) if doc.get('list')) == [('hdfc-swiggy', 'OFF')]
    assert db.merchants.find_one({'name': 'FLIPKART', 'list': None})['mode'] == 'ON'
    for card, mode in (('hdfc-swiggy', 'OFF'), ('hdfc-swiggy-ornge', 'ON'), ('sbi-cashback', 'ON')):
        assert client.get(f'/get-merchants-map?card={card}').json['merchants_map']['FLIPKART'] == mode
    assert listed('hdfc-swiggy')['FLIPKART'] == 'OFF'
    assert 'PYU*Swiggy FoodBangalore' in listed('hdfc-swiggy') and 'PYU*Swiggy FoodBangalore' not in listed('sbi-cashback')


def test_names_on_hdfc_statements(load_app):
    app, _ = load_app()
    names = [row for row in app.NAMES['hdfc'] if row['Seen on']]
    parts = {row['Merchant Name']: row['Brand'] for row in app.NAMES['hdfc'] if not row['Seen on']}
    assert {row['Seen on'] for row in names} == {'HDFC Bank', 'SBI Card'}
    assert len({row['Merchant Name'].lower() for row in names}) == len(names), 'none is there twice'
    on_hdfc = [''.join(row['Merchant Name'].lower().split()) for row in names if row['Seen on'] == 'HDFC Bank']
    assert len(set(on_hdfc)) == len(on_hdfc), 'older statements only differ in the space before the city'
    for row in names:
        assert app.resolve_mode_from_csv(row['Merchant Name'], None, parts) == row['Brand'], 'a new way to print it would be recognised'
        assert len(row['Merchant Name']) <= (22 + 13 if row['Seen on'] == 'HDFC Bank' else 22), 'HDFC cuts names after 22 characters'
    assert {row['Brand'] for row in names} | {'Ajio', 'Hotstar', 'Netflix'} == set(app.CARDS['hdfc-swiggy-ornge']['brands'])


def test_the_lookup_lists_every_name_under_its_brand(load_app):
    app, db = load_app()
    client = app.app.test_client()

    def lookup(card):
        merchants = client.get(f'/api/merchants/all?card={card}').json['merchants']
        return merchants, client.get(f'/get-merchants-map?card={card}').json['merchants_map']

    for card in ('hdfc-swiggy', 'hdfc-swiggy-ornge'):
        merchants, modes = lookup(card)
        brands = app.CARDS[card]['brands']
        assert list(dict.fromkeys(merchant['brand'] for merchant in merchants)) == list(brands), 'in the same order as in the file'
        for brand in brands:
            *named, others = [merchant for merchant in merchants if merchant['brand'] == brand]
            assert others['parts'] and all(modes[part] == ('' if card == 'hdfc-swiggy' and brand == 'Amazon' else brands[brand]) for part in others['parts'])
            assert all(merchant['name'] and merchant['mode'] == brands[brand] for merchant in named)
            sources = [merchant['seen_on'] for merchant in named]
            assert sources == sorted(sources), 'names from HDFC statements come before those from SBI Card'
        assert f"checked against {sum(bool(merchant['name']) for merchant in merchants)} merchant names" in client.get(f'/{card}').text
    amazon = {card: next(m['mode'] for m in lookup(card)[0] if m['name'] == 'AMAZON PAY INDIA PRIVABangalore') for card in ('hdfc-swiggy', 'hdfc-swiggy-ornge')}
    assert amazon == {'hdfc-swiggy': ['ON', 'OFF'], 'hdfc-swiggy-ornge': 'ON'}, 'the original card has paid both'

    # Approved names join their brand, and change nothing on the other card
    db.merchants.insert_many([{'name': name, 'mode': 'OFF', 'status': 'approved', 'list': 'hdfc-swiggy'} for name in ('SWIGGY', 'XYZ*SWIGGY GENIEPune', 'SAMPLE SHOESPune')])
    app.load_merchants()
    merchants, modes = lookup('hdfc-swiggy')
    assert [merchants[-1]['name'], merchants[-1].get('brand')] == ['SAMPLE SHOESPune', None]
    assert next(m for m in merchants if m['name'] == 'SWIGGY')['mode'] == modes['SWIGGY'] == 'OFF'
    assert not any('SWIGGY' in merchant.get('parts', []) for merchant in merchants), 'an approved change wins'
    assert not any('GENIE' in merchant['name'] for merchant in lookup('hdfc-swiggy-ornge')[0])


def test_the_sbi_list_has_no_brands(load_app):
    app, _ = load_app()
    merchants = app.app.test_client().get('/api/merchants/all').json['merchants']
    names = [merchant['name'] for merchant in merchants]
    assert names == sorted(names, key=str.lower) and any('SWIGGY' in name.upper() for name in names)
    assert not any({'brand', 'parts', 'seen_on'} & merchant.keys() for merchant in merchants)


def test_a_part_of_a_brand_name_matches_no_other_shops(load_app):
    app, _ = load_app()

    def earns(*printed):
        return {app.resolve_mode_from_csv(name, None, app.merchants_on(app.CARDS['hdfc-swiggy-ornge'])) for name in printed}

    assert earns('AMAZON PAY INDIA PRIVA Bangalore', 'UBER INDIA SYSTEMS PRI NOIDA', 'WWW OLACABS COM', 'ZOOMCAR INDIA PRIVATE', 'GOIBIBO GURGAON') == {'ON'}
    assert earns('AMAZON WEB SERVICES MUMBAI', 'Kuberlo Hyderabad', 'RAZ*OLA STORES TECHNOL', 'WWW ZOOMIN COM', 'Yatradham Eservices', 'ASMANI TECHNOLOGIESPune') == {None}
    assert earns('AMAZON DEBIT CARD WALWWW.AMAZON.IN', 'WWW AMAZON IN WALLET LBANGALORE') == {'NO'}, 'not the 5% of other Amazon names'
    # HDFC cuts the name after 22 characters and puts the city right behind it
    assert earns('Razorpay*FASHNEAR TECHBangalore', 'PAY*MEESHO TECHNOLOGIEBangalore', 'PNB*Ease My TripDelhi', 'ING*EASY TRIP PLANNERSNew Delhi') == {'ON'}
    assert earns('Cashfree*BUNDL TECHNOLBengaluru', 'Bundl Technologies PriBangalore', 'SwiggyBENGALURU') == {'SWIGGY'}


def test_the_weekly_sync_only_looks_at_the_sbi_list(load_app):
    _, db = load_app()
    db.merchants.insert_one({'name': 'NEW SHOP IN', 'mode': 'OFF', 'status': 'approved', 'list': 'hdfc-swiggy'})
    db.admin_approvals.insert_many([{'merchant_name': 'NEW SHOP IN', 'mode': 'ON', 'status': status, 'list': 'hdfc-swiggy'} for status in ('pending', 'rejected')])
    import sync_excel_merchants
    assert sync_excel_merchants.sync_with_mongodb({'NEW SHOP IN': 'ON'}) == 1
    assert db.admin_approvals.find_one({'list': None})['action_type'] == 'new'


# ---------- HDFC Bank ----------

def test_reading_an_hdfc_statement():
    from helpers.hdfc import parse_hdfc_statement
    statement = parse_hdfc_statement(HDFC_STATEMENT)
    assert statement['Complete'], 'the rows add up to the totals printed on the statement'
    assert not statement['Paid monthly']
    assert {key: value for key, value in statement.items() if isinstance(value, str)} == {
        'Customer name': 'Asha Rao', 'Statement Date': '01 Sep 2026', 'Statement Month': 'Sep', 'Payment Due Date': '21 Sep 2026',
        'Total amount due': '9,896.00', 'Minimum amount due': '495.00', 'Cashback amount': '538.15',
    }
    rows = statement['Transactions Details']
    assert [(r['Transaction Name'], r['Amount'], r['Type'], r.get('Cashback percent'), r.get('Cashback date'), r['Waiting']) for r in rows] == [
        ('PYU*Swiggy FoodBangalore', '615.00', 'D', 10, '07 Aug 26', False),  # one payment covered both of these
        ('PYU*Swiggy FoodBangalore', '365.00', 'D', 10, '07 Aug 26', False),
        ('RAZ*SwiggyBangalore', '175.00', 'D', None, None, False),
        ('Flipkart Internet PrivBangalore', '2599.00', 'D', 5, '14 Aug 26', False),
        ('SAMPLE STATIONERSBANGALORE', '1350.00', 'D', 1, '17 Aug 26', False),
        ('PYU*Swiggy FoodBangalore', '365.00', 'C', 10, '20 Aug 26', False),  # a refund, and its cashback taken back
        ('PAY*WWW DINEOUT CO INGURGAON', '2875.00', 'D', 10, '24 Aug 26', False),
        ('SAMPLE FUEL STATIONBENGALURU', '2100.00', 'D', None, None, False),
        ('Payu*Instamart GroceryBangalore', '720.00', 'D', None, None, True),  # too close to the end to be paid on this statement
    ]
    assert [(c['Percent'], c['Amount'], c['Type'], c['Earlier']) for c in statement['Cashback credits']] == [
        (10, '45.70', 'C', True), (10, '98.00', 'C', False), (5, '129.95', 'C', False), (1, '13.50', 'C', False), (10, '36.50', 'D', False), (10, '287.50', 'C', False),
    ]


def test_an_hdfc_row_that_could_not_be_read_is_noticed():
    from helpers.hdfc import parse_hdfc_statement
    assert parse_hdfc_statement(HDFC_STATEMENT.replace('C 175.00', 'C 175'))['Complete'] is False


def test_reading_an_older_hdfc_statement():
    from helpers.hdfc import parse_hdfc_statement
    statement = parse_hdfc_statement(OLDER_HDFC_STATEMENT)
    assert statement['Complete']
    assert {key: value for key, value in statement.items() if isinstance(value, str)} == {
        'Customer name': 'Asha Rao', 'Statement Date': '12 Jul 2025', 'Statement Month': 'Jul', 'Payment Due Date': '01 Aug 2025',
        'Total amount due': '885.00', 'Minimum amount due': '210.00', 'Cashback amount': '28.40',
    }
    # Back then cashback came with the next statement
    assert statement['Paid monthly']
    assert [(r['Transaction Name'], r['Amount'], r['Waiting']) for r in statement['Transactions Details']] == [('PYU*Swiggy Food Bangalore', '913.00', True)]
    assert [c['Earlier'] for c in statement['Cashback credits']] == [True]


def test_matching_cashback_gives_up_on_a_day_with_too_many_purchases():
    from helpers.hdfc import rows_that_earned
    rows = [{'Amount': f'{100 + 1.37 * n * n:.2f}'} for n in range(60)]
    assert rows_that_earned(rows[:8], 10, 1_000) == [rows[0]]
    assert rows_that_earned(rows, 10, 10**9) is None


@pytest.mark.parametrize('chosen, heading, card', [
    ('sbi-cashback', 'Swiggy HDFC Bank Credit Card Statement', 'hdfc-swiggy'),
    ('hdfc-swiggy', 'Swiggy Ornge HDFC Bank Credit Card Statement', 'hdfc-swiggy-ornge'),
    ('sbi-cashback', 'DUPLICATE STATEMENT Swig0gy HDFC Bank Credit Card Statement', 'hdfc-swiggy'),
    ('hdfc-swiggy-ornge', 'Name : Asha Rao Statement for HDFC Bank Credit Card', 'hdfc-swiggy-ornge'),
    ('hdfc-swiggy', 'Swiggy BLCK HDFC Bank Credit Card Statement', 'statement for the Swiggy BLCK HDFC Bank Credit Card'),
    ('sbi-cashback', 'Name : Asha Rao Statement for HDFC Bank Credit Card', 'Choose your HDFC Bank card'),
])
def test_an_hdfc_statement_opens_on_its_own_card(load_app, monkeypatch, chosen, heading, card):
    app, _ = load_app()
    text = HDFC_STATEMENT.replace('Swiggy HDFC Bank Credit Card Statement', heading)
    monkeypatch.setattr(app, 'read_pdf_as_string', lambda *args: text)
    reply = app.app.test_client().post('/upload', data={'card': chosen, 'file': (io.BytesIO(b''), 'statement.pdf')})
    if card in app.CARDS:
        assert reply.json['card'] == card
        assert len(reply.json['data']['Transactions Details']) == 9
    else:
        assert reply.status_code == 422
        assert card in reply.json['error']


def test_an_sbi_statement_opens_on_the_sbi_card(load_app):
    app, _ = load_app()
    with open(os.path.join(ROOT, 'tests', 'sample-statement.pdf'), 'rb') as pdf:
        reply = app.app.test_client().post('/upload', data={'card': 'hdfc-swiggy', 'file': (pdf, 'statement.pdf'), 'password': 'demo1234'})
    assert reply.json['card'] == 'sbi-cashback'


def test_an_hdfc_statement_without_purchases_says_so(load_app, monkeypatch):
    app, _ = load_app()
    text = '''Swiggy Ornge HDFC Bank Credit Card Statement
Asha Rao Credit Card No. 000000XXXXXX0000
Statement Date 01 Nov, 2026
Billing Period 02 Oct, 2026 - 01 Nov, 2026
_ C-0.60
C2,500.40 C2,501.00 + C0.00 + C0.00 =
C0.00 Nil
05/10/2026| 10:00 IMPS PMT 000000N (Ref# 000000) + C 2,501.00 l
'''
    monkeypatch.setattr(app, 'read_pdf_as_string', lambda *args: text)
    reply = app.app.test_client().post('/upload', data={'card': 'hdfc-swiggy', 'file': (io.BytesIO(b''), 'statement.pdf')})
    assert reply.status_code == 422
    assert 'no purchases' in reply.json['error']


def test_excel_for_an_hdfc_statement(load_app):
    from helpers.hdfc import parse_hdfc_statement
    app, _ = load_app()
    statement = parse_hdfc_statement(HDFC_STATEMENT)
    modes = ['Swiggy', 'Swiggy', 'Swiggy', 'Selected sites', 'Everything else', 'Swiggy', 'Swiggy', 'Not Eligible', 'Swiggy']
    transactions = [{**row, 'mode': mode} for row, mode in zip(statement['Transactions Details'], modes)]
    response = app.app.test_client().post('/generate-excel', json={
        'card': 'hdfc-swiggy', 'transactions': transactions, 'cashback': statement['Cashback amount'], 'payments': statement['Cashback credits']})
    sheet = openpyxl.load_workbook(io.BytesIO(response.data)).active

    assert [sheet.cell(row, 5).value for row in range(2, 11)] == ['SWIGGY', 'SWIGGY', 'SWIGGY', 'ON', 'OFF', 'SWIGGY', 'SWIGGY', 'NO', 'SWIGGY']
    minimum = 'IF(E2="SWIGGY",249,IF(E2="ON",100,IF(E2="OFF",100,0)))'
    assert sheet['F2'].value == f'=IF(ABS(C2)<{minimum},0,ROUND(ABS(C2)*IF(E2="SWIGGY",0.1,IF(E2="ON",0.05,IF(E2="OFF",0.01,0))),2)*SIGN(C2))'
    assert [sheet.cell(row, 9).value for row in (1, 2, 4, 10)] == ['Cashback Paid', '2026-08-07', None, 'Next statement']

    totals = {cell.value: sheet.cell(cell.row, 3).value for cell in sheet['B'] if cell.value}
    # 45.70 of the 1,500 went on the previous statement's purchases
    assert totals['Total Cashback Expected'] == ('=MIN(1454.3,SUMIFS(F2:F10,E2:E10,"SWIGGY",I2:I10,"<>Next statement"))'
        '+MIN(1500,SUMIFS(F2:F10,E2:E10,"ON",I2:I10,"<>Next statement"))+MIN(500,SUMIFS(F2:F10,E2:E10,"OFF",I2:I10,"<>Next statement"))')
    assert totals['Cashback Received'] == 492.45, '538.15 on the statement, without that 45.70'
    assert totals['Cashback On Next Statement'].startswith('=MIN(1500,SUMIFS(F2:F10,E2:E10,"SWIGGY",I2:I10,"Next statement"))')
    split = {cell.value: sheet.cell(cell.row, 12).value for cell in sheet['K'] if cell.value}
    assert split['User'] == '=SUMIF(H2:H10,"User",G2:G10)'
    assert split['Total Pending Payments'] == '=SUM(L3:L3)'
    assert split['Cashback Received And Coming'] == '=C14+C16'
    assert split['Cashback Over The Limit'] == '=SUM(F2:F10)-C13-C16'
    assert split['Reconciliation Status'].startswith('=IF(ROUND(C12,2)=ROUND(SUM(L5:L7),2),')


def test_excel_shares_one_limit_between_two_rates(load_app):
    app, _ = load_app()
    rows = [{'Transaction date': '05 Dec 26', 'Transaction Name': 'SWIGGY', 'Amount': '500', 'Type': 'D', 'mode': 'Swiggy', 'Waiting': False}]
    response = app.app.test_client().post('/generate-excel', json={'card': 'hdfc-swiggy-ornge', 'transactions': rows, 'payments': []})
    sheet = openpyxl.load_workbook(io.BytesIO(response.data)).active
    here = 'I2:I2,"<>Next statement"'
    assert sheet['C5'].value == f'=MIN(1500,SUMIFS(F2:F2,E2:E2,"SWIGGY",{here})+SUMIFS(F2:F2,E2:E2,"ON",{here}))+MIN(1000,SUMIFS(F2:F2,E2:E2,"OFF",{here}))'


def test_the_extension_has_its_own_page(load_app):
    app, _ = load_app(site_url='https://cards.example.com')
    client = app.app.test_client()
    page = client.get('/extension').get_data(as_text=True)
    assert 'Coming soon for Chrome and Edge' in page and 'Add to ' not in page, 'until a store has it'
    assert '/extension/privacy' in page and '₹2,000' in page and '₹100' in page
    assert '<link rel="canonical" href="https://cards.example.com/extension">' in page
    policy = client.get('/extension/privacy').get_data(as_text=True)
    assert 'What it sends' in policy and 'Limited Use' in policy



def test_the_extension_page_links_to_the_stores_that_have_it(load_app, monkeypatch):
    for settings, shown, missing in [
        ({'EXTENSION_URL': 'https://chrome.example/sample', 'EDGE_EXTENSION_URL': ''}, ['Add to Chrome'], ['Add to Edge', 'Coming soon']),
        ({'EXTENSION_URL': '', 'EDGE_EXTENSION_URL': 'https://edge.example/sample'}, ['Add to Edge'], ['Add to Chrome', 'Coming soon']),
        ({'EXTENSION_URL': 'https://chrome.example/sample', 'EDGE_EXTENSION_URL': 'https://edge.example/sample'}, ['Add to Chrome', 'Add to Edge'], ['Coming soon']),
    ]:
        for name, value in settings.items():
            monkeypatch.setenv(name, value)
        app, _ = load_app()
        page = app.app.test_client().get('/extension').get_data(as_text=True)
        assert all(text in page for text in [*shown, *(f'href="{url}"' for url in settings.values() if url)]) and not any(text in page for text in missing)


def test_only_the_sbi_card_offers_the_extension(load_app):
    app, _ = load_app()
    client = app.app.test_client()
    assert client.get('/').get_data(as_text=True).count('Try our extension') == 2, 'under the statement form, and under the search'
    assert 'Try our extension' not in client.get('/hdfc-swiggy').get_data(as_text=True), 'it does not work for other cards'


def test_the_policy_names_the_places_where_the_extension_runs(load_app):
    app, _ = load_app()
    with open(os.path.join(ROOT, 'extension', 'manifest.json'), encoding='utf-8') as file:
        places = json.load(file)['content_scripts'][0]['matches']
    policy = app.app.test_client().get('/extension/privacy').get_data(as_text=True)
    assert all(place.removeprefix('https://').removeprefix('*.').removesuffix('/*') in policy for place in places)
