"""Login e logout. Não há autocadastro: contas são criadas pela administração
(flask --app app create-user ...)."""
from flask import Blueprint, jsonify, request

from services import auth

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")


def _me_payload():
    user = auth.current_user()
    return {
        "user": auth.public_user(user),
        "permissions": auth.permissions_of(user),
        "roles": auth.ROLES,
    }


@auth_bp.get("/me")
def me():
    return jsonify(_me_payload())


@auth_bp.post("/login")
def login():
    data = request.get_json(silent=True) or {}
    user = auth.authenticate((data.get("username") or "").strip().lower(), data.get("password") or "")
    if not user:
        return jsonify({"error": "Usuário ou senha inválidos."}), 401
    auth.login_user(user)
    return jsonify(_me_payload())


@auth_bp.post("/logout")
def logout():
    auth.logout_user()
    return jsonify({"ok": True})

