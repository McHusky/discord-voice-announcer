# Unraid-Schnellstart (Deutsch)

Dieses Projekt ist wie `discord-voice-tracker` aufgebaut: GitHub Actions baut bei jedem Push auf `main` das Docker-Image, GHCR stellt das Image bereit, und Unraid installiert den Bot ueber ein XML-Template.

**Wichtig:** Das neue GitHub-Repository und das Container-Image sind noch nicht automatisch online. Zuerst das Projekt auf GitHub hochladen.

## Schritt 1: GitHub

1. Neues Repository `McHusky/discord-voice-announcer` anlegen.
2. Alle Projektdateien inklusive `.github/workflows` nach `main` hochladen. Keine `.env` und keinen Bot-Token committen.
3. Unter **Actions** den erfolgreichen Workflow `Test and publish Docker image to GHCR` abwarten.
4. Unter **Packages** das GHCR-Paket `discord-voice-announcer` auf **Public** stellen.

Das Image heisst danach `ghcr.io/mchusky/discord-voice-announcer:latest`.

## Schritt 2: Discord

1. Discord Developer Portal oeffnen, Bot erstellen und Token kopieren.
2. Mit den Rechten **View Channels**, **Connect** und **Speak** einladen. Gegebenenfalls **Use Voice Activity** erteilen.
3. In Discord den Developer Mode einschalten und die **Server-ID** kopieren.
4. Es sind keine privilegierten Intents (Message Content, Server Members, Presence) erforderlich.

## Schritt 3: Unraid

Im Unraid-Terminal eingeben:

```bash
mkdir -p /boot/config/plugins/dockerMan/templates-user
wget -O /boot/config/plugins/dockerMan/templates-user/discord-voice-announcer.xml \
  https://raw.githubusercontent.com/McHusky/discord-voice-announcer/main/unraid-templates/discord-voice-announcer.xml
```

Danach **Docker > Add Container**, das Template `discord-voice-announcer` auswaehlen und setzen:

- `DISCORD_TOKEN`: Dein Discord-Bot-Token (maskiertes Feld).
- `GUILD_ID`: Die Discord-Server-ID.
- `VOICE_CHANNEL_IDS`: Leer fuer alle normalen Voice-Channels; sonst IDs durch Komma trennen.
- `ANNOUNCE_LEAVES`: `true` fuer Beitritt und Austritt.
- `TTS_VOICE`: `en-US-JennyNeural` (weibliche englische Stimme).
- `TTS_RATE`: `-5%` (etwas langsamer).

**Apply** klicken. Der Bot braucht keine Portfreigabe, kein appdata-Verzeichnis und keinen zusaetzlichen Server.

## Schritt 4: Testen

Einen normalen Voice-Channel betreten: Der Bot verbindet sich, sagt `Max joined the channel.` und verlaesst ihn wieder. Beim Verlassen spielt er entsprechend `Max left the channel.` ab.

Die normale Docker-Logspeicherung ist aus Datenschutzgruenden deaktiviert (wie beim Voice Tracker). Falls es Probleme gibt, in der erweiterten Container-Konfiguration `--log-driver=none` voruebergehend aus `Extra Parameters` entfernen und neu erstellen, danach `docker logs -f discord-voice-announcer` pruefen.

**Hinweise:** Eine Leave-Ansage im danach leeren Channel hoert niemand. Die Sprachsynthese nutzt den Microsoft-Edge-TTS-Onlinedienst: Anzeigenamen werden an diesen externen Dienst uebertragen, und die Funktion haengt von seiner Verfuegbarkeit ab.
