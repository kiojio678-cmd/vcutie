"""Signed, read-only export of the existing public broadcast keyboard."""
from __future__ import annotations
import base64
import hashlib
import hmac
import json
import re
import zlib
from urllib.parse import urlsplit

PREFIX = 'DEMO_BUTTONS_V1:'
MAX_RAW = 32000


def validate_rows(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 60:
        raise ValueError('Expected a non-empty public URL keyboard')
    result = []
    count = 0
    for row in rows:
        if not isinstance(row, list) or not 1 <= len(row) <= 8:
            raise ValueError('Invalid button row')
        out = []
        for button in row:
            if not isinstance(button, dict) or set(button) != {'text', 'url'}:
                raise ValueError('Only public URL buttons may be exported')
            text, url = button['text'], button['url']
            if not isinstance(text, str) or not isinstance(url, str) or not 1 <= len(text) <= 256 or len(url) > 2000:
                raise ValueError('Invalid button text or URL')
            p = urlsplit(url)
            if p.scheme != 'https' or not p.hostname or p.username or p.password or any(c.isspace() for c in url):
                raise ValueError('Expected public HTTPS buttons')
            out.append({'text': text, 'url': url})
            count += 1
        result.append(out)
    if count > 90:
        raise ValueError('Too many public buttons')
    return result


def pack(rows, secret):
    if len(secret) < 32:
        raise ValueError('DEMO_BRIDGE_SECRET must be at least 32 characters')
    raw = json.dumps(validate_rows(rows), ensure_ascii=False, separators=(',', ':')).encode()
    if len(raw) > MAX_RAW:
        raise ValueError('Keyboard too large')
    payload = base64.urlsafe_b64encode(zlib.compress(raw, 9)).decode().rstrip('=')
    signature = hmac.new(secret.encode(), (PREFIX+payload).encode(), hashlib.sha256).hexdigest()
    packet = PREFIX + payload + '.' + signature
    if len(packet) > 3900:
        raise ValueError('Keyboard export too large for one Telegram message')
    return packet


def unpack(packet, secret):
    if len(secret) < 32 or len(packet) > 3900 or not packet.startswith(PREFIX):
        raise ValueError('Invalid public button sync packet')
    payload, sep, signature = packet[len(PREFIX):].rpartition('.')
    if not sep or not re.fullmatch(r'[A-Za-z0-9_-]+', payload) or not re.fullmatch(r'[a-f0-9]{64}', signature):
        raise ValueError('Invalid sync format')
    expected = hmac.new(secret.encode(), (PREFIX+payload).encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        raise ValueError('Signature mismatch: check the same DEMO_BRIDGE_SECRET in both bots')
    try:
        compressed = base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4))
        decoder = zlib.decompressobj()
        raw = decoder.decompress(compressed, MAX_RAW + 1)
        if len(raw) > MAX_RAW or decoder.unconsumed_tail or not decoder.eof or decoder.unused_data:
            raise ValueError('Invalid sync size')
        return validate_rows(json.loads(raw.decode()))
    except (ValueError, TypeError, zlib.error, UnicodeError) as exc:
        raise ValueError('Invalid signed public keyboard') from exc
