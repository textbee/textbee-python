from __future__ import annotations

import io
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.message import Message as HttpHeaders
from typing import Any, Callable
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request

import pytest

import textbee._client as client_module
from textbee import Textbee, TextbeeError, __version__

API_KEY = "test-api-key"
DEVICE_ID = "65f0000000000000000000aa"


@dataclass
class Call:
    url: str
    method: str
    headers: dict[str, str]
    body: Any


class FakeResponse:
    def __init__(self, status: int, raw: bytes) -> None:
        self.status = status
        self._raw = raw

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


class FakeUrlopen:
    """Stands in for the opener, raising HTTPError for non-2xx like the real one."""

    def __init__(self) -> None:
        self.calls: list[Call] = []
        self.responder: Callable[[int], tuple[int, Any]] = lambda _index: (200, {"data": []})

    def respond(self, status: int, body: Any = None) -> None:
        self.responder = lambda _index: (status, body)

    def respond_raw(self, status: int, text: str) -> None:
        self.responder = lambda _index: (status, RawText(text))

    def __call__(self, request: Request, timeout: float | None = None) -> FakeResponse:
        data = request.data
        assert data is None or isinstance(data, bytes)
        self.calls.append(
            Call(
                url=request.full_url,
                method=request.get_method(),
                # urllib stores header names capitalized, so compare lowercase.
                headers={key.lower(): value for key, value in request.header_items()},
                body=None if data is None else json.loads(data),
            )
        )

        status, body = self.responder(len(self.calls) - 1)
        if isinstance(body, RawText):
            raw = body.text.encode()
        else:
            raw = b"" if body is None else json.dumps(body).encode()

        if not 200 <= status < 300:
            raise HTTPError(request.full_url, status, "error", HttpHeaders(), io.BytesIO(raw))
        return FakeResponse(status, raw)

    @property
    def last(self) -> Call:
        assert self.calls, "urlopen was not called"
        return self.calls[-1]


@dataclass
class RawText:
    text: str


@pytest.fixture
def http(monkeypatch: pytest.MonkeyPatch) -> FakeUrlopen:
    fake = FakeUrlopen()
    monkeypatch.setattr(client_module._OPENER, "open", fake)
    return fake


def client(base_url: str | None = None) -> Textbee:
    return Textbee(api_key=API_KEY, base_url=base_url)


def sim_keys(body: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in body.items() if key.startswith("sim")}


class TestSendSms:
    def test_posts_the_modern_field_names_to_the_deviceless_send_endpoint(
        self, http: FakeUrlopen
    ) -> None:
        http.respond(200, {"data": {"successCount": 1}})

        client().send_sms(message="Hello from textbee", recipients=["+12025550123"])

        call = http.last
        assert call.url == "https://api.textbee.dev/api/v1/gateway/send-sms"
        assert call.method == "POST"
        assert call.headers["x-api-key"] == API_KEY
        assert call.headers["content-type"] == "application/json"
        assert call.body == {"message": "Hello from textbee", "recipients": ["+12025550123"]}
        assert "smsBody" not in call.body
        assert "receivers" not in call.body

    def test_unwraps_the_queued_response_and_keeps_it_narrowable(self, http: FakeUrlopen) -> None:
        http.respond(
            200,
            {
                "data": {
                    "success": True,
                    "message": "SMS added to queue for processing",
                    "smsBatchId": "batch-1",
                    "recipientCount": 2,
                }
            },
        )

        result = client().send_sms(message="queued", recipients=["+12025550123", "+12025550124"])

        assert "smsBatchId" in result
        if "smsBatchId" in result:
            assert result["smsBatchId"] == "batch-1"
            assert result["recipientCount"] == 2

    def test_passes_optional_fields_through_and_omits_them_entirely_when_unset(
        self, http: FakeUrlopen
    ) -> None:
        http.respond(200, {"data": {"successCount": 1}})

        client().send_sms(
            message="with options",
            recipients=["+12025550123"],
            device_id=DEVICE_ID,
            sim_subscription_id=2,
        )

        assert http.last.body == {
            "message": "with options",
            "recipients": ["+12025550123"],
            "deviceId": DEVICE_ID,
            "simSubscriptionId": 2,
        }

        client().send_sms(message="bare", recipients=["+12025550123"])

        assert set(http.last.body) == {"message", "recipients"}

    def test_sim_slot_index_is_sent_including_zero(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": {"successCount": 1}})

        client().send_sms(message="a", recipients=["+15555550123"], sim_slot_index=0)

        assert http.last.body == {
            "message": "a",
            "recipients": ["+15555550123"],
            "simSlotIndex": 0,
        }

    def test_both_sim_options_are_sent(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": {"successCount": 1}})

        client().send_sms(
            message="both",
            recipients=["+15555550123"],
            sim_slot_index=1,
            sim_subscription_id=2,
        )

        assert http.last.body["simSlotIndex"] == 1
        assert http.last.body["simSubscriptionId"] == 2

    def test_no_sim_option_sends_no_sim_keys(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": {"successCount": 1}})

        client().send_sms(message="none", recipients=["+15555550123"])

        assert "simSlotIndex" not in http.last.body
        assert "simSubscriptionId" not in http.last.body

    def test_sim_is_sent_with_its_slot_for_older_servers(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": {"successCount": 1}})

        client().send_sms(message="a", recipients=["+15555550123"], sim=1)
        assert http.last.body == {
            "message": "a",
            "recipients": ["+15555550123"],
            "sim": 1,
            "simSlotIndex": 0,
        }

        client().send_sms(message="a", recipients=["+15555550123"], sim=2, sim_subscription_id=7)
        assert sim_keys(http.last.body) == {"sim": 2, "simSlotIndex": 1, "simSubscriptionId": 7}

    @pytest.mark.parametrize("slot", [0, 1])
    def test_a_slot_the_caller_gives_is_kept_next_to_sim(
        self, http: FakeUrlopen, slot: int
    ) -> None:
        http.respond(200, {"data": {"successCount": 1}})

        client().send_sms(message="a", recipients=["+15555550123"], sim=2, sim_slot_index=slot)

        # The server refuses the pair when they name different SIMs.
        assert sim_keys(http.last.body) == {"sim": 2, "simSlotIndex": slot}

    @pytest.mark.parametrize("sim", [0, -1, 9])
    def test_an_invalid_sim_never_becomes_a_valid_slot(self, http: FakeUrlopen, sim: int) -> None:
        http.respond(200, {"data": {"successCount": 1}})

        client().send_sms(message="a", recipients=["+15555550123"], sim=sim)

        assert http.last.body["sim"] == sim
        assert http.last.body["simSlotIndex"] not in range(8)

    @pytest.mark.parametrize(
        ("sim", "slot"),
        [
            (True, -1),
            (False, -1),
            (1.5, -1),
            (float("nan"), -1),
            (float("inf"), -1),
            ([1], -1),
            ("SIM 2", -1),
            ("\u0662", -1),
            ("2", 1),
            (" 1 ", 0),
            (2.0, 1),
            ("", None),
        ],
    )
    def test_sim_goes_out_with_a_slot_an_older_server_understands_or_refuses(
        self, http: FakeUrlopen, sim: Any, slot: int | None
    ) -> None:
        http.respond(200, {"data": {"successCount": 1}})

        client().send_sms(message="a", recipients=["+15555550123"], sim=sim)

        sent = sim_keys(http.last.body)
        assert sent.get("simSlotIndex") == slot
        assert type(sent["sim"]) is type(sim)

    def test_accepts_any_sequence_of_recipients(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": {"successCount": 2}})

        client().send_sms(message="tuple", recipients=("+12025550123", "+12025550124"))

        assert http.last.body["recipients"] == ["+12025550123", "+12025550124"]

    def test_rejects_a_bare_string_of_recipients(self, http: FakeUrlopen) -> None:
        with pytest.raises(TypeError):
            client().send_sms(message="x", recipients="+12025550123")

        assert http.calls == []

    def test_serializes_a_datetime_and_does_not_enforce_the_72_hour_maximum(
        self, http: FakeUrlopen
    ) -> None:
        http.respond(200, {"data": {"successCount": 1}})

        # Well beyond 72 hours. The maximum is documentation, not client
        # validation, so the SDK must forward it and let the API decide.
        far_future = datetime(2099, 1, 2, 3, 4, 5, tzinfo=timezone.utc)

        client().send_sms(message="later", recipients=["+12025550123"], scheduled_at=far_future)

        assert http.last.body["scheduledAt"] == "2099-01-02T03:04:05.000Z"

    def test_converts_a_non_utc_datetime_to_utc(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": {"successCount": 1}})
        plus_three = timezone(timedelta(hours=3))

        client().send_sms(
            message="later",
            recipients=["+12025550123"],
            scheduled_at=datetime(2099, 1, 2, 6, 4, 5, 123456, tzinfo=plus_three),
        )

        assert http.last.body["scheduledAt"] == "2099-01-02T03:04:05.123Z"

    def test_passes_a_string_scheduled_at_through_untouched(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": {"successCount": 1}})

        client().send_sms(
            message="later", recipients=["+12025550123"], scheduled_at="2099-01-02T03:04:05+03:00"
        )

        assert http.last.body["scheduledAt"] == "2099-01-02T03:04:05+03:00"

    def test_rejects_a_naive_datetime(self, http: FakeUrlopen) -> None:
        with pytest.raises(ValueError, match="timezone-aware"):
            client().send_sms(
                message="later",
                recipients=["+12025550123"],
                scheduled_at=datetime(2099, 1, 2, 3, 4, 5),
            )

        assert http.calls == []


class TestSendSmsWithTemplate:
    def test_sends_template_id_variables_and_strict_variables_and_no_message(
        self, http: FakeUrlopen
    ) -> None:
        http.respond(200, {"data": {"successCount": 1}})

        client().send_sms(
            recipients=["+15555550123"],
            template_id="tpl-1",
            variables={"name": "Ana", "count": 3, "vip": True, "note": None},
            strict_variables=True,
        )

        assert http.last.body == {
            "recipients": ["+15555550123"],
            "templateId": "tpl-1",
            "variables": {"name": "Ana", "count": 3, "vip": True, "note": None},
            "strictVariables": True,
        }

    def test_sends_strict_variables_false_as_given(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": {"successCount": 1}})

        client().send_sms(recipients=["+15555550123"], template_id="tpl-1", strict_variables=False)

        assert http.last.body == {
            "recipients": ["+15555550123"],
            "templateId": "tpl-1",
            "strictVariables": False,
        }

    def test_sends_no_template_keys_on_a_plain_send(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": {"successCount": 1}})

        client().send_sms(message="plain", recipients=["+15555550123"])

        assert http.last.body == {"message": "plain", "recipients": ["+15555550123"]}

    def test_needs_message_or_template_id(self, http: FakeUrlopen) -> None:
        with pytest.raises(TypeError, match="message or template_id"):
            client().send_sms(recipients=["+15555550123"])
        assert http.calls == []


TEMPLATE: dict[str, Any] = {
    "id": "tpl-1",
    "name": "Order ready",
    "body": "Hi {{ name | there }}, order {{ order_id }} is ready",
    "variables": ["name", "order_id"],
    "lastUsedAt": None,
    "useCount": 0,
    "createdAt": "2026-12-01T00:00:00.000Z",
    "updatedAt": "2026-12-01T00:00:00.000Z",
}


class TestTemplates:
    def test_lists_templates_with_paging_and_search_and_returns_data_and_meta(
        self, http: FakeUrlopen
    ) -> None:
        page = {"data": [TEMPLATE], "meta": {"page": 2, "limit": 10, "total": 11, "totalPages": 2}}
        http.respond(200, page)

        result = client().list_templates(page=2, limit=10, search="order")

        call = http.last
        assert call.method == "GET"
        parts = urlsplit(call.url)
        assert parts.path == "/api/v1/gateway/templates"
        assert parse_qs(parts.query) == {"page": ["2"], "limit": ["10"], "search": ["order"]}
        assert call.body is None
        assert result == page

    def test_lists_templates_with_no_query_when_no_options_are_given(
        self, http: FakeUrlopen
    ) -> None:
        http.respond(
            200, {"data": [], "meta": {"page": 1, "limit": 100, "total": 0, "totalPages": 0}}
        )

        client().list_templates()

        assert http.last.url == "https://api.textbee.dev/api/v1/gateway/templates"

    def test_creates_a_template_and_unwraps_data(self, http: FakeUrlopen) -> None:
        http.respond(201, {"data": TEMPLATE})

        body = "Hi {{ name | there }}, order {{ order_id }} is ready"
        result = client().create_template(name="Order ready", body=body)

        call = http.last
        assert call.method == "POST"
        assert call.url == "https://api.textbee.dev/api/v1/gateway/templates"
        assert call.body == {"name": "Order ready", "body": body}
        assert result == TEMPLATE

    def test_updates_only_the_given_fields(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": {**TEMPLATE, "name": "New"}})

        result = client().update_template("tpl/1", name="New")

        call = http.last
        assert call.method == "PATCH"
        assert call.url == "https://api.textbee.dev/api/v1/gateway/templates/tpl%2F1"
        assert call.body == {"name": "New"}
        assert result["name"] == "New"

    def test_an_empty_204_still_raises_on_a_call_that_needs_data(self, http: FakeUrlopen) -> None:
        http.respond(204)

        with pytest.raises(TextbeeError, match="not a JSON object"):
            client().list_templates()

    def test_update_needs_a_field(self, http: FakeUrlopen) -> None:
        with pytest.raises(TypeError, match="name or body"):
            client().update_template("tpl-1")
        assert http.calls == []

    def test_deletes_a_template_on_204(self, http: FakeUrlopen) -> None:
        http.respond(204)

        client().delete_template("tpl-1")

        call = http.last
        assert call.method == "DELETE"
        assert call.url == "https://api.textbee.dev/api/v1/gateway/templates/tpl-1"

    def test_raises_textbee_error_with_the_limit_details_on_a_full_account(
        self, http: FakeUrlopen
    ) -> None:
        body = {
            "message": "Your plan allows up to 1 template and you have 1.",
            "hasReachedLimit": True,
            "templateLimit": 1,
            "templateCount": 1,
        }
        http.respond(400, body)

        with pytest.raises(TextbeeError) as raised:
            client().create_template(name="Second", body="Hi")

        assert raised.value.status == 400
        assert raised.value.message == body["message"]
        assert raised.value.body == body


BASE = "https://api.textbee.dev/api/v1"

CONVERSATION: dict[str, Any] = {
    "contact": "+15555550123",
    "lastMessage": {
        "id": "m1",
        "message": "See you",
        "direction": "received",
        "status": "received",
        "createdAt": "2026-12-15T10:00:00.000Z",
        "deviceId": DEVICE_ID,
    },
    "unread": True,
}

BULK_JOB: dict[str, Any] = {
    "id": "job/1",
    "status": "paused",
    "deviceId": DEVICE_ID,
    "totalRows": 3,
    "validRows": 2,
    "duplicateRows": 0,
    "invalidRows": 1,
    "queuedCount": 1,
    "sentCount": 1,
    "deliveredCount": 0,
    "failedCount": 0,
    "unknownCount": 0,
    "cancelledCount": 0,
    "createdAt": "2026-12-15T10:00:00.000Z",
    "scheduledAt": None,
    "startedAt": "2026-12-15T10:01:00.000Z",
    "pausedAt": "2026-12-15T10:02:00.000Z",
    "completedAt": None,
    "cancelledAt": None,
    "smsBatchId": "b1",
    "error": None,
    "messageTemplate": "Hi {{ name }}",
    "unknownVariables": [],
    "strictVariables": False,
}

WEBHOOK: dict[str, Any] = {
    "_id": "wh/1",
    "name": "Orders",
    "isActive": True,
    "events": ["MESSAGE_RECEIVED"],
    "deliveryUrl": "https://example.com/hook",
    "successfulDeliveryCount": 0,
    "deliveryFailureCount": 0,
    "deliveryAttemptCount": 0,
    "signatureVersion": 2,
    "createdAt": "2026-12-15T10:00:00.000Z",
    "updatedAt": "2026-12-15T10:00:00.000Z",
}


def query_of(url: str) -> dict[str, list[str]]:
    return parse_qs(urlsplit(url).query)


class TestIdempotencyKey:
    def test_sends_the_key_as_a_header_and_never_in_the_body(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": {"successCount": 1}})

        client().send_sms(message="Hi", recipients=["+15555550123"], idempotency_key="key-1")

        assert http.last.headers["idempotency-key"] == "key-1"
        assert http.last.body == {"message": "Hi", "recipients": ["+15555550123"]}

    def test_sends_no_header_without_a_key(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": {"successCount": 1}})

        client().send_sms(message="Hi", recipients=["+15555550123"])

        assert "idempotency-key" not in http.last.headers


class TestSendBulkSms:
    def test_posts_each_entry_with_its_own_text_and_recipients(self, http: FakeUrlopen) -> None:
        result = {"success": True, "message": "queued", "smsBatchId": "b1", "recipientCount": 3}
        http.respond(200, {"data": result})

        response = client().send_bulk_sms(
            device_id=DEVICE_ID,
            message_template="December promo",
            idempotency_key="bulk-1",
            messages=[
                {"message": "Hi Ana", "recipients": ["+15555550123"]},
                {
                    "message": "Hi Ben",
                    "recipients": ["+15555550124", "+15555550125"],
                    "sim_slot_index": 1,
                    "scheduled_at": datetime(2027, 1, 1, 9, tzinfo=timezone.utc),
                },
            ],
        )

        call = http.last
        assert call.method == "POST"
        assert call.url == f"{BASE}/gateway/send-bulk-sms"
        assert call.headers["idempotency-key"] == "bulk-1"
        assert call.body == {
            "deviceId": DEVICE_ID,
            "messageTemplate": "December promo",
            "messages": [
                {"message": "Hi Ana", "recipients": ["+15555550123"]},
                {
                    "message": "Hi Ben",
                    "recipients": ["+15555550124", "+15555550125"],
                    "simSlotIndex": 1,
                    "scheduledAt": "2027-01-01T09:00:00.000Z",
                },
            ],
        }
        assert response == result

    def test_sends_the_sim_of_each_entry(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": {"success": True}})

        client().send_bulk_sms(
            messages=[
                {"message": "a", "recipients": ["+15555550123"], "sim": 1},
                {"message": "b", "recipients": ["+15555550124"], "sim": 2, "sim_slot_index": 1},
                {"message": "c", "recipients": ["+15555550125"], "sim": 0},
                {"message": "d", "recipients": ["+15555550126"], "sim": True},
                {"message": "e", "recipients": ["+15555550127"]},
            ]
        )

        assert [sim_keys(entry) for entry in http.last.body["messages"]] == [
            {"sim": 1, "simSlotIndex": 0},
            {"sim": 2, "simSlotIndex": 1},
            {"sim": 0, "simSlotIndex": -1},
            {"sim": True, "simSlotIndex": -1},
            {},
        ]

    def test_rejects_a_string_as_recipients(self, http: FakeUrlopen) -> None:
        with pytest.raises(TypeError):
            client().send_bulk_sms(
                messages=[{"message": "Hi", "recipients": "+15555550123"}]  # type: ignore[typeddict-item]
            )
        assert not http.calls


class TestConversations:
    def test_lists_with_filters_and_returns_the_page(self, http: FakeUrlopen) -> None:
        page = {"data": [CONVERSATION], "nextCursor": "c2", "hasMore": True}
        http.respond(200, page)

        result = client().list_conversations(
            search="555", device_ids=["d1", "d2"], limit=20, cursor="c1"
        )

        assert urlsplit(http.last.url).path == "/api/v1/gateway/conversations"
        assert query_of(http.last.url) == {
            "search": ["555"],
            "deviceIds": ["d1,d2"],
            "limit": ["20"],
            "cursor": ["c1"],
        }
        assert result == page

    def test_iterates_every_page(self, http: FakeUrlopen) -> None:
        pages = [
            {"data": [CONVERSATION], "nextCursor": "c2", "hasMore": True},
            {
                "data": [{**CONVERSATION, "contact": "+15555550124"}],
                "nextCursor": None,
                "hasMore": False,
            },
        ]
        http.responder = lambda index: (200, pages[index])

        contacts = [c["contact"] for c in client().iterate_conversations(page_size=1)]

        assert contacts == ["+15555550123", "+15555550124"]
        assert len(http.calls) == 2
        assert query_of(http.last.url)["cursor"] == ["c2"]

    def test_returns_the_unread_count(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": {"count": 4}})

        assert client().get_unread_conversation_count() == 4
        assert http.last.url == f"{BASE}/gateway/conversations/unread-count"

    def test_marks_a_conversation_read(self, http: FakeUrlopen) -> None:
        http.respond(204)

        client().mark_conversation_read(
            "+15555550123", read_at=datetime(2026, 12, 15, 10, tzinfo=timezone.utc)
        )

        assert http.last.method == "POST"
        assert http.last.url == f"{BASE}/gateway/conversations/read"
        assert http.last.body == {"contact": "+15555550123", "readAt": "2026-12-15T10:00:00.000Z"}

        client().mark_conversation_read("+15555550123")
        assert http.last.body == {"contact": "+15555550123"}

    def test_filters_messages_by_contact(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": [], "meta": {"limit": 50}})

        client().get_messages(contact="+15555550123")

        assert query_of(http.last.url) == {"contact": ["+15555550123"]}


class TestBulkJobs:
    def test_creates_a_draft(self, http: FakeUrlopen) -> None:
        http.respond(201, {"id": "job1", "status": "draft"})

        result = client().create_bulk_job(
            message_template="Hi {{ name | there }}",
            device_id=DEVICE_ID,
            sim_slot_index=0,
            scheduled_at="2027-01-01T09:00:00Z",
            strict_variables=True,
        )

        assert http.last.method == "POST"
        assert http.last.url == f"{BASE}/gateway/bulk-jobs"
        assert http.last.body == {
            "messageTemplate": "Hi {{ name | there }}",
            "deviceId": DEVICE_ID,
            "simSlotIndex": 0,
            "scheduledAt": "2027-01-01T09:00:00Z",
            "strictVariables": True,
        }
        assert result == {"id": "job1", "status": "draft"}

    def test_creates_a_draft_with_a_sim(self, http: FakeUrlopen) -> None:
        http.respond(201, {"id": "job1", "status": "draft"})

        client().create_bulk_job(template_id="tpl-1", sim=2)

        assert http.last.body == {"templateId": "tpl-1", "sim": 2, "simSlotIndex": 1}

    def test_creates_a_draft_from_a_saved_template(self, http: FakeUrlopen) -> None:
        http.respond(201, {"id": "job1", "status": "draft"})

        client().create_bulk_job(template_id="tpl-1")

        assert http.last.body == {"templateId": "tpl-1"}

    def test_needs_text_or_a_template(self, http: FakeUrlopen) -> None:
        with pytest.raises(TypeError):
            client().create_bulk_job()
        assert not http.calls

    def test_adds_rows_and_returns_the_counts(self, http: FakeUrlopen) -> None:
        counts = {
            "accepted": 1,
            "duplicates": 0,
            "invalid": [{"index": 1, "reason": "Not a phone number"}],
            "totalRows": 2,
        }
        http.respond(200, counts)

        result = client().add_bulk_job_rows(
            "job/1",
            [{"phone": "+15555550123", "vars": {"name": "Ana", "visits": 3}}, {"phone": "nope"}],
        )

        assert http.last.url == f"{BASE}/gateway/bulk-jobs/job%2F1/rows"
        assert http.last.body == {
            "rows": [
                {"phone": "+15555550123", "vars": {"name": "Ana", "visits": 3}},
                {"phone": "nope"},
            ]
        }
        assert result == counts

    def test_starts_a_job(self, http: FakeUrlopen) -> None:
        started = {"id": "job1", "status": "queued", "smsBatchId": "b1"}
        http.respond(202, started)

        assert client().start_bulk_job("job1") == started
        assert http.last.method == "POST"
        assert http.last.url == f"{BASE}/gateway/bulk-jobs/job1/start"
        assert http.last.body is None

    def test_lists_jobs(self, http: FakeUrlopen) -> None:
        page = {"data": [BULK_JOB], "meta": {"page": 1, "limit": 10, "total": 1, "totalPages": 1}}
        http.respond(200, page)

        assert client().list_bulk_jobs(page=1, limit=10, status="paused") == page
        assert query_of(http.last.url) == {"page": ["1"], "limit": ["10"], "status": ["paused"]}

    def test_gets_a_job_and_unwraps_data(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": BULK_JOB})

        result = client().get_bulk_job("job/1")

        assert http.last.method == "GET"
        assert http.last.url == f"{BASE}/gateway/bulk-jobs/job%2F1"
        assert http.last.body is None
        assert result == BULK_JOB

    def test_pauses_a_job(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": BULK_JOB})

        result = client().pause_bulk_job("job/1")

        assert http.last.method == "POST"
        assert http.last.url == f"{BASE}/gateway/bulk-jobs/job%2F1/pause"
        assert http.last.body is None
        assert result["status"] == "paused"

    def test_resumes_a_job(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": {**BULK_JOB, "status": "running", "pausedAt": None}})

        result = client().resume_bulk_job("job/1")

        assert http.last.method == "POST"
        assert http.last.url == f"{BASE}/gateway/bulk-jobs/job%2F1/resume"
        assert result["status"] == "running"

    def test_cancels_a_job(self, http: FakeUrlopen) -> None:
        cancelled = {**BULK_JOB, "status": "cancelled", "cancelledCount": 1}
        http.respond(200, {"data": cancelled})

        result = client().cancel_bulk_job("job/1")

        assert http.last.method == "POST"
        assert http.last.url == f"{BASE}/gateway/bulk-jobs/job%2F1/cancel"
        assert result == cancelled

    def test_raises_404_for_an_unknown_job(self, http: FakeUrlopen) -> None:
        http.respond(404, {"message": "Bulk job not found"})

        with pytest.raises(TextbeeError) as info:
            client().get_bulk_job("nope")

        assert info.value.status == 404

    def test_raises_when_a_job_cannot_start(self, http: FakeUrlopen) -> None:
        http.respond(409, {"message": "Job is not a draft"})

        with pytest.raises(TextbeeError) as info:
            client().start_bulk_job("job1")

        assert info.value.status == 409
        assert str(info.value) == "Job is not a draft"


class TestAccount:
    def test_returns_the_stats(self, http: FakeUrlopen) -> None:
        stats = {
            "totalSentSMSCount": 10,
            "totalReceivedSMSCount": 4,
            "totalDeviceCount": 1,
            "totalApiKeyCount": 2,
        }
        http.respond(200, {"data": stats})

        assert client().get_stats() == stats
        assert http.last.url == f"{BASE}/gateway/stats"

    def test_returns_the_usage_as_sent(self, http: FakeUrlopen) -> None:
        usage = {
            "plan": {
                "name": "pro",
                "interval": "monthly",
                "price": {"amount": 999, "currency": "usd"},
            },
            "status": "active",
            "renewsAt": "2027-01-01T00:00:00.000Z",
            "endsAt": None,
            "paymentHold": False,
            "messages": {
                "today": {"used": 3, "limit": 1000, "remaining": 997},
                "period": {
                    "used": 30,
                    "limit": 5000,
                    "remaining": 4970,
                    "startedAt": "2026-12-01T00:00:00.000Z",
                    "resetsAt": "2027-01-01T00:00:00.000Z",
                },
            },
            "bulkSendLimit": -1,
            "devices": {"used": 1, "limit": 5},
            "webhooks": {"used": 0, "limit": 10},
            "templates": {"used": 2, "limit": 100},
        }
        http.respond(200, usage)

        assert client().get_usage() == usage
        assert http.last.url == f"{BASE}/billing/usage"


class TestWebhooks:
    def test_lists_and_gets_webhooks(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": [WEBHOOK]})
        assert client().list_webhooks() == [WEBHOOK]
        assert http.last.url == f"{BASE}/webhooks"

        http.respond(200, {"data": WEBHOOK})
        assert client().get_webhook("wh/1") == WEBHOOK
        assert http.last.url == f"{BASE}/webhooks/wh%2F1"

    def test_creates_a_webhook(self, http: FakeUrlopen) -> None:
        http.respond(201, {"data": WEBHOOK})

        client().create_webhook(
            delivery_url="https://example.com/hook",
            signing_secret="a-secret-of-twenty-chars",
            events=["MESSAGE_RECEIVED"],
            name="Orders",
        )

        assert http.last.method == "POST"
        assert http.last.body == {
            "deliveryUrl": "https://example.com/hook",
            "signingSecret": "a-secret-of-twenty-chars",
            "events": ["MESSAGE_RECEIVED"],
            "name": "Orders",
        }

    def test_updates_only_the_given_fields(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": {**WEBHOOK, "isActive": False}})

        result = client().update_webhook("wh/1", is_active=False, device_ids=[])

        assert http.last.method == "PATCH"
        assert http.last.url == f"{BASE}/webhooks/wh%2F1"
        assert http.last.body == {"isActive": False, "deviceIds": []}
        assert result["isActive"] is False

    def test_update_needs_a_field(self, http: FakeUrlopen) -> None:
        with pytest.raises(TypeError):
            client().update_webhook("wh1")
        assert not http.calls

    def test_deletes_a_webhook(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": {"success": True}})

        client().delete_webhook("wh/1")

        assert http.last.method == "DELETE"
        assert http.last.url == f"{BASE}/webhooks/wh%2F1"

    def test_lists_deliveries_with_filters_and_unwraps_the_page(self, http: FakeUrlopen) -> None:
        page = {
            "data": [
                {
                    "_id": "n1",
                    "webhookSubscription": "wh1",
                    "event": "MESSAGE_RECEIVED",
                    "payload": {"message": "Hi"},
                    "computedStatus": "failed",
                    "deliveryAttemptCount": 10,
                    "httpStatusCode": 500,
                    "createdAt": "2026-12-15T10:00:00.000Z",
                }
            ],
            "meta": {"page": 1, "limit": 10, "total": 1, "totalPages": 1},
        }
        http.respond(200, {"data": page})

        result = client().list_webhook_deliveries(
            status="failed",
            event_type="MESSAGE_RECEIVED",
            webhook_id="wh1",
            start=datetime(2026, 12, 1, tzinfo=timezone.utc),
            end="2026-12-16T00:00:00Z",
        )

        assert urlsplit(http.last.url).path == "/api/v1/webhooks/notifications"
        assert query_of(http.last.url) == {
            "status": ["failed"],
            "eventType": ["MESSAGE_RECEIVED"],
            "webhookSubscriptionId": ["wh1"],
            "start": ["2026-12-01T00:00:00.000Z"],
            "end": ["2026-12-16T00:00:00Z"],
        }
        assert result == page


class TestErrors:
    def test_maps_a_400_body_to_textbee_error(self, http: FakeUrlopen) -> None:
        http.respond(400, {"success": False, "error": "Failed to send SMS"})

        with pytest.raises(TextbeeError) as raised:
            client().send_sms(message="x", recipients=["+12025550123"])

        assert raised.value.status == 400
        assert raised.value.message == "Failed to send SMS"
        assert str(raised.value) == "Failed to send SMS"

    def test_maps_a_401_body_to_textbee_error(self, http: FakeUrlopen) -> None:
        http.respond(401, {"error": "Unauthorized"})

        with pytest.raises(TextbeeError) as raised:
            client().get_devices()

        assert raised.value.status == 401
        assert raised.value.message == "Unauthorized"
        assert raised.value.body == {"error": "Unauthorized"}

    def test_reads_a_message_field_when_there_is_no_error_field(self, http: FakeUrlopen) -> None:
        http.respond(404, {"message": "Device not found"})

        with pytest.raises(TextbeeError, match="Device not found"):
            client().get_device(DEVICE_ID)

    def test_falls_back_to_the_status_when_the_body_carries_no_error_text(
        self, http: FakeUrlopen
    ) -> None:
        http.respond_raw(502, "<html>gateway</html>")

        with pytest.raises(TextbeeError) as raised:
            client().get_devices()

        assert raised.value.status == 502
        assert raised.value.message == "HTTP 502"
        assert raised.value.body == "<html>gateway</html>"

    def test_never_puts_the_api_key_in_the_error_or_repr(self, http: FakeUrlopen) -> None:
        http.respond(401, {"error": "Unauthorized"})

        with pytest.raises(TextbeeError) as raised:
            client().get_devices()

        assert API_KEY not in repr(raised.value)
        assert API_KEY not in repr(client())


class TestClientHeaders:
    def test_identifies_the_sdk_and_its_version_on_every_request(self, http: FakeUrlopen) -> None:
        client().get_devices()

        expected = f"textbee-python/{__version__}"
        assert http.last.headers["user-agent"] == expected
        assert http.last.headers["x-sdk-client"] == expected
        assert http.last.headers["accept"] == "application/json"

    def test_puts_a_client_name_ahead_of_the_sdk(self, http: FakeUrlopen) -> None:
        Textbee(API_KEY, client_name=" my-tool/1.2.0  host/2.0.0-beta.1 ").get_devices()

        expected = f"my-tool/1.2.0 host/2.0.0-beta.1 textbee-python/{__version__}"
        assert http.last.headers["user-agent"] == expected
        assert http.last.headers["x-sdk-client"] == expected

    @pytest.mark.parametrize(
        "client_name",
        ["", "my tool", "my-tool", "a/1 b/2 c/3 d/4 e/5", "my-tool/1.0\nx: y"],
    )
    def test_rejects_a_malformed_client_name(self, client_name: str) -> None:
        with pytest.raises(ValueError):
            Textbee(API_KEY, client_name=client_name)


class TestResponseEnvelopes:
    def test_returns_get_messages_as_data_and_meta_because_it_has_no_outer_wrapper(
        self, http: FakeUrlopen
    ) -> None:
        page = {
            "data": [
                {
                    "_id": "sms-1",
                    "message": "hi",
                    "type": "RECEIVED",
                    "direction": "received",
                    "status": "received",
                }
            ],
            "meta": {
                "page": 1,
                "limit": 50,
                "total": 1,
                "totalPages": 1,
                "nextCursor": None,
                "hasMore": False,
            },
        }
        http.respond(200, page)

        result = client().get_messages(
            device_ids=["dev-a", "dev-b"],
            sms_batch_id="batch-1",
            direction="received",
            status="received",
            from_=datetime(2026, 8, 1, tzinfo=timezone.utc),
            to="2026-09-01T00:00:00Z",
            order="asc",
            limit=50,
        )

        assert result == page

        url = urlsplit(http.last.url)
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        assert url.path == "/api/v1/gateway/messages"
        assert query["deviceIds"] == "dev-a,dev-b"
        assert query["smsBatchId"] == "batch-1"
        assert query["direction"] == "received"
        assert query["status"] == "received"
        # Datetimes serialize to the explicit-timezone form the API requires
        assert query["from"] == "2026-08-01T00:00:00.000Z"
        assert query["to"] == "2026-09-01T00:00:00Z"
        assert query["order"] == "asc"
        assert query["limit"] == "50"
        assert "type" not in query

    def test_returns_error_history_on_a_message_that_failed_and_later_succeeded(
        self, http: FakeUrlopen
    ) -> None:
        entry = {
            "code": "FCM_SEND_FAILED",
            "message": "push failed",
            "at": "2026-10-01T10:00:00.000Z",
            "source": "push",
            "backfilled": True,
        }
        page = {
            "data": [
                {
                    "_id": "sms-2",
                    "message": "hi",
                    "type": "SENT",
                    "status": "sent",
                    "issueHistory": [entry],
                }
            ],
            "meta": {},
        }
        http.respond(200, page)

        result = client().get_messages()

        assert result["data"][0]["issueHistory"] == [entry]

    def test_sends_no_query_at_all_for_a_bare_get_messages(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": [], "meta": {}})

        client().get_messages()

        url = urlsplit(http.last.url)
        assert url.path == "/api/v1/gateway/messages"
        assert url.query == ""

    def test_iterate_messages_follows_next_cursor_to_the_end_and_then_stops(
        self, http: FakeUrlopen
    ) -> None:
        pages: list[dict[str, Any]] = [
            {
                "data": [{"_id": "a"}, {"_id": "b"}],
                "meta": {
                    "page": 1,
                    "limit": 2,
                    "total": 5,
                    "totalPages": 3,
                    "nextCursor": "cur-1",
                    "hasMore": True,
                },
            },
            {
                "data": [{"_id": "c"}, {"_id": "d"}],
                "meta": {"limit": 2, "nextCursor": "cur-2", "hasMore": True},
            },
            {
                "data": [{"_id": "e"}],
                "meta": {"limit": 2, "nextCursor": None, "hasMore": False},
            },
        ]
        http.responder = lambda index: (200, pages[index])

        seen = [message["_id"] for message in client().iterate_messages(order="asc")]

        assert seen == ["a", "b", "c", "d", "e"]
        assert len(http.calls) == 3
        # First call opens without a cursor; later calls carry the returned one
        cursors = [parse_qs(urlsplit(call.url).query).get("cursor") for call in http.calls]
        assert cursors == [None, ["cur-1"], ["cur-2"]]
        # Filters carry over to every page
        assert all(parse_qs(urlsplit(c.url).query)["order"] == ["asc"] for c in http.calls)

    def test_iterate_messages_stops_early_when_the_consumer_breaks_out(
        self, http: FakeUrlopen
    ) -> None:
        http.respond(
            200,
            {
                "data": [{"_id": "a"}, {"_id": "b"}],
                "meta": {"limit": 2, "nextCursor": "cur-1", "hasMore": True},
            },
        )

        for _message in client().iterate_messages():
            break

        assert len(http.calls) == 1

    def test_iterate_messages_is_lazy(self, http: FakeUrlopen) -> None:
        client().iterate_messages()

        assert http.calls == []

    def test_unwraps_the_nested_get_sms_batch_envelope(self, http: FakeUrlopen) -> None:
        http.respond(
            200,
            {
                "data": {
                    "batch": {"_id": "batch-1", "successCount": 1, "failureCount": 0},
                    "messages": [{"_id": "sms-1"}],
                }
            },
        )

        result = client().get_sms_batch(DEVICE_ID, "batch-1")

        assert http.last.url.endswith(f"/gateway/devices/{DEVICE_ID}/sms-batch/batch-1")
        assert result["batch"]["_id"] == "batch-1"
        assert len(result["messages"]) == 1

    def test_unwraps_the_plain_data_envelope_for_get_sms_and_get_device(
        self, http: FakeUrlopen
    ) -> None:
        http.respond(200, {"data": {"_id": "sms-1", "status": "delivered"}})
        assert client().get_sms(DEVICE_ID, "sms-1")["status"] == "delivered"
        assert http.last.url.endswith(f"/gateway/devices/{DEVICE_ID}/sms/sms-1")

        http.respond(200, {"data": {"_id": DEVICE_ID, "enabled": True}})
        assert client().get_device(DEVICE_ID)["_id"] == DEVICE_ID

    def test_posts_to_set_default_without_a_body(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": {"_id": DEVICE_ID, "isDefault": True}})

        result = client().set_default_device(DEVICE_ID)

        assert http.last.method == "POST"
        assert http.last.url == (
            f"https://api.textbee.dev/api/v1/gateway/devices/{DEVICE_ID}/set-default"
        )
        assert http.last.body is None
        assert "content-type" not in http.last.headers
        assert result["isDefault"] is True

    def test_escapes_ids_in_the_path(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": {"_id": "x"}})

        client().get_device("a/b?c")

        assert http.last.url.endswith("/gateway/devices/a%2Fb%3Fc")


class TestOptions:
    def test_strips_trailing_slashes_from_a_custom_base_url(self, http: FakeUrlopen) -> None:
        client(base_url="http://localhost:3001/api/v1/").get_devices()

        assert http.last.url == "http://localhost:3001/api/v1/gateway/devices"

    # Same cases as textbee-mcp's normalizeBaseUrl, so all clients agree.
    @pytest.mark.parametrize(
        ("base_url", "expected"),
        [
            (None, "https://api.textbee.dev/api/v1"),
            ("", "https://api.textbee.dev/api/v1"),
            ("  ", "https://api.textbee.dev/api/v1"),
            ("https://sms.example.com", "https://sms.example.com/api/v1"),
            ("https://sms.example.com/", "https://sms.example.com/api/v1"),
            ("https://sms.example.com/api/v1", "https://sms.example.com/api/v1"),
            ("https://sms.example.com/api/v1/", "https://sms.example.com/api/v1"),
            ("https://sms.example.com/textbee/api/v1", "https://sms.example.com/textbee/api/v1"),
            # A subpath deployment gets /api/v1 added after its prefix.
            ("https://sms.example.com/textbee", "https://sms.example.com/textbee/api/v1"),
            ("https://example.com/sms/", "https://example.com/sms/api/v1"),
            ("https://api.textbee.dev/api/v1/gateway/send-sms", "https://api.textbee.dev/api/v1"),
            ("api.textbee.dev", "https://api.textbee.dev/api/v1"),
            ("localhost:3001", "https://localhost:3001/api/v1"),
            ("http://localhost:3001", "http://localhost:3001/api/v1"),
            ("http://127.0.0.1:3001/api/v1", "http://127.0.0.1:3001/api/v1"),
            ("http://[::1]:3001", "http://[::1]:3001/api/v1"),
            ("http://sms.example.com", "http://sms.example.com/api/v1"),
            ("https://sms.example.com/API/V1", "https://sms.example.com/api/v1"),
            ("https://sms.example.com/v1", "https://sms.example.com/v1/api/v1"),
            ("https://example.com/my app/api/v1", "https://example.com/my%20app/api/v1"),
            ("https://b" + chr(0xFC) + "cher.example", "https://xn--bcher-kva.example/api/v1"),
            ("HTTPS://SMS.Example.com:443/?q=1#top", "https://sms.example.com/api/v1"),
        ],
    )
    def test_normalizes_a_self_hosted_base_url(
        self, http: FakeUrlopen, base_url: str | None, expected: str
    ) -> None:
        client(base_url=base_url).get_devices()

        assert http.last.url == f"{expected}/gateway/devices"

    @pytest.mark.parametrize(
        "base_url",
        [
            "not a url",
            "ftp://sms.example.com",
            "https://",
            "https://sms.example.com:99999",
            "https://user:pass@sms.example.com",
            "https://api.textbee.dev@evil.example",
        ],
    )
    def test_rejects_an_invalid_base_url_instead_of_falling_back(self, base_url: str) -> None:
        with pytest.raises(ValueError) as raised:
            Textbee(api_key=API_KEY, base_url=base_url)

        assert "api.textbee.dev" not in str(raised.value)

    def test_rejects_a_missing_api_key(self) -> None:
        with pytest.raises(ValueError):
            Textbee(api_key="")

    def test_forwards_the_timeout(self, monkeypatch: pytest.MonkeyPatch) -> None:
        seen: list[float | None] = []

        def fake(request: Request, timeout: float | None = None) -> FakeResponse:
            seen.append(timeout)
            return FakeResponse(200, b'{"data": []}')

        monkeypatch.setattr(client_module._OPENER, "open", fake)

        Textbee(api_key=API_KEY).get_devices()
        Textbee(api_key=API_KEY, timeout=5).get_devices()

        assert seen == [30.0, 5]


class TestReviewHardening:
    def test_strips_surrounding_whitespace_from_the_api_key(self, http: FakeUrlopen) -> None:
        Textbee(api_key=f"  {API_KEY}\n").get_devices()

        assert http.last.headers["x-api-key"] == API_KEY

    @pytest.mark.parametrize("api_key", ["secret\nkey", "secret" + chr(0xE9), "a\x00b"])
    def test_rejects_an_api_key_with_invalid_characters_without_echoing_it(
        self, api_key: str
    ) -> None:
        with pytest.raises(ValueError) as raised:
            Textbee(api_key=api_key)

        assert "secret" not in str(raised.value)

    def test_keeps_credentials_in_an_invalid_base_url_out_of_the_error(self) -> None:
        with pytest.raises(ValueError) as raised:
            Textbee(api_key=API_KEY, base_url="https://user:secret@sms.example.com:99999")

        assert "secret" not in str(raised.value)

    def test_rejects_a_bare_string_of_device_ids(self, http: FakeUrlopen) -> None:
        with pytest.raises(TypeError):
            client().get_messages(device_ids="65f0000000000000000000aa")
        with pytest.raises(TypeError):
            next(client().iterate_messages(device_ids="65f0000000000000000000aa"))

        assert http.calls == []

    @pytest.mark.parametrize("body", [None, [], "<html>dashboard</html>"])
    def test_a_2xx_that_is_not_a_json_object_raises_textbee_error(
        self, http: FakeUrlopen, body: Any
    ) -> None:
        if isinstance(body, str):
            http.respond_raw(200, body)
        else:
            http.respond(200, body)

        with pytest.raises(TextbeeError, match="base_url"):
            client().get_devices()

    def test_a_2xx_object_without_data_raises_textbee_error(self, http: FakeUrlopen) -> None:
        http.respond(200, {"ok": True})

        with pytest.raises(TextbeeError, match="base_url"):
            client().get_device(DEVICE_ID)
        with pytest.raises(TextbeeError, match="base_url"):
            client().get_messages()

    def test_prefers_message_over_the_reason_phrase_in_framework_errors(
        self, http: FakeUrlopen
    ) -> None:
        http.respond(
            404,
            {"statusCode": 404, "message": "Cannot GET /sms/gateway/devices", "error": "Not Found"},
        )
        with pytest.raises(TextbeeError, match="Cannot GET /sms/gateway/devices"):
            client().get_devices()

        http.respond(
            400,
            {
                "statusCode": 400,
                "message": ["recipients must be an array", "message should not be empty"],
                "error": "Bad Request",
            },
        )
        with pytest.raises(TextbeeError) as raised:
            client().get_devices()
        assert raised.value.message == ("recipients must be an array; message should not be empty")

    def test_textbee_error_survives_pickling_and_copying(self) -> None:
        import copy
        import pickle

        error = TextbeeError(404, "Device not found", {"error": "Device not found"})

        for clone in (pickle.loads(pickle.dumps(error)), copy.copy(error)):
            assert isinstance(clone, TextbeeError)
            assert (clone.status, clone.message, clone.body) == (
                404,
                "Device not found",
                {"error": "Device not found"},
            )

    def test_rejects_dates_and_other_non_datetime_values(self, http: FakeUrlopen) -> None:
        from datetime import date

        with pytest.raises(TypeError, match="scheduled_at"):
            client().send_sms(
                message="x",
                recipients=["+12025550123"],
                scheduled_at=date(2099, 1, 1),  # type: ignore[arg-type]
            )
        with pytest.raises(TypeError, match="from_"):
            client().get_messages(from_=date(2026, 8, 1))  # type: ignore[arg-type]

        assert http.calls == []

    def test_iterate_messages_page_size_is_sent_as_limit(self, http: FakeUrlopen) -> None:
        http.respond(200, {"data": [], "meta": {"limit": 100, "nextCursor": None}})

        list(client().iterate_messages(page_size=100))

        assert parse_qs(urlsplit(http.last.url).query)["limit"] == ["100"]
