# dicom-fhir-resilient-bridge

[![CI](https://github.com/xxxn3m3s1sxxx/dicom-fhir-resilient-bridge/actions/workflows/test.yml/badge.svg)](https://github.com/xxxn3m3s1sxxx/dicom-fhir-resilient-bridge/actions/workflows/test.yml)

**Prototyp: resiliente DICOM-to-FHIR Integrations-Pipeline (Demo)**
Domain: Medizininformatik / E-Health Interoperabilität

> **Hinweis (kein Klinikeinsatz):** Dieses Repository ist ein Architektur-/Demo-Prototyp. Es ist **nicht** als zertifiziertes Medizinprodukt validiert und ohne angebundene Klinik-Infrastruktur (Auth/OAuth, TLS, Persistenz, Monitoring, Betriebskonzept) **nicht** für den produktiven 24/7-Einsatz geeignet.

## Executive Summary

Architektur-Prototyp für eine DICOM-zu-FHIR-Brücke. Die Pipeline liest DICOM-Dateien, anonymisiert ausgewählte PII-Felder, erzeugt daraus FHIR-R4-`ImagingStudy`-Ressourcen und kann sie an einen lokalen FHIR-Stub-Server senden. Der Fokus liegt auf Resilienz-Mustern (Circuit Breaker, Dead Letter Queue, Retry) unter simulierten Fehler-/Lastszenarien.

Kern-Resilienz-Logik (Circuit Breaker, Dead Letter Queue, Exponential Backoff Retry, Thread-Safety) ist im Prototyp implementiert und automatisiert geprüft (siehe Qualitätssicherung).

## System-Architektur & Design

**Resilience-by-Design.** Modularer Aufbau entkoppelt Ingestion von Inferenz und Daten-Publikation.

```
Filesystem → [Watcher] → Validation → Anonymization → AI Inference → FHIR R4 → [lokaler FHIR-Stub-Server]
                              ↓                            ↓              ↓
                           Dead Letter Queue         Circuit Breaker   REST POST
```

```mermaid
graph TB
    subgraph Ingestion
        A[(DICOM Source)] --> B[Directory Watcher]
    end
    subgraph Pipeline
        B --> C[Validation]
        C --> D[Anonymization<br/>PS3.15 Baseline]
        D --> E[AI Inference<br/>simulated]
        E --> F[FHIR R4 Builder]
    end
    subgraph Resilience
        C -.->|corrupt| G[Dead Letter Queue]
        E -.->|timeout| H[Circuit Breaker]
        H -.->|retry| E
        F -.->|failure| G
    end
    subgraph Interoperability
        F --> I[[FHIR Server Stub]]
        F --> J[FHIR Server<br/>external]
    end
    G --> K[Isolated Storage<br/>UUID-suffixed JSON]
    style H fill:#ff6b6b,stroke:#333,color:#fff
    style G fill:#ffd43b,stroke:#333
    style I fill:#69db7c,stroke:#333
```

- **Ingestion:** Watchdog-basierte Überwachung von Dateisystemen (drag & drop)
- **Pipeline-Logik:** Validierung → PII-Anonymisierung (PS3.15 Baseline) → KI-Inferenz (simuliert) → FHIR-Generierung
- **Interoperabilität:** DICOM → FHIR R4 `ImagingStudy` (normierte REST-Ressource)
- **Service-Orientierung:** Integrierter FHIR-Server-Stub (zero-dependency, HTTP)

## Kernfeatures & Resilienz-Protokolle

| Pattern | Beschreibung |
|---|---|
| **Circuit Breaker** | Isoliert fehlerhafte Module autonom (CLOSED → OPEN → HALF_OPEN). Bei KI-Timeouts bleibt FHIR-Export erhalten. |
| **Exponential Backoff** | 2^attempt s Wartezeit vor Wiederholung, verhindert Lastspitzen bei Wiederherstellung. |
| **Dead Letter Queue** | UUID-suffigierte Isolation korrupter Datensätze. Pipeline blockiert nicht. |
| **Thread-Safety** | Getestet mit 100 parallelen Failures, 30 parallelen Pipeline-Durchläufen. |
| **PII-Anonymisierung** | PatientName/ID/BirthDate, InstitutionName → ANON-Pseudonyme (PS3.15 Baseline) |

## Qualitätssicherung

- **54 pytest-Tests** lokal/gruen gemessen (frischer Clone/Temp-venv, 2027-01-02, Python 3.14, pytest 9.2.0; `pytest --collect-only -q` / `pytest -q -W default -p no:cacheprovider`, Exit-Code 0).
- **67 + 67 Bug-Hunt-Checks** (`tests/test_bughunt.py`, `tests/test_bughunt_r2.py`, standalone Check-Skripte) lokal/grün (je Exit-Code 0).
- **CI (`.github/workflows/test.yml`)** läuft auf Python 3.10-3.13 (ubuntu-latest) aus: `pytest tests/test_pipeline.py tests/test_fhir.py tests/test_fhir_client.py tests/test_fhir_server.py tests/test_watcher.py -v` (40 Tests) plus `python -c "import tests.test_bughunt"` und `python -c "import tests.test_bughunt_r2"`.
- Edge-Case-Coverage (laut Tests/Checks): Path-Traversal, Encoding-Fehler, Timeouts, Parallelität, leere Datasets, Korruption, Unicode-Filenames, DLQ-Kollisionen.

## Quick Start

Lokale Demo ohne Docker (Python >= 3.10):

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
# Für lokale Entwicklung/Tests (pyproject): pip install -e ".[dev]"
python -m src demo --port 8899 --watch-dir ./incoming
```

Startet einen lokalen FHIR-Stub-Server + Directory-Watcher und generiert ein Demo-DICOM. Der Ablauf (File-Event → Validation → Anonymisierung → FHIR POST an den lokalen Stub) läuft lokal; Beenden mit `Ctrl+C`.

Nur die Oneshot-Demo (keine dauerhafte Watcher/Server-Session):

```bash
python -m src
```

### Betriebsmodi

| Befehl | Funktion |
|---|---|
| `python -m src` | Oneshot-Demo (4 Testszenarien, endet selbst) |
| `python -m src server` | Lokaler FHIR-Stub-Server (blockierend, Ctrl+C zum Stoppen) |
| `python -m src watch --watch-dir ./incoming` | Directory-Watcher + lokaler FHIR-Stub-Server (blockierend) |
| `python -m src demo --watch-dir ./incoming` | Demo: Watcher + lokaler FHIR-Stub-Server + Demo-DICOM (blockierend) |

## Production Readiness & Road-to-Production

Dieses Projekt ist ein **Architektur-Scaffold/Prototyp**. Die Kern-Resilienz-Muster sind implementiert und getestet; die peripheren Schichten (Auth, Persistence, Monitoring) sind bewusst als Demo/MVP ausgelegt.

| Bereich | Status | Anmerkung |
|---|---|---|
| **Resilienz (CB, DLQ, Retry)** | ✅ **im Code umgesetzt** | Circuit Breaker/DLQ/Retry implementiert; lokal durch pytest + Bug-Hunt-Skripte geprüft (siehe Qualitätssicherung) |
| **FHIR R4 Mapping (ImagingStudy)** | ✅ **im Code umgesetzt** | Erzeugt eine ImagingStudy-Ressource; Versand an lokalen Stub/konfigurierbaren HTTP-Endpunkt (kein zertifizierter Produktiv-FHIR-Server) |
| **PII-Anonymisierung (Baseline)** | ✅ **im Code umgesetzt** | Pseudonymisiert PatientName/ID/BirthDate/InstitutionName (PS3.15-Baseline-Auszug, kein vollständiges De-Identification-Profil) |
| **Thread-Safety** | ✅ **im Code geprüft** | Durch nebenläufige Tests/Bug-Hunt-Szenarien abgedeckt (keine Produktions-Lastgarantie) |
| **Transport Security (TLS)** | 🏗️ **MVP** | Aktuell HTTP (lokaler Stub); HTTPS nur über externe Infrastruktur/Reverse-Proxy |
| **Authentifizierung** | 🏗️ **MVP** | Kein OAuth/SMART-on-FHIR; Demo-Isolation, keine Zugriffskontrolle |
| **Daten-Persistenz** | 🏗️ **MVP** | In-Memory (Stub); für echte Persistenz DB-Adapter nötig |
| **Monitoring / Metriken** | 🏗️ **MVP** | Kein Prometheus/OTel; stdout-Logging vorhanden |
| **CI/CD** | 🏗️ **MVP** | Bereit für GitHub-Actions-Integration |
| **Deployment** | 🏗️ **MVP** | Standalone; Docker/K8s-Helm-Chart auf Roadmap |

### Architekten-Antwort auf "Ist das produktiv?"

> *"Die Kern-Resilienz-Logik (Circuit Breaker, DLQ, Retry) ist im Prototyp implementiert und automatisiert geprüft. Für einen realen Klinikeinsatz wären u. a. Auth/OAuth, TLS, Monitoring, persistente Speicherung, Betriebs-/Security-Härtung und eine medizinprodukt-/regulatorische Bewertung erforderlich. Die Code-Struktur trennt diese Schichten, ersetzt sie aber nicht."*

## Warum dieses Projekt?

Demonstrationsziel (Prototyp):
- Sicherheit (PII-Anonymisierung, Path-Traversal-Protection)
- Standardisierung (FHIR R4, DICOM)
- Ausfallsicherheit (Circuit Breaker, DLQ, Backoff, Thread-Safety)

Das Repository zeigt die Umsetzung dieser Muster im Code; es ist kein Nachweis für Produktions- oder Klinikreife.
