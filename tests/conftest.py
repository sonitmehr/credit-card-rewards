import os
import sys

import mongomock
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
