import os
import mimetypes
import tempfile
from urllib.parse import quote
import requests
from datetime import datetime, timezone
from src.services.microsoft_auth import get_access_token, load_config, load_tokens
from src.services import microsoft_auth as auth

GRAPH_BASE = "https://graph.microsoft.com/v1.0"

_default_notebooks = {}, {}


def graph_request(method, path, **kwargs):
    token, err = get_access_token()
    if err:
        return {"error": err}

    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    url = f"{GRAPH_BASE}{path}" if path.startswith("/") else path
    resp = requests.request(method, url, headers=headers, timeout=30, **kwargs)

    if resp.status_code in (202, 204):
        return {"status": "success"}
    try:
        return resp.json()
    except Exception:
        return {"error": f"HTTP {resp.status_code}: {resp.text[:500]}"}


def _get_shared_onenote_base():
    _shared_notebook_urls = notebooks()[0]
    for self_url in _shared_notebook_urls.values():
        parts = self_url.split("/onenote/")
        if len(parts) >= 2:
            return parts[0] + "/onenote"
    return None


def mail_attachment_path(arguments):
    mailbox = arguments.get("mailbox")
    owner = f"/users/{quote(mailbox, safe='')}" if mailbox else "/me"
    return f"{owner}/messages/{quote(arguments['message_id'], safe='')}/attachments"


def list_mail_attachments(arguments):
    path = mail_attachment_path(arguments)
    next_path = path + "?$select=id,name,contentType,size,isInline&$top=100"
    attachments = []
    seen = set()
    while next_path:
        if next_path in seen:
            raise ValueError("Repeated attachment pagination URL")
        seen.add(next_path)
        data = graph_request("GET", next_path)
        if "error" in data:
            return data
        attachments.extend(data.get("value", []))
        next_path = data.get("@odata.nextLink")
        if next_path and not next_path.startswith(GRAPH_BASE + path + "?"):
            raise ValueError("Unexpected attachment pagination URL")
    return {"count": len(attachments), "attachments": attachments}


def download_mail_attachment(arguments):
    path = (
        mail_attachment_path(arguments)
        + "/"
        + quote(arguments["attachment_id"], safe="")
    )
    metadata = graph_request("GET", path + "?$select=id,name,contentType,size,isInline")
    if "error" in metadata:
        return metadata
    if metadata.get("@odata.type") == "#microsoft.graph.referenceAttachment":
        return {
            "error": "Cloud reference attachments cannot be downloaded through the mail attachment API."
        }
    token, error = get_access_token()
    if error:
        return {"error": error}
    with requests.get(
        GRAPH_BASE + path + "/$value",
        headers={"Authorization": f"Bearer {token}"},
        timeout=60,
        stream=True,
        allow_redirects=False,
    ) as response:
        if response.status_code != 200:
            return {"error": f"Attachment download failed: HTTP {response.status_code}"}
        with tempfile.TemporaryDirectory(prefix="microsoft-attachment-") as staging:
            pending = os.path.join(staging, "download")
            size = 0
            with open(
                pending, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)
            ) as output:
                for chunk in response.iter_content(chunk_size=65536):
                    output.write(chunk)
                    size += len(chunk)
            directory = tempfile.mkdtemp(prefix="microsoft-attachment-")
            filename = os.path.basename(
                metadata.get("name", "attachment").replace("\\", "/")
            )
            if filename in ("", ".", ".."):
                filename = "attachment"
            destination = os.path.join(directory, filename)
            os.replace(pending, destination)
    return {
        "path": destination,
        "name": metadata.get("name"),
        "content_type": metadata.get("contentType"),
        "size": size,
    }


def _event_payload(arguments, *, creating):
    payload = {}
    if creating or arguments.get("subject"):
        payload["subject"] = arguments["subject"]
    for field in ("start", "end"):
        if creating or arguments.get(field):
            payload[field] = {
                "dateTime": arguments[field],
                "timeZone": arguments.get("timezone", "America/Los_Angeles"),
            }
    if arguments.get("body"):
        payload["body"] = {"contentType": "Text", "content": arguments["body"]}
    if arguments.get("attendees"):
        payload["attendees"] = [
            {"emailAddress": {"address": address.strip()}, "type": "required"}
            for address in arguments["attendees"].split(",")
        ]
    return payload


def _calendar_view(arguments, *, shared):
    from datetime import timedelta

    base = f"/me/calendars/{arguments['microsoft_calendar_id']}" if shared else "/me"
    now = datetime.now(timezone.utc)
    end = now + timedelta(days=arguments.get("days", 7))
    fields = "id,subject,start,end,location,organizer,"
    fields += "bodyPreview" if shared else "attendees,bodyPreview"
    params = (
        f"startDateTime={now:%Y-%m-%dT%H:%M:%SZ}&endDateTime={end:%Y-%m-%dT%H:%M:%SZ}"
        f"&$top={arguments.get('count', 20)}&$select={fields}&$orderby=start/dateTime"
    )
    data = graph_request("GET", f"{base}/calendarView?{params}")
    if "error" in data:
        return data
    events = []
    for ev in data.get("value", []):
        event = {
            "id": ev.get("id"),
            "subject": ev.get("subject"),
            "start": ev.get("start", {}).get("dateTime"),
            "end": ev.get("end", {}).get("dateTime"),
            "location": ev.get("location", {}).get("displayName", ""),
        }
        if shared:
            event["organizer"] = (
                ev.get("organizer", {}).get("emailAddress", {}).get("address")
            )
        event["preview"] = ev.get("bodyPreview", "")[:200]
        events.append(event)
    return {"events": events} if shared else {"count": len(events), "events": events}


def notebooks():
    item = auth._current.get()
    return item.notebooks if item else _default_notebooks


def execute(name, arguments):
    connector = arguments.get("connector", "default")
    if connector == "default":
        connector = auth.default_id()
        if not connector:
            return {
                "error": "Select a default Microsoft 365 connector in Settings > Connectors."
            }
    if connector == "default":
        return _execute(name, arguments)
    with auth._lock:
        item = auth.instance(connector)
        if not item.path.exists():
            return {"error": "Unknown Microsoft connector."}
        if item.locked:
            return {
                "error": "Connector locked. Use system.request_unlock with kind microsoft365 and this connector ID."
            }
    with auth.selected(item):
        return _execute(name, arguments)


def _execute(name, arguments):
    _shared_notebook_urls, _shared_notebook_drive_info = notebooks()
    result = {}

    if name == "microsoft_status":
        config = load_config()
        if not config.get("client_id"):
            result = {
                "status": "not_configured",
                "message": "Open Settings > Connectors > Microsoft 365.",
            }
        else:
            tokens = load_tokens()
            if not (tokens.get("refresh_token") or tokens.get("cache")):
                result = {
                    "status": "not_authenticated",
                    "message": "Configured but not logged in. Open Settings > Connectors > Microsoft 365.",
                }
            else:
                token, err = get_access_token()
                if err:
                    result = {"status": "auth_error", "message": err}
                else:
                    me = graph_request("GET", "/me")
                    if "error" in me:
                        result = {"status": "error", "message": str(me["error"])}
                    else:
                        result = {
                            "status": "authenticated",
                            "user": me.get("displayName"),
                            "email": me.get("userPrincipalName"),
                        }

    elif name == "microsoft_mail_list":
        count = min(arguments.get("count", 10), 50)
        folder = arguments.get("folder", "Inbox")
        params = f"$top={count}&$select=id,subject,from,receivedDateTime,isRead,bodyPreview&$orderby=receivedDateTime desc"
        if arguments.get("unread_only"):
            params += "&$filter=isRead eq false"
        data = graph_request("GET", f"/me/mailFolders/{folder}/messages?{params}")
        if "error" in data:
            result = data
        else:
            emails = []
            for msg in data.get("value", []):
                emails.append(
                    {
                        "id": msg["id"],
                        "subject": msg.get("subject", "(no subject)"),
                        "from": msg.get("from", {})
                        .get("emailAddress", {})
                        .get("address", "unknown"),
                        "date": msg.get("receivedDateTime", ""),
                        "read": msg.get("isRead", False),
                        "preview": msg.get("bodyPreview", "")[:200],
                    }
                )
            result = {"count": len(emails), "emails": emails}

    elif name == "microsoft_mail_read":
        data = graph_request(
            "GET",
            f"/me/messages/{arguments['message_id']}?$select=subject,from,toRecipients,receivedDateTime,body,isRead",
        )
        if "error" in data:
            result = data
        else:
            result = {
                "subject": data.get("subject"),
                "from": data.get("from", {}).get("emailAddress", {}).get("address"),
                "to": [
                    r.get("emailAddress", {}).get("address")
                    for r in data.get("toRecipients", [])
                ],
                "date": data.get("receivedDateTime"),
                "body": data.get("body", {}).get("content", ""),
            }

    elif name == "microsoft_mail_attachments_list":
        result = list_mail_attachments(arguments)

    elif name == "microsoft_mail_attachment_download":
        result = download_mail_attachment(arguments)

    elif name == "microsoft_mail_send":
        import base64

        payload = {
            "message": {
                "subject": arguments["subject"],
                "body": {
                    "contentType": "HTML" if arguments.get("html") else "Text",
                    "content": arguments["body"],
                },
                "toRecipients": [{"emailAddress": {"address": arguments["to"]}}],
            }
        }
        attachment_path = arguments.get("attachment_path")
        if attachment_path and os.path.isfile(attachment_path):
            with open(attachment_path, "rb") as f:
                content_bytes = base64.b64encode(f.read()).decode("utf-8")
            content_type = (
                mimetypes.guess_type(attachment_path)[0] or "application/octet-stream"
            )
            payload["message"]["attachments"] = [
                {
                    "@odata.type": "#microsoft.graph.fileAttachment",
                    "name": os.path.basename(attachment_path),
                    "contentType": content_type,
                    "contentBytes": content_bytes,
                }
            ]
        data = graph_request("POST", "/me/sendMail", json=payload)
        if "error" in data:
            result = data
        else:
            result = {
                "status": "sent",
                "to": arguments["to"],
                "subject": arguments["subject"],
            }

    elif name == "microsoft_calendar_list":
        result = _calendar_view(arguments, shared=False)

    elif name == "microsoft_calendar_create":
        payload = _event_payload(arguments, creating=True)
        if arguments.get("recurrence"):
            rec = arguments["recurrence"]
            parts = rec.split(":")
            pattern_type = parts[0].lower()
            interval = int(parts[1]) if len(parts) > 1 else 1
            rec_pattern = {"interval": interval}
            if pattern_type == "daily":
                rec_pattern["type"] = "daily"
            elif pattern_type == "weekly":
                rec_pattern["type"] = "weekly"
                from datetime import datetime as dt

                day_names = [
                    "monday",
                    "tuesday",
                    "wednesday",
                    "thursday",
                    "friday",
                    "saturday",
                    "sunday",
                ]
                start_day = dt.fromisoformat(
                    arguments["start"].replace("Z", "")
                ).weekday()
                rec_pattern["daysOfWeek"] = [day_names[start_day]]
            elif pattern_type == "weekdays":
                rec_pattern["type"] = "weekly"
                rec_pattern["interval"] = 1
                rec_pattern["daysOfWeek"] = [
                    "monday",
                    "tuesday",
                    "wednesday",
                    "thursday",
                    "friday",
                ]
            elif pattern_type == "monthly":
                rec_pattern["type"] = "absoluteMonthly"
                rec_pattern["dayOfMonth"] = int(
                    arguments["start"].split("T")[0].split("-")[2]
                )
            elif pattern_type == "yearly":
                rec_pattern["type"] = "absoluteYearly"
                date_parts = arguments["start"].split("T")[0].split("-")
                rec_pattern["dayOfMonth"] = int(date_parts[2])
                rec_pattern["month"] = int(date_parts[1])
            start_date = arguments["start"].split("T")[0]
            end_date = arguments.get("recurrence_end", "")
            rec_range = (
                {"type": "endDate", "startDate": start_date, "endDate": end_date}
                if end_date
                else {"type": "noEnd", "startDate": start_date}
            )
            payload["recurrence"] = {"pattern": rec_pattern, "range": rec_range}
        data = graph_request("POST", "/me/events", json=payload)
        if "error" in data:
            result = data
        else:
            result = {
                "status": "created",
                "id": data.get("id"),
                "subject": data.get("subject"),
                "start": data.get("start", {}).get("dateTime"),
                "end": data.get("end", {}).get("dateTime"),
                "recurrence": data.get("recurrence"),
            }

    elif name == "microsoft_calendar_update":
        event_id = arguments["event_id"]
        payload = _event_payload(arguments, creating=False)
        data = graph_request("PATCH", f"/me/events/{event_id}", json=payload)
        if "error" in data:
            result = data
        else:
            result = {
                "status": "updated",
                "subject": data.get("subject"),
                "start": data.get("start", {}).get("dateTime"),
                "end": data.get("end", {}).get("dateTime"),
            }

    elif name == "microsoft_calendar_delete":
        data = graph_request("DELETE", f"/me/events/{arguments['event_id']}")
        if "error" in data:
            result = data
        else:
            result = {"status": "deleted", "event_id": arguments["event_id"]}

    elif name == "microsoft_calendar_get":
        data = graph_request(
            "GET",
            f"/me/events/{arguments['event_id']}?$select=subject,start,end,location,organizer,attendees,body",
        )
        if "error" in data:
            result = data
        else:
            result = {
                "subject": data.get("subject"),
                "start": data.get("start", {}).get("dateTime"),
                "end": data.get("end", {}).get("dateTime"),
                "timezone": data.get("start", {}).get("timeZone"),
                "location": data.get("location", {}).get("displayName", ""),
                "organizer": data.get("organizer", {})
                .get("emailAddress", {})
                .get("address"),
                "attendees": [
                    a.get("emailAddress", {}).get("address")
                    for a in data.get("attendees", [])
                ],
                "body": data.get("body", {}).get("content", ""),
            }

    elif name == "microsoft_mail_reply":
        message_id = arguments["message_id"]
        payload = {"comment": arguments["body"]}
        data = graph_request("POST", f"/me/messages/{message_id}/reply", json=payload)
        if "error" in data:
            result = data
        else:
            result = {"status": "replied", "message_id": message_id}

    elif name == "microsoft_mail_search":
        query = arguments["search"]
        count = min(arguments.get("count", 10), 50)
        data = graph_request(
            "GET",
            f'/me/messages?$search="{query}"&$top={count}&$select=id,subject,from,receivedDateTime,isRead,bodyPreview',
        )
        if "error" in data:
            result = data
        else:
            emails = []
            for msg in data.get("value", []):
                emails.append(
                    {
                        "id": msg["id"],
                        "subject": msg.get("subject", "(no subject)"),
                        "from": msg.get("from", {})
                        .get("emailAddress", {})
                        .get("address", "unknown"),
                        "date": msg.get("receivedDateTime", ""),
                        "read": msg.get("isRead", False),
                        "preview": msg.get("bodyPreview", "")[:200],
                    }
                )
            result = {"count": len(emails), "emails": emails}

    elif name == "microsoft_calendars_list":
        data = graph_request(
            "GET", "/me/calendars?$select=id,name,owner,canEdit,isDefaultCalendar"
        )
        if "error" in data:
            result = data
        else:
            result = {
                "calendars": [
                    {
                        "id": c["id"],
                        "name": c.get("name"),
                        "owner": c.get("owner", {}).get("address"),
                        "canEdit": c.get("canEdit", False),
                        "isDefault": c.get("isDefaultCalendar", False),
                    }
                    for c in data.get("value", [])
                ]
            }

    elif name == "microsoft_calendar_shared_events":
        result = _calendar_view(arguments, shared=True)

    elif name == "microsoft_shared_mailbox_list":
        mailbox = arguments["mailbox"]
        count = min(arguments.get("count", 10), 50)
        folder = arguments.get("folder", "Inbox")
        params = f"$top={count}&$select=id,subject,from,receivedDateTime,isRead,bodyPreview&$orderby=receivedDateTime desc"
        data = graph_request(
            "GET", f"/users/{mailbox}/mailFolders/{folder}/messages?{params}"
        )
        if "error" in data:
            result = data
        else:
            result = {
                "emails": [
                    {
                        "id": msg["id"],
                        "subject": msg.get("subject", "(no subject)"),
                        "from": msg.get("from", {})
                        .get("emailAddress", {})
                        .get("address", "unknown"),
                        "date": msg.get("receivedDateTime", ""),
                        "read": msg.get("isRead", False),
                        "preview": msg.get("bodyPreview", "")[:200],
                    }
                    for msg in data.get("value", [])
                ]
            }

    elif name == "microsoft_shared_mailbox_send":
        mailbox = arguments["mailbox"]
        payload = {
            "message": {
                "subject": arguments["subject"],
                "body": {"contentType": "Text", "content": arguments["body"]},
                "toRecipients": [{"emailAddress": {"address": arguments["to"]}}],
                "from": {"emailAddress": {"address": mailbox}},
            }
        }
        data = graph_request("POST", f"/users/{mailbox}/sendMail", json=payload)
        if "error" in data:
            result = data
        else:
            result = {
                "status": "sent",
                "from": mailbox,
                "to": arguments["to"],
                "subject": arguments["subject"],
            }

    elif name == "microsoft_contacts_list":
        count = arguments.get("count", 20)
        search = arguments.get("search")
        if search:
            params = f"$top={count}&$filter=startswith(displayName,'{search}') or startswith(emailAddresses/any(e:e/address),'{search}')&$select=id,displayName,emailAddresses,businessPhones,companyName"
            data = graph_request(
                "GET",
                f'/me/contacts?$top={count}&$search="{search}"&$select=id,displayName,emailAddresses,businessPhones,companyName',
            )
        else:
            data = graph_request(
                "GET",
                f"/me/contacts?$top={count}&$select=id,displayName,emailAddresses,businessPhones,companyName&$orderby=displayName",
            )
        if "error" in data:
            result = data
        else:
            result = {
                "contacts": [
                    {
                        "id": c["id"],
                        "name": c.get("displayName"),
                        "emails": [
                            e.get("address") for e in c.get("emailAddresses", [])
                        ],
                        "phones": c.get("businessPhones", []),
                        "company": c.get("companyName"),
                    }
                    for c in data.get("value", [])
                ]
            }

    elif name == "microsoft_contact_create":
        payload = {
            "givenName": arguments["given_name"],
            "emailAddresses": [{"address": arguments["email"]}],
        }
        if arguments.get("surname"):
            payload["surname"] = arguments["surname"]
        if arguments.get("phone"):
            payload["businessPhones"] = [arguments["phone"]]
        if arguments.get("company"):
            payload["companyName"] = arguments["company"]
        data = graph_request("POST", "/me/contacts", json=payload)
        if "error" in data:
            result = data
        else:
            result = {
                "status": "created",
                "id": data.get("id"),
                "name": data.get("displayName"),
            }

    elif name == "microsoft_contact_delete":
        data = graph_request(
            "DELETE", f"/me/contacts/{arguments['microsoft_contact_id']}"
        )
        if "error" in data:
            result = data
        else:
            result = {
                "status": "deleted",
                "microsoft_contact_id": arguments["microsoft_contact_id"],
            }

    elif name == "microsoft_task_lists":
        data = graph_request("GET", "/me/todo/lists")
        if "error" in data:
            result = data
        else:
            result = {
                "lists": [
                    {
                        "id": item["id"],
                        "name": item.get("displayName"),
                        "isOwner": item.get("isOwner", True),
                    }
                    for item in data.get("value", [])
                ]
            }

    elif name == "microsoft_tasks_list":
        list_id = arguments["list_id"]
        count = arguments.get("count", 20)
        filter_str = (
            ""
            if arguments.get("include_completed")
            else "&$filter=status ne 'completed'"
        )
        data = graph_request(
            "GET", f"/me/todo/lists/{list_id}/tasks?$top={count}{filter_str}"
        )
        if "error" in data:
            result = data
        else:
            result = {
                "tasks": [
                    {
                        "id": t["id"],
                        "title": t.get("title"),
                        "status": t.get("status"),
                        "due": t.get("dueDateTime", {}).get("dateTime")
                        if t.get("dueDateTime")
                        else None,
                        "importance": t.get("importance"),
                        "body": (t.get("body", {}).get("content", "") or "")[:200],
                    }
                    for t in data.get("value", [])
                ]
            }

    elif name == "microsoft_task_create":
        list_id = arguments["list_id"]
        payload = {"title": arguments["title"]}
        if arguments.get("due_date"):
            payload["dueDateTime"] = {
                "dateTime": arguments["due_date"] + "T00:00:00",
                "timeZone": "UTC",
            }
        if arguments.get("body"):
            payload["body"] = {"contentType": "text", "content": arguments["body"]}
        data = graph_request("POST", f"/me/todo/lists/{list_id}/tasks", json=payload)
        if "error" in data:
            result = data
        else:
            result = {
                "status": "created",
                "id": data.get("id"),
                "title": data.get("title"),
            }

    elif name == "microsoft_task_update":
        list_id = arguments["list_id"]
        task_id = arguments["microsoft_task_id"]
        payload = {}
        if arguments.get("title"):
            payload["title"] = arguments["title"]
        if arguments.get("status"):
            payload["status"] = arguments["status"]
        if arguments.get("due_date"):
            payload["dueDateTime"] = {
                "dateTime": arguments["due_date"] + "T00:00:00",
                "timeZone": "UTC",
            }
        if arguments.get("body"):
            payload["body"] = {"contentType": "text", "content": arguments["body"]}
        data = graph_request(
            "PATCH", f"/me/todo/lists/{list_id}/tasks/{task_id}", json=payload
        )
        if "error" in data:
            result = data
        else:
            result = {
                "status": "updated",
                "id": data.get("id"),
                "title": data.get("title"),
            }

    elif name == "microsoft_task_delete":
        list_id = arguments["list_id"]
        task_id = arguments["microsoft_task_id"]
        data = graph_request("DELETE", f"/me/todo/lists/{list_id}/tasks/{task_id}")
        if "error" in data:
            result = data
        else:
            result = {"status": "deleted", "microsoft_task_id": task_id}

    elif name == "onenote_notebooks_list":
        data = graph_request(
            "GET", "/me/onenote/notebooks?$select=id,displayName,lastModifiedDateTime"
        )
        own_notebooks = []
        own_ids = set()
        if "error" not in data:
            for n in data.get("value", []):
                own_notebooks.append(
                    {
                        "id": n["id"],
                        "name": n.get("displayName"),
                        "modified": n.get("lastModifiedDateTime"),
                    }
                )
                own_ids.add(n["id"])

        shared_notebooks = []
        recent = graph_request(
            "GET",
            "/me/onenote/notebooks/getRecentNotebooks(includePersonalNotebooks=true)",
        )
        if "error" not in recent:
            for nb in recent.get("value", []):
                web_url = nb.get("links", {}).get("oneNoteWebUrl", {}).get("href")
                if not web_url:
                    continue
                resolved = graph_request(
                    "POST",
                    "/me/onenote/notebooks/GetNotebookFromWebUrl",
                    json={"webUrl": web_url},
                )
                if "error" in resolved:
                    continue
                nb_id = resolved.get("id", "")
                if nb_id and nb_id not in own_ids:
                    self_url = resolved.get("self", "")
                    _shared_notebook_urls[nb_id] = self_url
                    import base64 as _b64

                    encoded = (
                        _b64.urlsafe_b64encode(web_url.encode()).decode().rstrip("=")
                    )
                    share_item = graph_request(
                        "GET",
                        f"https://graph.microsoft.com/v1.0/shares/u!{encoded}/driveItem?$select=id,parentReference",
                    )
                    if "error" not in share_item:
                        _shared_notebook_drive_info[nb_id] = {
                            "drive_id": share_item.get("parentReference", {}).get(
                                "driveId", ""
                            ),
                            "item_id": share_item.get("id", ""),
                        }
                    shared_notebooks.append(
                        {
                            "id": nb_id,
                            "name": resolved.get("name", nb.get("displayName")),
                            "modified": resolved.get("lastModifiedTime"),
                            "shared": True,
                        }
                    )

        result = {"notebooks": own_notebooks + shared_notebooks}

    elif name == "onenote_notebook_create":
        nb_name = arguments["name"]
        data = graph_request(
            "POST", "/me/onenote/notebooks", json={"displayName": nb_name}
        )
        if "error" in data:
            result = data
        else:
            result = {"id": data.get("id"), "name": data.get("displayName")}

    elif name == "onenote_sections":
        nb_id = arguments["notebook_id"]
        if nb_id in _shared_notebook_urls:
            self_url = _shared_notebook_urls[nb_id]
            data = graph_request("GET", f"{self_url}/sections?$select=id,displayName")
        else:
            data = graph_request(
                "GET", f"/me/onenote/notebooks/{nb_id}/sections?$select=id,displayName"
            )
            if isinstance(data, dict) and "error" in data:
                recent = graph_request(
                    "GET",
                    "/me/onenote/notebooks/getRecentNotebooks(includePersonalNotebooks=true)",
                )
                if "error" not in recent:
                    for nb in recent.get("value", []):
                        web_url = (
                            nb.get("links", {}).get("oneNoteWebUrl", {}).get("href")
                        )
                        if not web_url:
                            continue
                        resolved = graph_request(
                            "POST",
                            "/me/onenote/notebooks/GetNotebookFromWebUrl",
                            json={"webUrl": web_url},
                        )
                        if "error" not in resolved and resolved.get("id") == nb_id:
                            self_url = resolved.get("self", "")
                            _shared_notebook_urls[nb_id] = self_url
                            data = graph_request(
                                "GET", f"{self_url}/sections?$select=id,displayName"
                            )
                            break
        if (
            isinstance(data, dict)
            and "error" in data
            and data.get("error", {}).get("code") == "10008"
        ):
            drive_info = _shared_notebook_drive_info.get(nb_id)
            if drive_info:
                import re as _re

                children = graph_request(
                    "GET",
                    f"/drives/{drive_info['drive_id']}/items/{drive_info['item_id']}/children?$select=name,webUrl",
                )
                if "error" not in children:
                    sections = []
                    for item in children.get("value", []):
                        fname = item.get("name", "")
                        if fname.endswith(".one") and "RecycleBin" not in fname:
                            web_url = item.get("webUrl", "")
                            match = _re.search(r"sourcedoc=%7B([^%]+)%7D", web_url)
                            if match:
                                sections.append(
                                    {
                                        "id": f"1-{match.group(1).lower()}",
                                        "name": fname[:-4],
                                    }
                                )
                    data = {
                        "value": [
                            {"id": s["id"], "displayName": s["name"]} for s in sections
                        ]
                    }
        if isinstance(data, dict) and "error" in data:
            result = data
        else:
            result = {
                "sections": [
                    {"id": s["id"], "name": s.get("displayName")}
                    for s in data.get("value", [])
                ]
            }

    elif name == "onenote_section_create":
        nb_id = arguments["notebook_id"]
        section_name = arguments["name"]
        if nb_id in _shared_notebook_urls:
            self_url = _shared_notebook_urls[nb_id]
            data = graph_request(
                "POST", f"{self_url}/sections", json={"displayName": section_name}
            )
        else:
            data = graph_request(
                "POST",
                f"/me/onenote/notebooks/{nb_id}/sections",
                json={"displayName": section_name},
            )
        if "error" in data:
            result = data
        else:
            result = {"id": data.get("id"), "name": data.get("displayName")}

    elif name == "onenote_pages":
        section_id = arguments["section_id"]
        count = arguments.get("count", 20)
        data = graph_request(
            "GET",
            f"/me/onenote/sections/{section_id}/pages?$top={count}&$select=id,title,createdDateTime,lastModifiedDateTime",
        )
        if "error" in data:
            base = _get_shared_onenote_base()
            if base:
                data = graph_request(
                    "GET",
                    f"{base}/sections/{section_id}/pages?$top={count}&$select=id,title,createdDateTime,lastModifiedDateTime",
                )
        if "error" in data:
            result = data
        else:
            result = {
                "pages": [
                    {
                        "id": p["id"],
                        "title": p.get("title"),
                        "modified": p.get("lastModifiedDateTime"),
                    }
                    for p in data.get("value", [])
                ]
            }

    elif name == "onenote_page_read":
        page_id = arguments["page_id"]
        token, err = get_access_token()
        if err:
            result = {"error": err}
        else:
            headers = {"Authorization": f"Bearer {token}"}
            resp = requests.get(
                f"{GRAPH_BASE}/me/onenote/pages/{page_id}/content",
                headers=headers,
                timeout=30,
            )
            if resp.status_code != 200:
                base = _get_shared_onenote_base()
                if base:
                    resp = requests.get(
                        f"{base}/pages/{page_id}/content", headers=headers, timeout=30
                    )
            if resp.status_code == 200:
                result = {"content": resp.text[:10000]}
            else:
                result = {"error": f"HTTP {resp.status_code}: {resp.text[:500]}"}

    elif name == "onenote_page_create":
        section_id = arguments["section_id"]
        html = f"<!DOCTYPE html><html><head><title>{arguments['title']}</title></head><body><p>{arguments['content']}</p></body></html>"
        token, err = get_access_token()
        if err:
            result = {"error": err}
        else:
            headers = {"Authorization": f"Bearer {token}", "Content-Type": "text/html"}
            resp = requests.post(
                f"{GRAPH_BASE}/me/onenote/sections/{section_id}/pages",
                headers=headers,
                data=html,
                timeout=30,
            )
            if resp.status_code not in (200, 201):
                base = _get_shared_onenote_base()
                if base:
                    resp = requests.post(
                        f"{base}/sections/{section_id}/pages",
                        headers=headers,
                        data=html,
                        timeout=30,
                    )
            if resp.status_code in (200, 201):
                data = resp.json()
                result = {
                    "status": "created",
                    "id": data.get("id"),
                    "title": data.get("title"),
                }
            else:
                result = {"error": f"HTTP {resp.status_code}: {resp.text[:500]}"}

    elif name == "onenote_notebook_delete":
        nb_id = arguments["notebook_id"]
        nb = graph_request("GET", f"/me/onenote/notebooks/{nb_id}?$select=displayName")
        if isinstance(nb, dict) and "error" in nb:
            result = nb
        else:
            nb_name = nb.get("displayName", "")
            data = graph_request(
                "DELETE", f"/me/drive/items/root:/Notebooks/{nb_name}:"
            )
            if isinstance(data, dict) and "error" in data:
                result = {
                    "error": f"Could not delete notebook via OneDrive. Name: {nb_name}"
                }
            else:
                result = {"status": "deleted", "notebook_id": nb_id}

    elif name == "onenote_section_delete":
        section_id = arguments["section_id"]
        section = graph_request(
            "GET",
            f"/me/onenote/sections/{section_id}?$expand=parentNotebook($select=id,displayName)",
        )
        if isinstance(section, dict) and "error" in section:
            result = section
        else:
            section_name = section.get("displayName", "")
            nb = section.get("parentNotebook", {}) or {}
            nb_name = nb.get("displayName", "")
            if nb_name and section_name:
                data = graph_request(
                    "DELETE",
                    f"/me/drive/items/root:/Notebooks/{nb_name}/{section_name}.one:",
                )
                if isinstance(data, dict) and "error" in data:
                    result = {
                        "error": f"Could not delete section via OneDrive. Section: {section_name}, Notebook: {nb_name}"
                    }
                else:
                    result = {"status": "deleted", "section_id": section_id}
            else:
                result = {
                    "error": f"Could not resolve names. section={section_name!r}, notebook={nb_name!r}"
                }

    elif name == "onenote_page_delete":
        page_id = arguments["page_id"]
        data = graph_request("DELETE", f"/me/onenote/pages/{page_id}")
        if isinstance(data, dict) and "error" in data:
            result = data
        else:
            result = {"status": "deleted", "page_id": page_id}

    elif name == "onedrive_files_list":
        path = arguments.get("path", "")
        count = arguments.get("count", 20)
        if path and path != "/":
            path = path.strip("/")
            endpoint = f"/me/drive/root:/{path}:/children?$top={count}&$select=id,name,size,lastModifiedDateTime,folder,file"
        else:
            endpoint = f"/me/drive/root/children?$top={count}&$select=id,name,size,lastModifiedDateTime,folder,file"
        data = graph_request("GET", endpoint)
        if "error" in data:
            result = data
        else:
            result = {
                "items": [
                    {
                        "id": i["id"],
                        "name": i.get("name"),
                        "type": "folder" if "folder" in i else "file",
                        "size": i.get("size"),
                        "modified": i.get("lastModifiedDateTime"),
                    }
                    for i in data.get("value", [])
                ]
            }

    elif name == "onedrive_file_read":
        path = arguments["path"].strip("/")
        data = graph_request("GET", f"/me/drive/root:/{path}")
        if "error" in data:
            result = data
        elif "folder" in data:
            result = {
                "error": "Path is a folder, not a file. Use microsoft_files_list instead."
            }
        else:
            download_url = data.get("@microsoft.graph.downloadUrl")
            mime = data.get("file", {}).get("mimeType", "")
            if download_url and (
                "text" in mime
                or mime
                in ("application/json", "application/xml", "application/javascript")
            ):
                resp = requests.get(download_url, timeout=30)
                result = {"name": data.get("name"), "content": resp.text[:20000]}
            elif download_url:
                result = {
                    "name": data.get("name"),
                    "mimeType": mime,
                    "size": data.get("size"),
                    "downloadUrl": download_url,
                }
            else:
                result = {"error": "Could not get download URL"}

    elif name == "onedrive_file_upload":
        path = arguments["path"].strip("/")
        content_text = arguments.get("content")
        local_path = arguments.get("local_path")
        if not content_text and not local_path:
            result = {
                "error": "Provide either 'content' (text) or 'local_path' (binary file)"
            }
        elif content_text and local_path:
            result = {
                "error": "Provide only one of 'content' or 'local_path', not both"
            }
        else:
            token, err = get_access_token()
            if err:
                result = {"error": err}
            else:
                url = f"{GRAPH_BASE}/me/drive/root:/{path}:/content"
                if local_path:
                    if not os.path.isfile(local_path):
                        result = {"error": f"File not found: {local_path}"}
                    elif os.path.getsize(local_path) > 4 * 1024 * 1024:
                        result = {"error": "File exceeds 4MB limit"}
                    else:
                        mime_type = (
                            mimetypes.guess_type(local_path)[0]
                            or "application/octet-stream"
                        )
                        with open(local_path, "rb") as f:
                            data = f.read()
                        headers = {
                            "Authorization": f"Bearer {token}",
                            "Content-Type": mime_type,
                        }
                        resp = requests.put(url, headers=headers, data=data, timeout=60)
                        if resp.status_code in (200, 201):
                            info = resp.json()
                            result = {
                                "status": "uploaded",
                                "name": info.get("name"),
                                "size": info.get("size"),
                            }
                        else:
                            result = {
                                "error": f"HTTP {resp.status_code}: {resp.text[:500]}"
                            }
                else:
                    headers = {
                        "Authorization": f"Bearer {token}",
                        "Content-Type": "text/plain",
                    }
                    resp = requests.put(
                        url,
                        headers=headers,
                        data=content_text.encode("utf-8"),
                        timeout=30,
                    )
                    if resp.status_code in (200, 201):
                        info = resp.json()
                        result = {
                            "status": "uploaded",
                            "name": info.get("name"),
                            "size": info.get("size"),
                        }
                    else:
                        result = {
                            "error": f"HTTP {resp.status_code}: {resp.text[:500]}"
                        }

    elif name == "onedrive_file_delete":
        path = arguments["path"].strip("/")
        data = graph_request("DELETE", f"/me/drive/root:/{path}")
        if "error" in data:
            result = data
        else:
            result = {"status": "deleted", "path": arguments["path"]}

    else:
        result = {"error": f"Unknown tool: {name}"}

    return result


def unread_messages():
    params = "$top=10&$select=id,subject,from,receivedDateTime,isRead,bodyPreview,internetMessageHeaders&$orderby=receivedDateTime desc&$filter=isRead eq false"
    data = graph_request("GET", f"/me/mailFolders/Inbox/messages?{params}")
    if "error" in data:
        raise RuntimeError(f"Graph API error: {data['error']}")
    for msg in reversed(data.get("value", [])):
        yield {
            "source": "microsoft365",
            "channel": "email",
            "id": msg["id"],
            "from": msg.get("from", {}).get("emailAddress", {}).get("address", ""),
            "subject": msg.get("subject", ""),
            "body": msg.get("bodyPreview", ""),
            "date": msg.get("receivedDateTime", ""),
            "headers": {
                h["name"]: h["value"] for h in msg.get("internetMessageHeaders", [])
            },
        }


def mark_read(message_id):
    marked = graph_request(
        "PATCH", f'/me/messages/{quote(message_id, safe="")}', json={"isRead": True}
    )
    if "error" in marked:
        raise RuntimeError(f"Cannot mark inbound email read: {marked['error']}")
