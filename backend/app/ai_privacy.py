"""Remove recognizable credentials and contact information from model inputs."""
import re

SECRET = re.compile(
    r'(?i)(?:\b(?:gsk_|gh[pousr]_|github_pat_|sk-)[\w-]{20,}|'
    r'\beyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{16,}|'
    r'\b[\w.+-]+@[\w.-]+\.[a-zа-я]{2,}|'
    r'\b(?:https?|postgres(?:ql)?(?:\+\w+)?)://[^\s/@]+:[^\s/@]+@[^\s]+|'
    r'(?:пароль|токен|секрет|password|api[_ -]?key|bearer)\s*(?:[:=]\s*|\s+)[^\s,;]{6,})'
)


def redact(value):
    return SECRET.sub('[скрыто]', value).replace('\x00', '')
