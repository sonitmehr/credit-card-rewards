#!/usr/bin/env python3
"""
Mails the admin about suggestions that wait at /admin and weren't in an earlier mail.
They come from visitors, and from the job that reads the community's sheet. If there's nothing new, it sends nothing.
Runs locally, and after the daily sync on GitHub Actions. Without the mail settings it only says so, because the site works without mails too.
Anyone can read the log of a public repository's jobs, so this only prints numbers. The names are in the mail.

Settings, in .env or in the repository's secrets:
- SMTP_USER and SMTP_PASSWORD: the mail account to send from. For Gmail, the password is an app password.
- ADMIN_EMAIL: where to send the mails, if not to SMTP_USER
- SMTP_HOST and SMTP_PORT: if it isn't a Gmail account
"""
import html
import json
import os
import smtplib
import ssl
import sys
from datetime import datetime, timezone
from email.message import EmailMessage

# Force UTF-8 output
if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

# Load environment variables if running locally
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env'))
except ImportError:
    pass

from pymongo import MongoClient

ROOT = os.path.dirname(os.path.abspath(__file__))
SHEET_SYNC = 'weekly-excel-sync'  # how sync_excel_merchants.py signs its suggestions, from when it ran once a week
MOST_LINES = 40  # for each source. The admin page has them all


def setting(name, default=''):
    return (os.environ.get(name) or default).strip()


def load_cards():
    """
    What each merchant list's card is called and pays, by the name of the list. The SBI card's list has no name.
    """
    cards = {}
    folder = os.path.join(ROOT, 'web', 'cards')
    for filename in sorted(os.listdir(folder)):
        with open(os.path.join(folder, filename), encoding='utf-8') as file:
            card = json.load(file)
        cards[card['list']] = card
    return cards


def describe(suggestion, cards, merchants):
    """
    One suggestion as a merchant's name and what's new about it, such as ('AIRTEL', '0% → 5%') or ('CROMA', '5%, new').
    """
    card = cards.get(suggestion.get('list'))
    rates = card['rates'] if card else {}

    def percent(mode):
        return f"{rates[mode]['percent']}%" if mode in rates else mode

    news = percent(suggestion.get('mode', ''))
    current = merchants.find_one({'name': suggestion.get('merchant_name'), 'list': suggestion.get('list')})
    if not current:
        news += ', new'
    elif current.get('mode') != suggestion.get('mode'):
        news = f"{percent(current.get('mode'))} → {news}"
    if suggestion.get('mcc'):
        news += f", MCC {suggestion['mcc']}"
    if suggestion.get('list') and card:
        news += f" ({card['short']})"
    return suggestion.get('merchant_name', ''), news


def count(number, word):
    return f"{number} {word}{'' if number == 1 else 's'}"


def write_mail(groups, waiting_before, admin_page):
    """
    The mail as plain text and as HTML. Strangers chose the names in it, so the HTML has them escaped.
    """
    total = sum(len(lines) for _, lines in groups)
    before = f"{waiting_before} from earlier mails {'is' if waiting_before == 1 else 'are'} still waiting too." if waiting_before else ''
    text, rows = [f"{count(total, 'new suggestion')} to review.", ''], []
    for title, lines in groups:
        if not lines:
            continue
        text.append(f'{title} ({len(lines)})')
        rows.append(f'<tr><td colspan="2" style="padding:18px 0 6px;font-weight:bold">{title} ({len(lines)})</td></tr>')
        for name, news in lines[:MOST_LINES]:
            text.append(f'  {name}: {news}')
            rows.append(f'<tr><td style="padding:6px 16px 6px 0;border-top:1px solid #e0dbec">{html.escape(name)}</td><td style="padding:6px 0;border-top:1px solid #e0dbec;white-space:nowrap">{html.escape(news)}</td></tr>')
        if len(lines) > MOST_LINES:
            text.append(f'  and {len(lines) - MOST_LINES} more')
            rows.append(f'<tr><td colspan="2" style="padding:6px 0;border-top:1px solid #e0dbec">and {len(lines) - MOST_LINES} more</td></tr>')
        text.append('')
    text += [*([before, ''] if before else []), f'Approve or reject them: {admin_page}']
    page = f"""<div style="max-width:600px;color:#1c1135;font:16px/1.5 Arial,sans-serif">
<p style="margin:0;font-size:20px;font-weight:bold">{count(total, 'new suggestion')} to review</p>
<table style="width:100%;border-collapse:collapse;font-size:15px">{''.join(rows)}</table>
<p style="margin:24px 0 0"><a href="{html.escape(admin_page)}" style="display:inline-block;padding:12px 22px;border-radius:10px;background:#ffdf1f;color:#1c1135;font-weight:bold;text-decoration:none">Approve or reject them</a></p>
{f'<p style="margin:16px 0 0;color:#625a78">{before}</p>' if before else ''}
</div>"""
    return f"{count(total, 'suggestion')} to review on Cashback Tracker", '\n'.join(text), page


def send(subject, text, page):
    user, port = setting('SMTP_USER'), int(setting('SMTP_PORT', '465'))
    mail = EmailMessage()
    mail['Subject'], mail['From'], mail['To'] = subject, f'Cashback Tracker <{user}>', setting('ADMIN_EMAIL', user)
    mail.set_content(text)
    mail.add_alternative(page, subtype='html')
    host, secure = setting('SMTP_HOST', 'smtp.gmail.com'), ssl.create_default_context()  # checks that it's really that server before it gets the password
    with smtplib.SMTP_SSL(host, port, timeout=30, context=secure) if port == 465 else smtplib.SMTP(host, port, timeout=30) as server:
        if port != 465:
            server.starttls(context=secure)
        server.login(user, setting('SMTP_PASSWORD').replace(' ', ''))  # Google shows app passwords in four groups
        server.send_message(mail)


def notify():
    """
    Sends the mail, and returns how many suggestions were in it.
    """
    if not (setting('SMTP_USER') and setting('SMTP_PASSWORD')):
        print('✉️ Mails are off, because SMTP_USER and SMTP_PASSWORD are not set.')
        return 0
    if not setting('MONGODB_URI'):
        raise ValueError('MONGODB_URI environment variable is missing!')

    client = MongoClient(setting('MONGODB_URI'), serverSelectionTimeoutMS=10000, connectTimeoutMS=10000, socketTimeoutMS=10000)
    db = client[setting('DATABASE_NAME', 'sbi_cashback_tracking')]
    approvals, merchants = db[setting('ADMIN_COLLECTION', 'admin_approvals')], db[setting('MERCHANTS_COLLECTION', 'merchants')]
    new = list(approvals.find({'status': 'pending', 'mailed_at': None}).sort('submitted_at', 1))
    if not new:
        print('✨ No new suggestions, so no mail.')
        return 0

    cards = load_cards()
    from_sheet = [describe(suggestion, cards, merchants) for suggestion in new if suggestion.get('submitted_by') == SHEET_SYNC]
    from_visitors = [describe(suggestion, cards, merchants) for suggestion in new if suggestion.get('submitted_by') != SHEET_SYNC]
    waiting_before = approvals.count_documents({'status': 'pending'}) - len(new)
    site = setting('SITE_URL', 'https://projects.sonitmehrotra.com/credit-card-rewards').rstrip('/')
    send(*write_mail([("In the community's sheet", from_sheet), ('Sent by visitors', from_visitors)], waiting_before, f'{site}/admin'))

    # Only now, so that they're in the next mail if this one couldn't be sent
    approvals.update_many({'_id': {'$in': [suggestion['_id'] for suggestion in new]}}, {'$set': {'mailed_at': datetime.now(timezone.utc)}})
    print(f'✅ Sent a mail about {len(from_sheet)} from the sheet and {len(from_visitors)} from visitors.')
    return len(new)


def main():
    try:
        notify()
    except smtplib.SMTPAuthenticationError:
        sys.exit('❌ The mail account refused the login. For Gmail, SMTP_PASSWORD has to be an app password.')
    except Exception as error:
        sys.exit(f'❌ Could not send the mail: {error}')


if __name__ == '__main__':
    main()
