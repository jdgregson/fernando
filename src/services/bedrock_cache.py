import re


CLAUDE = {
    "anthropic.claude-opus-5-6",
    "anthropic.claude-sonnet-5-6",
    "anthropic.claude-fable-5-2",
    "anthropic.claude-mythos-5-2",
    "anthropic.claude-haiku-5-5",
    "anthropic.claude-sonnet-5-5",
    "anthropic.claude-opus-5-5",
    "anthropic.claude-fable-5-1",
    "anthropic.claude-mythos-5-1",
    "anthropic.claude-fable-5",
    "anthropic.claude-mythos-5",
    "anthropic.claude-opus-5",
    "anthropic.claude-opus-4-8",
    "anthropic.claude-opus-4-7",
    "anthropic.claude-opus-4-6-v1",
    "anthropic.claude-opus-4-5-20251101-v1:0",
    "anthropic.claude-sonnet-5",
    "anthropic.claude-sonnet-4-6",
    "anthropic.claude-haiku-4-5-20251001-v1:0",
}
NOVA = {
    "amazon.nova-2-lite-v1:0",
    "amazon.nova-pro-v1:0",
    "amazon.nova-lite-v1:0",
    "amazon.nova-micro-v1:0",
}


def cache_fields(model_id):
    if model_id.startswith("arn:"):
        resource = model_id.split(":", 5)[-1]
        if not resource.startswith(("foundation-model/", "inference-profile/")):
            return ()
        model_id = resource.split("/", 1)[1]
    model = re.sub(r"^(?:global|us|eu|apac|jp|au|ca|uk|in|us-gov)\.", "", model_id)
    if model in CLAUDE:
        return ("tools", "system", "messages")
    if model in NOVA:
        return ("system", "messages")
    if model == "amazon.ergo-1.0":
        return ("tools", "system")
    return ()


def with_checkpoints(request, fields):
    if not fields:
        return request
    checkpoint = {"cachePoint": {"type": "default"}}
    result = dict(request)
    if "tools" in fields:
        config = request["toolConfig"]
        result["toolConfig"] = {**config, "tools": [*config["tools"], checkpoint]}
    if "system" in fields:
        result["system"] = [*request["system"], checkpoint]
    if "messages" in fields:
        messages = list(request["messages"])
        remaining = 2
        for index in reversed(range(len(messages))):
            message = messages[index]
            if message["role"] != "user":
                continue
            messages[index] = {**message, "content": [*message["content"], checkpoint]}
            remaining -= 1
            if not remaining:
                break
        result["messages"] = messages
    return result
