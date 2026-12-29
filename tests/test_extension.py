"""
Checks the Chrome extension: that it finds the merchant's name on differently built OTP pages, that it gives the right rate, and that it keeps what it says about privacy.
Its code runs with Node.js. Without that, those checks are skipped.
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

EXTENSION = os.path.join(ROOT, 'extension')

# Names as statements print them, the rate, and when it was last reported
LIST = [
    ['RAZ*SAMPLE SHOES Bengaluru KA IN', 'ON', '2026-05-01'],
    ['Sample Books Pvt Ltd Mumbai IN', 'NO', '2026-02-01'],
    ['SAMPLE INTERNET PRIVAT BANGALORE IN', 'ON', ''],
    ['SAMPLE PAY MUMBAI IN', 'NO', '2025-01-17'],
    ['SAMPLE PAY BANGALORE IN', 'ON', '2026-09-27'],
    ['SAMPLE TRAVEL MUMBAI IN', 'ON', '2024-03-01'],
    ['SAMPLE TRAVEL DELHI IN', 'NO', '2026-01-05'],
    ['SAMPLE FOODS MUMBAI IN', 'ON', ''],
    ['SAMPLE FOODS PUNE IN', 'NO', ''],
    ['SAMPLE STORE PUNE IN', 'OFF', '2026-06-30'],
    ['OTP Page - Sample Tickets Limi', 'ON', '2025-06-06'],
    ['-', 'NO', ''],
]


def source(name):
    with open(os.path.join(EXTENSION, name), encoding='utf-8') as file:
        return file.read()


@functools.cache
def node():
    path = shutil.which('node')
    version = subprocess.run([path, '--version'], capture_output=True, text=True).stdout if path else ''
    return path if re.match(r'v(2[2-9]|[3-9]\d)\.', version) else None


def call(name, *calls, **extra):
    if not node():
        pytest.skip('Needs Node.js 22 or newer')
    run = subprocess.run([node(), os.path.join(ROOT, 'tests', 'extension_code.mjs')], input=json.dumps({'name': name, 'calls': calls, **extra}),
                         capture_output=True, text=True, encoding='utf-8')
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


# ---------- Finding the name on a page. The browser gives a page's text line by line, with tabs between the cells of a table. ----------

PAGES_WITH_A_NAME = [
    'Merchant Name\tSAMPLE SHOES\nAmount\t₹1,499.00\nEnter OTP',
    'Merchant Name\t:\tSAMPLE SHOES\nAmount\t:\t₹1,499.00',
    'Merchant Name : SAMPLE SHOES\nAmount : 1,499.00',
    'MERCHANT: SAMPLE SHOES',
    'MerchantName:SAMPLE SHOES',
    'Merchant - SAMPLE SHOES',
    'Merchant Name SAMPLE SHOES',
    'Merchant: SAMPLE SHOES Amount: ₹1,499.00 Date: 27/12/2026',
    "Merchant's Name\nSAMPLE SHOES",
    'Name of the merchant\nSAMPLE SHOES',
    'Paying to\nSAMPLE SHOES\n₹1,499.00',
    'Date\tMerchant Name\tAmount\n27 Dec 2026\tSAMPLE SHOES\t₹1,499.00',  # a header row
    'Merchant Name\nTransaction Amount\nCard Number\nSAMPLE SHOES\nINR 1,499.00\nXXXX XXXX XXXX 0000',  # two columns
    'Personal Message\nMerchant Name\nSAMPLE SHOES\nAmount\n₹1,499.00',  # a label without a value comes first
    'Transaction details\nMerchant\nSAMPLE SHOES\nWebsite\nsample.example',
    'You are paying SAMPLE SHOES the amount of ₹1,499.00 on 12/27/26.',
    "You're paying Merchant SAMPLE SHOES, the amount of INR 1499 on 27/12/26.",
    'Enter the code we sent for your payment of Rs. 1,499.00 to SAMPLE SHOES on card ending 0000.',
    'Your code for the transaction of INR 1499.00 at M/S SAMPLE SHOES.',
    'A code was sent for your purchase at SAMPLE SHOES for ₹1,499.00',
    'You are making a payment to SAMPLE SHOES of Rs.1499.00',
    'Purchase at SAMPLE SHOES INR 1,499.00',
    'Paying SAMPLE SHOES ₹1,499.00',
    # SBI Card's real page, run by Wibmo, as it was in December 2026
    "Merchant Name\nSAMPLE SHOES\nDate\nDec 27, 2026\nCard Number\n0000 XXXX XXXX 0000\nTotal Amount\n₹ 1499.00\nOTP has been sent to card holder's registered Mobile Number ending with XXXXXX0000 "
    'and e-mail ID a@example.com\nRESEND\nCONFIRM\nCANCEL\nYour transaction will timeout after 4m 59s\nDo you need help?\nPowered by',
]
AMAZONS_OWN_PAGE = 'Cancel\nOTP sent to your registered mobile number\nRESEND\nCONFIRM'  # what its frame on amazon.in said in December 2026
PAGES_WITHOUT_ONE = [
    'Enter the OTP sent to your mobile number XXXXXX0000',
    'Merchant Name\nAmount\n₹1,499.00\nEnter OTP',  # the name isn't there yet
    'Merchant Name\nEnter OTP\nSubmit',
    'Merchant details\nAmount\n₹1,499.00',
    'We sent an OTP for ₹1,499.00 to your registered mobile number.',
    'The merchant name is shown on your statement.',
    'Merchant-initiated payments need no OTP',
    AMAZONS_OWN_PAGE,
]


def test_finds_the_merchant_on_differently_built_pages():
    expected = {page: 'SAMPLE SHOES' for page in PAGES_WITH_A_NAME} | {page: '' for page in PAGES_WITHOUT_ONE}
    assert dict(zip(expected, call('merchantIn', *([page] for page in expected)))) == expected


def test_only_reads_pages_that_ask_for_an_otp():
    expected = {page: True for page in ('Enter the OTP', 'One Time Password', 'one-time passcode', '3-D Secure', 'Authentication', 'Verification code')}
    expected |= {page: False for page in ('Your cart. Merchant: SAMPLE SHOES', 'A photocopy', 'How to get your OTP. ' + 'A long article. ' * 400)}
    assert dict(zip(expected, call('isOtpPage', *([page] for page in expected)))) == expected


def test_only_asks_for_a_name_when_paying():
    # A page without a merchant name can also be for signing in
    expected = {(AMAZONS_OWN_PAGE, 'in.3ds.websdk.amazon.dev'): True, ('Enter the OTP', 'secure-acs2ui.bank.example'): True, ('Enter the OTP', 'shop.example'): False,
                ('Enter the OTP for your card ending 0000', 'shop.example'): True, ('OTP for ₹1,499.00', 'shop.example'): True,
                ('Enter the OTP to sign in', 'shop.example'): False, ('Login to see your card. Enter the OTP', 'bank.example'): False}
    assert dict(zip(expected, call('isForPaying', *expected))) == expected


# ---------- Which card it's for ----------

CARDS_ON_PAGES = {
    PAGES_WITH_A_NAME[-1].replace('Card Number\n0000 XXXX XXXX 0000', 'Card Number\n0000 XXXX XXXX 1234'): '1234',  # and not the phone number's digits
    'Card Number: XXXX XXXX XXXX 1234': '1234',
    'Card No. ************1234': '1234',
    'Card\t0000 00•• •••• 1234': '1234',
    'Merchant Name\nCard Number\nSAMPLE SHOES\nXXXX-XXXX-XXXX-1234': '1234',  # two columns
    'Your code for ₹1,499.00 at SAMPLE SHOES on your SBI Card ending 1234.': '1234',
    'Enter the OTP for the card ending with XX1234': '1234',
    'Card number XX1234': '1234',
    AMAZONS_OWN_PAGE: '',
    'OTP sent to mobile number ending with XXXXXX1234': '',
    "Sent to the card holder's mobile number ending 1234": '',
    'Pay with the card ending 1234 or the card ending 5678': '',  # it isn't clear which
    'Order 1234567890123456, Merchant ID 0000 1111 2222 3333': '',  # no hidden digits, so not a card
}


def test_finds_the_card_on_a_page():
    assert dict(zip(CARDS_ON_PAGES, call('cardIn', *([page] for page in CARDS_ON_PAGES)))) == CARDS_ON_PAGES


def test_only_works_for_your_card():
    nothing, chosen, declined = {'mine': [], 'others': []}, {'mine': ['1234'], 'others': []}, {'mine': [], 'others': ['5678']}
    expected = [(['1234', nothing], None), (['1234', chosen], True), (['5678', chosen], False), (['5678', declined], False), (['1234', declined], None),
                (['', nothing], None), (['', chosen], None)]  # Amazon's window doesn't say, so it has to ask
    assert call('isMyCard', *(arguments for arguments, _ in expected)) == [answer for _, answer in expected]


# ---------- Looking up the rate ----------

ANSWERS = [
    ('RAZ*SAMPLE SHOES', 'will fetch 5% cashback', 'Last tested 1 May 2026 with the CASHBACK SBI Card.'),
    ('SAMPLE SHOES', 'will fetch 5% cashback', 'Last tested 1 May 2026 with the CASHBACK SBI Card.'),
    ('RAZSampleShoes', 'will fetch 5% cashback', 'Last tested 1 May 2026 with the CASHBACK SBI Card.'),
    ('Sample Books', 'will fetch no cashback', 'Last tested 1 February 2026 with the CASHBACK SBI Card.'),
    ('SAMPLE BOOKS PRIVATE LIMITED', 'will fetch no cashback', 'Last tested 1 February 2026 with the CASHBACK SBI Card.'),
    ('SampleInternetPrivateLtdSBIWi', 'will fetch 5% cashback', 'Last tested on an unknown date with the CASHBACK SBI Card.'),  # a real page glued names together like this
    ('Sample Tickets Limi', 'will fetch 5% cashback', 'Last tested 6 June 2025 with the CASHBACK SBI Card.'),
    ('SAMPLE STORE', 'will fetch 1% cashback', 'Last tested 30 June 2026 with the CASHBACK SBI Card.'),
    ('SAMPLE PAY', 'will fetch 5% cashback', 'Last tested 27 September 2026 with the CASHBACK SBI Card. Some others got no cashback.'),
    ('SAMPLE TRAVEL', 'will fetch no cashback', 'Last tested 5 January 2026 with the CASHBACK SBI Card. Some others got 5% cashback.'),
    ('SAMPLE FOODS', 'may fetch 5% cashback or nothing', 'Last tested on an unknown date with the CASHBACK SBI Card. People got different rates.'),
    ('SAMPLE GARDEN', "hasn't been tested yet", 'Nobody has reported what it fetches with the CASHBACK SBI Card.'),
    ('SAMPLE', "hasn't been tested yet", 'Nobody has reported what it fetches with the CASHBACK SBI Card.'),
]


def test_the_answer_for_a_name():
    answers = call('answerFor', *([name] for name, *_ in ANSWERS), list=LIST)
    assert [(answer['name'], f"{answer['says']} {answer['rate']}".strip(), f"{answer['tested']} {answer['detail']}".strip()) for answer in answers] == ANSWERS
    for answer in answers:
        assert answer['paysBack'] is (answer['says'] == 'will fetch' and answer['rate'] != 'no cashback')


TYPED = {
    'sample sh': ['SAMPLE SHOES'],
    'sample shoes': ['SAMPLE SHOES'],
    'Sample Books Private Limited': ['Sample Books Pvt Ltd'],  # more than the list has
    'sampel shoes': ['SAMPLE SHOES'],  # a typing mistake
    'sample pay': ['SAMPLE PAY'],  # the list has it twice
    'garden': [],
    'sa': [],
}


def test_the_matches_for_a_name_you_type():
    found = call('search', *([typed] for typed in TYPED), list=LIST)
    assert {typed: [answer['name'] for answer in result['answers']] for typed, result in zip(TYPED, found)} == TYPED
    everything = call('search', ['sample'], list=LIST)[0]
    assert len(everything['answers']) == 4 and everything['more'] == 4, 'so the list fits in a small window'
    assert [answer['name'] for answer in everything['answers']][0] == 'SAMPLE PAY', 'the newest report comes first'
    assert [(answer['short'], answer['day']) for answer in call('search', ['sample store'], ['sample foods'], list=LIST)[0]['answers']] == [('1%', '30 Jun 2026')]


def test_the_list_inside_gives_an_answer_for_each_of_its_names():
    entries = json.loads('[' + ','.join(re.findall(r'^    (\[.*\]),$', source('list.js'), re.M)) + ']')
    assert len(entries) > 500
    assert all(len(entry) == 3 and entry[1] in ('ON', 'OFF', 'NO') and re.fullmatch(r'(\d{4}-\d\d-\d\d)?', entry[2]) for entry in entries), 'only a name, a rate and a date'
    names = [entry[0] for entry in entries if len(re.findall(r'[^\W_]', entry[0])) > 2 and 'OTP' not in entry[0]]  # some have a note about the OTP page in them
    answers = call('answerFor', *([name] for name in names), list=entries)
    assert [name for name, answer in zip(names, answers) if not answer['rate']] == []


def test_dates_from_the_sheet():
    from update_extension import newest_reports
    soon = datetime.now() + timedelta(days=40)
    rows = [
        ('Cashback', None, None, None, None, None, None),
        ('Merchant', 'Merchant name on statement', 'Cashback received', 'Contributor', 'Date', 'Comments', 'Last Tried Date'),
        ('Shoes', 'SAMPLE  SHOES', 0.05, 'someone', datetime(2025, 3, 1), 'a note', '7-Sep-2025, 1-Jan-26'),
        ('Shoes', 'Sample Shoes', 0.05, 'someone', datetime(2025, 5, 1), None, None),
        ('Shoes', 'Sample Shoes', 0.0, 'someone', datetime(2024, 5, 1), None, None),
        ('Books', 'SAMPLE BOOKS', 0.05, 'someone', None, None, soon),  # a typing mistake
        ('Books', 'SAMPLE BOOKS', None, 'someone', datetime(2025, 5, 1), None, None),
    ]
    assert newest_reports(rows) == {('sample shoes', 'ON'): '2026-01-01', ('sample shoes', 'NO'): '2024-05-01'}


# ---------- Privacy ----------

def test_details_to_send_leave_out_what_is_private():
    page = 'Dear Asha Rao\nMerchant Name\tOne97 Shoes\nCard Number\tXXXX XXXX XXXX 1234\nOTP sent to 98XXXXXX10 and asha@example.com'
    assert call('detailsOf', [page]) == [['Merchant Name', 'One## Shoes', 'Card Number', 'XXXX XXXX XXXX ####', 'OTP sent to ##XXXXXX## and (email)']]


def test_it_cannot_send_anything():
    manifest = json.loads(source('manifest.json'))
    assert manifest['content_security_policy']['extension_pages'].startswith("default-src 'none';"), "so its own pages can't contact any address"
    assert manifest['permissions'] == ['storage'] and 'host_permissions' not in manifest
    code = '\n'.join(source(name) for name in os.listdir(EXTENSION) if name.endswith(('.js', '.html', '.css')) and name != 'list.js')
    links = re.findall(r'<a href="(https://[^"]+)" target="_blank" rel="noopener">', code)  # only opened if you click them
    assert {link.split('/')[2] for link in links} == {'projects.sonitmehrotra.com', 'github.com'}
    code = re.sub(r'<a href="[^"]+"', '<a', code)
    assert not re.search(r'\bfetch\s*\(|[.=\[(,]\s*["\']?fetch\b|XMLHttpRequest|WebSocket|EventSource|sendBeacon|RTCPeer|\bimport\s*\(|\.src\s*=|https?://(?!\W)', code)
    assert not re.search(r'\.value\b', source('page.js') + source('reader.js')), "never reads what is in the page's fields"
    assert set(re.findall(r'[\w.]+\.value\b', source('parts.js'))) == {'field.value'} and not re.search(r'document\.(?!createElement\b)', source('parts.js')), 'only reads the field that it makes itself'
    assert not re.search(r'storage\.(?!local\b)', code), 'what it remembers stays in this browser'


def test_chrome_accepts_the_folder():
    manifest = json.loads(source('manifest.json'))
    used = {*manifest['icons'].values(), manifest['background']['service_worker'], manifest['action']['default_popup'], *manifest['content_scripts'][0]['js'], *re.findall(r'(?:src|href)="(?!https:)([^"]+)"', source('popup.html'))}
    assert [name for name in used if not os.path.exists(os.path.join(EXTENSION, name))] == []
    assert len(manifest['description']) <= 132, 'the most the store allows'
    code = '\n'.join(source(name) for name in os.listdir(EXTENSION) if name.endswith(('.js', '.json', '.html', '.css')) and name != 'list.js')
    assert not re.search(r'\b(Chrome|Firefox|Safari|Edge)\b', code), "Edge's store doesn't allow other browsers' names, and both stores get the same files"
    assert not [name for _, folders, files in os.walk(EXTENSION) for name in folders + files if name.startswith('_')], 'Chrome keeps these names for itself'


def test_it_only_runs_where_otps_are_asked_for():
    manifest = json.loads(source('manifest.json'))
    assert [address for script in manifest['content_scripts'] for address in script['matches']] == ['https://*.wibmo.com/*', 'https://in.3ds.websdk.amazon.dev/*']
    assert re.fullmatch(r'\d+\.\d+\.\d+', manifest['version']) and 'draft' not in (source('manifest.json') + source('popup.html')).lower()


def test_it_compares_names_like_the_website():
    site = os.path.join(ROOT, 'web', 'static')
    with open(os.path.join(site, 'merchants.js'), encoding='utf-8') as file:
        assert file.read() == source('merchants.js'), 'run update_extension.py'
    with open(os.path.join(site, 'ui.js'), encoding='utf-8') as file:
        tidy = re.search(r'^const tidy = .*?;', file.read(), re.M)[0]
    assert tidy in source('lookup.js')
