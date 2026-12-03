from flask import Blueprint, redirect, render_template, url_for

from services.auth import current_user, permissions_of, public_user

main_bp = Blueprint('main', __name__)


@main_bp.route('/')
def index():
    # O acesso sem login é barrado antes (app.require_login); a página já sai com o usuário da sessão
    user = current_user()
    return render_template('index.html', me={"user": public_user(user), "permissions": permissions_of(user)})


@main_bp.route('/login')
def login_page():
    if current_user():
        return redirect(url_for('main.index'))
    return render_template('login.html')
