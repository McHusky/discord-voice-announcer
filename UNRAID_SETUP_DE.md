# VoiceAnnouncer (join + leave) – saubere Neuinstallation auf Unraid

Diese Anleitung richtet sich an die **Neuinstallation nach dem Löschen der bisherigen Voice-Announcer-Container**. Das neue Setup verwendet **einen Container** für **zwei unterschiedliche Discord-Bot-Identitäten**.

| Discord-Bot | Aufgabe | Token im Unraid-Template |
| --- | --- | --- |
| VoiceAnnouncer (join) | `Max joined the channel.` | `DISCORD_TOKEN_JOIN` |
| VoiceAnnouncer (leave) | `Max left the channel.` / `Max switched to channel Gaming.` / optional `Anna moved Max to channel Gaming.` | `DISCORD_TOKEN_LEAVE` |

Wenn Max **selbst** von Channel A nach Gaming wechselt, sagt der **Leave-Bot in A** `Max switched to channel Gaming.`, während der **Join-Bot in Gaming** `Max joined the channel.` sagt. Wenn Max Discord-Voice dagegen ganz verlässt, bleibt die Ansage `Max left the channel.`. Auch bei **privaten, eingeschränkten oder nicht überwachten Ziel-Channels** wird der tatsächliche Channel-Name angesagt. Voraussetzung ist, dass Discord dem Bot den Ziel-Channel im Voice-State-Event bereitstellt.

Der **Join-Bot beginnt die Voice-Verbindung sofort**, während er die TTS-Ansage parallel erzeugt. Er wartet nicht auf die Audit-Log-Pruefung des Leave-Bots. Wenn mehrere Join-Ansagen anstehen, bearbeitet er weiterhin seine eigene Warteschlange nacheinander. Beide Bots können gleichzeitig in **unterschiedlichen Channels** sprechen. Beim Befehl `/voiceannouncer-volume` treten beide für 90 Sekunden **demselben** Voice-Channel bei und spielen abwechselnd englische Testansagen, damit Nutzer die Lautstärke beider Bots individuell einstellen können.

## Schritt 1 – Discord-Bots prüfen

1. Im [Discord Developer Portal](https://discord.com/developers/applications) muss der bestehende Bot als **VoiceAnnouncer (join)** eingerichtet sein.
2. Die **zweite Anwendung** heißt **VoiceAnnouncer (leave)**. Beide benötigen unterschiedliche Bot-Tokens und müssen auf **demselben Server** installiert sein.
3. Für beide Bots: Guild Install, Scopes `bot` und `applications.commands`, Berechtigungen **Kanäle ansehen**, **Verbinden**, **Sprechen** (optional **Sprachaktivierung verwenden**).
4. **Für Moderator-Moves:** Gib **nur dem Leave-Bot** die serverweite Berechtigung **Audit-Log einsehen / View Audit Log** unter **Servereinstellungen → Rollen → VoiceAnnouncer (leave)**. **Administrator ist nicht nötig.** Du musst den Bot **nicht neu einladen**, wenn du seine bestehende Serverrolle bearbeitest. Eine Änderung der gewünschten Bot-Berechtigungen im **Developer Portal → Installation** verändert die bereits vorhandene Serverrolle nicht automatisch. Nach dem Speichern der Rolle den Unraid-Container neu starten. Ohne diese Berechtigung bleibt es bei der normalen Switch-Ansage.
5. Die privilegierten Intents **Presence**, **Server Members** und **Message Content** können ausgeschaltet bleiben.
6. Aktiviere in Discord den Entwicklermodus und kopiere die **Server-ID**.

**Wichtig:** Behalte die beiden Discord-Anwendungen. Nur die alten **Unraid-Docker-Container** sollen entfernt werden. Die Tokens niemals in GitHub oder in einem Chat veröffentlichen.

## Schritt 2 – Alte Container stoppen und entfernen

1. Öffne in Unraid den Bereich **Docker**.
2. Stoppe **alle bisherigen Voice-Announcer-Container** (Join und Leave).
3. Entferne die alten Container über die Unraid-Oberfläche. Die **Discord-Bots selbst werden dabei nicht gelöscht**.
4. Falls noch alte Unraid-Templates vorhanden sind, vermeide es, sie bei der Neuinstallation zu wählen. Du kannst sie nach Kontrolle unter `/boot/config/plugins/dockerMan/templates-user/` bereinigen.

Es darf später **kein zweiter Docker-Container mit einem der beiden Tokens** laufen.

## Schritt 3 – Vollständiges Repository auf GitHub aktualisieren

1. Entpacke das vollständige ZIP. Im Ordner `discord-voice-announcer/` liegen alle Repo-Dateien inklusive `.github`, `.gitignore` und `unraid-templates`.
2. Ersetze damit den Inhalt von [McHusky/discord-voice-announcer](https://github.com/McHusky/discord-voice-announcer). Die zwei alten Dateien `compose.paired.yaml` und `unraid-templates/discord-voice-announcer-leave.xml` gehören **nicht** mehr zur Neuinstallationsversion und sollten im bestehenden GitHub-Repository gelöscht werden.
3. Committe und pushe die Änderungen auf `main`. GitHub Actions testet den Code und baut das Docker-Image `ghcr.io/mchusky/discord-voice-announcer:latest`.
4. Unter **Actions** auf einen erfolgreichen Workflow **Test and publish Docker image to GHCR** achten.
5. Das GitHub-Container-Paket unter **Packages** auf **Public** stellen (oder GHCR-Zugangsdaten in Unraid einrichten).

**Erst weitermachen, wenn das neue GHCR-Image vorhanden ist.** Der GitHub-Code allein aktualisiert noch keinen Docker-Container.

## Schritt 4 – Unraid-Template herunterladen

Öffne ein Unraid-Terminal und führe aus:

```bash
mkdir -p /boot/config/plugins/dockerMan/templates-user
wget -O /boot/config/plugins/dockerMan/templates-user/discord-voice-announcer-template.xml \
  https://raw.githubusercontent.com/McHusky/discord-voice-announcer/main/unraid-templates/discord-voice-announcer.xml
```

Danach in **Docker → Add Container** im Auswahlmenü unter **User Templates** den Eintrag **discord-voice-announcer** auswählen.

Wenn du mehrere ähnliche Templates siehst, wähle ausdrücklich das neue mit **beiden** Token-Feldern. Bei der Installation legt Unraid eine eigene gespeicherte Konfiguration `my-discord-voice-announcer.xml` an. **Diese Datei später nicht erneut per wget überschreiben** (sie kann deine Tokens enthalten).

## Schritt 5 – Container konfigurieren

| Feld im Unraid-Template | Wert |
| --- | --- |
| `DISCORD_TOKEN_JOIN` | **Token des Join-Bots**, nicht der Leave-Token |
| `DISCORD_TOKEN_LEAVE` | **Token des Leave-Bots**, muss unterschiedlich sein |
| `GUILD_ID` | Deine Discord-Server-ID |
| `VOICE_CHANNEL_IDS` | Leer lassen = alle normalen Voice-Channels |
| `TTS_VOICE` | `en-US-JennyNeural` (weibliche englische Stimme) |
| `TTS_RATE` | `-5%` |
| `TTS_TIMEOUT_SECONDS` | `25` |
| `LOG_LEVEL` | `INFO` |

Die Rollen werden automatisch anhand von `DISCORD_TOKEN_JOIN` und `DISCORD_TOKEN_LEAVE` zugeordnet. Ein `ANNOUNCE_MODE`-Feld ist nicht erforderlich. Die Token-Felder sind maskiert. Der Container verwendet das Netzwerk **bridge** und benötigt **keine Ports**, **keine Datenbank** und **keinen Appdata-Pfad**. Falls Unraid eine zusätzliche Konfiguration anzeigt, lass die voreingestellten Werte stehen.

Klicke **Apply**, um das GHCR-Image herunterzuladen und den Container zu starten.

## Schritt 6 – Installation kontrollieren

1. Öffne in Unraid das Log des Containers `discord-voice-announcer`.
2. Du solltest innerhalb der Startmeldungen **zwei** Einträge für `mode=join` und `mode=leave` sehen. Beide Bots sollten in Discord **online** sein.
3. Betritt einen Voice-Channel: **VoiceAnnouncer (join)** sagt `Max joined the channel.`.
4. Verlasse einen Channel, in dem noch andere Menschen sind: **VoiceAnnouncer (leave)** sagt `Max left the channel.`.
5. Wechsle **selbst** von Channel A nach Gaming: Der Leave-Bot sagt **in A** `Max switched to channel Gaming.`, während der Join-Bot **in Gaming** `Max joined the channel.` sagt. Lass dich anschließend **einzeln durch eine andere Person** per Drag & Drop verschieben. Wenn Discord einen passenden, eindeutig zuordenbaren Audit-Log-Eintrag liefert, sagt der Leave-Bot z. B. `Anna moved Max to channel Gaming.`. Andernfalls bleibt es bei der bisherigen `switched`-Ansage. Auch bei privaten/nicht überwachten Ziel-Channels sagt der Leave-Bot den tatsächlichen Zielnamen an.
6. Führe im Text-Channel `/voiceannouncer-volume` aus, während du in einem Voice-Channel bist. Nach der Warteschlange kommen **beide Bots** gemeinsam für 90 Sekunden, spielen abwechselnd kurze Testansagen und verlassen den Channel anschließend wieder.

## Bestehenden Container aktualisieren (ohne Neuinstallation)

Für die optimierte Join-Latenz und die Moderator-Move-Ansage brauchst du **keine neuen Unraid-Variablen und keine XML-Änderung**. Du musst lediglich dem **Leave-Bot auf Discord** die Berechtigung **Audit-Log einsehen** geben. Aktualisiere nur die Repository-Dateien auf GitHub, warte auf ein erfolgreich gebautes GHCR-Image und führe in Unraid beim laufenden Container **Force Update** aus. Die bestehende `my-discord-voice-announcer.xml` mit den beiden Tokens bleibt erhalten. Das ursprüngliche Download-Template nicht erneut über die `my-`-Datei schreiben.

Für eine genaue Diagnose im Unraid-Terminal:

```bash
docker logs --tail 100 discord-voice-announcer
```

## Wenn etwas nicht funktioniert

- **Nur ein Bot online / Container stoppt:** Beide unterschiedlichen Tokens prüfen. Ein fehlender Leave-Token führt absichtlich zum Startabbruch mit erklärender Fehlermeldung.
- **Discord meldet Verbindungsprobleme:** Den alten Join- oder Leave-Container wirklich entfernen. Dasselbe Bot-Konto darf nicht doppelt mit Discord verbunden sein.
- **Keine Sprachausgabe:** Berechtigungen für beide Bot-Rollen im Voice-Channel prüfen; Discord und Edge TTS müssen vom Container aus erreichbar sein.
- **Beim Verschieben wird nur `switched` angesagt:** Prüfe **Audit-Log einsehen** bei der tatsächlichen Rolle des **Leave-Bots** auf deinem Server. Nach dem Neustart findest du im Log `Move audit preflight OK` oder eine konkrete Warnung. Die korrigierte Erkennung berücksichtigt verzögerte Einträge und aggregierte `MEMBER_MOVE`-Zähler, sofern sie einen früheren Zählerstand kennt. Discord übermittelt aber **keine zuverlässige ID der verschobenen Person**. Bei fehlenden/mehrdeutigen Einträgen bleibt der Bot bewusst bei `switched`, um keine falschen Personen zu nennen. Eine Move-Ansage kann wegen der Audit-Log-Abfrage einige Sekunden später als eine Join-Ansage kommen.
- **Slash-Command fehlt:** `applications.commands` bei der Join-App prüfen; unter **Servereinstellungen → Integrationen** kontrollieren. Die Anzeige im Bot-Profil wird von Discord gesteuert.
- **Zusätzliche Beitrittsgeräusche:** Diese sind Discord-eigene Sounds und lassen sich nicht per Bot unterdrücken.
- **Austritt der letzten Person:** Niemand kann eine Leave-Ansage hören, wenn kein Nutzer mehr im Channel ist.

**Datenschutz:** Die angesagten Discord-Anzeigenamen (inklusive der Namen von Moderatoren bei eindeutig zuordenbaren Verschiebungen) und bei einem Wechsel **auch die Namen privater bzw. eingeschränkter Ziel-Channels** werden für die Sprachsynthese an einen externen Microsoft-Sprachdienst übertragen. Personen im alten Channel können Ziel-Channel-Namen hören, die sie selbst nicht sehen dürfen. Das ist in diesem Setup bewusst so konfiguriert; informiere die Server-Mitglieder entsprechend. Es findet keine Aufnahme der Sprachgespräche statt.

### Moderator-Move-Fehlersuche (ohne Tokens anzuzeigen)

Nach einem Container-Neustart und einem **einzelnen** Drag-and-Drop-Test siehst du die Audit-Statusmeldungen mit:

```bash
docker logs --tail 200 discord-voice-announcer 2>&1 | grep -Ei 'Move audit|Moderator move|Forbidden|permission'
```

- `Move audit preflight OK` bedeutet, dass der Leave-Bot das Audit-Log abfragen konnte.
- `View Audit Log permission MISSING` oder `403 Forbidden` bedeutet: **Serverrolle des Leave-Bots** korrigieren und Container neu starten.
- `Moderator move matched` bedeutet: Ein passender Audit-Eintrag wurde gefunden.
- `Moderator move not identified` bedeutet: Kein belastbarer Treffer; deshalb wird weiterhin `switched` angesagt.

Im Discord-Server unter **Servereinstellungen → Audit-Log** kannst du prüfen, ob der betreffende Vorgang überhaupt als Verschiebung protokolliert wurde. Für einen hörbaren Test muss im **alten** Voice-Channel noch ein Zuhörer sein.
