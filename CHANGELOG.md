# Changelog

## 0.8.0 (2027-01-01)

- `sim` chooses the SIM on `send_sms`, on each `send_bulk_sms` entry and on `create_bulk_job`: `1` is SIM 1, `2` is SIM 2. It is now the recommended way. `sim_slot_index` and `sim_subscription_id` still work.
- Messages have `sim`, the SIM you asked for, and `simUsed`, the SIM that sent or received the message. Devices have `simInfo` and `simNumbers`. New types: `SimUsed`, `DeviceSim`, `DeviceSimInfo` and `DeviceSimNumber`.

## 0.7.0 (2026-12-15)

- `send_bulk_sms` sends several messages in one call, each with its own text and recipients.
- Bulk jobs: `create_bulk_job`, `add_bulk_job_rows`, `start_bulk_job`, `list_bulk_jobs`, `get_bulk_job`, `pause_bulk_job`, `resume_bulk_job` and `cancel_bulk_job`.
- Conversations: `list_conversations`, `iterate_conversations`, `get_unread_conversation_count` and `mark_conversation_read`. `get_messages` and `iterate_messages` take `contact` for the thread with one person.
- Webhooks: `list_webhooks`, `get_webhook`, `create_webhook`, `update_webhook`, `delete_webhook` and `list_webhook_deliveries`.
- `get_usage` returns the plan, its limits and what is used. `get_stats` returns the account totals.
- `send_sms` and `send_bulk_sms` take `idempotency_key`, so a retry of the same send is not sent twice.
