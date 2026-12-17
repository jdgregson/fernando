from flask import Blueprint, current_app, request
import os
import signal
import subprocess

from src.services import repositories


bp = Blueprint("repositories", __name__)
PUBLIC_ACTIONS = {"create", "request_unlock"}
BROWSER_ACTIONS = {
    "generate",
    "unlock",
    "lock",
    "dismiss",
    "verify",
    "clone",
    "delete",
    "update",
}


@bp.before_request
def authenticate():
    from src.routes.web import _check_api_key

    if not _check_api_key():
        return {"error": "Unauthorized"}, 401
    if request.method != "GET":
        if request.headers.get("Origin") not in current_app.config["ALLOWED_ORIGINS"]:
            return {"error": "Invalid origin"}, 403


@bp.errorhandler(repositories.RepositoryError)
def repository_error(error):
    return {"error": str(error)}, error.status


@bp.get("/api/repositories")
def listing():
    return repositories.call("list")


@bp.post("/api/repositories/<action>")
def browser_action(action):
    if action not in PUBLIC_ACTIONS | BROWSER_ACTIONS:
        return {"error": "Unknown repository action"}, 404
    if action == "clone":
        return repositories.clone_repository(request.get_json()), 202
    if action == "verify":
        data = request.get_json()
        access = repositories.git_access(data["repository_id"])
        process = subprocess.Popen(
            [
                "git",
                "-c",
                "core.sshCommand=" + access["git_ssh_command"],
                "ls-remote",
                access["remote"],
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
        try:
            output, error = process.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            return {"error": "Repository verification timed out"}, 504
        if process.returncode:
            return {
                "error": error.strip()[:2000] or "Repository verification failed"
            }, 400
        return {"verified": True, "write_permission": "GitHub deploy key setting"}
    return repositories.call(action, request.get_json())
