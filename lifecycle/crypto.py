"""라이선스 키 암호화 (Fernet).

암호화 키는 코드·DB에 두지 않는다. 순서대로 찾는다:
  1. 환경 변수 ITAM_LICENSE_KEY
  2. /etc/itam/db.env 의 ITAM_LICENSE_KEY 줄 (DB 설정과 같은 파일)
  3. settings.LICENSE_KEY_SECRET (테스트·개발용)
만들기: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
이 값을 잃어버리면 저장된 키를 읽을 수 없으므로 DB 백업과 따로 보관한다.
"""
import os
from pathlib import Path

from django.conf import settings

from assets.services import ValidationError

ENV_NAME = 'ITAM_LICENSE_KEY'
ENV_FILE = Path('/etc/itam/db.env')


def _secret():
    value = os.environ.get(ENV_NAME, '').strip()
    if not value:
        try:
            for line in ENV_FILE.read_text(encoding='utf-8').splitlines():
                line = line.strip()
                if line.startswith(ENV_NAME + '='):
                    value = line.split('=', 1)[1].strip().strip('"\'')
        except OSError:
            pass
    return value or getattr(settings, 'LICENSE_KEY_SECRET', '')


def _fernet():
    from cryptography.fernet import Fernet
    secret = _secret()
    if not secret:
        raise ValidationError(f'라이선스 키 암호화 설정({ENV_NAME})이 없어 키를 저장·보기 할 수 없습니다. '
                              '관리자에게 서버 설정을 요청해 주세요.')
    try:
        return Fernet(secret.encode())
    except (ValueError, TypeError):
        raise ValidationError(f'라이선스 키 암호화 설정({ENV_NAME}) 값이 올바르지 않습니다.')


def is_configured():
    try:
        _fernet()
        return True
    except ValidationError:
        return False


def encrypt(text):
    return _fernet().encrypt(text.encode('utf-8')).decode('ascii')


def decrypt(token):
    from cryptography.fernet import InvalidToken
    try:
        return _fernet().decrypt(token.encode('ascii')).decode('utf-8')
    except InvalidToken:
        raise ValidationError('키를 풀 수 없습니다. 암호화 설정이 바뀌었는지 관리자에게 확인해 주세요.')


def hint(text):
    s = ''.join(text.split())
    return s[-4:] if len(s) > 4 else ''
