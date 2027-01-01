"""Redact credentials from messages AND formatted tracebacks."""
import logging
import os
import re

class RedactingFormatter(logging.Formatter):
    def format(self, record):
        value = super().format(record)
        value = re.sub(r'bot[0-9]{6,}:[A-Za-z0-9_-]{20,}', 'bot[REDACTED]', value)
        for key in ('BOT_TOKEN','TURSO_AUTH_TOKEN','LIBSQL_AUTH_TOKEN','ADMIN_WEB_PASSWORD','ADMIN_WEB_SECRET','PERSONAL_SESSION','TELEGRAM_API_HASH'):
            secret = os.getenv(key, '')
            if len(secret) >= 8: value = value.replace(secret, '[REDACTED]')
        return value

def install():
    for handler in logging.getLogger().handlers:
        handler.setFormatter(RedactingFormatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s'))
    logging.getLogger('httpx').setLevel(logging.WARNING)
    logging.getLogger('httpcore').setLevel(logging.WARNING)
