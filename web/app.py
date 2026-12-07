import getpass
import os
from datetime import date, datetime

import click
from flask import Flask, jsonify, redirect, request, url_for
from flask.json.provider import DefaultJSONProvider

from config import Config
from extensions import init_db_clients
from routes.api import api_bp
from routes.auth import auth_bp
from routes.governance import gov_bp
from routes.main import main_bp

# Cabeçalho exigido em requisições que alteram estado (proteção simples contra CSRF:
# formulários de outros sites não conseguem enviar cabeçalhos customizados).
CSRF_HEADER = "X-OntoCube"

# Sem login, nada da plataforma fica acessível: só a tela de login, o POST que autentica e a
# folha de estilo usada pela tela de login.
PUBLIC_ENDPOINTS = frozenset({"main.login_page", "auth.login"})
PUBLIC_STATIC_FILES = frozenset({"index.css"})

# A SECRET_KEY assina o cookie de sessão: quem a conhece fabrica uma sessão de qualquer usuário
# sem senha. Fora do modo debug, chaves conhecidas (as do repositório) ou curtas impedem o boot.
KNOWN_SECRET_KEYS = frozenset({"", "dev-secret-key-mude-em-producao"})
MIN_SECRET_KEY_LENGTH = 32


def debug_enabled():
    return os.getenv("FLASK_DEBUG", "0") == "1"


def check_secret_key(app):
    key = app.config.get("SECRET_KEY") or ""
    if key not in KNOWN_SECRET_KEYS and len(key) >= MIN_SECRET_KEY_LENGTH:
        return
    problem = ("SECRET_KEY padrão do repositório" if key in KNOWN_SECRET_KEYS
               else f"SECRET_KEY com menos de {MIN_SECRET_KEY_LENGTH} caracteres")
    hint = 'gere uma com: python -c "import secrets; print(secrets.token_hex(32))"'
    if debug_enabled():
        print(f"[AUTH] Aviso: {problem}. Aceita só porque FLASK_DEBUG=1; {hint}")
        return
    raise RuntimeError(f"{problem}: com ela qualquer pessoa forja uma sessão de login. "
                       f"Defina SECRET_KEY no .env ({hint}) ou use FLASK_DEBUG=1 só em desenvolvimento.")


class IsoJSONProvider(DefaultJSONProvider):
    @staticmethod
    def default(o):
        if isinstance(o, (datetime, date)):
            return o.isoformat()
        return DefaultJSONProvider.default(o)


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)
    check_secret_key(app)
    app.json = IsoJSONProvider(app)

    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
    os.makedirs(app.config['REPOS_DIR'], exist_ok=True)

    init_db_clients(app)

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(gov_bp)
    app.register_blueprint(api_bp)

    @app.before_request
    def require_login():
        endpoint = request.endpoint
        if endpoint in PUBLIC_ENDPOINTS:
            return None
        if endpoint == "static" and (request.view_args or {}).get("filename") in PUBLIC_STATIC_FILES:
            return None
        from services.auth import current_user
        if current_user():
            return None
        if request.path.startswith("/api/"):
            return jsonify({"error": "Faça login para acessar a plataforma."}), 401
        return redirect(url_for("main.login_page"))

    @app.before_request
    def csrf_guard():
        if request.path.startswith("/api/") and request.method in ("POST", "PUT", "PATCH", "DELETE"):
            if request.headers.get(CSRF_HEADER) != "1":
                return jsonify({"error": "Requisição recusada (cabeçalho de segurança ausente)."}), 403

    @app.after_request
    def publish_events(response):
        # Eventos gravados no outbox durante a requisição vão para o Redis Stream logo após o commit.
        # Se o Redis estiver fora, ficam no outbox e o serviço de agentes reenvia.
        if request.path.startswith("/api/") and request.method in ("POST", "PUT", "PATCH", "DELETE") \
                and response.status_code < 400:
            from services.events import try_relay
            try_relay()
        return response

    @app.errorhandler(413)
    def file_too_large(_err):
        limit_mb = app.config['MAX_CONTENT_LENGTH'] // (1024 * 1024)
        return jsonify({"error": f"Conteúdo maior que o limite de {limit_mb} MB"}), 413

    @app.cli.command("create-user")
    @click.argument("username")
    @click.argument("role", type=click.Choice(["engenheiro", "especialista", "stakeholder"]))
    @click.option("--name", "display_name", default=None, help="Nome exibido")
    def create_user_cmd(username, role, display_name):
        """Cria um usuário com papel (ex.: flask --app app create-user maria especialista)."""
        from services.auth import create_user
        password = getpass.getpass("Senha: ")
        if len(password) < 8:
            raise click.ClickException("A senha deve ter pelo menos 8 caracteres.")
        if not create_user(username.lower(), display_name or username, password, role):
            raise click.ClickException("Usuário já existe.")
        click.echo(f"Usuário {username} criado com papel {role}.")

    return app


if __name__ == "__main__":
    app = create_app()
    # Debug (reloader + debugger interativo) só quando pedido explicitamente
    app.run(host="0.0.0.0", port=5000, debug=debug_enabled())
