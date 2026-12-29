"""
Runs the Flask app as a Cloud Function for Firebase.
Firebase Hosting sends /credit-card-rewards here (see firebase.json in the project root).
"""
import os

from firebase_functions import https_fn, options

os.environ.setdefault('URL_PREFIX', '/credit-card-rewards')
os.environ.setdefault('SITE_URL', 'https://projects.sonitmehrotra.com/credit-card-rewards')  # change this to deploy your own copy
os.environ.setdefault('EXTENSION_URL', '')  # the extension's page in the Chrome Web Store, once it's published
os.environ.setdefault('EDGE_EXTENSION_URL', '')  # and its page in Microsoft Edge Add-ons


@https_fn.on_request(
    region='asia-east1',  # Taiwan: of the regions that work best with Firebase Hosting, the closest to India
    memory=options.MemoryOption.MB_512,
    timeout_sec=60,
    max_instances=1,  # Keeps a traffic spike from multiplying the bill
    secrets=['MONGODB_URI', 'ADMIN_PASSWORD', 'SECRET_KEY'],
)
def credit_card_rewards(req: https_fn.Request) -> https_fn.Response:
    # Imported here because Firebase also loads this file while deploying, before the secrets exist
    from app import app
    return https_fn.Response.from_app(app.wsgi_app, req.environ)
