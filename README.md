<p align="center">
  <img src="assets/logo.png" alt="PadelRadar Banner" width="720">
</p>

<p align="center">
  <a href="https://github.com/hacs/integration"><img src="https://img.shields.io/badge/HACS-Custom-41BDF5.svg?style=for-the-badge" alt="HACS Custom"></a>
  <a href="https://github.com/magicmarcko/ha-padelradar/releases"><img src="https://img.shields.io/github/v/release/magicmarcko/ha-padelradar?style=for-the-badge&color=10b981" alt="GitHub Release"></a>
  <a href="https://github.com/magicmarcko/ha-padelradar/actions/workflows/validate.yml"><img src="https://img.shields.io/github/actions/workflow/status/magicmarcko/ha-padelradar/validate.yml?branch=main&style=for-the-badge&label=CI" alt="CI Status"></a>
  <img src="https://img.shields.io/badge/Home%20Assistant-2026.3%2B-03A9F4?style=for-the-badge" alt="Home Assistant 2026.3+">
  <a href="LICENSE"><img src="https://img.shields.io/github/license/magicmarcko/ha-padelradar?style=for-the-badge" alt="MIT License"></a>
</p>

<p align="center">
  <a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=magicmarcko&repository=ha-padelradar&category=integration">
    <img src="https://my.home-assistant.io/badges/hacs_repository.svg" alt="Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.">
  </a>
</p>

---

**PadelRadar** ist eine deutschlandweit nutzbare **Home-Assistant-Integration**, die automatisch neue **Padel Open Matches** in deiner Umgebung überwacht und dich sofort per **Home Assistant App Push** oder **E-Mail** benachrichtigt – gefiltert nach deinem **Spiel-Level**, deinen **Wunschzeiten** und deiner **maximalen PKW-Anfahrtszeit**.

---

## Warum PadelRadar?

| Feature | PadelRadar |
| :--- | :--- |
| **Plattformen** | **Bookaball** (deutschlandweit, mehrere Accounts) + **Playtomic Companion-App Bridge** |
| **Umgebungsfilter** | **Max. PKW-Fahrzeit (Min.)** via OpenStreetMap/OSRM **ODER** **Luftlinien-Radius (km)** **ODER** **Beides** |
| **Ohne API-Key-Zwang** | Startpunkt direkt aus `zone.home`, Routing kostenlos über OSRM & Nominatim (lokal gecacht) |
| **Zeitplan** | Globales Zeitfenster **oder individuelle Uhrzeiten pro Wochentag** (`Mo–So`) |
| **Benachrichtigungen** | **App Push** (klickbarer Deep-Link ins Match) & **E-Mail** (HTML-Mail via SMTP oder HA-Notify) |
| **HACS & UI** | 100 % über die Home-Assistant-UI konfigurierbar, kein YAML nötig |

> **Warum PKW-Fahrzeit besser ist als reiner Luftlinien-Radius:**  
> Gerade in Regionen mit Flüssen oder Autobahnen (z. B. am Rhein oder in Großstädten) können **7 km Luftlinie** über 30 Minuten Stadtverkehr bedeuten, während **17 km über die Autobahn** in 14 Minuten erreichbar sind. Mit dem OSRM-Fahrzeitfilter bekommst du nur Matches, zu denen du auch wirklich schnell hinkommst.

---

## Unterstützte Plattformen in Deutschland

### 1. Bookaball (Direktabfrage)
- **Voreingestellte Anbieter:** *The Padellers Deutschland*, *Padel Area*, *Match Center (Filderstadt)*
- **Eigene URL:** Jede beliebige deutsche Bookaball-Subdomain (`https://<club>.bookaball.com`)
- **Multi-Account:** Du kannst mehrere PadelRadar-Einträge für verschiedene Bookaball-Anbieter parallel anlegen.

### 2. Playtomic Companion-App Bridge
Da Playtomic Open Matches nur noch in der nativen Smartphone-App ausspielt, nutzt PadelRadar den offiziellen **`*_last_notification`-Sensor** der Home Assistant Android Companion App:
1. Öffne in der **Home Assistant Android App**: *Einstellungen → Companion-App → Sensoren verwalten → Letzte Benachrichtigung* (`sensor.mein_smartphone_last_notification`) aktivieren.
2. Erlaube der Playtomic-App Push-Benachrichtigungen für neue Open Matches in deiner Region.
3. Wähle den Sensor in PadelRadar aus – PadelRadar filtert eingehende Playtomic-Hinweise automatisch nach deiner **Anfahrtszeit, deinem Level und deinen Uhrzeiten**, verhindert Doppelmeldungen über mehrere Handys und sendet passende Treffer als **E-Mail und/oder Push**.

---

## Installation

### Option 1: Über HACS (Empfohlen)
1. Klicke oben auf **Open in HACS** oder öffne in Home Assistant **HACS → Menü (⋮) → Benutzerdefinierte Repositories**.
2. URL: `https://github.com/magicmarcko/ha-padelradar` • Typ: **Integration**.
3. **PadelRadar** herunterladen und Home Assistant **neu starten**.

### Option 2: Manuell / Per Deploy-Skript
Kopiere `custom_components/padelradar` nach `/config/custom_components/padelradar` (oder nutze `.\deploy_to_ha.ps1 -TargetHost homeassistant.local -TargetUser root`) und starte Home Assistant **neu**.

---

## Einrichtung (4-Schritte-Assistent)

Öffne **Einstellungen → Geräte & Dienste → Integration hinzufügen → PadelRadar**:

1. **Plattformen verbinden:** Bookaball-Anbieter/Zugangsdaten eingeben und/oder Playtomic `*_last_notification`-Sensoren auswählen.
2. **Umgebung, Fahrzeit & Radius:** Startpunkt (`zone.home` oder eigene Koordinaten), Filtermodus (`Max. PKW-Fahrzeit`, `Max. Radius`, `Beides` oder `Manuell`), sowie Limits festlegen.
3. **Level, Wochentage & Uhrzeiten:** Spiel-Level (`0.0–7.0`, optional Auto-Sync mit Bookaball), Match-Typ, aktive Wochentage und globale oder tagesindividuelle Startzeiten (z. B. ab `19:30 Uhr`).
4. **Push & E-Mail:** Push-Ziele (`notify.mobile_app_*`) und/oder E-Mail (integriertes SMTP mit HTML-Mail oder bestehender HA-Notify-Dienst) konfigurieren.

> **Tipp für Gmail per SMTP:**  
> Server `smtp.gmail.com` • Port `587` • Verschlüsselung `starttls` • Passwort = ein **Google App-Passwort** (*Google-Konto → Sicherheit → 2-Faktor-Authentifizierung → App-Passwörter*).

Alle Einstellungen lassen sich jederzeit über **Konfigurieren** bei der Integration ändern.

---

## Entitäten & Events

| Entität | Typ | Beschreibung |
| :--- | :--- | :--- |
| `sensor.*_passende_open_matches` | Sensor | Anzahl passender Open Matches (Attribute: `matches`, `next_match`, `next_match_url`, `schedule_summary`) |
| `sensor.*_clubs_in_der_umgebung` | Diagnose-Sensor | Gefundene Padel-Clubs im konfigurierten Fahrzeit-/Radius-Limit inkl. Minuten & km |
| `sensor.*_alle_offenen_matches` | Diagnose-Sensor | Alle offenen Matches vor Anwendung der Zeit-/Level-/Entfernungsfilter |
| `binary_sensor.*_passendes_match_verfugbar` | Binary Sensor | `on`, sobald mindestens ein passendes Match gefunden wurde |
| `switch.*_benachrichtigungen_aktiv` | Switch | Benachrichtigungen direkt im Dashboard pausieren/fortsetzen |
| `button.*_jetzt_prufen` | Button | Sofortige Prüfung auslösen |
| `button.*_test_benachrichtigung_senden` | Button | Test-Push / Test-E-Mail senden |
| `button.*_gesehene_matches_zurucksetzen` | Button (Config) | Merkliste bereits gemeldeter Matches zurücksetzen |

**Event für eigene Automationen:** `padelradar_new_match` (enthält alle Match-Felder wie `provider`, `location_name`, `drive_minutes`, `start_time`, `level_range`, `join_url`).

---

## Lovelace Dashboard Beispiel (Markdown-Karte)

```yaml
type: markdown
title: 🎾 PadelRadar – Passende Open Matches
content: >
  {% set matches = state_attr('sensor.padelradar_passende_open_matches', 'matches') or [] %}
  {% if matches | length == 0 %}
  Aktuell keine passenden Open Matches gefunden.
  {% else %}
  {% for m in matches %}
  **{{ m.date }} • {{ m.start_time }}–{{ m.end_time }} Uhr** ({{ m.provider_label }})  
  📍 {{ m.location_name }} – {{ m.court }}{% if m.distance_label %} • 🚗 {{ m.distance_label }}{% endif %}  
  📊 Level {{ m.level_range }} • 👥 {{ m.open_spots }}/{{ m.max_spots }} frei • [Match öffnen]({{ m.join_url }})

  ---
  {% endfor %}
  {% endif %}
```

---

## Lizenz

Veröffentlicht unter der [MIT License](LICENSE).
