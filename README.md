# Discord Translator

Bring multilingual conversations together on Discord. Automatically translate
across language-specific channels or within a shared channel, keep public-thread
conversations connected, and translate messages or image text privately on demand.
Powered by Google Gemini or OpenAI.

[Features](#what-it-does) · [Get started](#get-started) · [Discord commands](#translate-on-demand) ·
[Configuration](#configure-translations) · [Troubleshooting](#troubleshooting) ·
[Full reference](docs/operations.md)

## What it does

| Feature | How it helps |
| --- | --- |
| **Multilingual channel groups** | Connect two or more language-specific channels on the same server so people can converse across them. |
| **Single-channel translation** | Let people use two to five languages in one shared channel, with translations in the other configured languages. |
| **Public thread support** | Mirror public-thread conversations across grouped channels; threads in a single-channel setup inherit their parent channel's controls. |
| **Private message translation** | Translate a selected message or up to 10 messages from a chosen point, visible only to you. |
| **Image text translation** | Privately translate readable text in an attached image, together with its caption, using the existing **Translate message** action. Requires an opt-in OpenAI image model. |
| **Private-chat translation** | Approved users can translate individual messages in DMs using the user-installed app. Optional; see [setup](docs/operations.md#private-chat-translation). |
| **Conversation context and glossaries** | Use recent messages and replies as context, and provide preferred terms for each server and language pair. |
| **Conversation sync** | Forward attachments and sync edits, reactions, and deletions; use native replies when possible. |
| **Admin dashboard** | Configure channels, languages, per-channel controls, glossaries, and website access. |

Private threads are not translated.

![Admin dashboard showing an example English–German channel group](docs/configuration-ui.png)

*Example data; the dashboard is available in English, German, and Russian.*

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

For OpenAI, use a model available to your API key. Set `OPENAI_IMAGE_MODEL` to
an image-capable model if you also want to translate images:

```dotenv
TRANSLATION_PROVIDER=openai
OPENAI_API_KEY=your-openai-api-key
OPENAI_MODEL=gpt-4o-mini
OPENAI_IMAGE_MODEL=gpt-4o-mini
```

Leave `OPENAI_IMAGE_MODEL` blank to disable image translation.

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
4. Select **Save settings**.

## Configure translations

| Tab | Use it to… |
| --- | --- |
| **Channel groups** | Connect channels on one server; translation works in both directions. |
| **Single-channel translations** | Choose one channel and two to five distinct languages. |
| **Glossary** | Specify preferred source and target terms for a language pair. |
| **Access** | Let the primary admin manage dashboard access for the selected server. |
| **Global settings** | Enable private-chat translation and approve users across all servers. |

Each channel can appear in only one group or single-channel translation.

![Glossary tab with an example English-to-German term](docs/glossary-ui.png)

Glossary entries are directional and applied on a best-effort basis.

## Translate on demand

Open a **message's** context menu in a server:

| Discord action | Result |
| --- | --- |
| **Apps → Translate message** | Privately translate the selected message. If `OPENAI_IMAGE_MODEL` is configured, attached PNG, JPEG, or WebP images are translated along with the caption. |
| **Apps → Translate from here** | Privately translate the selected message and up to nine newer messages that existed when invoked. |
| `/translation-language` | Set a preferred language, or use `clear` to return to your Discord language. |

These commands work in servers, including outside configured translation channels.
Approved users can also use **Translate message** and `/translation-language`
in private chats after [setting up the user-installed app](docs/operations.md#private-chat-translation).
For image translation, [enable an OpenAI image model](#3-configure-the-bot).
**Translate message** supports one static PNG, JPEG, or WebP attachment up to
10 MB and 20 megapixels. **Translate from here** remains text-only.

## Troubleshooting

For troubleshooting, privacy, deployment, and configuration details, see the
**[full reference](docs/operations.md)**.

## Tests

```bash
python -m unittest discover -s tests -v
```

An optional live provider evaluation uses synthetic messages and may incur
charges. See [running the live evaluation](docs/operations.md#tests).
