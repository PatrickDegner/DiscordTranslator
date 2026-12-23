(() => {
  const texts = {
    title: ["Discord Translator – Einstellungen", "Discord Translator – Settings", "Discord Translator — настройки"],
    admin: ["Admin-Bereich", "Admin dashboard", "Панель администратора"],
    settingsDescription: ["Website-Zugriff für den gewählten Server verwalten.", "Manage website access for the selected server.", "Управление доступом к сайту для выбранного сервера."],
    settingsNotice: ["Website-Zugriffe können nur vom Hauptadmin verwaltet werden.", "Only the primary admin can manage website access.", "Только главный администратор может управлять доступом к сайту."],
    uiLanguage: ["Website-Sprache", "Website language", "Язык сайта"],
    logout: ["Abmelden", "Sign out", "Выйти"],
    eyebrow: ["Übersetzung verwalten", "Manage translation", "Управление переводом"],
    dashboardTitle: ["Übersetzungseinstellungen", "Translation settings", "Настройки перевода"],
    settingsSections: ["Einstellungsbereiche", "Settings sections", "Разделы настроек"],
    groups: ["Channel-Gruppen", "Channel groups", "Группы каналов"],
    description: ["Verbinde Channels und wähle ihre Sprachen. Der laufende Bot übernimmt Änderungen innerhalb von 20 Sekunden.", "Connect channels and choose their languages. The running bot applies changes within 20 seconds.", "Соедините каналы и выберите их языки. Работающий бот применит изменения в течение 20 секунд."],
    server: ["Discord-Server", "Discord server", "Сервер Discord"],
    loadingServers: ["Server werden geladen …", "Loading servers …", "Загрузка серверов …"],
    serverLoadHelp: ["Prüfe deine Verbindung und versuche es erneut.", "Check your connection and try again.", "Проверьте соединение и повторите попытку."],
    retry: ["Erneut versuchen", "Try again", "Повторить"],
    groupHelp: ["Wähle sichtbare Text-Channels dieses Servers. Innerhalb einer Gruppe wird in beide Richtungen übersetzt; serverübergreifende Übersetzungen sind nicht möglich.", "Choose visible text channels on this server. Translation works in both directions within a group; cross-server translation is not supported.", "Выберите видимые текстовые каналы этого сервера. Перевод внутри группы работает в обоих направлениях; перевод между серверами недоступен."],
    loadChannels: ["Discord-Channels laden", "Load Discord channels", "Загрузить каналы Discord"],
    addGroup: ["Gruppe hinzufügen", "Add group", "Добавить группу"],
    groupsEmpty: ["Noch keine Gruppen. Füge eine Gruppe hinzu, um Channels zu verbinden.", "No groups yet. Add a group to connect channels.", "Групп пока нет. Добавьте группу, чтобы связать каналы."],
    singleChannels: ["Einzelne Channel-Übersetzungen", "Single-channel translations", "Перевод в одном канале"],
    singleHelp: ["Übersetze in einem Channel zwischen zwei bis fünf Sprachen. Dieser Channel darf keiner Gruppe angehören.", "Translate between two to five languages in one channel. The channel cannot also belong to a group.", "Переводите между двумя–пятью языками в одном канале. Канал не может одновременно принадлежать группе."],
    singleChannel: ["Channel", "Channel", "Канал"],
    addSingle: ["Einzelübersetzung hinzufügen", "Add single-channel translation", "Добавить перевод в одном канале"],
    singleEmpty: ["Noch keine Einzelübersetzungen. Füge eine hinzu, um in einem Channel zu übersetzen.", "No single-channel translations yet. Add one to translate within a channel.", "Переводов в одном канале пока нет. Добавьте перевод для нужного канала."],
    removeSingle: ["Einzelübersetzung entfernen", "Remove single-channel translation", "Удалить перевод в одном канале"],
    firstLanguage: ["Erste Sprache", "First language", "Первый язык"],
    secondLanguage: ["Zweite Sprache", "Second language", "Второй язык"],
    numberedLanguage: ["Sprache {number}", "Language {number}", "Язык {number}"],
    addLanguage: ["Sprache hinzufügen", "Add language", "Добавить язык"],
    removeLanguage: ["Sprache entfernen", "Remove language", "Удалить язык"],
    pauseChannel: ["Übersetzung pausieren", "Pause translation", "Приостановить перевод"],
    localTranslation: ["Übersetzungen in diesem Channel anzeigen", "Show local translations in this channel", "Показывать переводы в этом канале"],
    glossary: ["Glossar", "Glossary", "Глоссарий"],
    glossaryHelp: ["Lege Begriffe für ein Sprachpaar fest. Gleiche Begriffe bleiben unverändert.", "Set terms for a language pair. Use the same term to preserve it.", "Задайте термины для языковой пары. Одинаковый перевод сохраняет термин без изменений."],
    glossaryEntry: ["Glossareintrag", "Glossary entry", "Запись глоссария"],
    addGlossary: ["Begriff hinzufügen", "Add term", "Добавить термин"],
    glossaryEmpty: ["Das Glossar ist leer. Füge einen Begriff hinzu, um eine bevorzugte Übersetzung festzulegen.", "The glossary is empty. Add a term to specify a preferred translation.", "Глоссарий пуст. Добавьте термин, чтобы указать предпочтительный перевод."],
    removeGlossary: ["Begriff entfernen", "Remove term", "Удалить термин"],
    sourceLanguage: ["Ausgangssprache", "Source language", "Исходный язык"],
    targetLanguage: ["Zielsprache", "Target language", "Язык перевода"],
    sourceTerm: ["Ausgangsbegriff", "Source term", "Исходный термин"],
    targetTerm: ["Zielbegriff", "Target term", "Перевод термина"],
    saveSettings: ["Einstellungen speichern", "Save settings", "Сохранить настройки"],
    accessTitle: ["Zugriff", "Access", "Доступ"],
    websiteAccessTitle: ["Website-Zugriff", "Website access", "Доступ к сайту"],
    accessHelp: ["Nur der Hauptadmin kann Benutzer für den gewählten Server freischalten. Diese Benutzer können nur die Server verwalten, für die sie ausdrücklich freigeschaltet wurden.", "Only the primary admin can grant users access to the selected server. Users can manage only servers for which they have been explicitly approved.", "Только главный администратор может предоставить пользователям доступ к выбранному серверу. Пользователи могут управлять только серверами, к которым им предоставлен доступ."],
    privateAccessTitle: ["Privatnachrichten-Übersetzung", "Private-chat translation", "Перевод личных сообщений"],
    privateAccessHelp: ["Der Hauptadmin und die hier freigeschalteten Benutzer dürfen private Nachrichten übersetzen. Diese Freigabe gilt serverübergreifend.", "The primary admin and users approved here can translate private messages. Access applies across servers.", "Главный администратор и пользователи, которым здесь предоставлен доступ, могут переводить личные сообщения. Доступ действует на всех серверах."],
    privateAccessSaved: ["Zugriff auf Privatnachrichten-Übersetzung gespeichert.", "Private-chat translation access saved.", "Доступ к переводу личных сообщений сохранён."],
    globalSettings: ["Globale Einstellungen", "Global settings", "Общие настройки"],
    close: ["Schließen", "Close", "Закрыть"],
    privateEnabled: ["Privatnachrichten-Übersetzung aktivieren", "Enable private-chat translation", "Включить перевод личных сообщений"],
    privateRestart: ["Zum Aktivieren oder Deaktivieren der Discord-Befehle den Bot neu starten. Das Deaktivieren sperrt neue private Anfragen sofort.", "Restart the bot to update Discord commands after changing this setting. Disabling blocks new private requests immediately.", "Перезапустите бота, чтобы обновить команды Discord после изменения настройки. Отключение сразу блокирует новые запросы в личных сообщениях."],
    privateSettingsSaved: ["Gespeichert. Starte den Bot neu, um die Discord-Befehle zu aktualisieren.", "Saved. Restart the bot to update Discord commands.", "Сохранено. Перезапустите бота, чтобы обновить команды Discord."],
    userId: ["Discord-Benutzer-ID", "Discord user ID", "ID пользователя Discord"],
    addAccess: ["Zugriff hinzufügen", "Add access", "Предоставить доступ"],
    lookingUpUser: ["Discord-Benutzername wird geladen …", "Looking up Discord username…", "Поиск имени пользователя Discord…"],
    selectChannel: ["Channel auswählen", "Select channel", "Выберите канал"],
    notVisible: ["nicht sichtbar", "not visible", "не виден"],
    saved: ["gespeichert", "saved", "сохранён"],
    channel: ["Channel {number}", "Channel {number}", "Канал {number}"],
    optionalChannel: ["Channel {number} (optional)", "Channel {number} (optional)", "Канал {number} (необязательно)"],
    removeChannel: ["Channel entfernen", "Remove channel", "Удалить канал"],
    removeChannelNumber: ["Channel {number} entfernen", "Remove channel {number}", "Удалить канал {number}"],
    language: ["Sprache", "Language", "Язык"],
    openLanguage: ["Sprachauswahl öffnen", "Open language list", "Открыть список языков"],
    searchLanguage: ["Sprache suchen oder auswählen", "Search or select a language", "Найдите или выберите язык"],
    chooseLanguage: ["Bitte eine Sprache aus der Liste auswählen.", "Please select a language from the list.", "Выберите язык из списка."],
    previousLanguage: ["{code} (bisher)", "{code} (previously saved)", "{code} (сохранён ранее)"],
    matches: ["{count} Treffer.", "{count} matches.", "Найдено: {count}."],
    limitedMatches: ["{shown} von {count} Treffern – Suche verfeinern.", "{shown} of {count} matches – refine your search.", "Показано {shown} из {count} — уточните поиск."],
    group: ["Übersetzungsgruppe", "Translation group", "Группа перевода"],
    groupName: ["Gruppenname", "Group name", "Название группы"],
    groupPlaceholder: ["z. B. chat", "e.g. chat", "например, chat"],
    addChannel: ["+ Channel hinzufügen", "+ Add channel", "+ Добавить канал"],
    removeGroup: ["Gruppe entfernen", "Remove group", "Удалить группу"],
    confirmSwitch: ["Server wechseln? Ungespeicherte Änderungen gehen verloren.", "Switch servers? Unsaved changes will be lost.", "Сменить сервер? Несохранённые изменения будут потеряны."],
    noUsers: ["Keine weiteren Benutzer freigeschaltet.", "No other users have access.", "Другим пользователям доступ не предоставлен."],
    userLabel: ["Bezeichnung für {id}", "Label for {id}", "Название для {id}"],
    saveLabel: ["Bezeichnung speichern", "Save label", "Сохранить название"],
    remove: ["Entfernen", "Remove", "Удалить"],
    saving: ["Speichere …", "Saving …", "Сохранение …"],
    accessSaved: ["Website-Zugriffe gespeichert.", "Website access saved.", "Доступ к сайту сохранён."],
    invalidUser: ["Gib eine gültige, noch nicht freigeschaltete Discord-ID ein.", "Enter a valid Discord ID that does not already have access.", "Введите корректный ID Discord, которому ещё не предоставлен доступ."],
    loadingChannels: ["Discord-Channels werden geladen …", "Loading Discord channels …", "Загрузка каналов Discord …"],
    channelsLoaded: ["{count} sichtbare Text-Channels geladen.", "{count} visible text channels loaded.", "Загружено видимых текстовых каналов: {count}."],
    noChannels: ["Keine sichtbaren Text-Channels gefunden. Prüfe, ob der Bot auf dem Server ist und die Berechtigung „Channel ansehen“ hat. Lade die Channels danach erneut.", "No visible text channels found. Check that the bot is on the server and has View Channel permission, then load channels again.", "Видимые текстовые каналы не найдены. Убедитесь, что бот находится на сервере и имеет право «Просматривать канал», затем загрузите каналы снова."],
    channelLoadHelp: ["Prüfe deine Verbindung und ob der Bot Zugriff auf diesen Server und seine Channels hat. Versuche es dann erneut.", "Check your connection and the bot's access to this server and its channels, then try again.", "Проверьте соединение и доступ бота к серверу и его каналам, затем повторите попытку."],
    changesSaved: ["Gespeichert. Der laufende Bot übernimmt Änderungen innerhalb von 20 Sekunden.", "Saved. The running bot applies changes within 20 seconds.", "Сохранено. Работающий бот применит изменения в течение 20 секунд."],
    noServers: ["Keine freigeschalteten Server verfügbar", "No authorized servers available", "Нет доступных серверов"],
    noServersHelp: ["Für dieses Konto ist kein verfügbarer Server freigeschaltet. Bitte den Hauptadmin um Zugriff und prüfe, ob der Bot auf dem Server ist.", "No available server has been authorized for this account. Ask the primary admin for access and check that the bot is on the server.", "Для этой учётной записи нет доступных разрешённых серверов. Попросите главного администратора предоставить доступ и проверьте, что бот находится на сервере."],
    requestFailed: ["Anfrage fehlgeschlagen.", "Request failed.", "Ошибка запроса."],
    invalidResponse: ["Der Server hat eine ungültige Antwort gesendet (HTTP {status}).", "The server returned an invalid response (HTTP {status}).", "Сервер вернул недопустимый ответ (HTTP {status})."],
    networkFailed: ["Netzwerkfehler. Bitte Verbindung prüfen und erneut versuchen.", "Network error. Check your connection and try again.", "Ошибка сети. Проверьте соединение и повторите попытку."],
    signedOut: ["Du wurdest abgemeldet.", "You have been signed out.", "Вы вышли из системы."],
    authTitle: ["Discord Translator – Anmeldung", "Discord Translator – Sign in", "Discord Translator — вход"],
    signIn: ["Mit Discord anmelden", "Sign in with Discord", "Войти через Discord"],
    invalidSignIn: ["Ungültige Anmeldung. Bitte versuche es erneut.", "Invalid sign-in request. Please try again.", "Неверный запрос входа. Попробуйте ещё раз."],
    expiredSignIn: ["Die Anmeldung ist abgelaufen. Bitte versuche es erneut.", "The sign-in request expired. Please try again.", "Время запроса входа истекло. Попробуйте ещё раз."],
    cancelledSignIn: ["Die Discord-Anmeldung wurde abgebrochen oder abgelehnt.", "Discord sign-in was cancelled or denied.", "Вход через Discord отменён или отклонён."],
    failedSignIn: ["Discord-Anmeldung fehlgeschlagen. Bitte versuche es später erneut.", "Discord sign-in failed. Please try again later.", "Не удалось войти через Discord. Повторите попытку позже."],
    deniedSignIn: ["Dieses Discord-Konto ist nicht für die Website freigeschaltet.", "This Discord account is not authorized to use the website.", "Этой учётной записи Discord не предоставлен доступ к сайту."],
    tooManySignIns: ["Zu viele aktive Discord-Anmeldungen. Bitte später erneut versuchen.", "Too many active Discord sign-in attempts. Please try again later.", "Слишком много попыток входа через Discord. Повторите попытку позже."],
  };

  const errors = {
    "Zugriff verweigert.": ["Zugriff verweigert.", "Access denied.", "Доступ запрещён."],
    "Kein Zugriff auf diesen Discord-Server.": ["Kein Zugriff auf diesen Discord-Server.", "No access to this Discord server.", "Нет доступа к этому серверу Discord."],
    "Dieser Discord-Server ist nicht verfügbar.": ["Dieser Discord-Server ist nicht verfügbar.", "This Discord server is unavailable.", "Этот сервер Discord недоступен."],
    "Bitte erneut mit Discord anmelden.": ["Bitte erneut mit Discord anmelden.", "Please sign in with Discord again.", "Войдите через Discord ещё раз."],
    "Nur der Hauptadmin darf Website-Zugriffe verwalten.": ["Nur der Hauptadmin darf Website-Zugriffe verwalten.", "Only the primary admin can manage website access.", "Только главный администратор может управлять доступом к сайту."],
    "Die Nutzerliste muss gültige Discord-Benutzer-IDs enthalten.": ["Die Nutzerliste muss gültige Discord-Benutzer-IDs enthalten.", "The user list must contain valid Discord user IDs.", "Список должен содержать корректные ID пользователей Discord."],
    "Die Hauptadmin-ID ist festgelegt und kann hier nicht hinzugefügt werden.": ["Die Hauptadmin-ID ist festgelegt und kann hier nicht hinzugefügt werden.", "The primary admin ID is fixed and cannot be added here.", "ID главного администратора задан и не может быть добавлен здесь."],
    "Die Nutzerliste enthält eine Discord-Benutzer-ID mehrfach.": ["Die Nutzerliste enthält eine Discord-Benutzer-ID mehrfach.", "The user list contains a duplicate Discord ID.", "Список содержит повторяющийся ID Discord."],
    "Die Bezeichnung muss höchstens 80 Zeichen lang sein.": ["Die Bezeichnung muss höchstens 80 Zeichen lang sein.", "The label must be at most 80 characters.", "Название должно содержать не более 80 символов."],
    "Die gespeicherten Server-Zugriffe sind ungültig.": ["Die gespeicherten Server-Zugriffe sind ungültig.", "The saved server access list is invalid.", "Сохранённый список доступа к серверам недействителен."],
    "Invalid private translation access list.": ["Die gespeicherten Privatnachrichten-Zugriffe sind ungültig.", "The saved private-chat translation access list is invalid.", "Сохранённый список доступа к переводу личных сообщений недействителен."],
    "Discord user not found.": ["Discord-Benutzer nicht gefunden.", "Discord user not found.", "Пользователь Discord не найден."],
    "Discord is rate limiting user lookups. Please try again later.": ["Discord begrenzt derzeit Benutzerabfragen. Bitte versuche es später erneut.", "Discord is rate limiting user lookups. Please try again later.", "Discord ограничивает поиск пользователей. Повторите попытку позже."],
    "Could not look up the Discord user. Please try again later.": ["Discord-Benutzer konnte nicht geladen werden. Bitte versuche es später erneut.", "Could not look up the Discord user. Please try again later.", "Не удалось найти пользователя Discord. Повторите попытку позже."],
    "Discord returned an invalid user response.": ["Discord hat ungültige Benutzerdaten zurückgegeben.", "Discord returned an invalid user response.", "Discord вернул недопустимые данные пользователя."],
    "Die gespeicherte Channel-Konfiguration ist ungültig.": ["Die gespeicherte Channel-Konfiguration ist ungültig.", "The saved channel configuration is invalid.", "Сохранённая конфигурация каналов недействительна."],
    "Ungültige Channel-Konfiguration.": ["Ungültige Channel-Konfiguration.", "Invalid channel configuration.", "Недействительная конфигурация каналов."],
    "Ungültige Server-Konfiguration.": ["Ungültige Server-Konfiguration.", "Invalid server configuration.", "Недействительная конфигурация сервера."],
    "Ungültige Einstellungen.": ["Ungültige Einstellungen.", "Invalid settings.", "Недействительные настройки."],
    "Ungültige Channel-Einstellungen.": ["Ungültige Channel-Einstellungen.", "Invalid channel settings.", "Недействительные настройки канала."],
    "Ungültiges Glossar.": ["Ungültiges Glossar.", "Invalid glossary.", "Недействительный глоссарий."],
    "Ungültige Anfrage.": ["Ungültige Anfrage.", "Invalid request.", "Недействительный запрос."],
    "Ungültige Anfragelänge.": ["Ungültige Anfragelänge.", "Invalid request length.", "Недопустимый размер запроса."],
    "Ungültige Channel-Gruppen.": ["Ungültige Channel-Gruppen.", "Invalid channel groups.", "Недействительные группы каналов."],
    "Ungültige Einzelübersetzungen.": ["Ungültige Einzelübersetzungen.", "Invalid single-channel translations.", "Недействительные настройки перевода в одном канале."],
    "Ungültige Einzelübersetzung.": ["Ungültige Einzelübersetzung.", "Invalid single-channel translation.", "Недействительная настройка перевода в одном канале."],
    "Wähle einen Channel und zwei verschiedene Sprachen.": ["Wähle einen Channel und zwei verschiedene Sprachen.", "Choose a channel and two different languages.", "Выберите канал и два разных языка."],
    "Wähle zwei verschiedene Sprachen für die Einzelübersetzung.": ["Wähle zwei verschiedene Sprachen für die Einzelübersetzung.", "Choose two different languages for the single-channel translation.", "Выберите два разных языка для перевода в одном канале."],
    "Wähle einen Channel und zwei bis fünf verschiedene Sprachen.": ["Wähle einen Channel und zwei bis fünf verschiedene Sprachen.", "Choose a channel and two to five different languages.", "Выберите канал и от двух до пяти разных языков."],
    "Wähle verschiedene Sprachen für die Einzelübersetzung.": ["Wähle verschiedene Sprachen für die Einzelübersetzung.", "Choose distinct languages for the single-channel translation.", "Выберите разные языки для перевода в одном канале."],
    "Jeder Channel darf nur einmal für Einzelübersetzungen verwendet werden.": ["Jeder Channel darf nur einmal für Einzelübersetzungen verwendet werden.", "Each channel can be used only once for single-channel translation.", "Каждый канал можно использовать для перевода только один раз."],
    "Ein Channel kann nur in einer Gruppe oder Einzelübersetzung verwendet werden.": ["Ein Channel kann nur in einer Gruppe oder Einzelübersetzung verwendet werden.", "A channel can belong to a group or a single-channel translation, but not both.", "Канал может принадлежать группе или использоваться для перевода в одном канале, но не одновременно."],
    "Ungültiger Gruppenname.": ["Ungültiger Gruppenname.", "Invalid group name.", "Недопустимое название группы."],
    "Ungültige Channel-Liste.": ["Ungültige Channel-Liste.", "Invalid channel list.", "Недействительный список каналов."],
    "Ungültiger Channel.": ["Ungültiger Channel.", "Invalid channel.", "Недействительный канал."],
    "Ungültige Channel-ID oder Sprache.": ["Ungültige Channel-ID oder Sprache.", "Invalid channel ID or language.", "Недопустимый ID канала или язык."],
    "Channel-ID und Sprache müssen zusammen gesetzt sein.": ["Channel-ID und Sprache müssen zusammen gesetzt sein.", "Channel ID and language must both be set.", "Необходимо указать ID канала и язык."],
    "Jede Gruppe benötigt mindestens zwei Channels.": ["Jede Gruppe benötigt mindestens zwei Channels.", "Each group needs at least two channels.", "В каждой группе должно быть не менее двух каналов."],
    "Mindestens eine Gruppe ist erforderlich.": ["Mindestens eine Gruppe ist erforderlich.", "At least one group is required.", "Необходима хотя бы одна группа."],
    "Alle Channels müssen auf diesem Server sichtbar sein.": ["Alle Channels müssen auf diesem Server sichtbar sein.", "All channels must be visible on this server.", "Все каналы должны быть видимы на этом сервере."],
    "Translation group names must start with a letter and contain only letters, numbers, or underscores.": ["Gruppennamen müssen mit einem Buchstaben beginnen und dürfen nur ASCII-Buchstaben, Zahlen und Unterstriche enthalten.", "Group names must start with a letter and contain only ASCII letters, numbers, and underscores.", "Название группы должно начинаться с латинской буквы и содержать только латинские буквы, цифры и подчёркивания."],
    "Group names must be unique.": ["Gruppennamen dürfen nicht doppelt vorkommen.", "Group names must be unique.", "Названия групп должны быть уникальными."],
    "Each channel ID must belong to only one translation group.": ["Jeder Channel darf nur einer Übersetzungsgruppe angehören.", "Each channel can belong to only one translation group.", "Каждый канал может принадлежать только одной группе перевода."],
    "Each configured channel must have a unique channel ID.": ["Jeder konfigurierte Channel muss eine eindeutige ID haben.", "Each configured channel must have a unique ID.", "Каждый настроенный канал должен иметь уникальный ID."],
    "Die Discord-Verbindung wurde vorzeitig beendet.": ["Die Discord-Verbindung wurde vorzeitig beendet.", "The Discord connection closed prematurely.", "Соединение с Discord преждевременно закрыто."],
    "Zeitüberschreitung beim Laden der Discord-Channels.": ["Zeitüberschreitung beim Laden der Discord-Channels.", "Timed out while loading Discord channels.", "Истекло время загрузки каналов Discord."],
    "Das Discord-Botkonto konnte nicht geladen werden.": ["Das Discord-Botkonto konnte nicht geladen werden.", "Could not load the Discord bot account.", "Не удалось загрузить учётную запись бота Discord."],
    "Discord Bot Token ungültig.": ["Discord Bot Token ungültig.", "Invalid Discord bot token.", "Недействительный токен бота Discord."],
    "Discord-Verbindung fehlgeschlagen. Bitte Token und Netzwerk prüfen.": ["Discord-Verbindung fehlgeschlagen. Bitte Token und Netzwerk prüfen.", "Discord connection failed. Check the token and network.", "Не удалось подключиться к Discord. Проверьте токен и сеть."],
    "Bitte DISCORD_BOT_TOKEN in der .env setzen.": ["Bitte DISCORD_BOT_TOKEN in der .env setzen.", "Set DISCORD_BOT_TOKEN in .env.", "Укажите DISCORD_BOT_TOKEN в .env."],
    "Einstellungen konnten nicht gespeichert werden.": ["Einstellungen konnten nicht gespeichert werden.", "Could not save settings.", "Не удалось сохранить настройки."],
    "Website-Zugriffe konnten nicht gespeichert werden.": ["Website-Zugriffe konnten nicht gespeichert werden.", "Could not save website access.", "Не удалось сохранить доступ к сайту."],
    "Nicht gefunden.": ["Nicht gefunden.", "Not found.", "Не найдено."],
  };
  const locales = ["de", "en", "ru"];
  const storageKey = "discord-translator-ui-language";
  let saved = "";
  try { saved = localStorage.getItem(storageKey) || ""; }
  catch (error) { console.warn("Website language preference could not be read.", error); }
  const browser = (navigator.language || "de").split("-")[0].toLowerCase();
  let current = locales.includes(saved) ? saved : (locales.includes(browser) ? browser : "de");

  function t(key, values = {}) {
    const text = texts[key][locales.indexOf(current)];
    return text.replace(/\{(\w+)\}/g, (match, name) => Object.prototype.hasOwnProperty.call(values, name) ? String(values[name]) : match);
  }
  function translateError(message) {
    const variants = errors[message];
    if (variants) return variants[locales.indexOf(current)];
    const server = message.match(/^Discord-Server (.+) ist derzeit nicht verfügbar\.$/);
    if (server) return [
      `Discord-Server ${server[1]} ist derzeit nicht verfügbar.`,
      `Discord server ${server[1]} is currently unavailable.`,
      `Сервер Discord ${server[1]} сейчас недоступен.`,
    ][locales.indexOf(current)];
    const invalidChannel = message.match(/^(.+) must be (?:set to a|a positive) Discord channel ID\.$/);
    if (invalidChannel) return [
      `${invalidChannel[1]} benötigt eine gültige Discord-Channel-ID.`,
      `${invalidChannel[1]} requires a valid Discord channel ID.`,
      `Для ${invalidChannel[1]} требуется корректный ID канала Discord.`,
    ][locales.indexOf(current)];
    return message;
  }
  function updateElement(element) {
    const values = element.dataset.i18nValues ? JSON.parse(element.dataset.i18nValues) : {};
    if (element.dataset.i18n) element.textContent = t(element.dataset.i18n, values);
    if (element.dataset.i18nPlaceholder) element.placeholder = t(element.dataset.i18nPlaceholder, values);
    if (element.dataset.i18nAriaLabel) element.setAttribute("aria-label", t(element.dataset.i18nAriaLabel, values));
    if (element.dataset.serverError) element.textContent = translateError(element.dataset.serverError);
  }
  function apply() {
    document.documentElement.lang = current;
    document.querySelectorAll("[data-i18n], [data-i18n-placeholder], [data-i18n-aria-label], [data-server-error]")
      .forEach(updateElement);
    document.querySelectorAll("[data-language-selector]").forEach(select => { select.value = current; });
    document.dispatchEvent(new CustomEvent("translator-language-change"));
  }
  function clear(element) {
    delete element.dataset.i18n;
    delete element.dataset.i18nValues;
    delete element.dataset.serverError;
    element.textContent = "";
  }
  function message(element, key, values = {}) {
    clear(element);
    element.dataset.i18n = key;
    element.dataset.i18nValues = JSON.stringify(values);
    updateElement(element);
  }
  function error(element, value) {
    clear(element);
    element.dataset.serverError = value;
    updateElement(element);
  }
  window.translatorI18n = {t, apply, updateElement, message, error, clear, get language() { return current; }};
  document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("[data-language-selector]").forEach(select => {
      select.addEventListener("change", () => {
        if (!locales.includes(select.value)) return;
        current = select.value;
        try { localStorage.setItem(storageKey, current); }
        catch (error) { console.warn("Website language preference could not be saved.", error); }
        apply();
      });
    });
    apply();
  });
})();
