import time
import uuid

import jwt
from django.conf import settings

from .authorities import effective_authorities


def generate_access_token(user):
    config = settings.JWT
    now = int(time.time())
    expires_in = config['EXPIRY_MINUTES'] * 60
    roles = sorted({assignment.role for assignment in user.roles.all()})
    claims = {
        'sub': str(user.id),
        'email': user.email,
        'role': roles,
        'authority': effective_authorities(roles),
        'iss': config['ISSUER'],
        'iat': now,
        'nbf': now,
        'exp': now + expires_in,
        'jti': str(uuid.uuid4()),
    }
    access_token = jwt.encode(claims, config['SECRET'], algorithm=config['ALGORITHM'])
    return {'access_token': access_token, 'expires_in': expires_in}