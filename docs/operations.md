# Configuration and operations

[← Back to the README](../README.md)

- [Environment and dashboard setup](#environment-and-dashboard-setup)
- [Translation behavior](#translation-behavior)
- [Private translations](#private-translations)
- [Private-chat translation](#private-chat-translation)
- [Retries and limits](#retries-and-limits)
- [Troubleshooting](#troubleshooting)
- [Data files](#data-files)
- [Tests](#tests)

## Environment and dashboard setup

Copy `.env.example` to `.env`; configure the Discord token and the selected
provider. The dashboard does not display or edit credentials, models, or the
database path. Process environment variables take precedence over `.env`.
Restart the bot after changing environment settings; for systemd, restart its
service.

| Variable | Purpose |
| --- | --- |
| `DISCORD_BOT_TOKEN` | Required Discord bot token. |
| `TRANSLATION_PROVIDER` | `google` or `openai`; defaults to `google`. |
| `GEMINI_API_KEY` | Google AI Studio key, required for Google. |
| `GEMINI_MODEL` | Primary Gemini model; defaults to `gemini-helium`. |
| `GEMINI_FALLBACK_MODEL` | Optional different Gemini model for repeated HTTP 503s. |
| `OPENAI_API_KEY` | OpenAI API key, required for OpenAI. |
| `OPENAI_MODEL` | OpenAI chat model; defaults to `gpt-4o-mini`. |
| `OPENAI_IMAGE_MODEL` | Optional OpenAI vision model for image translation. Blank disables image processing. |
| `PRIVATE_TRANSLATION_ENABLED` | Legacy default for private-chat translation (`true` or `false`); overridden by a saved global dashboard setting. |
| `MESSAGE_STORE_PATH` | SQLite path; defaults to `translator_state.sqlite3`. |
| `DISCORD_OAUTH_CLIENT_ID` | Discord application ID for the dashboard. |
| `DISCORD_OAUTH_CLIENT_SECRET` | Discord OAuth client secret. |
| `DISCORD_OAUTH_REDIRECT_URI` | Registered callback URL ending in `/oauth/callback`. |
| `ADMIN_WEB_OWNER_ID` | Primary admin's Discord user ID. |
| `ADMIN_WEB_HOST` | Dashboard bind address; defaults to `127.0.0.1`. |
| `ADMIN_WEB_PORT` | Dashboard port; defaults to `8484`. |

Choose models available to your API key from the [Gemini model list](https://ai.google.dev/gemini-api/docs/models)
or [OpenAI model list](https://platform.openai.com/docs/models). A configured
Gemini fallback must differ from the primary model and be available to the same key.
`OPENAI_IMAGE_MODEL` requires `TRANSLATION_PROVIDER=openai` and the OpenAI API
key. It enables image handling through the existing **Translate message** action;
it does not add another Apps menu command.

### Enable the dashboard

Set all four OAuth values and register the **exact** redirect URI in the Discord
Developer Portal. For example, for an HTTPS hostname:

```dotenv
DISCORD_OAUTH_CLIENT_ID=your-discord-application-id
DISCORD_OAUTH_CLIENT_SECRET=your-discord-oauth-client-secret
DISCORD_OAUTH_REDIRECT_URI=https://translator.example.com/oauth/callback
ADMIN_WEB_OWNER_ID=your-discord-user-id
ADMIN_WEB_HOST=127.0.0.1
ADMIN_WEB_PORT=8484
```

The website requests only the `identify` OAuth scope. Leave all four OAuth values
blank to disable it; incomplete or invalid settings cause startup to fail.
The callback must use HTTPS except on `localhost`, `127.0.0.1`, or `::1`.

| Access | Behavior |
| --- | --- |
| Primary admin | Can manage all servers the bot has joined and grant access per server. |
| Approved users | Can manage only explicitly authorized servers; cannot manage website access. |
| New server | Its allowlist is empty; only the primary admin can use the dashboard for it. |

Access is based on Discord user IDs, not roles or membership. The **Access**
tab saves changes separately from channel and glossary settings.
When adding website or private-chat access, enter the user's Discord ID; the
bot looks up their username. If the lookup fails, access is not added. The
saved username is a snapshot and does not update automatically.
Sessions are in memory; restarting the website signs users out.

For standalone setup, run `python -m web.config_ui`. Stop it before starting
the bot to avoid a port conflict.

### Expose the website safely

For a Cloudflare Tunnel on the same machine, keep `ADMIN_WEB_HOST=127.0.0.1`
and forward the public HTTPS hostname to `http://127.0.0.1:8484`. Use that
public hostname in the registered redirect URI.

If the tunnel runs on a different host or container, bind to an address it can
reach and restrict access with a firewall. If overriding the tunnel's origin
`Host` header, use the public HTTPS hostname.

### Channel configuration

- Group names start with an ASCII letter; remaining characters are ASCII letters,
  numbers, or underscores.
- A group needs at least two channels, all on the selected server.
- A channel belongs to at most one group or single-channel translation.
- **Pause translation** stops new translations to and from that channel.
  **Show local translations in this channel** controls in-channel replies;
  disabling it for a single-channel translation disables that translation.
- Search the language picker by German, English, or Russian name, or by code.
- The integrated dashboard uses the running bot's Discord connection. **Load
  Discord channels** opens a separate temporary connection to refresh the list.
  The standalone dashboard connects on first use and retains its server and
  channel list until the refresh button is used.
- The running bot reloads saved changes within 20 seconds. If reload fails,
  it logs the error and retains its previous routes.
- Paused or removed channels stop receiving new translations, but translations
  already in progress can finish. Existing tracked messages can still synchronize.

### Glossary examples

Each server can have up to 100 entries. Entries are directional, sent to the
provider with the message, and applied by the model on a best-effort basis.
They apply to automatic, edited, and on-demand translations.

| Source | Target | Source term | Target term |
| --- | --- | --- | --- |
| English | German | quest | Aufgabe |
| German | English | Gilde | guild |
| English | German | Moonhaven | Moonhaven |

The last example requests that the name remain unchanged. Examples are not
automatically installed.

## Translation behavior

| Topic | Behavior |
| --- | --- |
| Channel groups | The provider detects the message language and translates into the group's needed languages in one request. Other channels receive the result. |
| Local replies | If detection differs from the original channel's language, the bot replies there without mentioning the author. It skips this reply if detection is uncertain or mixed. |
| Single-channel | Configure two to five languages. When detection matches one, the bot replies with the other translations combined; long replies are split as needed. |
| Detection | Short or mixed-language messages may be detected incorrectly. |
| Conversation context | Automatic translations and edits send the replied-to text and up to three recent non-bot messages from the same channel or thread as background. Each is limited to 500 characters. This is enabled automatically for configured channels. |
| Authors | Without Manage Webhooks, translations are posted as the bot. Native replies are also sent as the bot with the original author's name. If a cached webhook is deleted, the bot replaces it and retries the failed send once; failures are logged. |
| Attachments | Files and GIFs are forwarded; source links preserve previews. Embed-only image URLs are forwarded if no source link or attachment exists. |
| Replies | A native reply is used when the translated parent is tracked; otherwise a plain-text quote is included. |
| Threads | Public threads are mirrored under active grouped channels; single-channel threads inherit parent controls. Private threads are ignored. Thread names and archive, lock, and deletion state are not synchronized. |
| Sync | Reactions, edits, and deletions use persisted associations. Deleting any tracked message removes its group when permissions allow. In-channel translations also participate in sync. |

Bot messages are ignored. Links, Discord mentions and timestamps, custom emoji,
and backtick-formatted code are protected outside translation requests.
Messages containing only protected content, emoji, numbers, or punctuation are
forwarded without a translation request. The filter is heuristic: unformatted
code and other text can still be sent to the provider.

Results are cached in bounded memory until the bot stops. Invalid or incomplete
provider results are logged and not delivered. Review your provider's privacy
terms and pricing; retries may incur additional requests.

Conversation context increases provider usage and may include raw text, links,
mentions, or code from earlier messages, even when those messages were not
themselves translated. Inform server members before enabling translation. If
history or a replied-to message cannot be read, translation proceeds with the
context available; permission and request errors are logged. Private
translation commands do not include conversation context.

## Private translations

- **Translate message** translates the selected message; **Translate from
  here** includes that message and up to nine newer messages existing when the
  command was invoked, in chronological order.
- If `OPENAI_IMAGE_MODEL` is configured, **Translate message** also translates
  caption text and readable text in one PNG, JPEG, or WebP attachment. Images
  must be static, at most 10 MB, and 20 megapixels. The bot downloads the image
  in memory and sends it to OpenAI only when requested; it does not store the image.
  Multiple images, other image formats, and image links are not supported.
- Only the requester sees the result. Empty messages count toward the limit;
  attachments are not translated by **Translate from here**. Each text message
  can cause a separate request.
- Requester and bot need view and history permissions for **Translate from here**.
  Translation can stop early if the private interaction expires.
- The saved `/translation-language` override takes precedence over Discord's
  interaction locale. Regional variants are reduced to language codes.
- Both translation menu names follow the user's Discord language for
  supported locales and falls back to English. Translation replies remain private.
- Commands work in servers. With the optional user install enabled,
  **Translate message** and `/translation-language` also work in private
  chats. Global commands are registered at bot startup and may take time to
  appear. Same-named global commands are updated; other global commands are
  left alone.

## Private-chat translation

1. In the Discord Developer Portal's **Installation** settings, enable
   **User Install**, add the `applications.commands` scope, and keep the
   existing **Guild Install** settings.
2. Set a valid `ADMIN_WEB_OWNER_ID`, then enable private-chat translation in
   the dashboard's **Global settings** and restart the bot.
3. Use the app's installation link and choose **Add to my apps**. Each
   approved user must install it to their own account.
4. As the primary admin, open **Global settings** and add the
   Discord IDs of users allowed to use private-chat translation. The primary
   admin is automatically allowed. Adding or removing someone takes effect on
   their next request and does not grant dashboard access.
5. In a DM or group DM, open a message's **Apps → Translate message** action.
   The result is visible only to the requester. Use `/translation-language`
   to set a preferred language.

The approval list is global, not per server. It also applies when the app is
used through a user install in a server where the bot is not installed.
Existing server-installed commands continue to work for server users without
this approval. **Translate from here** remains server-only.

Global settings are stored alongside the approval list in
`private_translation_users.json`. Existing lists remain valid. Until the
enablement setting is saved in the dashboard, `PRIVATE_TRANSLATION_ENABLED`
provides its default (false when unset); afterward the saved value takes
precedence. Restart the bot after changing enablement to update Discord command
registration. Disabling immediately blocks new private requests, even before
restart; already running requests can finish.

Only the selected message and, if enabled, its image are sent to the configured
provider; private-chat history is not fetched. Text translation results may be
cached in memory until the bot stops. Requests already in progress may finish
after access is revoked. Providers may charge for each request.

## Retries and limits

| Situation | Behavior |
| --- | --- |
| Discord HTTP 429 | discord.py normally handles it. If one reaches the bot, the affected request retries from an in-memory queue, waiting at least 15 seconds or Discord's longer delay. |
| Gemini HTTP 429, 500, 502, 503, 504 or network error | Up to three attempts with approximately 2- and 4-second waits plus jitter. Three consecutive primary-model 503s can trigger up to three fallback attempts. |
| OpenAI recognized rate limits, HTTP 500, 502, 503, 504 or network error | Up to three attempts with the same backoff. Quota and billing errors are not retried. |
| Provider `Retry-After` | A valid delay is honored; invalid delays or delays over 30 seconds fail rather than retry early. |
| Other provider errors | Not retried. Gemini fallback is only for three consecutive 503s. |

Failed translations are logged and not delivered. Each new Gemini translation
starts with the primary model; other translations wait during Gemini retries.
Each provider request has a 60-second timeout.

Discord-rate-limited delivery to one destination does not block other destination
channels, although edits and deletions can wait for queued deliveries. Queued
requests are in memory and are lost on restart.

## Troubleshooting

| Problem | Check |
| --- | --- |
| Missing channel | Bot invitation and **View Channel** permission; then refresh channels. Previously saved but invisible channels remain marked. |
| Missing Apps commands | Start the updated bot and check logs for registration errors. Open a message context menu in a server; global registration may take time. |
| No message text | Enable **Message Content Intent** and verify channel permissions. |
| Image-only message says it has no text to translate | Check that the running bot uses the OpenAI provider and has `OPENAI_IMAGE_MODEL` set. Confirm the image is an attachment, not a link or embed. |
| Gemini 404 | Model ID, API version support, and availability to the key. Environment variables override `.env`. |
| Gemini 503 | The service is unavailable. Retries and the optional fallback can still fail. |
| Gemini 429 | The project's quota and rate limits. Provider retries differ from the Discord queue. |
| OpenAI 401 or 404 | API key and model availability for the OpenAI project. |
| OpenAI 429 | Logged reason, API credits, spending limits, and rate limits. ChatGPT subscriptions do not provide API credits. |
| Voice dependency warnings | PyNaCl and davey support voice; this text bot does not require them. |
| Dashboard startup error | Complete OAuth settings, matching callback URI, valid host/port, and port availability. |

## Data files

| File | Contents |
| --- | --- |
| `.env` | Private credentials and model settings. |
| `settings.json` | Server-scoped channel settings and glossaries. |
| `admin_web_server_users.json` | Per-server website access lists. |
| `private_translation_users.json` | Global user IDs and optional labels approved for private-chat translation. |
| `translator_state.sqlite3` | Message, reaction, thread, and user-language associations; path is configurable. |
| `.env.example` | Template for a new `.env` file. |

Restrict access to configuration and database files. Default private files are
ignored by Git; ensure custom database paths are not committed. The database is
not age-pruned: removing associations stops old messages from synchronizing.

## Tests

Run the local suite:

```bash
python -m unittest discover -s tests -v
```

The dashboard language-switch regression runs in an installed Chrome, Chromium,
or Edge browser; it is skipped when none is available.

The optional live evaluation sends synthetic messages to the configured
provider. It uses `.env`, may incur charges, and does not connect to Discord or
read real messages. Its keyword checks are not a complete measure of translation
quality; ambiguous short-message detection is reported without a required answer.
The gaming-slang evaluation includes MMO terminology, cooldowns, buffs, a
military use of "tank", and a glossary check. AI output is variable, so review
failures as well as the printed translations.

<details>
<summary>Run the live evaluation</summary>

PowerShell:

```powershell
$env:RUN_LIVE_LLM_EVAL = "1"
python -m unittest discover -s tests -p test_live_translation_eval.py -v
```

Linux / macOS:

```bash
RUN_LIVE_LLM_EVAL=1 python -m unittest discover -s tests -p test_live_translation_eval.py -v
```

</details>
