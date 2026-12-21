# Data inventory

This inventory describes current application behavior. It is not a legal assessment; the
controller and qualified counsel must confirm the purpose, lawful basis, notice, retention,
processor terms, and data-subject request process before public launch.

| Data | Current storage / flow | Purpose | Retention and deletion |
|---|---|---|---|
| Chat request metadata | `chat_audit`: random request ID, `emergency` / `normal` category, timestamp. New message text, answer, and tool payload are not written to the database. | Operational counts and request tracing. | Delete from the primary database at 90 days by the worker's daily cleanup job. If the worker is down, deletion resumes on its next successful run. Backup copies may persist under the backup script's 14-day default retention when scheduled. |
| Legacy chat transcripts | `chat_log`: session ID, question, answer, called tools, data version, timestamp from before metadata-only chat was deployed. | Previously used for conversation history and quality review. | Retained by the existing decision; new chatbot requests do not read this history. No deletion schedule is configured. Backups may also contain these records. |
| Chat text sent to model provider | User message is redacted for common email, Thai phone and national-ID patterns, contextual LINE ID, name introductions, and long account-like numbers; then sent to OpenRouter and the configured model. | Generate a chatbot response. | Not stored by this application as a new transcript. Redaction is best-effort and does not guarantee removal of all personal data; provider retention and processing terms must be reviewed. |
| Web Push subscription | Endpoint, encryption keys, selected area IDs, timestamps. | Deliver alerts. | Deleted on user unsubscribe or push-service 404/410 response. |
| Community report | Area, flood status, optional depth/photo, coordinates rounded to three decimal places. | Collect flood observations and prepare labels. | No general retention or deletion schedule is configured. |
| Application logs | Request ID, HTTP method/path/status/duration, event and error type; request body is not logged by the request middleware. | Operations and error diagnosis. | Log retention is controlled by deployment infrastructure and is not configured in this repository. |
| Rate-limit keys | Hashed client address and endpoint name in Redis sorted sets. Raw IP is not stored in the key; counters expire after the configured window. Redis persistence is disabled in the local Compose service. | Enforce per-client chat/report limits across API processes. | Expire after the rate-limit window; production Redis persistence and retention are deployment choices. |

**Before launch:** identify the data controller and contact channel, document retention periods,
confirm OpenRouter/model-provider processing terms, define deletion/export procedures, and assess
whether existing database backups and legacy chat transcripts must be retained or erased.
