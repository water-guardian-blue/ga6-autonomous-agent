# Project 2 Telegram Agent

Persistent Telegram user-account agent for Project 2. It listens to the TDS IITM bot and one selected P2 group, stores tasks durably, uses an OpenAI-compatible model plus constrained tools, verifies proposed answers independently, and replies to the original Telegram message only after verification.

## What it does

- Telegram user-client authentication through QR login; optional 2-step verification is entered once in the protected dashboard.
- Listens to the private chat with `@tdsiitmbot` and one user-selected P2 group.
- Sends `/notifications on` after authentication.
- Reads group context; only responds in the group when mentioned or explicitly called upon.
- Stores tasks/messages in SQLite on a persistent Railway volume and checks recent bot messages after reconnect.
- Uses model tool calling for restricted Python calculations, temporary Git repository/blob/commit creation, and optional current web search.
- Supports image input and PDF/text/CSV/JSON attachments.
- Checks proposed answers with an independent verifier; low-confidence or unverified answers are held for human review, not sent.
- Sends exact replies to the original Telegram task message and alerts the user's Saved Messages.

## Railway deployment

Mount a persistent volume at `/data` (500 MB recommended) and set these Railway service variables:

| Variable | Purpose |
|---|---|
| `ADMIN_TOKEN` | Random secret of at least 32 characters to protect the setup dashboard |
| `TELEGRAM_API_ID` | API ID from https://my.telegram.org/apps |
| `TELEGRAM_API_HASH` | API hash from https://my.telegram.org/apps |
| `OPENAI_API_KEY` | Model provider API key (not the same as a ChatGPT subscription) |
| `OPENAI_BASE_URL` | Optional; defaults to https://api.openai.com/v1 |
| `MODEL` | Optional; defaults to gpt-4.1-mini |
| `TAVILY_API_KEY` | Optional web search; obtain from Tavily |
| `DATA_DIR` | /data |

After deployment, open the Railway-generated HTTPS domain, enter `ADMIN_TOKEN`, generate a QR code, then use Telegram on your phone: Settings → Devices → Link Desktop Device. Select the P2 group after the dashboard shows Telegram is connected.

The Telegram session file, database and config stay on the Railway volume. They are not written to the Git repository.

## Testing

1. Confirm the dashboard shows Telegram connected and model configured.
2. Confirm the selected Project 2 group is correct.
3. Press Test Saved Messages; a harmless message should arrive in your Saved Messages.
4. Send `/test_agent` to `@tdsiitmbot`.
5. Verify the resulting task was received and the agent responded correctly in the relevant task thread. Check the task list and bot acknowledgement.
6. Do not rely on the agent for graded tasks until the zero-mark test passes end-to-end.

## Security and limitations

- Never commit or share Telegram session files, API credentials, model keys, QR tokens, login codes or `ADMIN_TOKEN`.
- `/health` and `/status` are public but expose no message contents or credentials. All setup, QR, group and task-history APIs require Bearer admin authentication.
- The Python tool is resource-limited and allows common standard-library modules only; it has no shell, filesystem or network access. Git blob creation is a separate narrowly scoped tool.
- Web search requires a Tavily API key. Use a model with tool-calling and image-input support.
- The independent verifier reduces errors but cannot guarantee correctness. Tasks it cannot verify are not auto-submitted.
- This is a first integration build. Complete the zero-mark test and inspect its logs before trusting it for time-limited graded tasks.
