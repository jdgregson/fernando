import requests
from botocore.exceptions import BotoCoreError, ClientError
from flask import Blueprint, request

from src.services import provider_profiles as profiles


bp = Blueprint("provider_profiles", __name__, url_prefix="/api/provider-profiles")


@bp.before_request
def authenticate_request():
    from src.routes.web import _check_api_key

    if not _check_api_key():
        return {"error": "Unauthorized"}, 401


@bp.errorhandler(ValueError)
def invalid(error):
    return {"error": str(error)}, 400


@bp.errorhandler(RuntimeError)
@bp.errorhandler(requests.RequestException)
def unavailable(error):
    return {
        "error": "Account operation failed. Check authentication and runtime availability."
    }, 502


@bp.errorhandler(BotoCoreError)
@bp.errorhandler(ClientError)
def bedrock_error(error):
    code = (
        error.response["Error"]["Code"]
        if isinstance(error, ClientError)
        else type(error).__name__
    )
    return {
        "error": f"AWS: {code}. Check the host profile, region, and Bedrock permissions."
    }, 502


@bp.post("/<profile_id>/bedrock")
def bedrock(profile_id):
    profiles.update_bedrock(profile_id, request.get_json())
    return {"ok": True}


@bp.get("")
def listing():
    return profiles.public_profiles()


@bp.post("")
def create():
    data = request.get_json()
    profile = profiles.create(
        data["name"], data["backend"], data["provider"], setup=data
    )
    return {"id": profile["id"], "name": profile["name"]}, 201


@bp.post("/<profile_id>/inference")
def inference(profile_id):
    profiles.update_inference(profile_id, request.get_json())
    return {"ok": True}


@bp.get("/providers")
def providers():
    return profiles.providers()


@bp.post("/<profile_id>/default")
def set_default(profile_id):
    profiles.set_default(profile_id, request.get_json()["purpose"])
    return {"ok": True}


@bp.post("/<profile_id>/delete")
def delete(profile_id):
    profiles.delete(profile_id)
    return {"ok": True}


@bp.post("/<profile_id>/default-model")
def set_default_model(profile_id):
    profiles.set_default_model(profile_id, request.get_json()["model"])
    return {"ok": True}


@bp.post("/<profile_id>/native-tool")
def set_native_tool(profile_id):
    data = request.get_json()
    if not isinstance(data, dict):
        raise ValueError("Invalid OpenCode tool setting")
    profiles.set_native_tool(profile_id, data.get("name"), data.get("enabled"))
    return {"ok": True}


@bp.post("/<profile_id>/compaction")
def set_compaction(profile_id):
    data = request.get_json()
    if not isinstance(data, dict) or "compact_at" not in data:
        raise ValueError("Missing compact_at")
    profiles.set_compaction(profile_id, data["compact_at"])
    return {"ok": True}


@bp.get("/<profile_id>/catalog")
def catalog(profile_id):
    return profiles.catalog(profile_id)


@bp.get("/<profile_id>/models")
def models(profile_id):
    return profiles.models(profile_id)


@bp.post("/<profile_id>/authenticate")
def authenticate(profile_id):
    data = request.get_json()
    return profiles.authenticate(
        profile_id,
        data.get("provider"),
        data.get("method"),
        data.get("inputs", {}),
        data.get("key"),
    )


@bp.get("/<profile_id>/authentication/<flow_id>")
def status(profile_id, flow_id):
    return profiles.flow_status(profile_id, flow_id)


@bp.post("/<profile_id>/authentication/<flow_id>")
def complete(profile_id, flow_id):
    data = request.get_json()
    if "callback_url" in data:
        profiles.relay_callback(profile_id, flow_id, data["callback_url"])
    else:
        profiles.complete(profile_id, flow_id, data.get("code"))
    return {"ok": True}


@bp.post("/<profile_id>/authentication/<flow_id>/cancel")
def cancel(profile_id, flow_id):
    profiles.cancel(profile_id, flow_id)
    return {"ok": True}


@bp.post("/chat/<session_id>")
def switch_chat(session_id):
    from src.services.acp import acp_manager

    data = request.get_json()
    acp_manager.switch_profile(session_id, data.get("profile_id"), data.get("model"))
    return {"ok": True}
