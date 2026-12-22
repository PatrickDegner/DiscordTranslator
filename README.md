# Discord Translator

Translate conversations between Discord text channels with Google Gemini or OpenAI.
Choose channels and languages in a browser UI; keep credentials and model
names in `.env`.

Google Cloud Translation is not currently integrated.

![Configuration UI showing an example channel group](docs/configuration-ui.png)

*The local configuration UI, shown with example channels.*

## Features

- **Channel groups:** Connect two or more channels on the same Discord server;
  messages are translated to every other channel in the group. Separate groups
  and servers stay independent.
- **Local configuration UI:** Discover visible Discord channels, search a list
  of 30 common languages, and add channels with **+ Channel hinzufügen**.
- **Multilingual website:** Switch between German, English, and Russian. The
  selected website language is remembered in the browser and does not change
  the configured translation languages.
- **Per-server access:** The primary admin can grant other Discord users access
  to selected servers in the website.
- **Conversation sync:** Forward attachments, mirror reactions, and propagate
  edits and deletions. Replies include a quoted excerpt of the original.
- **Fewer API requests:** Skip translation for emoji-only, link-only,
  numeric-only, and other non-text messages. Recognized links, Discord markup,
  and formatted code are preserved outside translation requests.
- **Retries:** Retry temporary Gemini 503 errors, optionally using a fallback
  model, and queue Discord 429 responses that escape discord.py's own retries.

## Requirements

- Python 3.10 or newer
- A Discord bot invited to the server with access to the selected channels
- Either a [Google AI Studio API key](https://aistudio.google.com/apikey) for
  Gemini or an [OpenAI API key](https://platform.openai.com/api-keys) for a GPT model
- Internet access for Discord and the selected provider

## Quick start

### 1. Create a Python environment

Run these commands from the project directory.

<details>
<summary>Windows (PowerShell)</summary>

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

If you don't already have a `.env` file:

```powershell
Copy-Item .env.example .env
```

</details>

<details>
<summary>Debian / Linux</summary>

```bash
sudo apt update
sudo apt install python3 python3-venv python3-pip
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

If you don't already have a `.env` file:

```bash
cp .env.example .env
```

</details>

### 2. Configure credentials and models

Edit `.env` and choose one provider. For Google:

```dotenv
DISCORD_BOT_TOKEN=your-discord-bot-token
TRANSLATION_PROVIDER=google
GEMINI_API_KEY=your-google-ai-studio-api-key
GEMINI_MODEL=gemini-helium
GEMINI_FALLBACK_MODEL=
```

For OpenAI:

```dotenv
DISCORD_BOT_TOKEN=your-discord-bot-token
TRANSLATION_PROVIDER=openai
OPENAI_API_KEY=your-openai-api-key
OPENAI_MODEL=gpt-4o-mini
```

Only the selected provider's key and model are used. Choose a model available
to your key from [Google's model list](https://ai.google.dev/gemini-api/docs/models)
or [OpenAI's model list](https://platform.openai.com/docs/models). The Google
fallback is optional; if set, it must be a different model available to the
same key.

| Variable | Purpose |
| --- | --- |
| `DISCORD_BOT_TOKEN` | Discord bot token; required. |
| `TRANSLATION_PROVIDER` | `google` or `openai`; defaults to `google` for existing configurations. |
| `GEMINI_API_KEY` | Google AI Studio API key; required for Google. |
| `GEMINI_MODEL` | Primary model ID. Defaults to `gemini-helium` if unset. |
| `GEMINI_FALLBACK_MODEL` | Google only: optional fallback model ID for repeated HTTP 503 responses. |
| `OPENAI_API_KEY` | OpenAI API key; required for OpenAI. |
| `OPENAI_MODEL` | OpenAI chat model ID. Defaults to `gpt-4o-mini` if unset. |
| `MESSAGE_STORE_PATH` | Optional SQLite path; defaults to `translator_state.sqlite3`. |
| `DISCORD_OAUTH_CLIENT_ID` | Discord application client ID; required to enable the admin website. |
| `DISCORD_OAUTH_CLIENT_SECRET` | Discord OAuth client secret; required to enable the admin website. |
| `DISCORD_OAUTH_REDIRECT_URI` | Exact Discord OAuth callback URI, ending in `/oauth/callback`. |
| `ADMIN_WEB_OWNER_ID` | Primary admin Discord user ID; can manage website access. |
| `ADMIN_WEB_HOST` | Bind address for the website; defaults to `127.0.0.1`. |
| `ADMIN_WEB_PORT` | Listening port for the website; defaults to `8484`. |

Existing process environment variables override `.env`. The UI does not
display or change credentials, model names, or the database path.

> **Keep `.env` private.** It stores the bot token and API key unencrypted.
> Never commit, share, or paste them into logs or support requests.

#### Admin website and Cloudflare Tunnel

To enable the admin website, set all four OAuth values in `.env`. For example:

```dotenv
DISCORD_OAUTH_CLIENT_ID=your-discord-application-id
DISCORD_OAUTH_CLIENT_SECRET=your-discord-oauth-client-secret
DISCORD_OAUTH_REDIRECT_URI=https://translator.example.com/oauth/callback
ADMIN_WEB_OWNER_ID=your-discord-user-id
ADMIN_WEB_HOST=127.0.0.1
ADMIN_WEB_PORT=8484
```

Register the exact redirect URI in the Discord Developer Portal. The website
requests only the `identify` OAuth scope. `ADMIN_WEB_OWNER_ID` can manage every
server the bot has joined and can add or remove Discord user IDs for the
selected server under **Einstellungen → Website-Zugriff**. Initially each server's allowlist is
empty, so only the primary admin can sign in. Other allowed users see and edit
only the servers for which they were explicitly approved; they cannot manage
website access. Access is based on user IDs, not Discord roles or membership.
The lists are stored in `admin_web_server_users.json`; the primary admin
remains configured in `.env`.
Leave the OAuth settings blank to keep the website disabled. Sessions are
in-memory, so restarting the website signs out existing sessions.

For a Cloudflare Tunnel running on the same machine, keep
`ADMIN_WEB_HOST=127.0.0.1` and `ADMIN_WEB_PORT=8484`, and configure the tunnel
service to forward the public hostname to `http://127.0.0.1:8484`. If
`cloudflared` runs on another machine or container, bind to an address reachable
from it and restrict that port to the tunnel host with your firewall. HTTPS is
terminated by Cloudflare; use the public HTTPS hostname in the registered
redirect URI. If you override the tunnel's origin `Host` header, set it to that
same public hostname.

### 3. Set up the Discord bot

In the [Discord Developer Portal](https://discord.com/developers/applications),
create a bot, enable **Message Content Intent**, and invite it to your server.
Give it access to all channels you want to connect:

| Permission | Purpose |
| --- | --- |
| View Channel | Discover and access configured channels. |
| Read Message History | Fetch messages for replies and synchronization. |
| Send Messages | Post translated messages. |
| Attach Files | Forward uploaded files and GIFs. |
| Add Reactions | Mirror reactions. |
| Manage Webhooks | Optional: post with the original author's name and avatar. |
| Manage Messages | Optional: delete an original user message when a tracked copy is deleted elsewhere. |

Without **Manage Webhooks**, translations are sent as the bot instead.

### 4. Choose channels and languages

For initial setup, start the configuration UI on its own:

```bash
python -m web.config_ui
```

1. Open the admin website URL printed in the terminal, choose a website language
   if desired, and select a Discord server.
2. The UI loads its visible text channels. Use **Discord-Channels laden** to refresh.
3. Give the group a unique name starting with an ASCII letter; use only ASCII
   letters, numbers, and underscores.
4. Select at least two channels and a language for each. Search by German,
   English, or Russian name or language code inside the dropdown.
5. Use **+ Channel hinzufügen** for additional channels or **Gruppe hinzufügen**
   for another independent group. All channels in a group must be on the selected
   server, and a channel can belong to only one group.
6. Select **Einstellungen speichern**. The running bot reloads channel groups
   within a few seconds; no restart is needed.

The UI listens on `ADMIN_WEB_HOST:ADMIN_WEB_PORT`, requires the configured
Discord owner or an owner-approved user to sign in, and writes channel groups
to `settings.json`. Stop the standalone UI with `Ctrl+C` before starting the bot,
so both processes do not try to use the same port.

### 5. Start the bot

With the environment activated:

```bash
python main.py
```

When OAuth is configured, this also starts the admin website at the configured
host and port. Leave it running to translate messages; press `Ctrl+C` to stop
both the bot and website. If OAuth is blank, only the bot starts. Incomplete or
invalid website settings, or a port already in use, prevent startup and report
an error. If channel settings cannot be reloaded, the bot logs the error and
keeps its previous routes. Translations already in progress may still finish
using the previous routes. Removing a channel stops new translations to or from
it, but reactions and deletions for previously tracked messages can still sync.

## How translation works

Each channel has a configured language. For each text message, the selected
provider detects its language and translates it into all languages needed by the
group in one request. The bot forwards each result to its configured channel
on the same server. If the detected language differs from the original channel,
the bot also replies there with a translation, without mentioning the author.
The original message is not changed. For uncertain or mixed-language detection,
the bot skips the in-channel reply but still translates to the other channels.

The bot ignores messages from bots. It forwards uploaded attachments and GIFs,
preserves source links for Discord previews, and forwards an embed-only image
URL when no source link or attachment is available.

Messages consisting only of links, emoji, numbers, punctuation, Discord
mentions or timestamps, or backtick-formatted code are forwarded without a
translation request. Recognized HTTP(S) URLs, custom Discord emoji, mentions,
timestamps, and backtick-formatted code stay outside requests even when mixed
with text. Standard emoji and numbers accompanying text may be sent with that
text.

This filter is heuristic: unformatted code or other non-chat content containing
letters can still be sent. Translatable segments are sent together, and protected
content is restored locally. The provider must return every requested language
and segment; invalid or incomplete results are logged and not delivered.
Results are reused across repeated text and matching destination languages in a
bounded in-memory cache, which is cleared when the bot stops. Retries may require
additional requests. Check the selected provider's privacy terms and pricing
before use.

Reactions are mirrored through Discord without a translation request. Translated
replies include a plain-text quote rather than a native Discord reply bar.
Message associations are stored in SQLite so edits, reactions, and deletions
can continue to synchronize after a restart. In-channel translations are updated
or removed when the original is edited and participate in the same synchronization.
Language detection is not always accurate, especially for short messages.
The database is not age-pruned:
removing older associations would stop those messages from synchronizing edits,
reactions, and deletions. Deleting any tracked message removes the rest of its
group when permissions allow.

## Retries and limits

| Situation | Behavior |
| --- | --- |
| Discord HTTP 429 | discord.py normally handles the limit. If a 429 reaches the bot, the affected request stays in an in-memory queue and retries until success or a different error. It waits at least 15 seconds, or longer if Discord specifies a longer delay. |
| Gemini HTTP 503 | Up to three attempts per model, with approximately 2- and 4-second waits plus jitter. After three primary-model 503s, the optional fallback gets up to three attempts. |
| Other Gemini errors | Errors such as HTTP 429 and network timeouts are not retried and do not trigger the fallback. |
| OpenAI errors | API and network errors are not retried; the Gemini fallback does not apply. |

If translation fails, it is logged as failed and is not delivered. Each new
Gemini translation starts with the primary model. Other translations wait
while Gemini is retrying, and each provider request uses a 60-second network
timeout.

A Discord-rate-limited destination does not block delivery to other destination
channels, although edits and deletions can wait for queued deliveries. Pending
requests are in memory and are lost when the bot stops or restarts.

## Troubleshooting

| Problem | What to check |
| --- | --- |
| Channel missing in the UI | Confirm the bot is invited and can **View Channel**, then select **Discord-Channels laden**. Previously saved but invisible channels remain marked in the UI. |
| Gemini HTTP 404 | Check the model ID, API version support, and model availability to your key. Environment variables override `.env`. |
| Gemini HTTP 503 | The service reported that it was unavailable. The bot retries and can switch to the configured fallback; both models may still fail. |
| Gemini HTTP 429 | Check the Gemini project's quota and rate limits. This is separate from the Discord 429 queue. |
| OpenAI HTTP 401 or 404 | Check the API key and model availability for the OpenAI project. |
| OpenAI HTTP 429 | Check the logged reason: API credit balance, spending or usage limits, or request rate limits. If no reason is available, check all three in the OpenAI platform. ChatGPT subscriptions do not provide API credits. Failed translations are not automatically resent. |
| Voice dependency warnings | PyNaCl and davey are for voice support; this text bot does not require voice. |
| Bot does not see message text | Enable **Message Content Intent** and verify channel permissions. |

## Files and existing configurations

| File | Contents |
| --- | --- |
| `.env` | Private credentials and model settings. |
| `settings.json` | Channel groups saved by the UI. |
| `admin_web_server_users.json` | Per-server Discord user IDs allowed by the primary admin. |
| `admin_web_users.json` | Previous global allowlist, retained for manual migration but no longer used for access. |
| `translator_state.sqlite3` | Message and reaction associations; the path can be changed with `MESSAGE_STORE_PATH`. |
| `.env.example` | Template for a new `.env` file. |

Restrict access to configuration and database files. The default private files
are ignored by Git; if you use a custom database path, ensure it is not
committed.

### Migrating an existing installation

Back up `.env`, `settings.json`, `admin_web_users.json`, and the message
database before upgrading. Existing channel groups are retained as unassigned
groups. The owner can select a server, open **Einstellungen**, and use
**Frühere Gruppen zuordnen** to
import a group whose channels are all visible on that server. A group spanning
servers cannot be imported: record its channels and languages, explicitly remove
the old group, then create separate same-server groups. Until assigned or removed, old groups still
produce routes within each server, but never between servers.

Existing global website users are **not** automatically granted access to any
server. The owner must add them separately for each server; the old
`admin_web_users.json` is left untouched for reference. Existing message
associations spanning servers are retained but are not synchronized, including
edits, reactions, and deletions. Associations whose channels cannot currently
be verified are also skipped.

Existing channel settings in `.env` remain usable until the first UI save.
The UI loads them for migration; after saving, `settings.json` takes precedence.
The old channel variables are left unchanged and can be removed manually.
Previously saved languages outside the current dropdown remain configured.

## Tests

With the virtual environment activated, run:

```bash
python -m unittest discover -s tests -v
```

An optional live evaluation sends five synthetic messages to the configured
translation provider and checks language detection, translations, and preserved
tokens. It uses the same `.env` provider settings as the bot and may incur API
charges. It does not connect to Discord or read real messages. Translation
checks use a few keywords and are not a complete measure of translation quality;
the detected language for the ambiguous short message is reported without
requiring a particular answer.

```powershell
$env:RUN_LIVE_LLM_EVAL = "1"
python -m unittest discover -s tests -p test_live_translation_eval.py -v
```

On macOS or Linux, use
`RUN_LIVE_LLM_EVAL=1 python -m unittest discover -s tests -p test_live_translation_eval.py -v`.
