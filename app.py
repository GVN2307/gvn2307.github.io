import os
import json
import datetime
import logging
from flask import Flask, render_template, request, jsonify
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
import bleach

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("CyberPortfolio")

app = Flask(__name__)
# Cryptographically secure 256-bit entropy generated directly from OS CSPRNG
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY') or os.urandom(32).hex()
app.config['MAX_CONTENT_LENGTH'] = 1 * 1024 * 1024  # Enforce 1MB payload ceiling against DoS memory exhaustion

# Enterprise Rate Limiter (Distributed Redis with graceful local in-memory fallback)
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=["200 per day", "50 per hour"],
    storage_uri=os.environ.get('REDIS_URL', 'memory://')
)

PORTFOLIO_DATA_PATH = os.path.join('data', 'portfolio.json')
TRANSMISSIONS_LOG_PATH = os.path.join('data', 'transmissions.txt')
VISITOR_LOG_PATH = os.path.join('data', 'visitor_logs.txt')

def _sanitize_log_field(value, max_len=300):
    """Strip HTML and newlines so log entries cannot forge lines or inject markup."""
    if not isinstance(value, str):
        return ""
    cleaned = bleach.clean(value, tags=[], strip=True)
    return cleaned.replace('\r', ' ').replace('\n', ' ').strip()[:max_len]

def append_log_entry(log_path, entry_text):
    """Append a single UTF-8 log record safely to a .txt file."""
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    with open(log_path, 'a', encoding='utf-8') as f:
        f.write(entry_text + '\n')

def load_data():
    with open(PORTFOLIO_DATA_PATH, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    # Dynamic Badge Auto-Discovery from filesystem
    if not data.get('badges'):
        badge_dir = os.path.join('static', 'badges')
        data['badges'] = []
        if os.path.exists(badge_dir):
            for filename in os.listdir(badge_dir):
                if filename.lower().endswith(('.png', '.jpg', '.jpeg', '.gif')):
                    data['badges'].append({
                        "name": filename.rsplit('.', 1)[0].replace('_', ' ').replace('-', ' ').title(),
                        "image": filename
                    })
    return data

def get_integrity_hash():
    """Generates cryptographic SHA-256 fingerprint of the core configuration data."""
    try:
        import hashlib
        with open(PORTFOLIO_DATA_PATH, 'rb') as f:
            file_hash = hashlib.sha256(f.read()).hexdigest()
        return file_hash[:16]
    except Exception as exc:
        logger.warning(f"Integrity computation fallback: {exc}")
        return "UNKNOWN"

# Deterministic timestamp generated at boot for constant client integrity checks
STATIC_TIMESTAMP = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

def get_render_context():
    data = load_data()
    integrity = get_integrity_hash()
    return {
        "data": data,
        "integrity": integrity,
        "last_scanned": STATIC_TIMESTAMP
    }

@app.after_request
def add_security_headers(response):
    """
    Inject defense-in-depth security response headers (OWASP Secure Headers guidelines).
    """
    csp = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://cdnjs.cloudflare.com; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdnjs.cloudflare.com; "
        "font-src 'self' https://fonts.gstatic.com https://cdnjs.cloudflare.com; "
        "img-src 'self' data: https://images.unsplash.com https://cdn.jsdelivr.net; "
        "connect-src 'self' https://api.ipify.org https://ipapi.co https://api.db-ip.com https://script.google.com https://script.googleusercontent.com; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self';"
    )
    response.headers['Content-Security-Policy'] = csp
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    response.headers['X-XSS-Protection'] = '1; mode=block'
    response.headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains; preload'
    response.headers['Permissions-Policy'] = 'geolocation=(), camera=(), microphone=(), payment=()'
    return response

@app.route('/')
@app.route('/index.html')
def home():
    return render_template('home.html', **get_render_context())

@app.route('/about.html')
def identity():
    return render_template('about.html', **get_render_context())

@app.route('/skills.html')
def capabilities():
    return render_template('skills.html', **get_render_context())

@app.route('/projects.html')
def operations():
    return render_template('projects.html', **get_render_context())

@app.route('/badges.html')
def verified():
    return render_template('badges.html', **get_render_context())

@app.route('/contact.html')
def transmission():
    return render_template('contact.html', **get_render_context())

@app.route('/contact', methods=['POST'])
@limiter.limit("5 per minute")
def contact():
    """
    Handle transmission dispatch with strict schema validation and XSS neutralization.
    Zero HTML tags are permitted in names or message bodies.
    """
    try:
        data = request.get_json(silent=True)
        if not data or not isinstance(data, dict):
            return jsonify({'status': 'error', 'message': 'Invalid JSON transmission'}), 400

        name = data.get('name')
        email = data.get('email')
        message = data.get('message')

        if not name or not email or not message:
            return jsonify({'status': 'error', 'message': 'Missing required fields: name, email, message'}), 400
        
        # Enforce string types and bounds
        if not isinstance(name, str) or not isinstance(email, str) or not isinstance(message, str):
            return jsonify({'status': 'error', 'message': 'Invalid parameter data types'}), 400

        if len(name.strip()) > 100 or len(email.strip()) > 100 or len(message.strip()) > 5000:
            return jsonify({'status': 'error', 'message': 'Field lengths exceed maximum safety thresholds'}), 400

        # Strict XSS Neutralization: strip all tags completely
        safe_name = bleach.clean(name.strip(), tags=[], strip=True)
        safe_message = bleach.clean(message.strip(), tags=[], strip=True)
        
        # Email format and injection validation
        if '@' not in email or '.' not in email or any(c in email for c in ['\r', '\n', '<', '>', '"', '\'']):
            return jsonify({'status': 'error', 'message': 'Invalid email address format'}), 400

        safe_email = email.strip()
        if not app.testing:
            timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
            ip = get_remote_address() or "unknown"
            entry = (
                f"[{timestamp}] IP: {ip}\n"
                f"Name: {safe_name.replace(chr(10), ' ').replace(chr(13), ' ')}\n"
                f"Email: {safe_email}\n"
                f"Message: {safe_message}\n"
                f"{'-' * 60}"
            )
            append_log_entry(TRANSMISSIONS_LOG_PATH, entry)

        logger.info(f"Secure transmission accepted from {safe_name} ({safe_email}) - payload size: {len(safe_message)} chars")
        return jsonify({
            'status': 'success',
            'message': 'Transmission received and logged to transmissions.txt.'
        })
    except Exception as exc:
        logger.error(f"Transmission processing exception: {exc}")
        # Never leak raw stack traces or internal implementation details
        return jsonify({'status': 'error', 'message': 'Internal processing anomaly. Event logged.'}), 500

@app.route('/api/visit', methods=['POST'])
@limiter.limit("30 per minute")
def log_visit():
    """Record a sanitized visitor telemetry entry into data/visitor_logs.txt."""
    try:
        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            return jsonify({'status': 'error', 'message': 'Invalid payload'}), 400

        timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        ip = _sanitize_log_field(payload.get('ip') or get_remote_address() or 'unknown', 64)
        page = _sanitize_log_field(payload.get('page', '/'), 200)
        referrer = _sanitize_log_field(payload.get('referrer', 'direct'), 300) or 'direct'
        ua = _sanitize_log_field(payload.get('userAgent') or request.headers.get('User-Agent', 'unknown'), 300)
        screen = _sanitize_log_field(payload.get('screen', 'unknown'), 40)

        entry = f"[{timestamp}] IP={ip} | PAGE={page} | REF={referrer} | SCREEN={screen} | UA={ua}"
        if not app.testing:
            append_log_entry(VISITOR_LOG_PATH, entry)

        return jsonify({'status': 'ok'}), 200
    except Exception as exc:
        logger.warning(f"Visitor log exception: {exc}")
        return jsonify({'status': 'error'}), 500

@app.errorhandler(404)
def not_found_handler(e):
    return jsonify({'status': 'error', 'message': 'Requested node not found in cyber routing matrix.'}), 404

@app.errorhandler(413)
def request_entity_too_large_handler(e):
    return jsonify({'status': 'error', 'message': 'Payload exceeds 1MB buffer limit (DoS mitigation active).'}), 413

@app.errorhandler(429)
def ratelimit_handler(e):
    return jsonify({'status': 'error', 'message': 'Rate limit exceeded. Request terminated by security firewall.'}), 429

@app.errorhandler(500)
def internal_server_error_handler(e):
    # Mask internal traceback to prevent information leakage
    return jsonify({'status': 'error', 'message': 'Internal Server Error. Anomaly isolated.'}), 500

if __name__ == '__main__':
    logger.info("Initializing CyberPortfolio Engine...")
    debug_mode = os.environ.get("FLASK_DEBUG", "False").lower() in ("true", "1")
    app.run(debug=debug_mode, port=5000)
