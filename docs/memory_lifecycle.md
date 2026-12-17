# Memory lifecycle

Authoritative store: **SQLite** (`schema.sql`). Markdown exports in `outputs/` are read-only views and are never read back,
so an export cannot overwrite approvals, feedback or preferences.

| Memory | Table(s) | Saved when | Retrieved when | Access | Correction / deletion |
|---|---|---|---|---|---|
| Working state | `checkpoints` | after every workflow step | on `--resume`, and for "resume interrupted run" next action | same user_id only; bounded to 20 kB JSON | overwritten by later checkpoints; `done` runs are replayed idempotently |
| Preferences (long-term) | `preferences` | user edit, or user-approved agent proposal | start of every run (ranking, source plan) | same user_id | `set_pref` supersedes (status `superseded`, version+1); `remove_pref` supersedes; history kept |
| Pending proposals | `preferences` (status `pending_approval`) | agent rule after repeated dislikes | shown as "approval required" | same user_id | approve -> current; reject -> `rejected`; never affects ranking before approval |
| Feedback (long-term) | `feedback`, derived `affinity` | user rates a shown item | ranking (affinity), proposal rule | same user_id; only items shown to that user | re-rating supersedes; identical click is a no-op |
| Reading history / episodes | `editions`, `edition_items`, `reading_history` | edition persisted (one transaction) | repeat suppression, feedback lookup | same user_id | regeneration creates a new revision; old one `superseded` |
| Learned source yield | `source_yield` | edition persisted | next run's fetch plan | same user_id | recomputed by use; deleted with the user |
| Source knowledge | `articles` | each fetch | candidate pool, archive search | shared **public** cache (no private data) | refreshed when content hash changes |
| Audit | `tool_log`, `memory_log`, `decisions` | every tool call / memory read / write / decision | CLI `logs`, web `/u/<id>/logs` | same user_id in UI | retained for evaluation |

Deletion: `python cli.py user delete <id>` removes all private rows for that user (article cache is public and kept).
Isolation: every `Memory` method filters by `user_id`; there is no cross-user query. The web UI has **no authentication**
(localhost demo), so isolation there is data-layer only.
