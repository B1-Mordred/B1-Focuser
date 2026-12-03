# Firmware-Download und Update am SV48P

Diese Anleitung gilt für den ESP32-C3 mit **nativem USB**, 28BYJ-48 (5 V)
und ULN2003. FQBN: `esp32:esp32:esp32c3:CDCOnBoot=cdc`.
Ein Board mit USB-UART-Brücke oder abweichender Flash-/Partitionskonfiguration
benötigt eine gesonderte Prüfung.

## 1. Das richtige Paket herunterladen

Im Repository **Actions → Compile firmware** einen erfolgreichen Lauf des
gewünschten **main-Commits** öffnen. Unter **Artifacts**
`B1-Focuser-esp32c3-<vollständige Commit-ID>` herunterladen und entpacken.
Die Aufbewahrungszeit beträgt 90 Tage, soweit die Repository-Richtlinie dies
zulässt. Ein GitHub-Login kann erforderlich sein. Alte Läufe ohne Upload-Schritt
liefern auch bei erneutem Ausführen kein Paket; nach Übernahme der Änderung
einen neuen Lauf starten, beispielsweise über **Run workflow**.

PR-Artefakte können einen temporären Merge-Commit enthalten. Für das Gerät einen
geprüften main-Lauf auswählen. `build-info.json` muss die erwartete Commit-ID,
FQBN und `source_dirty: false` enthalten. Es dokumentiert auch die tatsächlich
installierten Werkzeug-/Bibliotheksversionen sowie den CI-Lauf.

| Datei | Adresse | Zweck |
| --- | --- | --- |
| `B1-Focuser.ino.bootloader.bin` | `0x0000` | ESP32-C3-Bootloader |
| `B1-Focuser.ino.partitions.bin` | `0x8000` | Partitionstabelle |
| `boot_app0.bin` | `0xe000` | Initialisierung der OTA-Auswahl |
| `B1-Focuser.ino.bin` | `0x10000` | Fokussierer-Anwendung |
| `flash_args` | — | Vom gepinnten ESP32-Core erzeugte Einstellungen/Adressen |
| `SHA256SUMS` | — | SHA-256 aller übrigen Paketdateien einschließlich Anleitung |

Das Paket enthält absichtlich kein zusammengeführtes `.merged.bin`. Eine solche
Datei enthält auch Füllbytes zwischen den Images und würde beim Schreiben ab
Adresse 0 den NVS-Bereich mit den bisherigen Positionsdaten überschreiben.

Im entpackten Paket prüfen (Linux):

```bash
sha256sum -c SHA256SUMS
```

Windows PowerShell, im entpackten Paket:

```powershell
Get-Content .\SHA256SUMS | ForEach-Object {
    $expected, $file = $_ -split '  ', 2
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $expected) {
        throw "SHA-256 stimmt nicht: $file"
    }
}
```

Bei fehlender Datei oder Prüfsummenfehler abbrechen. Prüfsummen erkennen
Beschädigungen; die Vertrauensgrundlage bleibt der ausgewählte Repository-Lauf.

## 2. Position und Mechanik sichern

1. Autofokus/Bewegung beenden, Handschalter in Mittelstellung stellen und mindestens
   **fünf Sekunden im Stillstand** warten, damit die Firmware speichern kann.
2. Position, Halb-/Vollschrittmodus, Geschwindigkeit, INDI-Grenzen, Backlash und
   physische Auszugstellung notieren; Ekos-Profil sichern. Die Koordinaten hängen
   vom Schrittmodus ab. Bei Bedarf bei 9600 Baud einzeln `:GI#` (soll `00#`
   liefern), `:GP#`, `:GH#` und `:GD#` abfragen. `FF#` bei GH bedeutet Halbschritt,
   `00#` Vollschritt. Zahlen des Protokolls sind hexadezimal, INDI zeigt dezimal.
   Vor Terminalzugriff INDI trennen; Öffnen des Ports kann das Board zurücksetzen.
3. Kamera und Auszug mechanisch gegen Absacken sichern. Nach etwa zwölf Sekunden
   Stillstand gibt es kein Motorhaltemoment. Die Position während des Updates
   nicht durch Handdrehen, Schlupf oder Abkoppeln verändern.
4. INDI/Ekos und alle seriellen Terminals schließen. Vor Änderungen an der
   Verkabelung alle Versorgungen trennen. Für Sicherung/Flash nur den ESP32 per USB
   versorgen; die separate 5-V-Motorversorgung bleibt aus. Den Motor nicht unter
   Spannung abstecken.

Die Firmware speichert `focuser/pos` und `focuser/half` getrennt in Preferences/NVS.
Stromausfall kann alte oder inkonsistente Werte hinterlassen; Geschwindigkeit wird
nicht gespeichert. Ein Flash-Backup ersetzt daher nicht die schriftliche Referenz.

## 3. Vollständiges Flash-Backup und Partitionsvergleich

Python mit esptool installieren, z. B. in einer separaten virtuellen Umgebung.
Die folgenden Befehle verwenden die Syntax von esptool **5.3.1**:

```text
python -m pip install esptool==5.3.1
python -m esptool version
python -m esptool --chip esp32c3 --port COM5 flash-id
python -m esptool --chip esp32c3 --port COM5 read-flash 0 ALL focuser-before-update.bin
```

`COM5` durch den eindeutig identifizierten Port ersetzen; unter Linux z. B.
`/dev/ttyACM0`, gegebenenfalls `python3` statt `python`. Ein separates
Backup-Verzeichnis oder ein eindeutiger Dateiname verhindert Überschreiben alter
Sicherungen. Falls nötig BOOT halten, RESET kurz drücken, BOOT loslassen;
anschließend den Port erneut prüfen. Kein `erase-flash`, `--erase-all` oder `--force`.

Das Standardpaket ist für **4 MB Flash** konfiguriert. Bei anderer Größe oder
abweichender Hardware zunächst die Boardkonfiguration prüfen. Backup-Erfolg und
Dateigröße gegen die erkannte Flashgröße prüfen; bei 4 MB sind das 4.194.304 Bytes.
Zusätzlich einen SHA-256-Hash der Sicherung aufbewahren:

```powershell
Get-FileHash .\focuser-before-update.bin -Algorithm SHA256
```

Unter Linux: `sha256sum focuser-before-update.bin`. Backup und notierte Referenz
außerhalb des Download-Pakets sichern. Die Sicherung enthält Firmware und NVS.

Vor dem Schreiben muss die vorhandene Partitionstabelle zur neuen passen.
Mit Backup und Paketdateien im aktuellen Verzeichnis prüfen:

```text
python -c "from pathlib import Path; b=Path('focuser-before-update.bin').read_bytes(); p=Path('B1-Focuser.ino.partitions.bin').read_bytes(); ok=len(b)==4194304 and b[0x8000:0x8000+len(p)]==p; print('OK: Partitionstabelle unveraendert' if ok else 'STOP: Backupgroesse oder Partitionstabelle abweichend'); raise SystemExit(0 if ok else 1)"
```

Bei `STOP` **nicht fortfahren**: zuerst den alten Aufbau klären und eine gezielte
Migration planen. Ein neues Partitionslayout könnte bisherige Positionsdaten
unzugänglich machen oder überschreiben. Der Paketbau prüft NVS bei
`0x9000..0xdfff`; er kann die Partitionierung deines angeschlossenen Boards
nicht kennen.

## 4. Update schreiben – erst nach bewusster Freigabe am Gerät

Nach erfolgreicher Sicherung, Prüfsummen- und Partitionsprüfung im Paketverzeichnis
ausführen; Motorversorgung weiterhin aus:

```text
python -m esptool --chip esp32c3 --port COM5 --baud 460800 write-flash @flash_args
```

In PowerShell `@flash_args` quotieren, damit PowerShell es nicht als Splatting liest:

```powershell
python -m esptool --chip esp32c3 --port COM5 --baud 460800 write-flash '@flash_args'
```

Esptool prüft die geschriebenen Daten. Bei Verbindungsproblemen Port/BOOT-Modus
prüfen und gegebenenfalls 115200 Baud verwenden. Keine Schutzprüfung mit `--force`
übergehen. Die einzelnen Images lassen den NVS-Bereich beim hier geprüften Layout
frei. Danach Board neu starten, falls es nicht selbst in die Anwendung startet.

## 5. Kontrolle vor dem ersten Motorlauf

1. Mit ausgeschalteter Motorversorgung `:GI#`, `:GP#` und `:GH#` gegen die Notizen
   prüfen. `:GV#` liefert weiterhin `10#` und identifiziert **nicht** den Commit.
   Commit-ID des geflashten Pakets deshalb im Geräteprotokoll notieren.
2. Bei abweichendem Modus oder Zähler keine Bewegung starten. Eine Sync-Korrektur
   ist nur zulässig, wenn die physische Position unverändert und sicher bekannt
   ist: zuerst den ursprünglichen Schrittmodus wählen, dann mit INDI Sync den
   notierten Wert setzen. Sync bewegt nicht und findet keine Referenz. Bei
   unbekannter Position neu kalibrieren, keine alten Koordinaten blind übernehmen.
3. Geschwindigkeit, Grenzwerte und Backlash prüfen. Fünf Sekunden warten und
   nach einem weiteren Reset die Persistenz von Position/Modus kontrollieren.
4. Spannungsfrei für den Betrieb vorbereiten, dann Motorversorgung einschalten.
   Weit weg von den Endlagen einen kleinen beobachteten Testweg, etwa 20 Schritte,
   und die Rückbewegung ausführen. Richtung, Schlupf und Halt unter Kameralast prüfen.
5. Für den normalen Betrieb bei Halbschritt bleiben. Ein Wechsel zu Halbschritt
   aus einer bisherigen Vollschrittkonfiguration erfordert angepasste Koordinaten,
   Grenzen und Backlash; nicht einfach Werte im anderen Maßstab übernehmen.

Es gibt **keine Endschalter, kein physisches Homing, keinen Encoder und keine
firmwareseitige maximale Verfahrgrenze**. `PH` fährt lediglich zur logischen Null.
Abort bremst ab und ist kein sofortiger Notstopp. Der gemergte Fix verhindert die
Ausführung eines nur mit SN vorgemerkten Ziels durch einen Moduswechsel; Rundung
ungerader Halbschrittwerte und elektrische Phasensprünge bleiben bestehen.
Siehe [bekannte Einschränkungen](known-issues.md) und [Kalibrierung](usage.md).

## Rückkehr zur vorherigen Firmware

Bei einem Fehler Motorversorgung ausgeschaltet lassen und zunächst Port, Paket
und Referenz prüfen. Ein vollständiges Backup kann auf **dasselbe Board**
zurückgeschrieben werden, nachdem seine Integrität und Herkunft geprüft wurden.
Dies überschreibt sämtliche Flashdaten einschließlich NVS und stellt den alten
Softwarestand mit dessen bekannten Fehlern wieder her. Kein pauschales Löschen
und kein Rückspielen auf ein anderes Gerät. Danach erneut Position/Modus und die
physische Referenz prüfen; zwischenzeitliche Bewegung wird nicht rückgängig gemacht.

## Nachbaubarkeit und Grenzen

CI pinnt Arduino CLI 1.2.2, ESP32-Core 3.3.12, AccelStepper 1.64 sowie die verwendeten
Actions auf Commit-IDs und verwendet Ubuntu 24.04. `build-info.json` erfasst die
aufgelösten Versionen und das Runner-Image. Für einen Nachbau den dort genannten
Quellcommit und die Werkzeuge aus [build.md](build.md) verwenden, danach:

```bash
./scripts/build.sh
bash scripts/test-host.sh
python3 -m unittest discover -s tests -p 'test_package_firmware.py' -v
python3 scripts/package-firmware.py
```

Ergebnis: `build/firmware-package/`. Ein lokal geänderter Quellbaum wird als
`source_dirty: true` markiert; CI verweigert dafür das Paket. Gepinnte Abhängigkeiten
und Herkunftsdaten machen den Build nachvollziehbar. Bitidentische Firmware über
unterschiedliche Runner, Buildpfade oder Zeitpunkte ist damit nicht zugesichert.
Ein erfolgreicher CI-Lauf ersetzt keine Prüfung an der Mechanik.

Referenzen: [esptool-Befehle](https://docs.espressif.com/projects/esptool/en/latest/esp32c3/esptool/basic-commands.html),
[Flash-Rezept des ESP32-Core 3.3.12](https://github.com/espressif/arduino-esp32/blob/3.3.12/platform.txt).
