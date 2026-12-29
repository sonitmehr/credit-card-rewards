"""
Checks the Contribute page: that it reads statements correctly, and that it keeps what it says about people's privacy.
The page's own code runs with Node.js. Without that, those checks are skipped.
"""
import functools
import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timedelta

import pytest

from conftest import ROOT
from test_app import HDFC_STATEMENT, OLDER_HDFC_STATEMENT, save

SBI_STATEMENT = '''ASHA RAO Credit Card Number XXXX XXXX XXXX XX00
Statement Date 22 Dec 2026
CARD CASHBACK SUMMARY
Cashback earned 143
24 Nov 26 PAYMENT RECEIVED 000PP000000000000000000 4,000.00 C
22 Dec 26 24 Nov 26 RAZ*SAMPLE SHOES PRIVA Mumbai MH IN 2,500.00 D
26 Nov 26 SWIGGY LIMITED BANGALORE IN 1,250.50 D
28 Nov 26 DR SAMPLE DENTAL CLINIC PUNE IN 800.00 D (Pay in EMIs)
28 Nov 26 IGST DB @ 18.00% 18.00 D
30 Nov 26 RAZ*SAMPLE SHOES PRIVA Mumbai MH IN 500.00 C
'''


@functools.cache
def node():
    """Where Node.js is. It has to be a version that can run the page's code."""
    path = shutil.which('node')
    version = subprocess.run([path, '--version'], capture_output=True, text=True).stdout if path else ''
    return path if re.match(r'v(2[2-9]|[3-9]\d)\.', version) else None


def in_browser(task, **request):
    if not node():
        pytest.skip('Needs Node.js 22 or newer')
    run = subprocess.run([node(), os.path.join(ROOT, 'tests', 'browser_code.mjs')], input=json.dumps({'do': task, **request}), capture_output=True, text=True, encoding='utf-8')
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def call(name, *calls):
    return in_browser('call', name=name, calls=calls)


def lists_from(app):
    client = app.app.test_client()
    return {card: client.get(f'/get-merchants-map?card={card}').json for card in app.CARDS}


# ---------- Reading statements ----------

def test_the_browser_reads_statements_like_the_server(load_app):
    from helpers.hdfc import parse_hdfc_statement
    from helpers.utils import parse_statement
    app, _ = load_app()
    texts = [HDFC_STATEMENT, OLDER_HDFC_STATEMENT, SBI_STATEMENT]
    fields = ('Transaction date', 'Transaction Name', 'Amount', 'Type', 'Cashback percent')
    for text, parse, found in zip(texts, (parse_hdfc_statement, parse_hdfc_statement, parse_statement), in_browser('read', texts=texts, cards=list(app.CARDS.values()))):
        rows = parse(text)['Transactions Details']
        assert rows and found['rows'] == [{field: row[field] for field in fields if field in row} for row in rows]


def test_the_browser_opens_pdfs(tmp_path):
    from helpers.utils import read_pdf_as_string
    sample, other = os.path.join(ROOT, 'tests', 'sample-statement.pdf'), tmp_path / 'other.pdf'
    other.write_text('not a PDF')
    text, locked, wrong, broken = in_browser('pdfs', files=[{'path': sample, 'password': 'demo1234'}, {'path': sample}, {'path': sample, 'password': 'wrong'}, {'path': str(other)}])
    rows = re.compile(r'^\d\d \w{3} \d\d .+ [CD]$', re.M)
    assert rows.findall(text) == rows.findall(read_pdf_as_string(sample, 'demo1234'))
    assert 'Enter its password' in locked['error']
    assert "didn't open" in wrong['error']
    assert "can't be read" in broken['error']


@pytest.mark.parametrize('text, cards, is_sure', [
    (HDFC_STATEMENT, ['hdfc-swiggy'], True),
    (HDFC_STATEMENT.replace('Swiggy HDFC', 'Swiggy Ornge HDFC'), ['hdfc-swiggy-ornge'], True),
    (HDFC_STATEMENT.replace('Swiggy HDFC', 'DUPLICATE STATEMENT Swig0gy HDFC'), ['hdfc-swiggy'], True),  # duplicates have a stray digit
    (OLDER_HDFC_STATEMENT, ['hdfc-swiggy', 'hdfc-swiggy-ornge'], False),
    (SBI_STATEMENT, ['sbi-cashback'], True),
    (SBI_STATEMENT.replace('CARD CASHBACK SUMMARY', 'REWARD SUMMARY'), ['sbi-cashback'], False),  # another SBI card, perhaps
])
def test_which_card_a_statement_is_for(load_app, text, cards, is_sure):
    app, _ = load_app()
    found, = in_browser('read', texts=[text], cards=list(app.CARDS.values()))
    assert ([card['id'] for card in found['cards']], found['isSure']) == (cards, is_sure)


def test_statements_it_cannot_use_get_a_clear_message(load_app):
    app, _ = load_app()
    quiet = re.sub(r'^\d\d/\d\d/\d{4}.*\n', '', HDFC_STATEMENT, flags=re.M)
    other, empty, bill = in_browser('read', texts=[HDFC_STATEMENT.replace('Swiggy HDFC', 'Regalia HDFC'), quiet, 'An electricity bill'], cards=list(app.CARDS.values()))
    assert other['error'] == "This is a statement for the Regalia HDFC Bank Credit Card, which isn't on this site yet."
    assert empty['error'] == 'This statement has no purchases on it, so there are no merchants to share.'
    assert bill['error'].startswith('No purchases found in this PDF.')


# ---------- Comparing names ----------

def test_the_browser_finds_the_same_merchant_as_the_server(load_app):
    app, _ = load_app()
    for card, data in lists_from(app).items():
        merchants = data['merchants_map']
        names = [*merchants, *(f'XYZ*{name}  PUNE IN' for name in merchants), 'SAMPLE SHOP', '-']
        entries, = call('byLength', [merchants])
        assert call('findMerchant', *([name, entries] for name in names)) == [app.resolve_mode_from_csv(name, None, merchants) for name in names], card


@pytest.mark.parametrize('printed, shared', [
    ('RAZ*GOIBIBO MUMBAI IN', 'RAZ*GOIBIBO'),
    ('SAMPLE SHOES NEW DELHI IN', 'SAMPLE SHOES'),
    ('SAMPLE SHOES Banglore IND', 'SAMPLE SHOES'),
    ('RAZ*SAMPLE SHOES Bengaluru KA IN', 'RAZ*SAMPLE SHOES'),
    ('SAMPLE SHOES AND BAGS UNKNOWNTOWN IN', 'SAMPLE SHOES AND BAGS'),  # what comes after 22 letters is the city
    ('SAMPLE SHOES AND BAGS P UNKNOWNTOWN IN', 'SAMPLE SHOES AND BAGS P UNKNOWNTOWN'),
    ('SAMPLE SHOES AND BAGSS UNKNOWNTOWN IN', 'SAMPLE SHOES AND BAGSS'),
    ('SAMPLE SHOES 560001 IN', 'SAMPLE SHOES'),
    ('SAMPLE SHOES 9000000000 IN', 'SAMPLE SHOES'),
    ('SAMPLE SHOES WWW.SAMPLE.CO IN', 'SAMPLE SHOES'),
    ('RAZ*SAMPLESHOES HTTP:// SAMPLE IN', 'RAZ*SAMPLESHOES'),
    ('SAMPLE FUEL STATIONBENGALURU', 'SAMPLE FUEL STATION'),  # HDFC Bank leaves no space
    ('SAMPLE SHOES', 'SAMPLE SHOES'),
    ('KFC PUNE IN', 'KFC PUNE IN'),  # "KFC" alone would match too much
])
def test_a_shared_name_does_not_say_where_someone_shops(printed, shared):
    assert call('nameToShare', [printed, None]) == [shared]


@pytest.mark.parametrize('printed, listed, is_same', [
    ('GOIBIBO GURUGRAM IN', 'RAZ*GOIBIBO MUMBAI IN', True),
    ('PAYU*SAMPLE SHOES PRIVATE BENGALURU IN', 'Sample Shoes Pvt Ltd', True),
    ('SAMPLE ADVENTURE HOLID PUNE IN', 'SAMPLE ADVENTURE HOLIDAYS', True),  # cut off after 22 letters
    ('ZOMATO GOLD NEW DELHI IN', 'ZOMATO LIMITED GURGAON IN', False),
    ('DECATHLONE PUNE IN', 'DECATHLON', False),
    ('HOTEL ASHOKA PUNE IN', 'HOTEL SAMRAT', None),  # many names start with "Hotel"
    ('SAMPLE SHOES', 'THIRD WAVE COFFEE', None),
])
def test_spotting_a_merchant_under_another_name(printed, listed, is_same):
    known, = call('withCores', [[{'name': listed, 'mode': 'ON'}]])
    match, = call('closest', [printed, known])
    assert (match and match['sure']) is is_same


@pytest.mark.parametrize('name, could_be', [
    ('SAMPLE SHOES PRIVATE LIMITED', False),
    ('RAZ*SAMPLE ADVENTURE P', False),  # cut off in "Private"
    ('SAMPLE SHOES INDIA PUNE IN', False),
    ('WWW.SAMPLESHOES.COM', False),
    ('RAMESH P', True),
    ('ASHA RAO PUNE IN', True),
    ('UPI-ASHA RAO', True),
    ('SAMPLE KIRANA STORE', True),
    ('RAZ*SAMPLE CAFE', True),
    ('DR SAMPLE DENTAL CLINIC', True),
    ('SAMPLE DIAGNOSTICS PVT LTD', True),
    ('HOTEL SAMPLE PALACE PVT LTD', True),
    ('SAMPLE SHAADI.COM', True),
    ('SAMPLE INTERNET CAFE', True),  # a small shop, not an internet company
])
def test_names_that_could_be_personal(name, could_be):
    assert call('couldBePersonal', [name]) == [could_be]


def test_what_an_sbi_statement_can_add(load_app):
    app, db = load_app()
    db.merchants.insert_one({'name': 'SAMPLE SHOES PVT LTD', 'mode': 'ON', 'status': 'approved'})
    app.load_merchants()
    card = app.CARDS['sbi-cashback']
    statement, = in_browser('read', texts=[SBI_STATEMENT], cards=[card])
    found = in_browser('sort', rows=statement['rows'], card=card, lists=lists_from(app))
    assert found['listed'] == 1, 'Swiggy. The payment, the tax and the refund are not merchants.'
    assert [(row['name'], row['group'], row['mode'], row['from']) for row in found['rows']] == [
        ('DR SAMPLE DENTAL CLINIC', 'personal', '', ''),
        ('RAZ*SAMPLE SHOES PRIVA', 'spelling', 'ON', 'list'),
    ]
    assert found['rows'][1]['like'] == 'SAMPLE SHOES PVT LTD'


def test_what_an_hdfc_statement_can_add(load_app):
    app, db = load_app()
    db.merchants.insert_one({'name': 'SAMPLE STATIONERS', 'mode': 'ON', 'status': 'approved', 'list': 'hdfc-swiggy'})
    app.load_merchants()
    card = app.CARDS['hdfc-swiggy']
    text = HDFC_STATEMENT.replace('RAZ*SwiggyBangalore', 'XYZ*SWIGGY GENIEPune').replace('Flipkart Internet PrivBangalore', 'SAMPLE SHOES INDIABangalore')
    statement, = in_browser('read', texts=[text], cards=[card])
    found = in_browser('sort', rows=statement['rows'], card=card, lists=lists_from(app))
    assert [(row['name'], row['group'], row['mode'], row['from'], row['isUpdate']) for row in found['rows']] == [
        ('SAMPLE FUEL STATION', 'personal', '', '', False),  # HDFC Bank hadn't paid for it yet
        ('SAMPLE SHOES INDIA', 'new', 'ON', 'bank', False),
        ('SAMPLE STATIONERS', 'changed', 'OFF', 'bank', True),  # it paid 1%, not the 5% on the list
        ('XYZ*SWIGGY GENIEPune', 'spelling', 'SWIGGY', 'list', False),  # spellings of a brand stay exactly as printed
    ]
    assert found['rows'][3]['like'] == 'Swiggy'


def test_once_approved_a_name_is_not_new_any_more(load_app):
    app, db = load_app()
    card = app.CARDS['hdfc-swiggy']
    db.merchants.insert_many([{'name': name, 'mode': 'OFF', 'status': 'approved', 'list': 'hdfc-swiggy'} for name in ('SAMPLE FUEL STATION', 'SAMPLE STATIONERS')])
    app.load_merchants()
    statement, = in_browser('read', texts=[HDFC_STATEMENT], cards=[card])
    assert in_browser('sort', rows=statement['rows'], card=card, lists=lists_from(app))['rows'] == []


# ---------- What the page and the server do with it ----------

def test_the_page_can_only_talk_to_this_site(load_app):
    for prefix in ('', '/credit-card-rewards'):
        app, _ = load_app(prefix=prefix)
        client = app.app.test_client()
        page, again = client.get(f'{prefix}/contribute'), client.get(f'{prefix}/contribute')
        policy = dict(rule.split(' ', 1) for rule in page.headers['Content-Security-Policy'].split('; '))
        assert {name: policy[name] for name in ('default-src', 'connect-src', 'worker-src', 'form-action')} == {
            'default-src': "'none'", 'connect-src': "'self'", 'worker-src': "'self'", 'form-action': "'none'"}
        nonce = re.fullmatch(r"'self' 'nonce-([\w-]+)'", policy['script-src'])[1]
        scripts = re.findall(r'<script([^>]*)>', page.text)
        assert len(scripts) > 5 and all(' src="/' in script or script == f' nonce="{nonce}"' for script in scripts)
        assert nonce not in again.text, 'a new one each time, so nobody can guess it'
        for url in re.findall(r'"(/[^"]+\.mjs[^"]*)"', page.text):
            reply = client.get(url)
            assert reply.status_code == 200 and reply.mimetype == 'text/javascript'
            assert reply.headers['Content-Security-Policy'] == "default-src 'none'", 'the PDF reader never needs to send anything'
        assert 'Content-Security-Policy' not in client.get(f'{prefix}/').headers


def test_every_page_links_to_contribute(load_app):
    app, _ = load_app()
    client = app.app.test_client()
    for card in app.CARDS:
        assert '<a href="/contribute">Contribute</a>' in client.get(f'/{card}').text
    page = client.get('/contribute').text
    assert all(f'href="{url}"' in page for url in ('/', '/hdfc-swiggy', '/hdfc-swiggy-ornge', '/#statement', '/#lookup'))


def test_nothing_about_the_sender_is_saved(load_app):
    app, db = load_app()
    app.app.test_client().post('/save-merchant-changes', json={'changes': [{'merchant_name': 'SAMPLE SHOES', 'mode': 'ON'}], 'name': 'Asha Rao'},
                               headers={'X-Forwarded-For': '203.0.113.7', 'User-Agent': 'Sample/1.0'}, environ_base={'REMOTE_ADDR': '203.0.113.8'})
    suggestion = db.admin_approvals.find_one()
    assert suggestion['submitted_by'] == 'visitor'
    assert not re.search(r'203\.0\.113|Sample/1\.0|Asha', repr(suggestion))


def test_a_new_name_stays_hidden_until_it_is_approved(load_app):
    app, db = load_app()
    client = app.app.test_client()
    public = lambda: client.get('/api/merchants/all').text + client.get('/get-merchants-map').text
    save(client, 'SAMPLE SHOES', 'ON')
    assert 'SAMPLE SHOES' not in public()
    client.post('/admin/login', data={'password': 'test-password'})
    client.post(f"/admin/approve/{db.admin_approvals.find_one()['_id']}")
    assert 'SAMPLE SHOES' in public()
    save(client, 'SAMPLE SHOES', 'OFF')
    changed, = [merchant for merchant in client.get('/api/merchants/all').json['merchants'] if merchant.get('has_pending_update')]
    assert (changed['name'], changed['mode']) == ('SAMPLE SHOES', 'ON')


def test_the_same_suggestion_is_only_counted_again(load_app):
    app, db = load_app()
    client = app.app.test_client()
    for mode, card in (('ON', None), ('ON', None), ('ON', None), ('OFF', None), ('ON', 'hdfc-swiggy')):
        assert save(client, 'SAMPLE SHOES', mode, card).json['success']
    assert [(doc['mode'], doc.get('list'), doc.get('sent_again', 0)) for doc in db.admin_approvals.find()] == [('ON', None, 2), ('OFF', None, 0), ('ON', 'hdfc-swiggy', 0)]
    client.post('/admin/login', data={'password': 'test-password'})
    assert [item['times'] for item in json.loads(re.search(r'const APPROVALS = (.*);', client.get('/admin/dashboard').text)[1])] == [3, 1, 1]
    client.post(f"/admin/reject/{db.admin_approvals.find_one()['_id']}")
    save(client, 'SAMPLE SHOES', 'ON')
    assert db.admin_approvals.count_documents({}) == 4, 'one that was already decided on is suggested anew'


def test_hints_for_the_admin(load_app):
    app, db = load_app()
    listed = next(iter(app.merchants_map[None]))
    changes = [{'merchant_name': f'SAMPLE {i}', 'mode': 'OFF', **hints} for i, hints in enumerate((
        {'like': listed, 'rate_from': 'you'}, {'like': 'Swiggy', 'rate_from': 'bank'}, {'like': 'Visit example.com', 'rate_from': '<b>'}, {'like': ['x'], 'rate_from': {}}))]
    app.app.test_client().post('/save-merchant-changes', json={'changes': changes[:1]})
    app.app.test_client().post('/save-merchant-changes', json={'card': 'hdfc-swiggy', 'changes': changes[1:]})
    assert [(doc.get('like'), doc.get('rate_from')) for doc in db.admin_approvals.find()] == [(listed, 'you'), ('Swiggy', 'bank'), (None, None), (None, None)], 'only names from the list'


def test_there_is_a_daily_limit(load_app, monkeypatch):
    app, db = load_app()
    monkeypatch.setattr(app, 'MAX_SUGGESTIONS_PER_DAY', 2)
    client, now = app.app.test_client(), datetime.utcnow()
    db.admin_approvals.insert_many([
        {'merchant_name': 'A', 'submitted_by': 'visitor', 'submitted_at': now - timedelta(days=2)},
        {'merchant_name': 'B', 'submitted_by': 'weekly-excel-sync', 'submitted_at': now},
    ])
    assert [save(client, f'SAMPLE {i}', 'ON').status_code for i in range(3)] == [200, 200, 429]
    assert 'tomorrow' in save(client, 'SAMPLE 3', 'ON').json['error']


def test_the_monthly_job_blanks_old_network_addresses(load_app):
    _, db = load_app()
    import cleanup_db
    senders = ['203.0.113.7', '2001:db8::7', 'weekly-excel-sync', 'visitor', 'unknown']
    db.admin_approvals.insert_many([{'status': 'pending', 'submitted_by': sender} for sender in senders])
    cleanup_db.cleanup_rejected_approvals()
    assert [doc['submitted_by'] for doc in db.admin_approvals.find()] == ['visitor', 'visitor', 'weekly-excel-sync', 'visitor', 'unknown']
