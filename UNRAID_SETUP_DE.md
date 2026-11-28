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
2. Mit den Scopes **bot** und **applications.commands** sowie den Rechten **View Channels**, **Connect** und **Speak** einladen. Gegebenenfalls **Use Voice Activity** erteilen.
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

## Individuelle Lautstaerke / Stummschalten mit Slash-Command

Der Befehl **`/voiceannouncer-volume`** wird jetzt **global** registriert. Dadurch kann Discord ihn auch im **Bot-Profil unter Commands / Befehle** anzeigen. Er bleibt ausschliesslich auf dem in `GUILD_ID` konfigurierten Server nutzbar. Die alte servergebundene Registrierung wird beim Start automatisch entfernt, um doppelte Befehle zu vermeiden.

Mit **`/voiceannouncer-volume`** kannst du den Bot fuer **90 Sekunden** in deinem Voice-Channel halten, um ihn in Ruhe individuell leiser zu stellen oder zu muten:

1. Betritt einen normalen Voice-Channel, den der Bot ueberwacht.
2. Schreibe **`/voiceannouncer-volume`** in einen Textkanal auf demselben Discord-Server.
3. Der Bot tritt deinem Voice-Channel nach eventuell wartenden Ansagen bei und bleibt bis zu **90 Sekunden**.
4. Klicke im Voice-Channel per Rechtsklick auf **Discord Voice Announcer** und stelle die **Benutzerlautstaerke** ein (z. B. 30 %) oder waehle **Stummschalten**. Auf dem Handy das Bot-Profil lange gedrueckt halten; falls kein Mute vorhanden ist, auf 0 % stellen.
5. Etwa alle **20 Sekunden** spricht der Bot einen kurzen Testtext. Nach der Einstellzeit verlaesst er den Channel automatisch.

Die privaten Antworten des Bots sind nun vollstaendig auf **Englisch**. Die Startmeldung lautet:

> I'll join your voice channel for **90 seconds** after any pending announcements have finished. Right-click my name and adjust **User Volume** or select **Mute**. I'll play a short test announcement approximately every 20 seconds so you can check the volume. Your settings only affect what you hear, not other listeners.

Diese Einstellung betrifft nur **deine** Discord-Wiedergabe. Ein echter `/mute`- oder `/volume`-Befehl, der serverseitig nur eine einzelne Person stummschaltet, ist ueber die Discord-Bot-API nicht moeglich. Auch die nativen Discord-Bei- und Austrittssounds werden dadurch nicht unterdrueckt.

**Hinweise:** Pro Server kann nur eine Einstell-Session gleichzeitig laufen. Pro Nutzer gibt es eine **120-Sekunden-Sperre** zwischen Aufrufen. Waehrend der 90 Sekunden wartet der Bot mit anderen Ansagen, und Ansagen, die laenger als 45 Sekunden in der Warteschlange liegen, werden verworfen. Wenn du deinen Channel verlaesst, endet die Session vorzeitig.

Falls `/voiceannouncer-volume` nicht angezeigt wird, pruefe bei der Bot-Installation die Scopes **`bot`** und **`applications.commands`**, starte den Container neu und kontrolliere, ob `GUILD_ID` stimmt. Global registrierte Befehle koennen erst mit Verzoegerung im Bot-Profil sichtbar werden. Pruefe ausserdem **Use Application Commands** in den Serverrollen und eventuelle Regeln unter **Servereinstellungen > Integrationen**. Gegebenenfalls die Anwendung ueber **Installation** im Discord Developer Portal erneut autorisieren.

**Serverseitiges Stummschalten** ist nicht das Richtige, weil es alle Teilnehmer betrifft.

**Hinweise:** Eine Leave-Ansage im danach leeren Channel hoert niemand. Die Sprachsynthese nutzt den Microsoft-Edge-TTS-Onlinedienst: Anzeigenamen werden an diesen externen Dienst uebertragen, und die Funktion haengt von seiner Verfuegbarkeit ab.
