from flask import Flask
from flask_socketio import SocketIO
from src.config import config
import os

socketio = SocketIO()


def create_app(config_name=None):
    from src.services.context_templates import sync_harness_settings

    role = os.environ.get('FERNANDO_ROLE', 'runtime')
    if role != 'web':
        sync_harness_settings()

    if config_name is None:
        config_name = os.environ.get("FLASK_ENV", "development")

    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.from_object(config[config_name])

    # Support for proxy path prefix
    from werkzeug.middleware.proxy_fix import ProxyFix

    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    if role != 'web':
        socketio.init_app(
            app,
            cors_allowed_origins=app.config["ALLOWED_ORIGINS"],
            path=os.environ.get("SOCKET_PATH", "socket.io"),
        )

    from src.routes import web, file_browser, jobs, repositories, provider_profiles

    app.register_blueprint(web.bp)
    app.register_blueprint(file_browser.bp)
    app.register_blueprint(jobs.bp)
    app.register_blueprint(repositories.bp)
    app.register_blueprint(provider_profiles.bp)
    if role != 'web':
        from src.routes import websocket
        websocket.register_handlers(socketio)

    if 'FERNANDO_ROLE' in os.environ:
        from src.services.service_boundary import install_boundary
        install_boundary(app, role)

    @app.after_request
    def add_no_cache_headers(response):
        response.headers["Cache-Control"] = (
            "no-store, no-cache, must-revalidate, max-age=0"
        )
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
        return response

    # Check if RAG index migration is needed (old format -> sentence-based)
    from src.services import rag
    if role != 'web':
        rag.maybe_start_migration()

    return app
