"""
Checks the mails about new suggestions. No real mail is sent, and the database is in memory.
"""
import smtplib
from datetime import datetime, timedelta

import mongomock
import pytest

import notify_admin

NOW = datetime(2026, 12, 29, 6, 0)


@pytest.fixture
def outbox(monkeypatch):
    """The database, and the mails that would have been sent."""
    client, mails = mongomock.MongoClient(), []

    class Server:
        def __init__(self, host, port, timeout, context):
            assert (host, port) == ('smtp.gmail.com', 465) and context.check_hostname, 'the password only goes to the real server'

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def login(self, user, password):
            if password != 'abcdefghijklmnop':
                raise smtplib.SMTPAuthenticationError(535, b'5.7.8 Username and Password not accepted')

        def send_message(self, mail):
            mails.append(mail)

    monkeypatch.setattr(notify_admin, 'MongoClient', lambda *args, **kwargs: client)
    monkeypatch.setattr(smtplib, 'SMTP_SSL', Server)
    for name in ('SMTP_HOST', 'SMTP_PORT', 'SITE_URL', 'ADMIN_COLLECTION', 'MERCHANTS_COLLECTION'):
        monkeypatch.delenv(name, raising=False)
    for name, value in {'MONGODB_URI': 'mongodb://test.invalid', 'DATABASE_NAME': 'test', 'SMTP_USER': 'site@example.com', 'SMTP_PASSWORD': 'abcd efgh ijkl mnop', 'ADMIN_EMAIL': 'admin@example.com'}.items():
        monkeypatch.setenv(name, value)
    return client['test'], mails


def suggest(db, name, mode='ON', by='visitor', days_ago=0, **more):
    db.admin_approvals.insert_one({'merchant_name': name, 'mode': mode, 'status': 'pending', 'submitted_by': by, 'submitted_at': NOW - timedelta(days=days_ago), **more})


def bodies(mail):
    return mail.get_body(('plain',)).get_content(), mail.get_body(('html',)).get_content()


def test_one_mail_has_everything_new(outbox):
    db, mails = outbox
    db.merchants.insert_many([{'name': 'SAMPLE TELECOM', 'mode': 'NO', 'status': 'approved'}, {'name': 'SAMPLE FOODS', 'mode': 'OFF', 'status': 'approved', 'list': 'hdfc-swiggy'}])
    suggest(db, 'SAMPLE TELECOM', 'ON', by='weekly-excel-sync')
    suggest(db, 'SAMPLE SHOES', 'ON', by='weekly-excel-sync')
    suggest(db, 'SAMPLE FOODS', 'SWIGGY', list='hdfc-swiggy')
    suggest(db, 'SAMPLE GROCER', 'OFF', mcc='5411')
    assert notify_admin.notify() == 4
    [mail] = mails
    assert (mail['Subject'], mail['To']) == ('4 suggestions to review on Cashback Tracker', 'admin@example.com')
    text, page = bodies(mail)
    assert text.splitlines()[:10] == [
        '4 new suggestions to review.', '',
        "In the community's sheet (2)", '  SAMPLE TELECOM: 0% → 5%', '  SAMPLE SHOES: 5%, new', '',
        'Sent by visitors (2)', '  SAMPLE FOODS: 1% → 10% (HDFC Swiggy)', '  SAMPLE GROCER: 1%, new, MCC 5411', '']
    assert not any(line.startswith('From ') for line in text.splitlines()), 'mail programs put a ">" in front of these'
    for body in (text, page):
        assert 'https://projects.sonitmehrotra.com/credit-card-rewards/admin' in body


def test_each_suggestion_is_mailed_once(outbox):
    db, mails = outbox
    suggest(db, 'SAMPLE SHOES')
    db.admin_approvals.insert_one({'merchant_name': 'DECIDED', 'mode': 'ON', 'status': 'rejected'})
    assert notify_admin.notify() == 1
    assert notify_admin.notify() == 0 and len(mails) == 1, 'a quiet day sends nothing'
    suggest(db, 'SAMPLE BOOKS')
    assert notify_admin.notify() == 1
    text, _ = bodies(mails[1])
    assert mails[1]['Subject'] == '1 suggestion to review on Cashback Tracker'
    assert 'SAMPLE BOOKS' in text and 'SAMPLE SHOES' not in text and '1 from earlier mails is still waiting too.' in text


def test_a_mail_that_failed_is_tried_again(outbox, monkeypatch, capsys):
    db, mails = outbox
    suggest(db, 'SAMPLE SHOES')
    monkeypatch.setenv('SMTP_PASSWORD', 'my normal password')
    with pytest.raises(SystemExit) as stopped:
        notify_admin.main()
    assert 'app password' in str(stopped.value)
    monkeypatch.setenv('SMTP_PASSWORD', 'abcdefghijklmnop')
    assert notify_admin.notify() == 1 and len(mails) == 1


def test_without_mail_settings_nothing_happens(outbox, monkeypatch, capsys):
    db, mails = outbox
    suggest(db, 'SAMPLE SHOES')
    monkeypatch.delenv('SMTP_PASSWORD')
    notify_admin.main()
    assert not mails and 'Mails are off' in capsys.readouterr().out
    assert db.admin_approvals.count_documents({'mailed_at': None}) == 1, 'so it is in the first mail once they are on'


def test_names_from_strangers_are_harmless(outbox, capsys):
    db, mails = outbox
    suggest(db, '<a href="https://bad.example">SAMPLE</a>')
    for i in range(45):
        suggest(db, f'SAMPLE {i}', by='weekly-excel-sync')
    notify_admin.main()
    text, page = bodies(mails[0])
    assert '<a href="https://bad' not in page and '&lt;a href' in page
    assert 'and 5 more' in text and 'and 5 more' in page
    assert 'SAMPLE' not in capsys.readouterr().out, "the log is public"
