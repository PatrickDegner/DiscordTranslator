# Discord Translator

Bring multilingual conversations together on Discord. Connect channels, translate
within one channel, or translate messages privately with Google Gemini or OpenAI.

[Get started](#get-started) · [Discord commands](#translate-on-demand) ·
[Configuration](#configure-translations) · [Troubleshooting](#troubleshooting) ·
[Full reference](docs/operations.md)

![Admin dashboard showing an example English–German channel group](docs/configuration-ui.png)

*Example data; the dashboard is available in English, German, and Russian.*

## What it does

| Feature | How it helps |
| --- | --- |
| **Channel groups** | Connect two or more channels on the same server and translate conversations between them. |
| **Single-channel translation** | Translate between two languages in one channel. |
| **Private translations** | Translate one message or up to 10 messages from a chosen point. |
| **Glossaries** | Give the model preferred terms for each server and language pair. |
| **Conversation context** | Use recent same-channel messages and replies to help translate natural Discord and gaming slang. |
| **Conversation sync** | Forward attachments and sync edits, reactions, and deletions; use native replies when possible. |
| **Public threads** | Mirror conversations across grouped channels. Private threads are ignored. |
| **Admin dashboard** | Configure channels, languages, per-channel controls, and website access. |

Supported providers: **Google Gemini** and **OpenAI**. Google Cloud Translation
is not integrated.

## Get started

### 1. Before you begin

- Python **3.10+** and internet access.
- A Discord application and bot, with **Message Content Intent** enabled.
- A [Google AI Studio API key](https://aistudio.google.com/apikey) or an
  [OpenAI API key](https://platform.openai.com/api-keys).
- Discord OAuth credentials and a primary admin user ID if you want the dashboard.

### 2. Install

Clone the repository and enter its directory:

```bash
git clone https://github.com/PatrickDegner/DiscordTranslator.git
cd DiscordTranslator
```

Then create an environment:

<details>
<summary><b>Windows (PowerShell)</b></summary>

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

</details>

<details>
<summary><b>Linux / macOS</b></summary>

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

</details>

> **Keep `.env` private.** It contains unencrypted credentials. Never commit it
> or include secrets in logs or support requests.

### 3. Configure the bot

Edit `.env`. Set the Discord token, select **one** provider, and supply its API key:

```dotenv
DISCORD_BOT_TOKEN=your-discord-bot-token
TRANSLATION_PROVIDER=google
GEMINI_API_KEY=your-google-ai-studio-api-key
GEMINI_MODEL=gemini-helium
```

For OpenAI, set `TRANSLATION_PROVIDER=openai` and fill in `OPENAI_API_KEY` and
`OPENAI_MODEL` instead. Use a model available to your API key. Existing
environment variables override `.env`.

To use the dashboard, also configure Discord OAuth and `ADMIN_WEB_OWNER_ID`;
register the exact callback URL in Discord. See the
**[OAuth and environment setup](docs/operations.md#environment-and-dashboard-setup)**
for an example, local access, and secure hosting.

### 4. Invite the bot

In the [Discord Developer Portal](https://discord.com/developers/applications),
enable **Message Content Intent**, then invite the bot to your server.
Give it access to the channels you want to translate:

| Permission | Purpose |
| --- | --- |
| View Channel, Read Message History | Discover channels and read messages for sync and on-demand translation. |
| Send Messages, Attach Files, Add Reactions | Post translations and mirror attachments and reactions. |
| Create Public Threads, Send Messages in Threads | Mirror public-thread conversations. |
| Manage Webhooks | Optional: use the original author's name and avatar. |
| Manage Messages | Optional: remove an original when a tracked copy is deleted. |

### 5. Start and configure

```bash
python main.py
```

When OAuth is configured, the bot also starts the admin website. Open its
configured URL, sign in with Discord, and:

1. Select your server and check that its channels are visible.
2. Under **Channel groups**, add a group and select at least two channels and
   their languages. Alternatively, use **Single-channel translations**.
3. Optionally add glossary entries or pause individual channels.
4. Select **Save settings**. A running bot picks up changes within 20 seconds.

Stop the bot with `Ctrl+C`. For standalone setup, run `python -m web.config_ui`
instead; stop that process before starting the bot to avoid a port conflict.

## Configure translations

| Tab | Use it to… |
| --- | --- |
| **Channel groups** | Connect channels on one server; translation works in both directions. |
| **Single-channel translations** | Choose one channel and two distinct languages. |
| **Glossary** | Specify preferred source and target terms for a language pair. |
| **Website access** | Let the primary admin grant users access to the selected server. |

Each channel can appear in only one group or single-channel translation.
Group names start with an ASCII letter and contain only ASCII letters, numbers,
and underscores. Groups need at least two channels.

**Pause translation** stops new translations to and from that channel.
**Show local translations in this channel** controls in-channel replies; disabling
it for a single-channel translation disables that translation.

![Glossary tab with an example English-to-German term](docs/glossary-ui.png)

Glossary entries are directional and best-effort: `quest → Aufgabe` for English
to German does not create the reverse rule. Use the same source and target term
to request that a name remain unchanged. Examples are not added automatically.

## Translate on demand

Open a **message's** context menu in a server:

| Discord action | Result |
| --- | --- |
| **Apps → Translate message** | Privately translate the selected message. If `OPENAI_IMAGE_MODEL` is configured, attached PNG, JPEG, or WebP images are translated along with the caption. |
| **Apps → Translate from here** | Privately translate the selected message and up to nine newer messages that existed when invoked. |
| `/translation-language` | Set a preferred language, or use `clear` to return to your Discord language. |

The translation menu labels follow your Discord language when supported,
falling back to English. The commands use your Discord interaction language unless you set an override.
They work outside configured translation channels, but not in DMs. For
**Translate from here**, you and the bot need channel and message-history access;
empty messages count toward the limit and attachments are not translated.
For image translation, set `OPENAI_IMAGE_MODEL` with the OpenAI provider. It
supports one static image attachment up to 10 MB and 20 megapixels per message;
images are sent to OpenAI only when **Translate message** is invoked. The
original image is not stored by the bot. **Translate from here** remains text-only.

## Troubleshooting

| Problem | Try this |
| --- | --- |
| No channels in the dashboard | Verify that the bot is on the server and has **View Channel** permission; select **Load Discord channels** again. |
| Apps commands missing | Restart the updated bot and check startup logs for command-registration errors. Open a message menu in a server; global registration may take time. |
| Messages are not translated | Check **Message Content Intent**, channel permissions, provider credentials, and bot logs. |
| Provider returns 401, 404, or 429 | Check the API key, model availability, quota, and billing. Provider retries are bounded. |
| Dashboard will not start | Check all four OAuth values, the exact redirect URI, and whether the port is already in use. |

For access controls, privacy, retries, deployment, data files, and additional
troubleshooting, see the **[full reference](docs/operations.md)**.

## Tests

```bash
python -m unittest discover -s tests -v
```

An optional live provider evaluation uses synthetic messages and may incur
charges. See [running the live evaluation](docs/operations.md#tests).
