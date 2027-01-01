from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime, timezone
from typing import Any, Union, cast
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from ._errors import TextbeeError
from ._types import (
    AccountStats,
    AddBulkJobRowsResult,
    BulkJobDetail,
    BulkJobList,
    BulkJobRow,
    BulkJobStatus,
    BulkSmsMessage,
    Conversation,
    ConversationList,
    CreateBulkJobResult,
    Device,
    Direction,
    Message,
    MessageList,
    MessageStatus,
    MessageTemplate,
    Order,
    SendSmsResponse,
    Sms,
    SmsBatchResult,
    StartBulkJobResult,
    TemplateList,
    TemplateVariables,
    Usage,
    Webhook,
    WebhookDeliveryList,
    WebhookDeliveryStatus,
    WebhookEvent,
)
from ._version import __version__

DEFAULT_BASE_URL = "https://api.textbee.dev/api/v1"
DEFAULT_TIMEOUT = 30.0
CLIENT_ID = f"textbee-python/{__version__}"
_CLIENT_NAME_PART = re.compile(r"[A-Za-z0-9._-]{1,64}/[A-Za-z0-9._+-]{1,32}")

DateInput = Union[str, datetime]
QueryValue = Union[str, int, None]


class Textbee:
    """Client for the textbee REST API.

    ```python
    textbee = Textbee(api_key=os.environ["TEXTBEE_API_KEY"])
    textbee.send_sms(recipients=["+12025550123"], message="Hello from textbee!")
    ```
    """

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        client_name: str | None = None,
    ) -> None:
        """Create a client.

        ``api_key`` comes from the textbee dashboard and is sent as the
        ``x-api-key`` header.

        ``base_url`` points the client at a self-hosted instance instead of
        ``https://api.textbee.dev/api/v1``. ``/api/v1`` is added unless the
        path already contains it, so ``https://sms.example.com`` and
        ``https://example.com/textbee`` both work. A URL that contains
        ``/api/v1`` is cut there, so a pasted endpoint URL still works. A value
        with no scheme gets ``https://``. An invalid URL raises ``ValueError``
        rather than falling back, so a typo never sends your key to the public
        API.

        ``timeout`` is in seconds and applies to each connect and read, not to
        the request as a whole.

        ``client_name`` names an app or tool built on this SDK, for example
        ``my-app/1.2.0``. It is sent ahead of the SDK's own name in the client
        headers. Each space-separated part must look like ``name/version``, or
        ``ValueError`` is raised.
        """
        api_key = (api_key or "").strip()
        if not api_key:
            raise ValueError("Textbee requires an api_key")
        # Never echo the key: this error ends up in logs and error trackers.
        if not api_key.isascii() or not api_key.isprintable():
            raise ValueError("api_key contains invalid characters")

        self._api_key = api_key
        self._base_url = _normalize_base_url(base_url)
        self._timeout = timeout
        self._client_id = _client_id(client_name)

    def __repr__(self) -> str:
        return f"Textbee(base_url={self._base_url!r})"

    def send_sms(
        self,
        *,
        message: str | None = None,
        recipients: Sequence[str],
        device_id: str | None = None,
        sim: int | None = None,
        sim_slot_index: int | None = None,
        sim_subscription_id: int | None = None,
        scheduled_at: DateInput | None = None,
        template_id: str | None = None,
        variables: TemplateVariables | None = None,
        strict_variables: bool | None = None,
        idempotency_key: str | None = None,
    ) -> SendSmsResponse:
        """Send an SMS to one or more recipients.

        Pass ``message``, or ``template_id`` to send a saved template. Passing
        both fails with 400.

        ``recipients`` are phone numbers or short codes. International format
        (``+12025550123``) reaches any country. Local numbers reach recipients
        in the sending SIM's country. Short codes work only in that country,
        and some only on one carrier. Values with letters are rejected with
        400.

        ``device_id`` picks the sending phone. Get ids from ``get_devices()``.
        Omit it and textbee picks the sender: your default device first,
        otherwise the enabled device with the most recent heartbeat. A malformed
        id fails with 400 rather than falling back, so a typo cannot send from
        the wrong phone.

        ``sim`` picks the SIM: ``1`` is SIM 1 and ``2`` is SIM 2, up to ``8``.
        Any other number fails with 400. Omit it and the phone uses the
        preferred SIM set in the textbee app, or its default SIM. It works with
        or without ``device_id``. It is a place in the phone, not a specific
        card: a different card in that place sends from the new
        card. If the place has no active SIM, the message fails with the error
        code ``SIM_SLOT_EMPTY`` and is not sent from another SIM (textbee app
        2.10.0 or later). With older
        textbee app versions, the server refuses a SIM that is not in the
        phone's last SIM report with HTTP 400, so the call raises.

        ``sim_slot_index`` is the older way to pick the same SIM, counted from
        zero: ``0`` is SIM 1 and ``1`` is SIM 2. It is still supported. If you
        pass it with ``sim``, both must name the same SIM, or the send fails
        with 400.

        ``sim_subscription_id`` is deprecated: use ``sim``. It is an Android id
        that changes when a SIM is reinserted, and a stale id sends from the
        default SIM with no error. It still works. textbee ignores it when you
        pass ``sim`` or ``sim_slot_index``.

        ``scheduled_at`` sends later instead of now, as an ISO 8601 string or a
        timezone-aware ``datetime`` in the future.

        ``template_id`` is the id of a saved template, from
        ``list_templates()``. The message is the template text with its
        variables filled in. The template counts one use when the send is
        accepted.

        ``variables`` holds the values for the template variables, by variable
        name. Used only with ``template_id``. A variable with no value, or an
        empty, blank or ``None`` value, gets its default from
        ``{{ name | default }}``. A variable with no default becomes empty
        text, or fails the send with ``strict_variables``. Numbers and booleans
        are sent as text. More than 100 values, or a value over 9000
        characters, fails with 400.

        ``strict_variables`` is used only with ``template_id``. When ``True``,
        a variable without a default that has no value, or an empty or blank
        value, fails the send with 400 that names the variables, and nothing
        is sent. The API default is ``False``: such a variable becomes empty
        text.

        ``idempotency_key`` is a unique value for this send, such as a UUID,
        sent as the ``Idempotency-Key`` header. Send the same key when you
        retry the same request: for 24 hours textbee answers the retry with
        the first answer, and nothing is sent or counted again. A retry while
        the first request still runs gets 409, and the same key with a
        different request gets 422.
        """
        if isinstance(recipients, str):
            raise TypeError("recipients must be a list of phone numbers, not a string")
        if message is None and template_id is None:
            raise TypeError("send_sms needs message or template_id")

        body: dict[str, Any] = {"recipients": list(recipients)}
        if message is not None:
            body["message"] = message
        if template_id is not None:
            body["templateId"] = template_id
        if variables is not None:
            body["variables"] = dict(variables)
        if strict_variables is not None:
            body["strictVariables"] = strict_variables
        if device_id is not None:
            body["deviceId"] = device_id
        body.update(_sim_fields(sim, sim_slot_index))
        if sim_subscription_id is not None:
            body["simSubscriptionId"] = sim_subscription_id
        if scheduled_at is not None:
            body["scheduledAt"] = _to_iso_string(scheduled_at, "scheduled_at")

        payload = self._request(
            "POST", "/gateway/send-sms", body=body, idempotency_key=idempotency_key
        )
        return cast(SendSmsResponse, _data(payload))

    def send_bulk_sms(
        self,
        *,
        messages: Sequence[BulkSmsMessage],
        device_id: str | None = None,
        message_template: str | None = None,
        idempotency_key: str | None = None,
    ) -> SendSmsResponse:
        """Send several messages in one call, each with its own text and recipients.

        Each entry of ``messages`` has ``message`` and ``recipients``, and
        optional ``sim`` and ``scheduled_at``. ``sim`` works as on
        ``send_sms``, and the older ``sim_slot_index`` is still supported. For
        one text to many people, ``send_sms`` is enough. For a long list you
        want to check, pause or cancel, use a bulk job (``create_bulk_job``).

        ``device_id`` picks the sending phone, as on ``send_sms``.
        ``message_template`` is only a label for the batch.
        ``idempotency_key`` works as on ``send_sms``.
        """
        if isinstance(messages, (str, Mapping)):
            raise TypeError("messages must be a list of message entries")

        entries: list[dict[str, Any]] = []
        for entry in messages:
            recipients = entry["recipients"]
            if isinstance(recipients, str):
                raise TypeError("recipients must be a list of phone numbers, not a string")
            item: dict[str, Any] = {"message": entry["message"], "recipients": list(recipients)}
            item.update(_sim_fields(entry.get("sim"), entry.get("sim_slot_index")))
            if entry.get("scheduled_at") is not None:
                item["scheduledAt"] = _to_iso_string(entry["scheduled_at"], "scheduled_at")
            entries.append(item)

        body: dict[str, Any] = {"messages": entries}
        if device_id is not None:
            body["deviceId"] = device_id
        if message_template is not None:
            body["messageTemplate"] = message_template

        payload = self._request(
            "POST", "/gateway/send-bulk-sms", body=body, idempotency_key=idempotency_key
        )
        return cast(SendSmsResponse, _data(payload))

    def get_devices(self) -> list[Device]:
        """List the devices registered to this account."""
        payload = self._request("GET", "/gateway/devices")
        return cast(list[Device], _data(payload))

    def get_device(self, device_id: str) -> Device:
        """Fetch a single device by id."""
        payload = self._request("GET", f"/gateway/devices/{_segment(device_id)}")
        return cast(Device, _data(payload))

    def set_default_device(self, device_id: str) -> Device:
        """Make a device the default sender for requests that omit ``device_id``."""
        payload = self._request("POST", f"/gateway/devices/{_segment(device_id)}/set-default")
        return cast(Device, _data(payload))

    def get_messages(
        self,
        *,
        device_ids: Sequence[str] | None = None,
        sms_batch_id: str | None = None,
        direction: Direction | None = None,
        status: MessageStatus | None = None,
        search: str | None = None,
        contact: str | None = None,
        from_: DateInput | None = None,
        to: DateInput | None = None,
        order: Order | None = None,
        page: int | None = None,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> MessageList:
        """Page through the account's sent and received messages.

        ``device_ids`` narrows to some devices; omit it for every device.
        ``sms_batch_id`` narrows to one send; combine it with
        ``status="failed"`` to list the recipients that failed. ``search`` is a
        free text match across body, recipient and sender. ``contact`` keeps
        the messages with one person, sent and received: a phone number in any
        common form or a sender name.

        ``from_`` is an inclusive lower bound on when the platform stored the
        message, ``to`` an exclusive upper bound. Pass a timezone-aware
        ``datetime`` or a string with an explicit timezone
        (``2026-08-01T00:00:00Z``); a bare date like ``2026-08-01`` is read as
        UTC midnight.

        ``page`` is 1-based and ``limit`` defaults to 50, capped at 100 by the
        API. ``cursor`` is ``meta["nextCursor"]`` from a previous response and
        is mutually exclusive with ``page``; in cursor mode ``meta`` omits the
        total count.
        """
        if isinstance(device_ids, str):
            raise TypeError("device_ids must be a list of device ids, not a string")

        # The endpoint returns {data, meta} with no outer wrapper, so the whole
        # payload is the result.
        payload = self._request(
            "GET",
            "/gateway/messages",
            query={
                "deviceIds": ",".join(device_ids) if device_ids else None,
                "smsBatchId": sms_batch_id,
                "direction": direction,
                "status": status,
                "search": search,
                "contact": contact,
                "from": _to_iso_string(from_, "from_"),
                "to": _to_iso_string(to, "to"),
                "order": order,
                "page": page,
                "limit": limit,
                "cursor": cursor,
            },
        )
        _data(payload)
        return cast(MessageList, payload)

    def iterate_messages(
        self,
        *,
        device_ids: Sequence[str] | None = None,
        sms_batch_id: str | None = None,
        direction: Direction | None = None,
        status: MessageStatus | None = None,
        search: str | None = None,
        contact: str | None = None,
        from_: DateInput | None = None,
        to: DateInput | None = None,
        order: Order | None = None,
        page_size: int | None = None,
    ) -> Iterator[Message]:
        """Iterate every message matching the filters, following the cursor to the end.

        Takes the ``get_messages`` filters minus the paging knobs it drives
        itself. ``page_size`` is how many messages each request fetches (the
        API's ``limit``), not a cap on the total. Use ``order="asc"`` with a
        ``from_`` bound to drain forward when polling. ``from_`` is inclusive,
        so a poll that resumes from the last ``createdAt`` sees that message
        again; skip ids you have already handled.

        ```python
        for message in textbee.iterate_messages(direction="received"):
            handle(message)
        ```
        """
        filters: dict[str, Any] = {
            "device_ids": device_ids,
            "sms_batch_id": sms_batch_id,
            "direction": direction,
            "status": status,
            "search": search,
            "contact": contact,
            "from_": from_,
            "to": to,
            "order": order,
            "limit": page_size,
        }

        page = self.get_messages(**filters)
        yield from page["data"]

        while page["meta"].get("nextCursor"):
            page = self.get_messages(**filters, cursor=page["meta"].get("nextCursor"))
            yield from page["data"]

    def get_sms(self, device_id: str, sms_id: str) -> Sms:
        """Fetch a single message, including its delivery status."""
        payload = self._request(
            "GET",
            f"/gateway/devices/{_segment(device_id)}/sms/{_segment(sms_id)}",
        )
        return cast(Sms, _data(payload))

    def get_sms_batch(self, device_id: str, sms_batch_id: str) -> SmsBatchResult:
        """Fetch a batch and every message in it, by the ``smsBatchId`` a send returns.

        Needs the id of the device that sent the batch. When textbee picked the
        device, use ``get_messages(sms_batch_id=...)`` instead.
        """
        payload = self._request(
            "GET",
            f"/gateway/devices/{_segment(device_id)}/sms-batch/{_segment(sms_batch_id)}",
        )
        return cast(SmsBatchResult, _data(payload))

    def list_templates(
        self,
        *,
        page: int | None = None,
        limit: int | None = None,
        search: str | None = None,
    ) -> TemplateList:
        """List one page of the account's message templates, last used first.

        ``page`` is 1-based and defaults to 1. A page after the last one
        returns an empty ``data`` list. ``limit`` is 1 to 100 and defaults to
        100; a larger value means 100. ``search`` keeps templates whose name
        contains the text, case ignored, at most 60 characters.
        ``meta["totalPages"]`` says how many pages there are.
        """
        # The endpoint returns {data, meta} with no outer wrapper.
        payload = self._request(
            "GET",
            "/gateway/templates",
            query={"page": page, "limit": limit, "search": search},
        )
        _data(payload)
        return cast(TemplateList, payload)

    def create_template(self, *, name: str, body: str) -> MessageTemplate:
        """Save a new message template.

        ``name`` is 1 to 60 characters after spaces at the start and end are
        removed. Each name is used once per account, so a taken name fails
        with 409.

        ``body`` is the template text, 1 to 1600 characters. ``{{ name }}`` is
        a variable, and ``{{ name | there }}`` uses ``there`` when the value is
        empty. Quotes around the default are optional, and keep spaces at its
        ends.

        The plan sets how many templates an account can keep. A create over
        the limit raises ``TextbeeError`` with status 400, and
        ``error.body["hasReachedLimit"]`` is ``True``.
        """
        payload = self._request("POST", "/gateway/templates", body={"name": name, "body": body})
        return cast(MessageTemplate, _data(payload))

    def update_template(
        self,
        template_id: str,
        *,
        name: str | None = None,
        body: str | None = None,
    ) -> MessageTemplate:
        """Change the name or text of a template. Omitted fields keep their value."""
        if name is None and body is None:
            raise TypeError("update_template needs name or body")
        changes: dict[str, Any] = {}
        if name is not None:
            changes["name"] = name
        if body is not None:
            changes["body"] = body
        payload = self._request(
            "PATCH", f"/gateway/templates/{_segment(template_id)}", body=changes
        )
        return cast(MessageTemplate, _data(payload))

    def delete_template(self, template_id: str) -> None:
        """Delete a template."""
        self._request("DELETE", f"/gateway/templates/{_segment(template_id)}", allow_empty=True)

    def list_conversations(
        self,
        *,
        search: str | None = None,
        device_ids: Sequence[str] | None = None,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> ConversationList:
        """List one page of conversations, one per contact, the newest first.

        ``search`` keeps contacts whose number or sender name contains the
        text; numbers match on digits. ``device_ids`` keeps conversations with
        a message on one of these devices. ``limit`` is 1 to 50 and defaults
        to 30. Pass ``nextCursor`` from the previous page as ``cursor``.
        """
        if isinstance(device_ids, str):
            raise TypeError("device_ids must be a list of device ids, not a string")
        # The endpoint returns {data, nextCursor, hasMore} with no outer wrapper.
        payload = self._request(
            "GET",
            "/gateway/conversations",
            query={
                "search": search,
                "deviceIds": ",".join(device_ids) if device_ids else None,
                "limit": limit,
                "cursor": cursor,
            },
        )
        _data(payload)
        return cast(ConversationList, payload)

    def iterate_conversations(
        self,
        *,
        search: str | None = None,
        device_ids: Sequence[str] | None = None,
        page_size: int | None = None,
    ) -> Iterator[Conversation]:
        """Iterate every conversation, following ``nextCursor`` to the end.

        ``page_size`` is how many each request fetches, not a cap on the total.
        """
        filters: dict[str, Any] = {"search": search, "device_ids": device_ids, "limit": page_size}
        page = self.list_conversations(**filters)
        yield from page["data"]
        while page.get("hasMore") and page.get("nextCursor"):
            page = self.list_conversations(**filters, cursor=page["nextCursor"])
            yield from page["data"]

    def get_unread_conversation_count(self) -> int:
        """Count the conversations with a message that came in after they were
        last marked read. Counted up to 100: 100 means 100 or more."""
        payload = self._request("GET", "/gateway/conversations/unread-count")
        return cast(int, _data(payload)["count"])

    def mark_conversation_read(self, contact: str, *, read_at: DateInput | None = None) -> None:
        """Mark the conversation with ``contact`` read.

        ``contact`` is the value from ``list_conversations``. ``read_at`` is
        the ``createdAt`` of the newest message you showed; omit it for now. A
        message that comes in later makes the conversation unread again.
        """
        body: dict[str, Any] = {"contact": contact}
        if read_at is not None:
            body["readAt"] = _to_iso_string(read_at, "read_at")
        self._request("POST", "/gateway/conversations/read", body=body, allow_empty=True)

    def create_bulk_job(
        self,
        *,
        message_template: str | None = None,
        template_id: str | None = None,
        device_id: str | None = None,
        sim: int | None = None,
        sim_slot_index: int | None = None,
        scheduled_at: DateInput | None = None,
        strict_variables: bool | None = None,
    ) -> CreateBulkJobResult:
        """Create a draft bulk job. Nothing is sent until ``start_bulk_job``.

        Pass ``message_template``, the text of every message, or
        ``template_id``, a saved template; not both. ``{{ name }}`` takes the
        row value ``vars["name"]``, and ``{{ name | there }}`` uses ``there``
        when the value is empty.

        ``device_id`` and ``sim`` work as on ``send_sms``. The older
        ``sim_slot_index`` is still supported.
        ``scheduled_at`` must be in the future at create and at start. With
        ``strict_variables=True``, a row with no value for a variable without
        a default is invalid: it is not stored, sent or billed. A draft not
        started in 24 hours is deleted.
        """
        if message_template is None and template_id is None:
            raise TypeError("create_bulk_job needs message_template or template_id")
        body: dict[str, Any] = {}
        if message_template is not None:
            body["messageTemplate"] = message_template
        if template_id is not None:
            body["templateId"] = template_id
        if device_id is not None:
            body["deviceId"] = device_id
        body.update(_sim_fields(sim, sim_slot_index))
        if scheduled_at is not None:
            body["scheduledAt"] = _to_iso_string(scheduled_at, "scheduled_at")
        if strict_variables is not None:
            body["strictVariables"] = strict_variables
        # The endpoint returns {id, status} with no outer wrapper.
        return cast(CreateBulkJobResult, self._request("POST", "/gateway/bulk-jobs", body=body))

    def add_bulk_job_rows(self, job_id: str, rows: Sequence[BulkJobRow]) -> AddBulkJobRowsResult:
        """Add 1 to 5,000 recipients to a draft job.

        Each row is ``{"phone": ..., "vars": {...}}``. Call it again for a
        longer list. A job holds at most the bulk limit of your plan, and
        never more than 100,000 rows; a call past it gets a 400. A number the
        job already has is counted in ``duplicates``, and a bad row comes back
        in ``invalid`` with its position and the reason.
        """
        if isinstance(rows, (str, Mapping)):
            raise TypeError("rows must be a list of rows")
        payload = self._request(
            "POST",
            f"/gateway/bulk-jobs/{_segment(job_id)}/rows",
            body={"rows": [dict(row) for row in rows]},
        )
        return cast(AddBulkJobRowsResult, payload)

    def start_bulk_job(self, job_id: str) -> StartBulkJobResult:
        """Start a draft job.

        textbee checks the plan limits against the valid rows, then sends in
        paced waves, or at ``scheduled_at``. Every valid row counts as one
        message.
        """
        payload = self._request("POST", f"/gateway/bulk-jobs/{_segment(job_id)}/start")
        return cast(StartBulkJobResult, payload)

    def list_bulk_jobs(
        self,
        *,
        page: int | None = None,
        limit: int | None = None,
        status: BulkJobStatus | None = None,
    ) -> BulkJobList:
        """List one page of started bulk jobs, newest first. Drafts are not listed.

        ``page`` is 1-based; a page above 10,000 gets a 400. ``limit`` is 1 to
        100 and defaults to 10.
        """
        # The endpoint returns {data, meta} with no outer wrapper.
        payload = self._request(
            "GET",
            "/gateway/bulk-jobs",
            query={"page": page, "limit": limit, "status": status},
        )
        _data(payload)
        return cast(BulkJobList, payload)

    def get_bulk_job(self, job_id: str) -> BulkJobDetail:
        """Fetch a bulk job with live counts and its text."""
        return self._bulk_job("GET", job_id, "")

    def pause_bulk_job(self, job_id: str) -> BulkJobDetail:
        """Stop new waves of a running job. Messages already on the phone still send."""
        return self._bulk_job("POST", job_id, "/pause")

    def resume_bulk_job(self, job_id: str) -> BulkJobDetail:
        """Send the waves of a paused job again."""
        return self._bulk_job("POST", job_id, "/resume")

    def cancel_bulk_job(self, job_id: str) -> BulkJobDetail:
        """Cancel every message of a job not yet handed to the phone.

        Cancelled messages are not sent or counted. A draft can be cancelled too.
        """
        return self._bulk_job("POST", job_id, "/cancel")

    def get_stats(self) -> AccountStats:
        """Totals across the account: messages sent and received, devices, API keys."""
        return cast(AccountStats, _data(self._request("GET", "/gateway/stats")))

    def get_usage(self) -> Usage:
        """The plan, its limits, and the messages, devices, webhooks and templates used."""
        # The endpoint returns the usage with no outer wrapper.
        return cast(Usage, self._request("GET", "/billing/usage"))

    def list_webhooks(self) -> list[Webhook]:
        """List the webhooks on this account."""
        return cast(list[Webhook], _data(self._request("GET", "/webhooks")))

    def get_webhook(self, webhook_id: str) -> Webhook:
        """Fetch one webhook."""
        return cast(Webhook, _data(self._request("GET", f"/webhooks/{_segment(webhook_id)}")))

    def create_webhook(
        self,
        *,
        delivery_url: str,
        signing_secret: str,
        events: Sequence[WebhookEvent],
        name: str | None = None,
        device_ids: Sequence[str] | None = None,
    ) -> Webhook:
        """Add a webhook.

        textbee POSTs the chosen ``events`` to ``delivery_url``, a public http
        or https URL, signed with ``signing_secret`` (at least 20 characters).
        ``name`` is a label up to 64 characters. ``device_ids`` keeps events
        from these devices only; omit it for every device. The plan sets how
        many webhooks you can have.
        """
        if isinstance(events, str):
            raise TypeError("events must be a list of event names, not a string")
        if isinstance(device_ids, str):
            raise TypeError("device_ids must be a list of device ids, not a string")
        body: dict[str, Any] = {
            "deliveryUrl": delivery_url,
            "signingSecret": signing_secret,
            "events": list(events),
        }
        if name is not None:
            body["name"] = name
        if device_ids is not None:
            body["deviceIds"] = list(device_ids)
        return cast(Webhook, _data(self._request("POST", "/webhooks", body=body)))

    def update_webhook(
        self,
        webhook_id: str,
        *,
        delivery_url: str | None = None,
        signing_secret: str | None = None,
        events: Sequence[WebhookEvent] | None = None,
        name: str | None = None,
        device_ids: Sequence[str] | None = None,
        is_active: bool | None = None,
    ) -> Webhook:
        """Change a webhook. Omitted fields keep their value.

        ``is_active=False`` stops deliveries; ``True`` turns them on again,
        also after textbee paused the webhook. ``device_ids=[]`` means every
        device.
        """
        if isinstance(events, str):
            raise TypeError("events must be a list of event names, not a string")
        if isinstance(device_ids, str):
            raise TypeError("device_ids must be a list of device ids, not a string")
        changes: dict[str, Any] = {}
        if delivery_url is not None:
            changes["deliveryUrl"] = delivery_url
        if signing_secret is not None:
            changes["signingSecret"] = signing_secret
        if events is not None:
            changes["events"] = list(events)
        if name is not None:
            changes["name"] = name
        if device_ids is not None:
            changes["deviceIds"] = list(device_ids)
        if is_active is not None:
            changes["isActive"] = is_active
        if not changes:
            raise TypeError("update_webhook needs at least one field to change")
        payload = self._request("PATCH", f"/webhooks/{_segment(webhook_id)}", body=changes)
        return cast(Webhook, _data(payload))

    def delete_webhook(self, webhook_id: str) -> None:
        """Delete a webhook. Its delivery history stays readable."""
        self._request("DELETE", f"/webhooks/{_segment(webhook_id)}", allow_empty=True)

    def list_webhook_deliveries(
        self,
        *,
        page: int | None = None,
        limit: int | None = None,
        status: WebhookDeliveryStatus | None = None,
        event_type: WebhookEvent | None = None,
        device_id: str | None = None,
        webhook_id: str | None = None,
        start: DateInput | None = None,
        end: DateInput | None = None,
    ) -> WebhookDeliveryList:
        """List one page of webhook deliveries, newest first.

        Shows what textbee sent, what your endpoint answered, and whether a
        retry is pending. ``limit`` defaults to 10. ``start`` works only
        together with ``end``.
        """
        payload = self._request(
            "GET",
            "/webhooks/notifications",
            query={
                "page": page,
                "limit": limit,
                "status": status,
                "eventType": event_type,
                "deviceId": device_id,
                "webhookSubscriptionId": webhook_id,
                "start": _to_iso_string(start, "start"),
                "end": _to_iso_string(end, "end"),
            },
        )
        return cast(WebhookDeliveryList, _data(payload))

    def _bulk_job(self, method: str, job_id: str, action: str) -> BulkJobDetail:
        payload = self._request(method, f"/gateway/bulk-jobs/{_segment(job_id)}{action}")
        return cast(BulkJobDetail, _data(payload))

    def _request(
        self,
        method: str,
        path: str,
        *,
        query: Mapping[str, QueryValue] | None = None,
        body: Mapping[str, Any] | None = None,
        allow_empty: bool = False,
        idempotency_key: str | None = None,
    ) -> Any:
        url = f"{self._base_url}{path}"
        params = {key: str(value) for key, value in (query or {}).items() if value is not None}
        if params:
            url = f"{url}?{urlencode(params)}"

        headers = {
            "x-api-key": self._api_key,
            "user-agent": self._client_id,
            "x-sdk-client": self._client_id,
            "accept": "application/json",
        }
        if idempotency_key is not None:
            headers["idempotency-key"] = idempotency_key
        data = None
        if body is not None:
            headers["content-type"] = "application/json"
            data = json.dumps(body).encode("utf-8")

        request = Request(url, data=data, headers=headers, method=method)
        location = None
        try:
            with _OPENER.open(request, timeout=self._timeout) as response:
                status: int = response.status
                raw: bytes = response.read()
        except HTTPError as error:
            status = error.code
            location = error.headers.get("location") if error.headers else None
            raw = error.read()
            error.close()

        payload = _parse_body(raw)

        if 300 <= status < 400:
            # Redirects are refused so the key never follows one to another
            # host or to plain http.
            target = f" to {location}" if location else ""
            raise TextbeeError(
                status, f"base_url redirects{target}. Set base_url to the final URL.", payload
            )
        if not 200 <= status < 300:
            raise TextbeeError(status, _error_message(payload, status), payload)
        if allow_empty and payload is None:
            return None
        if not isinstance(payload, dict):
            raise TextbeeError(
                status,
                "The response was not a JSON object. Check that base_url points at the "
                "textbee API.",
                payload,
            )

        return payload


class _RefuseRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_OPENER = build_opener(_RefuseRedirects)


def _data(payload: dict[str, Any]) -> Any:
    if "data" not in payload:
        raise TextbeeError(
            200,
            "The response had no data field. Check that base_url points at the textbee API.",
            payload,
        )
    return payload["data"]


def _normalize_base_url(raw: str | None) -> str:
    """Resolve the API root from a base URL. Same rule as textbee-js.

    /api/v1 is added unless the path already contains it, and a path that
    contains /api/v1 is cut there.
    """
    value = (raw or "").strip()
    if not value:
        return DEFAULT_BASE_URL

    with_scheme = value if _HAS_SCHEME.match(value) else f"https://{value}"
    parts = urlsplit(with_scheme)
    scheme = parts.scheme.lower()

    if scheme not in ("http", "https"):
        raise ValueError(f"base_url must be http or https, got {scheme!r}")
    if "@" in parts.netloc:
        # textbee never uses basic auth, and https://api.textbee.dev@evil.com
        # reads like textbee while sending the key to evil.com.
        raise ValueError("base_url must not contain a username or password")

    try:
        port = parts.port
    except ValueError:
        port = -1
    host = _ascii_host(parts.hostname)
    if port == -1 or not host or not _VALID_HOST.fullmatch(host):
        raise ValueError(
            "base_url is not a valid URL. Use your textbee API, for example "
            "https://sms.example.com."
        )

    if ":" in host:
        host = f"[{host}]"
    origin = f"{scheme}://{host}"
    if port is not None and port != _DEFAULT_PORTS[scheme]:
        origin = f"{origin}:{port}"

    segments = [segment for segment in parts.path.split("/") if segment]
    lower = [segment.lower() for segment in segments]
    cut = -1
    for index in range(len(lower) - 2, -1, -1):
        if lower[index] == "api" and lower[index + 1] == "v1":
            cut = index + 2
            break

    # Anything after /api/v1 is a route, not part of the root, so it is dropped.
    root = segments if cut == -1 else segments[: cut - 2]
    path = [*root, "api", "v1"]

    return "/".join([origin, *(quote(segment, safe=_PATH_SAFE) for segment in path)])


def _ascii_host(host: str | None) -> str | None:
    """Punycode an internationalized hostname, as browsers and fetch do."""
    if not host or host.isascii():
        return host
    try:
        return host.encode("idna").decode("ascii")
    except UnicodeError:
        return None


_HAS_SCHEME = re.compile(r"[a-z][a-z0-9+.-]*://", re.IGNORECASE)
_VALID_HOST = re.compile(r"[A-Za-z0-9._~-]+|[0-9A-Fa-f:.]+")
_DEFAULT_PORTS = {"http": 80, "https": 443}
_PATH_SAFE = "!$&'()*+,;=:@~%"


def _segment(value: str) -> str:
    return quote(value, safe="")


def _slot_of_sim(sim: Any) -> int | None:
    if isinstance(sim, str):
        text = sim.strip()
        if not text:
            return None
        return int(text) - 1 if re.fullmatch(r"[0-9]{1,9}", text) else -1
    if isinstance(sim, bool) or not isinstance(sim, (int, float)) or sim != sim // 1:
        return -1
    return int(sim) - 1


def _sim_fields(sim: int | None, sim_slot_index: int | None) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    if sim is not None:
        fields["sim"] = sim
        # Servers from before sim ignore it and would use the default SIM, so
        # send the slot too. An invalid sim gives an invalid slot, never a real one.
        if sim_slot_index is None:
            sim_slot_index = _slot_of_sim(sim)
    if sim_slot_index is not None:
        fields["simSlotIndex"] = sim_slot_index
    return fields


def _to_iso_string(value: DateInput | None, name: str) -> str | None:
    if value is None or isinstance(value, str):
        return value
    if not isinstance(value, datetime):
        raise TypeError(
            f"{name} must be an ISO 8601 string or a timezone-aware datetime, "
            f"not {type(value).__name__}"
        )

    if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
        raise ValueError(f"{name} must be a timezone-aware datetime")

    utc = value.astimezone(timezone.utc)
    return utc.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _parse_body(raw: bytes) -> Any:
    if not raw:
        return None

    text = raw.decode("utf-8", errors="replace")
    try:
        return json.loads(text)
    except ValueError:
        return text


def _error_message(payload: Any, status: int) -> str:
    if isinstance(payload, dict):
        # Framework errors ({statusCode, message, error}) carry the detail in
        # message, and error is only the reason phrase such as "Not Found".
        keys = ("message", "error") if "statusCode" in payload else ("error", "message")
        for key in keys:
            value = payload.get(key)
            if isinstance(value, str) and value:
                return value
            if isinstance(value, list) and value and all(isinstance(v, str) for v in value):
                return "; ".join(value)

    return f"HTTP {status}"


def _client_id(client_name: str | None) -> str:
    if client_name is None:
        return CLIENT_ID
    parts = client_name.split() if isinstance(client_name, str) else []
    if not parts or len(parts) > 4 or not all(_CLIENT_NAME_PART.fullmatch(p) for p in parts):
        raise ValueError("client_name must look like name/version, for example my-app/1.2.0")
    return " ".join([*parts, CLIENT_ID])
