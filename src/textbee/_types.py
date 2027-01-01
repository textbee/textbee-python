"""Response shapes. Keys are the API's wire names, so they stay camelCase."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional, TypedDict, Union, final

Direction = Literal["all", "sent", "received"]
"""Filter values for ``direction``."""

Order = Literal["desc", "asc"]
"""``desc`` (default) for newest first, ``asc`` to walk forward when polling."""

MessageStatus = Literal[
    "pending",
    "dispatched",
    "sent",
    "delivered",
    "failed",
    "unknown",
    "cancelled",
    "received",
]
"""Delivery state of a message, lowercase."""

SmsBatchStatus = Literal[
    "pending",
    "processing",
    "completed",
    "partial_success",
    "failed",
    "unknown",
    "cancelled",
]

WebhookEvent = Literal[
    "MESSAGE_RECEIVED",
    "MESSAGE_SENT",
    "MESSAGE_DELIVERED",
    "MESSAGE_FAILED",
    "UNKNOWN_STATE",
    "SMS_STATUS_UPDATED",
    "DEVICE_OFFLINE",
    "DEVICE_ONLINE",
]
"""Event names textbee sends in a webhook payload."""


TemplateVariables = Dict[str, Union[str, int, float, bool, None]]
"""Values for template variables, by variable name."""


class SendSmsWarning(TypedDict):
    """A reason the send will probably fail, such as ``SMS_PERMISSION_MISSING``."""

    code: str
    message: str


class _SendSmsQueuedRequired(TypedDict):
    success: Literal[True]
    message: str
    smsBatchId: str
    recipientCount: int


@final
class SendSmsQueuedResponse(_SendSmsQueuedRequired, total=False):
    """Returned when the message was accepted for delivery and queued."""

    estimatedCompletionAt: str
    """When a large send, spread over several waves, should finish."""

    warning: SendSmsWarning
    """Present when the phone last reported a problem, such as the SMS permission off."""


class _SendSmsImmediateRequired(TypedDict):
    successCount: int


@final
class SendSmsImmediateResponse(_SendSmsImmediateRequired, total=False):
    """Returned when the message was dispatched to the device immediately."""

    success: bool
    failureCount: int
    warning: SendSmsWarning
    """Present when the phone last reported a problem, such as the SMS permission off."""


SendSmsResponse = Union[SendSmsQueuedResponse, SendSmsImmediateResponse]
"""The send response shape depends on how the message was dispatched.

Narrow it with ``"smsBatchId" in result`` before reading batch fields.
"""


class SimUsed(TypedDict, total=False):
    """The SIM the phone reports for a message. Every key can be absent."""

    sim: int
    """SIM number: ``1`` is SIM 1, ``2`` is SIM 2."""

    slotIndex: int
    """The same SIM counted from zero."""

    subscriptionId: int
    """Android id of the SIM. It can change when the SIM is reinserted."""

    carrierName: str
    displayName: str
    countryIso: str
    mcc: str
    mnc: str


class DeviceSim(TypedDict, total=False):
    """A SIM in a phone, from the phone's last SIM report."""

    sim: int
    """SIM number: ``1`` is SIM 1, ``2`` is SIM 2. Pass it as ``sim`` to send from this SIM."""

    simSlotIndex: int
    """The same SIM counted from zero."""

    subscriptionId: int
    """Android id of the SIM. It can change when the SIM is reinserted."""

    carrierName: str
    displayName: str
    countryIso: str
    mcc: str
    mnc: str
    subscriptionType: str


class DeviceSimInfo(TypedDict, total=False):
    lastUpdated: str
    sims: List[DeviceSim]


class DeviceSimNumber(TypedDict, total=False):
    """A phone number label you set for a SIM."""

    sim: int
    """SIM number: ``1`` is SIM 1, ``2`` is SIM 2."""

    slotIndex: int
    """The same SIM counted from zero."""

    phoneNumber: str


class _DeviceRequired(TypedDict):
    _id: str
    enabled: bool
    isDefault: bool
    sentSMSCount: int
    receivedSMSCount: int


class Device(_DeviceRequired, total=False):
    name: str
    brand: str
    manufacturer: str
    model: str
    lastHeartbeat: str
    os: str
    osVersion: str
    appVersionName: str
    appVersionCode: int
    simInfo: DeviceSimInfo
    simNumbers: List[DeviceSimNumber]
    createdAt: str
    updatedAt: str


class _MessageDeviceRequired(TypedDict):
    _id: str


class MessageDevice(_MessageDeviceRequired, total=False):
    name: str
    brand: str
    model: str
    buildId: str
    enabled: bool


MessageIssueSource = Literal["push", "device", "server"]
"""Where a failure was reported from."""


class _MessageIssueEntryRequired(TypedDict):
    code: str
    at: str
    """When the failure happened. ISO date."""

    source: MessageIssueSource


class MessageIssueEntry(_MessageIssueEntryRequired, total=False):
    """One failure a message had. Kept after the message later succeeds."""

    message: str
    backfilled: bool
    """Set on entries rebuilt from old message fields."""

    deliveryReport: bool
    """True for a delivery report that did not confirm delivery.

    The message was sent; this is not a send failure.
    """


class _MessageRequired(TypedDict):
    _id: str
    message: str
    type: Literal["SENT", "RECEIVED"]
    """Direction, uppercase. Deprecated: read ``direction`` instead."""


class _MessageFields(_MessageRequired, total=False):
    channel: str
    """Message channel. Currently always ``sms``; absent means ``sms``."""

    status: MessageStatus
    """Lowercase, and absent on messages stored before status tracking."""

    sender: str
    recipient: str
    requestedAt: str
    dispatchedAt: str
    sentAt: str
    deliveredAt: str
    failedAt: str
    """When the message failed. Present only while status is ``failed``."""

    receivedAt: str
    errorCode: str
    """Current failure code. Present only while status is ``failed``.

    Test accounts can keep ``FCM_SEND_SKIPPED``.
    """

    errorMessage: str
    """Current failure text.

    Present only while status is ``failed``, or as a timeout note on ``unknown``.
    """

    issueHistory: List[MessageIssueEntry]
    """Every failure the message had, plus unconfirmed delivery reports.

    Delivery reports carry ``deliveryReport: true`` and are not failures.
    Oldest first. At most 15: the first 5 and the newest 10.
    """

    sim: int
    """The SIM the send asked for: ``1`` is SIM 1, ``2`` is SIM 2.

    Absent when the send named no SIM or used ``sim_subscription_id``. Read
    ``simUsed`` for the SIM used.
    """

    simSlotIndex: int
    """The same requested SIM as ``sim``, counted from zero."""

    simSubscriptionId: int
    simUsed: SimUsed
    """The SIM that sent or received the message. Absent until the phone reports it."""

    smsBatch: str
    createdAt: str
    updatedAt: str


class _SmsBatchRequired(TypedDict):
    _id: str
    message: str
    recipientCount: int
    successCount: int
    """Messages sent or delivered: ``sentCount + deliveredCount``."""

    failureCount: int
    """Messages that failed."""

    status: SmsBatchStatus


class SmsBatch(_SmsBatchRequired, total=False):
    """A send batch.

    The status and counts are calculated from the batch's messages, so they
    change as each message reports.
    """

    recipientPreview: str
    pendingCount: int
    """Messages not yet handed to the phone."""

    dispatchedCount: int
    """Messages handed to the phone with no result yet."""

    sentCount: int
    """Messages sent with no delivery report yet."""

    deliveredCount: int
    """Messages with a delivery report."""

    unknownCount: int
    """Messages with no report from the phone within 20 minutes."""

    cancelledCount: int
    """Messages a cancel of a bulk send stopped before they went to the phone."""

    error: str
    completedAt: str
    """When the batch reached its current final status. Absent while processing."""

    statusCheckedAt: str
    """When the status and counts were last calculated."""

    createdAt: str
    updatedAt: str


class _MessageListMetaRequired(TypedDict):
    limit: int


class MessageListMeta(_MessageListMetaRequired, total=False):
    """Meta for the account-level message list.

    Page mode carries the counters and the cursor fields. Cursor mode carries
    ``limit``, ``nextCursor`` and ``hasMore`` only, skipping the total count.
    """

    page: int
    total: int
    totalPages: int
    nextCursor: Optional[str]
    """Opaque position after the last message. ``None`` on the final page."""

    hasMore: bool


class Message(_MessageFields, total=False):
    direction: Literal["sent", "received"]
    """Direction, lowercase. Matches the ``direction`` filter values."""

    device: MessageDevice
    """The sending or receiving device."""


class Sms(_MessageFields, total=False):
    """A message as ``get_sms`` and ``get_sms_batch`` return it: ``device`` is
    the id string, and ``direction`` is absent (read ``type``)."""

    device: str
    """The id of the sending or receiving device."""


class MessageList(TypedDict):
    data: List[Message]
    meta: MessageListMeta


class SmsBatchResult(TypedDict):
    batch: SmsBatch
    messages: List[Sms]


class MessageTemplate(TypedDict):
    """A saved message template.

    ``{{ name }}`` in ``body`` is a variable, and ``{{ name | default }}``
    gives it a default for an empty value.
    """

    id: str
    name: str
    """1 to 60 characters, used once per account."""

    body: str
    """Template text, 1 to 1600 characters."""

    variables: List[str]
    """Variable names in ``body``, in order of first use, each once. Names only,
    without defaults."""

    lastUsedAt: Optional[str]
    """When a send or bulk job last used the template. ``None`` when it was never used."""

    useCount: int
    """How many sends and bulk jobs used the template."""

    createdAt: str
    updatedAt: str


class TemplateListMeta(TypedDict):
    page: int
    limit: int
    total: int
    """Templates that match the search, or all of them without one."""

    totalPages: int


class TemplateList(TypedDict):
    data: List[MessageTemplate]
    """Last used first, then never used ones, each group sorted by name."""

    meta: TemplateListMeta


class _BulkSmsMessageRequired(TypedDict):
    message: str
    """The message text. At most 9000 bytes."""

    recipients: List[str]
    """Phone numbers or short codes, with the same rules as ``send_sms``."""


class BulkSmsMessage(_BulkSmsMessageRequired, total=False):
    """One entry of ``send_bulk_sms``: its own text and recipients.

    An argument, not a response, so its keys are snake_case like the other
    arguments. The SDK sends them under the API's names."""

    sim: int
    """SIM for this entry. ``1`` is SIM 1, ``2`` is SIM 2."""

    sim_slot_index: int
    """Older way to pick the SIM, still supported. ``0`` is SIM 1, ``1`` is SIM 2."""

    scheduled_at: Union[str, datetime]
    """Send this entry later, as an ISO 8601 string or a timezone-aware datetime."""


class ConversationLastMessage(TypedDict, total=False):
    id: str
    message: str
    direction: Literal["sent", "received"]
    status: MessageStatus
    createdAt: str
    deviceId: str


class Conversation(TypedDict):
    """A conversation partner and the newest message with them."""

    contact: str
    """A phone number in E.164 form, a short code, or a sender name in
    lowercase. Pass it to ``get_messages(contact=...)`` for the thread, and to
    ``mark_conversation_read``."""

    lastMessage: ConversationLastMessage
    unread: bool
    """Whether a message came in after the conversation was last marked read."""


class ConversationList(TypedDict):
    data: List[Conversation]
    """Newest conversation first."""

    nextCursor: Optional[str]
    """Pass it back as ``cursor`` for the next page. ``None`` on the last page."""

    hasMore: bool


class AccountStats(TypedDict):
    """Totals across the whole account."""

    totalSentSMSCount: int
    totalReceivedSMSCount: int
    totalDeviceCount: int
    totalApiKeyCount: int


class UsageCount(TypedDict):
    """Used and allowed. A ``limit`` of ``-1`` means unlimited."""

    used: int
    limit: int


class UsageWindow(TypedDict):
    """Messages in a window. ``limit`` and ``remaining`` are ``-1`` when unlimited."""

    used: int
    limit: int
    remaining: int


class UsagePeriod(UsageWindow):
    startedAt: str
    resetsAt: str


class UsageMessages(TypedDict):
    today: UsageWindow
    """The current day, in UTC."""

    period: UsagePeriod
    """The current billing period."""


class UsagePrice(TypedDict):
    amount: int
    """Price per interval in the smallest currency unit, such as cents."""

    currency: str


class UsagePlan(TypedDict):
    name: str
    """Such as ``free``, ``pro`` or ``scale``. A plan made for one account shows as ``custom``."""

    interval: Optional[Literal["monthly", "yearly"]]
    price: Optional[UsagePrice]


class Usage(TypedDict):
    """The plan, its limits and what is used."""

    plan: UsagePlan
    status: str
    """Such as ``active``, ``trialing`` or ``past_due``."""

    renewsAt: Optional[str]
    endsAt: Optional[str]
    paymentHold: bool
    """True while the limits are lowered to the free plan because a renewal payment is unpaid."""

    messages: UsageMessages
    bulkSendLimit: int
    """Most recipients one bulk send can have. ``-1`` means unlimited."""

    devices: UsageCount
    webhooks: UsageCount
    templates: UsageCount
    """A ``limit`` of ``-1`` means no plan limit; the account then holds up to 1,000."""


BulkJobStatus = Literal["draft", "queued", "running", "paused", "completed", "cancelled", "failed"]
"""``draft``: rows can be added, nothing is sent. ``paused``: no new waves go
to the phone. ``failed``: the job stopped, see ``error``."""


class CreateBulkJobResult(TypedDict):
    id: str
    status: Literal["draft"]


class _BulkJobRowRequired(TypedDict):
    phone: str
    """Phone number or short code. Spaces, dashes, dots and brackets are removed."""


class BulkJobRow(_BulkJobRowRequired, total=False):
    """One recipient of a bulk job."""

    vars: Dict[str, Union[str, int, float, bool]]
    """Values for the template variables, by name. Numbers and booleans are stored as text."""


class BulkJobInvalidRow(TypedDict):
    index: int
    """Position of the row in this call, from 0."""

    reason: str


class AddBulkJobRowsResult(TypedDict):
    accepted: int
    """Rows stored from this call."""

    duplicates: int
    """Rows left out because the job already has that number."""

    invalid: List[BulkJobInvalidRow]
    totalRows: int
    """Rows sent to the job so far, over all calls, valid or not."""


class StartBulkJobResult(TypedDict):
    id: str
    status: Literal["queued"]
    smsBatchId: str
    """Use it with ``get_messages(sms_batch_id=...)`` to follow each message."""


class BulkJob(TypedDict):
    """A bulk job with live counts."""

    id: str
    status: BulkJobStatus
    deviceId: str
    totalRows: int
    validRows: int
    duplicateRows: int
    invalidRows: int
    queuedCount: int
    sentCount: int
    deliveredCount: int
    failedCount: int
    unknownCount: int
    cancelledCount: int
    """Messages a cancel stopped. They do not count against the plan."""

    createdAt: str
    scheduledAt: Optional[str]
    startedAt: Optional[str]
    pausedAt: Optional[str]
    completedAt: Optional[str]
    cancelledAt: Optional[str]
    smsBatchId: Optional[str]
    error: Optional[str]
    """Why a failed job stopped."""


class BulkJobDetail(BulkJob):
    """A bulk job with its text, as ``get_bulk_job`` and the job actions return it."""

    messageTemplate: str
    unknownVariables: List[str]
    """Variables without a default that no stored row provides. They become empty text."""

    strictVariables: bool


class PageMeta(TypedDict):
    page: int
    limit: int
    total: int
    totalPages: int


class BulkJobList(TypedDict):
    data: List[BulkJob]
    """Started jobs, newest first. Drafts are not listed."""

    meta: PageMeta


class WebhookNote(TypedDict):
    at: str
    text: str


class _WebhookRequired(TypedDict):
    _id: str
    isActive: bool
    events: List[WebhookEvent]
    deliveryUrl: str
    successfulDeliveryCount: int
    deliveryFailureCount: int
    deliveryAttemptCount: int
    signatureVersion: int
    createdAt: str
    updatedAt: str


class Webhook(_WebhookRequired, total=False):
    """A webhook subscription."""

    name: str
    deviceIds: List[str]
    """Empty or absent when events from every device are delivered."""

    signingSecret: str
    lastDeliveryAttemptAt: str
    lastDeliverySuccessAt: str
    lastDeliveryFailureAt: str
    notes: List[WebhookNote]
    """Notes textbee added, such as why it paused the webhook."""


WebhookDeliveryStatus = Literal["pending", "retrying", "delivered", "failed"]
"""``retrying`` means textbee tries again; ``failed`` means it gave up after 10 attempts."""


class _WebhookDeliveryRequired(TypedDict):
    _id: str
    webhookSubscription: str
    event: WebhookEvent
    payload: Dict[str, Any]
    """The exact JSON body textbee sent."""

    computedStatus: WebhookDeliveryStatus
    deliveryAttemptCount: int
    createdAt: str


class WebhookDelivery(_WebhookDeliveryRequired, total=False):
    """One webhook delivery record."""

    deliveryUrl: str
    deliveredAt: str
    lastDeliveryAttemptAt: str
    nextDeliveryAttemptAt: str
    deliveryAttemptAbortedAt: str
    errorType: Literal["retryable", "non-retryable"]
    httpStatusCode: int
    """Status code your endpoint returned on the last attempt."""

    responseBody: str
    """First 1000 characters of your endpoint's answer."""

    idempotencyKey: str


class WebhookDeliveryList(TypedDict):
    data: List[WebhookDelivery]
    """Newest first."""

    meta: PageMeta
