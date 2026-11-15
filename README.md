# Discord Channel Translator

A Discord bot that translates messages locally with Argos Translate between
configured Discord channel groups.

## Requirements

- Python 3.10 or newer
- A Discord application/bot with access to all configured channels

## Setup on Debian

Install Python and venv support, then create and activate the environment:

```bash
sudo apt update
sudo apt install python3 python3-venv python3-pip
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Copy `.env.example` to `.env` and set the bot token and channel settings:

```bash
cp .env.example .env
nano .env
```

Keep `.env` private and do not commit it.

## Setup on Windows

From PowerShell, create and activate a virtual environment:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` to set the bot token and channel settings.

## Configure channel groups

- `DISCORD_BOT_TOKEN`: the bot token from the Discord Developer Portal
- `CHANNEL_A_ID`: ID of the first channel
- `CHANNEL_A_LANGUAGE`: language used in channel A (for example, `ru`)
- `CHANNEL_B_ID`: ID of the second channel
- `CHANNEL_B_LANGUAGE`: language used in channel B (for example, `en`)
- `CHANNEL_C_ID` and `CHANNEL_C_LANGUAGE`: optional third channel. Leave both
  blank if unused.

The existing `CHANNEL_A/B/C` variables create one group: each configured
channel translates to every other channel in that group. For three channels
this creates six language directions.

To configure multiple independent pairs, set `TRANSLATION_GROUPS` to a
comma-separated list of group names and use `<GROUP>_CHANNEL_A_ID`,
`<GROUP>_CHANNEL_A_LANGUAGE`, and corresponding `B` variables for each group.
Group names are case-insensitive in the environment variable names. For
example:

```dotenv
TRANSLATION_GROUPS=chat,important
CHAT_CHANNEL_A_ID=111111111111111111
CHAT_CHANNEL_A_LANGUAGE=ru
CHAT_CHANNEL_B_ID=222222222222222222
CHAT_CHANNEL_B_LANGUAGE=en
IMPORTANT_CHANNEL_A_ID=333333333333333333
IMPORTANT_CHANNEL_A_LANGUAGE=ru
IMPORTANT_CHANNEL_B_ID=444444444444444444
IMPORTANT_CHANNEL_B_LANGUAGE=en
```

In this example, `chat-ru` only translates to `chat-en`, and `important-ru`
only translates to `important-en`. The `A/B/C` channel definitions can also be
used inside each group; `C` is optional and receives translations from both
other channels. Each channel ID must be unique across all groups. When
`TRANSLATION_GROUPS` is set, the legacy unprefixed `CHANNEL_A/B/C` settings are
ignored.

In the Discord Developer Portal, enable **Message Content Intent** for the bot.
Invite it to the server with permission to view and read history in each
configured channel, send messages in each destination channel, and add
reactions. **Manage Webhooks** lets the bot post ordinary translations with
the original sender's name and avatar. Replies use the same webhook identity
and include a quoted excerpt of the replied-to message; Discord webhooks cannot
create a native reply bar.
Manage Messages is only needed if the bot must delete an original user message
when a translated copy is deleted. Keep `.env` private.

## Install translation models

Argos Translate needs a local model for the configured language direction.
With the virtual environment activated, install the models once:

```bash
argospm update
argospm install translate-ru_en
argospm install translate-en_ru
argospm install translate-en_de
argospm install translate-de_en
```

The bot prefers a direct installed model and can fall back to one intermediate
language. For Russian, English, and German, the four models below provide all
six directions by routing Russian↔German through English. Install direct
Russian↔German models instead if you prefer. Model downloads require internet
access; translations run locally afterward.

## Run

With the virtual environment activated:

```bash
python main.py
```

## Tests

Run the test suite from the project folder with the virtual environment active:

```bash
python -m unittest discover -s tests -v
```

The bot ignores its own messages and messages from other bots. Uploaded images
and GIFs are copied as attachments. Source links are preserved so Discord can
generate their previews; the bot avoids reposting embed image and thumbnail
URLs separately. Embed-only media without a source link or attachment forwards
one image URL. Custom Discord emoji codes and URLs are preserved while
surrounding text is translated.
Replies include a quoted excerpt of the referenced message, and the translated
reply is posted under the person who wrote it. The quote is plain message text,
not a native Discord reply bar.
Reactions are mirrored, and edits and deletions propagate to copies made by
this bot. Deleting any tracked copy removes the rest of its message group;
deleting an original user message from another channel requires Manage Messages
there. Message associations are saved in `translator_state.sqlite3` so these
actions can continue after a restart. No translation API key is needed.
