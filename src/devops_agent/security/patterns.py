
"""Shared secret-detection patterns."""

SECRET_PATTERNS = [
    # Authorization headers and Bearer tokens.
    r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*",

    # JWTs, including Kubernetes ServiceAccount tokens.
    r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\b",

    # Secret assignments in YAML, logs, and plain text.
    # Quoted JSON keys are handled structurally by input_scanner.py.
    (
        r"""(?im)(?<!["'])\b(?:password|passwd|token|secret|api[_-]?key|"""
        r"""client[_-]?secret|access[_-]?key|private[_-]?key|"""
        r"""client[_-]?key[_-]?data|client[_-]?certificate[_-]?data)"""
        r"""\b\s*[:=]\s*["']?[^\s"',}]+"""
    ),

    # PEM private keys.
    (
        r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"
        r"[\s\S]*?"
        r"-----END [A-Z0-9 ]*PRIVATE KEY-----"
    ),

    # AWS access key IDs.
    r"\bAKIA[0-9A-Z]{16}\b",
    r"\bASIA[0-9A-Z]{16}\b",

    # GitHub tokens.
    r"\bgh[pousr]_[A-Za-z0-9]{20,}\b",

    # GitLab tokens.
    r"\bglpat-[A-Za-z0-9_-]{20,}\b",

    # Slack tokens.
    r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b",

    # Google API keys.
    r"\bAIza[0-9A-Za-z_-]{35}\b",

    # Stripe secret and restricted keys.
    r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}\b",

    # npm tokens.
    r"\bnpm_[A-Za-z0-9]{20,}\b",

    # PyPI tokens.
    r"\bpypi-[A-Za-z0-9_-]{50,}\b",

    # Credentials embedded in URLs.
    r"(?i)\b[a-z][a-z0-9+.-]*://[^/\s:@]+:[^@\s/]+@",

    # Database connection strings.
    (
        r"(?i)\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis)"
        r"://[^/\s:@]+:[^@\s/]+@"
    ),

    # Azure storage connection strings.
    (
        r"(?i)DefaultEndpointsProtocol=https?;"
        r"AccountName=[^;]+;AccountKey=[^;]+"
    ),

    # Environment variable assignments.
    (
        r"""(?im)\b(?:AWS_SECRET_ACCESS_KEY|AWS_SESSION_TOKEN|"""
        r"""GOOGLE_API_KEY|GITHUB_TOKEN|GITLAB_TOKEN|"""
        r"""SLACK_BOT_TOKEN|DATABASE_URL|DB_PASSWORD|"""
        r"""KUBECONFIG_TOKEN|K8S_SERVER_TOKEN)"""
        r"""\s*=\s*["']?[^\s"',]+"""
    ),

    # Docker registry authentication fields.
    r"""(?i)["']auth["']\s*:\s*["'][A-Za-z0-9+/=]+["']""",

    # Kubernetes TLS private key data.
    r"""(?im)["']?tls\.key["']?\s*:\s*["']?[A-Za-z0-9+/=\r\n]+""",

    # Kubernetes Docker configuration secret fields.
    (
        r"""(?im)["']?(?:\.dockerconfigjson|\.dockercfg)["']?"""
        r"""\s*:\s*["']?[A-Za-z0-9+/=\r\n]+"""
    ),
]


# Used when scanning structured dictionaries rather than serialized text.
SENSITIVE_FIELD_NAMES = {
    "password",
    "passwd",
    "token",
    "secret",
    "api_key",
    "api-key",
    "client_secret",
    "client-secret",
    "access_key",
    "access-key",
    "secret_access_key",
    "private_key",
    "private-key",
    "authorization",
    "client_key_data",
    "client_certificate_data",
    "k8s_server_token",
    "kubeconfig_token",
}
