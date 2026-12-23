import re
from contextlib import closing

import boto3
import botocore.session
from botocore.config import Config
from botocore.exceptions import NoCredentialsError
from src.services.bedrock_cache import cache_fields


def settings(data):
    allowed = {"backend", "provider", "name", "aws_profile", "region", "model_ids"}
    if set(data) - allowed:
        raise ValueError(
            "Bedrock only accepts a host AWS profile, region, and model IDs"
        )
    profile = data.get("aws_profile")
    region = data.get("region", "")
    models = data.get("model_ids", [])
    if not isinstance(profile, str) or not profile.strip():
        raise ValueError("Enter an AWS profile name")
    if not isinstance(region, str) or (
        region and not re.fullmatch(r"[a-z]{2,4}(-[a-z0-9]+)+-\d+", region)
    ):
        raise ValueError("Enter a valid AWS region")
    if not isinstance(models, list) or not all(
        isinstance(m, str) and re.fullmatch(r"[\w.:/-]{1,2048}", m, re.ASCII)
        for m in models
    ):
        raise ValueError("Enter valid Bedrock model or inference profile IDs")
    account = {
        "aws_profile": profile.strip(),
        "region": region,
        "model_ids": list(dict.fromkeys(models)),
    }
    session(account)
    return account


def session(account):
    core = botocore.session.Session(profile=account["aws_profile"])
    scoped = core.get_scoped_config()
    region = account["region"] or scoped.get("region")
    if not region:
        raise ValueError("Specify a region here or in the named AWS profile")
    resolver = core.get_component("credential_provider")
    for method in ("ec2-credentials-file", "boto-config", "container-role", "iam-role"):
        resolver.remove(method)
    return boto3.Session(botocore_session=core, region_name=region)


def client(account, service):
    aws = session(account)
    if aws.get_credentials() is None:
        raise NoCredentialsError()
    return closing(
        aws.client(
            service,
            config=Config(signature_version="v4", read_timeout=300, connect_timeout=10),
        )
    )


def inference_profiles(api):
    params = {}
    while True:
        page = api.list_inference_profiles(**params)
        yield from (
            p for p in page["inferenceProfileSummaries"] if p["status"] == "ACTIVE"
        )
        if not page.get("nextToken"):
            return
        params = {"nextToken": page["nextToken"]}


def profile_fields(profile):
    if "." in profile["inferenceProfileId"]:
        return cache_fields(profile["inferenceProfileId"])
    policies = {cache_fields(target["modelArn"]) for target in profile["models"]}
    return policies.pop() if len(policies) == 1 else ()


def session_fields(account, model):
    if account["model_ids"] or "." in model:
        return cache_fields(model)
    with client(account, "bedrock") as api:
        return next(
            (
                profile_fields(p)
                for p in inference_profiles(api)
                if p["inferenceProfileId"] == model
            ),
            (),
        )


def model_choices(items):
    return {"models": sorted(items, key=lambda item: not item["explicit_caching"])}


def models(account):
    if account["model_ids"]:
        return model_choices(
            [
                {"id": m, "name": m, "explicit_caching": bool(cache_fields(m))}
                for m in account["model_ids"]
            ]
        )
    with client(account, "bedrock") as api:
        items = {
            m["modelId"]: (m["modelName"], cache_fields(m["modelId"]))
            for m in api.list_foundation_models(
                byInferenceType="ON_DEMAND", byOutputModality="TEXT"
            )["modelSummaries"]
            if m.get("responseStreamingSupported") and "TEXT" in m["inputModalities"]
        }
        for p in inference_profiles(api):
            items[p["inferenceProfileId"]] = (
                p["inferenceProfileName"],
                profile_fields(p),
            )
    return model_choices(
        [
            {"id": key, "name": f"{name} ({key})", "explicit_caching": bool(fields)}
            for key, (name, fields) in sorted(items.items())
        ]
    )
