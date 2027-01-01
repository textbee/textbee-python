# textbee

[![PyPI](https://img.shields.io/pypi/v/textbee)](https://pypi.org/project/textbee/)
[![CI](https://github.com/textbee/textbee-python/actions/workflows/ci.yaml/badge.svg)](https://github.com/textbee/textbee-python/actions/workflows/ci.yaml)
[![Python](https://img.shields.io/pypi/pyversions/textbee)](https://pypi.org/project/textbee/)
[![license](https://img.shields.io/pypi/l/textbee)](https://github.com/textbee/textbee-python/blob/main/LICENSE)

Official Python SDK for [textbee.dev](https://textbee.dev), the open source SMS gateway that turns an Android phone into an SMS API.

Zero dependencies, fully typed, works on Python 3.9+.

Writing JavaScript or TypeScript? Use the official [JavaScript SDK](https://github.com/textbee/textbee-js): `npm install @textbee/sdk`.

## Install

```bash
pip install textbee
```

```bash
uv add textbee
```

## Quickstart

Get an API key from the [textbee dashboard](https://textbee.dev/dashboard), then:

```python
import os

from textbee import Textbee

textbee = Textbee(api_key=os.environ["TEXTBEE_API_KEY"])

textbee.send_sms(
    recipients=["+12025550123"],
    message="Hello from textbee!",
)
```

## Send options

`send_sms` needs `recipients`, and either `message` or a `template_id` (see [Message templates](#message-templates)). Everything else is optional.

| Option | Type | What it does |
| --- | --- | --- |
| `device_id` | `str` | Which phone sends the message. Omit it and textbee uses your default device, or the enabled device with the most recent heartbeat. |
| `sim` | `int` | Which SIM sends the message. `1` is SIM 1, `2` is SIM 2. Omit it and the phone uses the preferred SIM set in the textbee app, or its default SIM. See [Choosing a SIM](#choosing-a-sim). |
| `sim_slot_index` | `int` | Older way to choose the SIM, still supported. `0` is SIM 1, `1` is SIM 2. |
| `sim_subscription_id` | `int` | Deprecated. Use `sim`. See [Choosing a SIM](#choosing-a-sim). |
| `scheduled_at` | `str \| datetime` | Send later instead of now. An ISO 8601 string or a timezone-aware `datetime`, in the future. |
| `idempotency_key` | `str` | A unique value for this send, such as a UUID. See [Safe retries](#safe-retries). |

```python
from datetime import datetime, timedelta, timezone

textbee.send_sms(
    recipients=["+12025550123"],
    message="Your appointment is tomorrow at 9am",
    device_id="65f0000000000000000000aa",
    sim=2,
    scheduled_at=datetime.now(timezone.utc) + timedelta(hours=1),
)
```

A naive `datetime` (one with no `tzinfo`) raises `ValueError`, because the SDK cannot know which timezone you meant.

The response shape depends on how the message was dispatched. A queued send carries a batch id. Narrow with `in`, not `.get()`, so your type checker knows which shape you have:

```python
result = textbee.send_sms(recipients=recipients, message=message)
if "smsBatchId" in result:
    print(result["smsBatchId"], result["recipientCount"])

# Present when the phone last reported a problem, such as the SMS permission off
if "warning" in result:
    print(result["warning"]["message"])
```

### Choosing a SIM

Use `sim=1` for SIM 1 and `sim=2` for SIM 2. It takes `1` to `8`. Any other number, `0` included, raises an error with status 400. It works the same on `send_sms`, on each `send_bulk_sms` entry and on `create_bulk_job`.

`sim` is the place in the phone, not a specific card. It stays the same when you take the SIM out and put it back. A different card in that place sends from the new card.

It works with or without `device_id`. If the place has no active SIM, the message fails with the error code `SIM_SLOT_EMPTY`. With textbee app 2.10.0 or later it is not sent from another SIM. An older app can use the default SIM when the SIM was removed or swapped after its last report. With older textbee app versions, the server refuses a SIM that is not in the phone's last SIM report with HTTP 400, so the call raises an error.

Replies use the same number. `message["sim"]` is the SIM you asked for, and `message["simUsed"]["sim"]` is the SIM that sent or received the message. A device lists its SIMs in `device["simInfo"]["sims"]`, each with its `sim`. Use `.get()`: these keys are absent when the SIM is not known, and `sim` is also absent when the send used `sim_subscription_id`.

Older ways to choose a SIM still work:

- `sim_slot_index` counts the same SIMs from zero: `0` is SIM 1 and `1` is SIM 2. If you pass it with `sim`, both must name the same SIM, or the call raises an error with status 400.
- `sim_subscription_id` is deprecated. It is an Android id that changes when a SIM is reinserted. A stale id sends from the default SIM and nothing errors. textbee ignores it when you pass `sim` or `sim_slot_index`.

### Safe retries

Pass `idempotency_key` when you may retry a send, for example after a timeout. The SDK sends it as the `Idempotency-Key` header. Use the same key for the retry of the same request: for 24 hours textbee answers it with the first answer, and nothing is sent or counted again. A retry while the first request still runs raises `TextbeeError` with status 409. The same key with a different request raises with status 422. `send_bulk_sms` takes the same option.

```python
import uuid

key = str(uuid.uuid4())
try:
    textbee.send_sms(recipients=recipients, message=message, idempotency_key=key)
except OSError:
    # A timeout or a dropped connection. A TextbeeError is an answer from
    # textbee and is not retried. Retry once with the same key: if the first
    # request went through, nothing is sent twice.
    textbee.send_sms(recipients=recipients, message=message, idempotency_key=key)
```

## Several messages in one call

`send_bulk_sms` sends a batch where each entry has its own text and recipients. For one text to many people, `send_sms` with several recipients is enough. For a long list you want to check, pause or cancel, use a [bulk job](#bulk-jobs).

```python
textbee.send_bulk_sms(
    messages=[
        {"message": "Hi Ana, your table is ready", "recipients": ["+12025550123"]},
        {
            "message": "Hi Ben, your order shipped",
            "recipients": ["+12025550124"],
            "sim": 2,
        },
    ],
    device_id=device_id,  # optional, as on send_sms
)
```

## Bulk jobs

A bulk job sends one text, or a saved template, to a long list. You add the recipients to a draft, check the counts, and then start it. textbee sends in paced waves, and you can pause, resume or cancel the job while it runs.

```python
# 1. A draft. Nothing is sent yet. A draft not started in 24 hours is deleted.
job = textbee.create_bulk_job(
    message_template="Hi {{ name | there }}, your code is {{ code }}",
    # or template_id="a saved template id"
    strict_variables=True,  # a row with no code is invalid; a row with no name gets "there"
)

# 2. Recipients, 1 to 5,000 per call. Call again for a longer list, up to your
#    plan's bulk limit (at most 100,000 rows per job).
result = textbee.add_bulk_job_rows(
    job["id"],
    [
        {"phone": "+12025550123", "vars": {"name": "Ana", "code": "A-1042"}},
        {"phone": "+12025550124", "vars": {"code": "B-2201"}},
    ],
)
print(result["accepted"], result["duplicates"], result["invalid"])

# 3. Start. Each valid row counts as one message against your plan.
started = textbee.start_bulk_job(job["id"])

# Follow it
detail = textbee.get_bulk_job(job["id"])
print(detail["status"], detail["sentCount"], detail["deliveredCount"], detail["failedCount"])

textbee.pause_bulk_job(job["id"])  # messages already on the phone still send
textbee.resume_bulk_job(job["id"])
textbee.cancel_bulk_job(job["id"])  # cancelled messages are not sent or counted

# Started jobs, newest first
page = textbee.list_bulk_jobs(status="running", page=1, limit=10)
```

`create_bulk_job` also takes `device_id`, `sim` and `scheduled_at`. Each failed message of a started job is in `get_messages(sms_batch_id=started["smsBatchId"], status="failed")`.

## Message templates

Save a text once and send it with different values. `{{ name }}` in a template is a variable. `{{ name | there }}` uses `there` when the value is empty. Quotes around the default are optional, and they keep spaces at its ends: `{{ name | " friend" }}`.

```python
template = textbee.create_template(
    name="Order ready",
    body="Hi {{ name | there }}, order {{ order_id }} is ready",
)

textbee.send_sms(
    recipients=["+12025550123"],
    template_id=template["id"],
    variables={"name": "Ana", "order_id": "A-1042"},
)
```

Pass `template_id` in place of `message`. Passing both fails with 400.

| Option | Type | What it does |
| --- | --- | --- |
| `template_id` | `str` | Id of a saved template. The message is the template text with its variables filled in. |
| `variables` | `dict` | Values by variable name: text, numbers, `True`, `False` or `None`. At most 100 values. A missing, empty or `None` value gets the default, or empty text when there is no default. |
| `strict_variables` | `bool` | When `True`, a variable with no value and no default fails the send with 400, and nothing is sent. The API default is `False`. |

Manage templates:

```python
# One page, last used first. limit is 1 to 100 and defaults to 100.
page = textbee.list_templates(search="order", page=1, limit=20)
print(page["meta"]["total"], page["meta"]["totalPages"])

# variables lists the names a template uses, without defaults
for t in page["data"]:
    print(t["id"], t["name"], t["variables"])

textbee.update_template(template["id"], body="Hi {{ name }}, your order is ready")
textbee.delete_template(template["id"])
```

Each template name is used once per account. Your plan sets how many templates you can keep. A create over the limit raises `TextbeeError` with status 400, and `error.body["hasReachedLimit"]` is `True`.

## Devices

```python
devices = textbee.get_devices()
device = textbee.get_device(device_id)

# Change which device handles sends that omit device_id
textbee.set_default_device(device_id)
```

## Messages and delivery status

History is account-level: one call covers every device, and `device_ids` narrows it.

```python
# Paginated history across the whole account, filterable and searchable
page = textbee.get_messages(
    direction="sent",  # "all" | "sent" | "received"
    device_ids=[device_id],  # omit for every device
    status="delivered",  # delivery state; status="failed" lists failed sends
    search="invoice",
    from_="2026-08-01",  # dates are UTC; datetimes need an explicit timezone
    to="2026-09-01T00:00:00Z",  # exclusive, so windows never double-count
    page=1,
    limit=50,
)
messages, meta = page["data"], page["meta"]

# direction on each message is lowercase and feeds straight back into filters
sent = [m for m in messages if m.get("direction") == "sent"]

# Which recipients of a bulk send failed: filter by the batch a send returned
result = textbee.send_sms(recipients=recipients, message=message)
if "smsBatchId" in result:
    failed = textbee.get_messages(sms_batch_id=result["smsBatchId"], status="failed")

# Drain everything matching a filter: iterate_messages follows the
# pagination cursor for you until there is nothing left. page_size is the
# number fetched per request, not a cap on the total.
for message in textbee.iterate_messages(direction="received", order="asc", page_size=100):
    print(message.get("sender"), message["message"])

# A single message and its current status
sms = textbee.get_sms(device_id, sms_id)

# A whole batch, using the smsBatchId returned by send_sms. This needs the id
# of the device that sent it; when textbee picked the device, use
# get_messages(sms_batch_id=...) instead.
batch_result = textbee.get_sms_batch(device_id, sms_batch_id)
batch, batch_messages = batch_result["batch"], batch_result["messages"]
```

`get_sms` and `get_sms_batch` return the `Sms` type. It differs from the `Message` that `get_messages` returns: `device` is the device id string, not an object with the phone's name and model, and `direction` is absent (read `type`).

The filter is named `from_` because `from` is a Python keyword. It is sent to the API as `from`.

`batch["status"]` and the batch counts come from the messages in the batch, so they change as each message reports. `successCount` counts messages sent or delivered, and `failureCount` counts failed ones. `pendingCount`, `dispatchedCount`, `sentCount`, `deliveredCount` and `unknownCount` break the rest down by state.

Responses are plain dicts typed as `TypedDict`s, so keys keep the API's names (`smsBatchId`, `createdAt`) and your editor completes them.

## Conversations

One entry per contact, the newest conversation first. Each entry has the newest message and an `unread` flag.

```python
page = textbee.list_conversations(search="555", limit=30)
# page["data"], page["nextCursor"], page["hasMore"]

# Or every conversation, following the cursor for you
for conversation in textbee.iterate_conversations():
    print(conversation["contact"], conversation["unread"])

# The thread with one contact, sent and received
thread = textbee.get_messages(contact="+12025550123")

# Mark it read up to the newest message you showed
if thread["data"]:
    textbee.mark_conversation_read("+12025550123", read_at=thread["data"][0]["createdAt"])

unread = textbee.get_unread_conversation_count()  # counted up to 100
```

## Account and usage

```python
# Plan, limits and what is used today and this period
usage = textbee.get_usage()
print(usage["plan"]["name"], usage["messages"]["period"]["remaining"], usage["templates"]["limit"])

# Totals: messages sent and received, devices, API keys
stats = textbee.get_stats()
```

A limit of `-1` means unlimited.

## Webhooks

```python
webhook = textbee.create_webhook(
    delivery_url="https://example.com/webhooks/textbee",
    signing_secret=os.environ["TEXTBEE_WEBHOOK_SECRET"],  # at least 20 characters
    events=["MESSAGE_RECEIVED", "MESSAGE_FAILED"],
    name="Orders",  # optional
    device_ids=[device_id],  # optional; omit for every device
)

webhooks = textbee.list_webhooks()
textbee.get_webhook(webhook["_id"])
textbee.update_webhook(webhook["_id"], is_active=False)  # omitted fields keep their value
textbee.delete_webhook(webhook["_id"])

# What textbee sent and what your endpoint answered, newest first
deliveries = textbee.list_webhook_deliveries(
    webhook_id=webhook["_id"],
    status="failed",  # "pending", "retrying", "delivered" or "failed"
    start="2026-12-01T00:00:00Z",  # start works only together with end
    end=datetime.now(timezone.utc),
)
for delivery in deliveries["data"]:
    print(delivery["event"], delivery.get("httpStatusCode"), delivery.get("responseBody"))
```

textbee pauses a webhook that keeps failing. `update_webhook(webhook_id, is_active=True)` turns it on again. Your plan sets how many webhooks you can have.

## Verifying webhooks

textbee signs each webhook delivery with your signing secret and sends a timestamped signature in the `X-Textbee-Signature` header:

```
X-Textbee-Signature: t=1762300000,v1=5f2b...
```

`v1` is the hex HMAC-SHA256 of `<t>.<raw body>`. `verify_webhook_request` reads the signature header, checks `v1` against the raw body in constant time, and rejects the request when `t` is more than 300 seconds from now. The signed timestamp makes a captured delivery useless after that window.

Verify the raw body exactly as received. A parsed and re-serialized body can differ by one byte and fail.

```python
import json
import os

from flask import Flask, request
from textbee import verify_webhook_request

app = Flask(__name__)


@app.post("/webhooks/textbee")
def textbee_webhook():
    raw_body = request.get_data()
    valid = verify_webhook_request(
        payload=raw_body,
        headers=request.headers,
        signing_secret=os.environ["TEXTBEE_WEBHOOK_SECRET"],
    )
    if not valid:
        return "", 401

    event = json.loads(raw_body)
    # Retries carry the same idempotencyKey. Skip keys you have already handled.
    return "", 200
```

`payload` takes `bytes` or `str`. `headers` takes any mapping or headers object with `.items()`, such as Flask's `request.headers`, Django's `request.headers` or a plain dict, and header names match in any case.

Options:

- `tolerance_seconds`: the largest allowed distance between `t` and now, in either direction. Defaults to `300`. Keep your server clock in sync (NTP).
- `allow_legacy`: an explicit opt-in for old receivers. Off by default. When it is `True` and the signature header is absent, the request is checked against `X-Signature` instead, which has no replay protection.

To check the signature header value yourself, call `verify_timestamped_webhook_signature(payload=..., signature_header=..., signing_secret=...)`. It takes the same `tolerance_seconds` option.

Retries and duplicates: a failed delivery is retried with a fresh `t`, so each attempt passes the freshness check. Every payload carries an `idempotencyKey`. Store the keys you have processed and skip repeats.

**Deprecated:** `verify_webhook_signature` checks only `X-Signature`. It still works because textbee still sends that header, but it has no replay protection. See [textbee.dev/docs/webhooks](https://textbee.dev/docs/webhooks) for the upgrade steps.

## SMS utilities

Pure helpers for working with SMS text and phone numbers. No API key, no network calls, and they are useful with any SMS provider, not just textbee.

### Segments and encoding

Carriers bill per segment, not per message. A message stays in the 7-bit GSM alphabet at 160 characters per segment, but a single character outside that alphabet, one emoji or one curly quote, switches the whole message to UCS-2 and drops the limit to 70.

```python
from textbee import count_sms_segments, find_non_gsm7_characters, get_sms_encoding

count_sms_segments("Your code is 123456")
# SmsSegmentInfo(encoding='gsm-7', length=19, segments=1, remaining_in_segment=141)

count_sms_segments("Your code is 123456 🎉")
# SmsSegmentInfo(encoding='ucs-2', length=22, segments=1, remaining_in_segment=48)

get_sms_encoding("plain ascii")  # 'gsm-7'
find_non_gsm7_characters("Hi 🎉")  # ['🎉']
```

Longer messages are split, and concatenation headers shrink each segment to 153 characters (GSM-7) or 67 (UCS-2). In UCS-2, lengths count UTF-16 code units the way phones do, so an emoji costs 2. `remaining_in_segment` counts single-unit characters, so a two-unit character such as an emoji or `€` may not fit even when it reads as 1.

### Keeping messages in GSM-7

Text pasted from a word processor or a CMS is full of curly quotes, ellipses, and non-breaking spaces. `sanitize_for_gsm7` swaps them for plain equivalents so a message does not silently cost three times as much.

```python
from textbee import count_sms_segments, sanitize_for_gsm7

pasted = "“Your order shipped…”"
count_sms_segments(pasted).encoding  # 'ucs-2'

clean = sanitize_for_gsm7(pasted)  # '"Your order shipped..."'
count_sms_segments(clean).encoding  # 'gsm-7'

# Optionally strip accents that GSM-7 does not carry. Letters it does carry,
# like é, ü, and ñ, are always left alone.
sanitize_for_gsm7("naïve", transliterate_accents=True)  # 'naive'
```

It is best effort: characters with no safe equivalent pass through untouched. Check the result with `get_sms_encoding` and see what is left with `find_non_gsm7_characters`.

### Phone number helpers

textbee does not require international format. Local numbers are sent as written and reach recipients in the same country as the sending SIM. Short codes are sent as written too. They work only in the sending SIM's country, and some work only on one carrier. International format works for every recipient, so use these helpers when you send to more than one country or match replies to stored numbers.

```python
from textbee import is_valid_e164, normalize_phone_number

is_valid_e164("+12025550123")  # True
is_valid_e164("202-555-0123")  # False

normalize_phone_number("+1 (202) 555-0123")  # '+12025550123'
normalize_phone_number("0012025550123")  # '+12025550123'
normalize_phone_number("(202) 555-0123", default_country_code="1")  # '+12025550123'
normalize_phone_number("not a number")  # None
```

These are format-only helpers, not [phonenumbers](https://pypi.org/project/phonenumbers/). They know nothing about country dialing plans, so a well-formed but unassigned number still passes. Input that cannot be normalized returns `None`; an unusable `default_country_code` raises `ValueError`.

## Errors

Any non-2xx response raises a `TextbeeError` carrying the status and the parsed body. So does a redirect (the client never follows one, so your key never goes to another host) and a response that is not the API's JSON. Both usually mean a wrong `base_url`.

Network failures raise the underlying error instead: an `OSError` such as `URLError` or a socket timeout, or an `http.client` error when the connection drops.

```python
from textbee import TextbeeError

try:
    textbee.send_sms(recipients=["+12025550123"], message="hi")
except TextbeeError as error:
    print(error.status, error.message, error.body)
```

## Client options

```python
Textbee(
    api_key="your-api-key",
    base_url="https://api.textbee.dev/api/v1",  # the default
    timeout=30.0,  # seconds for each connect and each read
    client_name="my-app/1.2.0",  # optional
)
```

Set `client_name` when you publish a tool or integration built on this SDK. It names your tool in the request headers, ahead of the SDK's own name. Use `name/version`.

### Self-hosted textbee

Point `base_url` at your own instance. A bare origin gets `/api/v1` added, so all of these reach the same API:

```python
Textbee(api_key=api_key, base_url="https://sms.example.com")
Textbee(api_key=api_key, base_url="https://sms.example.com/api/v1")
Textbee(api_key=api_key, base_url="http://localhost:3001")
```

If the API sits under a path prefix, give the prefix: `https://example.com/textbee` reaches `https://example.com/textbee/api/v1`. The SDK adds `/api/v1` unless the path already contains it, the same rule the textbee MCP server uses for `TEXTBEE_BASE_URL`. A value with no scheme gets `https://`. An invalid URL, or one with a username or password, raises `ValueError` instead of falling back to the hosted API, so a typo never sends your key to textbee.dev.

## What is not covered

Device settings such as rename, enable and offline alerts stay in the textbee dashboard. Everything else in the [public API](https://textbee.dev/docs) has a method here. The client is synchronous; call it from a thread (`asyncio.to_thread`) inside async code.

## Community and support

Questions or feedback? Join the community on [Discord](https://textbee.dev/discord) or email support@textbee.dev.

## License

MIT. Part of the [textbee](https://github.com/textbee/textbee) project.
