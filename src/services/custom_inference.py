import json
import re
from pathlib import Path

import requests


ID = "custom-inference"
NAME = "Custom OpenAI-compatible"
RESERVED = {
    "host",
    "connection",
    "content-length",
    "transfer-encoding",
    "upgrade",
    "te",
    "trailer",
    "expect",
    "proxy-authorization",
    "proxy-connection",
    "__proto__",
    "constructor",
    "prototype",
}


def path(profile):
    return Path(profile["data_home"]) / "inference.json"


def load(profile):
    return json.loads(path(profile).read_text())


def request_headers(values, saved):
    if not isinstance(values, dict):
        raise ValueError("Expected a mapping of header names to values")
    headers = {}
    seen = set()
    for name, value in values.items():
        if (
            not re.fullmatch(r"[A-Za-z0-9!#$%&'*+.^_`|~-]+", name)
            or name.lower() in RESERVED
        ):
            raise ValueError("Invalid or reserved HTTP header name")
        if name.lower() in seen:
            raise ValueError("Header names must be unique")
        seen.add(name.lower())
        if value is None:
            value = saved.get(name)
        if (
            not isinstance(value, str)
            or not re.fullmatch(r"[!-~][ -~]*", value)
            or re.search(r"\{(?:file|env):", value)
        ):
            raise ValueError("Enter a valid single-line value for each new header")
        headers[name] = value
    return headers


def settings(data, previous=None):
    context = data.get("context")
    if type(context) is not int or not 1 <= context <= 2147483647:
        raise ValueError("Enter a positive integer context window in tokens")
    url = previous["url"] if previous else data.get("url")
    if not isinstance(url, str) or not re.fullmatch(
        r"https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?(?:/[a-zA-Z0-9._~-]+)*/?", url
    ):
        raise ValueError("Enter an HTTPS API base URL including the API version")
    saved = previous["headers"] if previous else {}
    headers = request_headers(data.get("headers", saved), saved)
    config = {"url": url.rstrip("/"), "context": context, "headers": headers}
    discover(config)
    return config


def discover(config):
    with requests.Session() as session:
        session.trust_env = False
        response = session.get(
            config["url"] + "/models",
            headers=config["headers"],
            timeout=10,
            allow_redirects=False,
        )
    if response.status_code != 200:
        raise ValueError(
            f"Model discovery failed (HTTP {response.status_code}). Check the URL and request headers."
        )
    payload = response.json()
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not rows:
        raise ValueError("No models returned by /models")
    ids = {}
    for row in rows:
        model = row.get("id") if isinstance(row, dict) else None
        if (
            not isinstance(model, str)
            or not model.strip()
            or "{" in model
            or model in ("__proto__", "constructor", "prototype")
            or any(
                token == model or (len(token) >= 8 and token in model)
                for token in config["headers"].values()
            )
        ):
            raise ValueError("Invalid model ID returned by /models")
        ids[model] = None
    return list(ids)


def provider(profile, selected):
    config = load(profile)
    ids = discover(config)
    if selected not in {ID + "/" + model for model in ids}:
        raise ValueError("Select a model currently served by this endpoint")
    context = config["context"]
    return {
        "npm": "@ai-sdk/openai-compatible",
        "name": NAME,
        "options": {"baseURL": config["url"], "headers": config["headers"]},
        "models": {
            model: {
                "name": model,
                "tool_call": True,
                "limit": {"context": context, "output": max(1, context // 4)},
            }
            for model in ids
        },
    }
