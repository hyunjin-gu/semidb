"""CLI 로그인과 역할 검사 (인증 자체는 services.authenticate)."""
import os

import db
import services
from services import require_role  # noqa: F401  (app.py가 auth.require_role로 사용)


def login(conn):
    """환경변수 EQ_USER / EQ_PASSWORD → QRY-01. 사용자 dict 반환."""
    login_id = os.environ.get("EQ_USER")
    password = os.environ.get("EQ_PASSWORD")
    if not login_id or not password:
        raise db.PermissionError("EQ_USER, EQ_PASSWORD 환경변수를 설정하세요")
    return services.authenticate(conn, login_id, password)
