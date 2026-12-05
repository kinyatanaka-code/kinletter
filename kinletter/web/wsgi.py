"""本番起動用（gunicorn kinletter.web.wsgi:app）"""
from .app import create_app

app = create_app()
