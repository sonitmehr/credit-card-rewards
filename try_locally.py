#!/usr/bin/env python3
"""
Starts the site on this computer with a pretend database, to try things out safely.
Suggestions and approvals only live in memory: they never reach the real database, and stopping the program forgets them.
The merchant lists are copied from the live site, so names are compared with the real ones.

Usage: python try_locally.py
"""
import contextlib
import io
import json
import os
import subprocess
import sys
from urllib.request import urlopen

ROOT = os.path.dirname(os.path.abspath(__file__))
LIVE_SITE = 'https://projects.sonitmehrotra.com/credit-card-rewards'
PORT = 5001  # python web/app.py uses 5000
ADMIN_PASSWORD = 'test'

try:
    import mongomock
    import pymongo
except ImportError:
    # Another Python on this computer, such as Anaconda's, may not have it. The project's own does.
    project_python = os.path.join(ROOT, 'web', 'venv', *(('Scripts', 'python.exe') if os.name == 'nt' else ('bin', 'python')))
    if os.path.exists(project_python) and os.path.realpath(sys.executable) != os.path.realpath(project_python):
        try:
            sys.exit(subprocess.call([project_python, __file__]))
        except KeyboardInterrupt:
            sys.exit()
    sys.exit('This needs a few more packages. Install them with: python -m pip install -r requirements-dev.txt')


def copy_live_list(card):
    """
    The approved merchants on the live site's list for a card, as the database would have them.
    """
    with urlopen(f"{LIVE_SITE}/api/merchants/all?card={card['id']}", timeout=20) as reply:
        merchants = json.load(reply)['merchants']
    fields = {'status': 'approved', **({'list': card['list']} if card['list'] else {})}
    return [{'name': merchant['name'], 'mode': merchant['mode'], **fields, **({'mcc': merchant['mcc']} if merchant['mcc'] else {})}
            for merchant in merchants if merchant.get('status') == 'approved' and 'seen_on' not in merchant]


def main():
    client = mongomock.MongoClient()
    pymongo.MongoClient = lambda *args, **kwargs: client  # whatever .env says, the app gets the pretend database
    os.environ.update(MONGODB_URI='mongodb://pretend.invalid', DATABASE_NAME='pretend', ADMIN_PASSWORD=ADMIN_PASSWORD, SECRET_KEY='pretend', URL_PREFIX='', SITE_URL='')
    sys.path.insert(0, os.path.join(ROOT, 'web'))
    print('Copying the merchant lists from the live site…')
    with contextlib.redirect_stdout(io.StringIO()):  # the app thinks it's using the real database, and says so
        import app
        try:
            merchants = [merchant for card in app.CARDS.values() for merchant in copy_live_list(card)]
            client['pretend'].merchants.delete_many({})
            client['pretend'].merchants.insert_many(merchants)
            app.load_merchants()
            problem = ''
        except OSError as error:
            problem = f'Could not copy them ({error}), so this uses the short list in merchants.csv.'
    if problem:
        print(problem)

    print(f'\nOpen     http://localhost:{PORT}/contribute')
    print(f'Admin    http://localhost:{PORT}/admin (password: {ADMIN_PASSWORD})')
    print('Nothing you do there reaches the real database. Press Ctrl+C to stop.\n')
    app.app.run(host='127.0.0.1', port=PORT)


if __name__ == '__main__':
    main()
