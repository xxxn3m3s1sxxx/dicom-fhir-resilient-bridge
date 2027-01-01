import sys
import time
import signal
import tempfile
import argparse
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.pipeline import HealthcareDICOMPipeline
from src.fhir import build_imaging_study, serialize as fhir_serialize
from src.fhir_client import FhirClient
from src.fhir_server import FhirServer
from src.watcher import DirectoryWatcher
import pydicom
import logging

logger = logging.getLogger("SABES_System_Architect")

TEMP_DIR = Path(tempfile.mkdtemp())


def _make_mock_dicom(output_path: Path) -> None:
    ds = pydicom.Dataset()
    ds.PatientID = "SABES-98321"
    ds.PatientName = "John Doe"
    ds.PatientBirthDate = "19800415"
    ds.StudyInstanceUID = "1.2.826.0.1.3680043.8.498.20260706120000"
    ds.SeriesInstanceUID = "1.2.826.0.1.3680043.8.498.20260706120001"
    ds.SOPInstanceUID = "1.2.826.0.1.3680043.8.498.20260706120002"
    ds.Modality = "MR"
    ds.StudyDate = "20260706"
    ds.StudyTime = "120000"
    ds.PixelData = b"\x00\x01"
    ds.BitsAllocated = 8
    ds.BitsStored = 8
    ds.HighBit = 7
    ds.PixelRepresentation = 0
    ds.Rows = 1
    ds.Columns = 1
    ds.SamplesPerPixel = 1
    ds.save_as(output_path, implicit_vr=True, little_endian=True)


def _generate_corrupt_dicom(output_path: Path) -> None:
    output_path.write_bytes(b"\x00\x00\x00\x00")


def run_oneshot() -> None:
    fhir_dir = TEMP_DIR / "fhir_output"
    pipeline = HealthcareDICOMPipeline(TEMP_DIR / "dlq", fhir_output_dir=fhir_dir)

    logger.info("=" * 60)
    logger.info("SABES Self-Healing Watchdog V2.0 — mit FHIR R4 Integration")
    logger.info("=" * 60)

    logger.info("\n[Test 1] Valid DICOM mit KI + FHIR ImagingStudy:")
    valid = TEMP_DIR / "valid_scan.dcm"
    _make_mock_dicom(valid)
    pipeline.process(valid)

    logger.info("\n[Test 2] Korrupte Datei (kein gültiges DICOM → DLQ):")
    corrupt = TEMP_DIR / "broken.dcm"
    _generate_corrupt_dicom(corrupt)
    pipeline.process(corrupt)

    logger.info("\n[Test 3] Valid DICOM ohne PixelData → DLQ:")
    no_pixel = TEMP_DIR / "no_pixel.dcm"
    ds = pydicom.Dataset()
    ds.PatientID = "SABES-00000"
    ds.PatientName = "No Pixel"
    ds.save_as(no_pixel, implicit_vr=True, little_endian=True)
    pipeline.process(no_pixel)

    logger.info("\n[Test 4] Circuit Breaker Trigger (mehrere KI-Fehlschläge):")
    trigger = TEMP_DIR / "trigger.dcm"
    _make_mock_dicom(trigger)
    for _ in range(5):
        pipeline.process(trigger)

    logger.info("\nDone. DLQ contents:")
    for f in (TEMP_DIR / "dlq").iterdir():
        logger.info(f"  {f.name}")

    logger.info("\nGenerated FHIR resources:")
    for f in fhir_dir.iterdir():
        logger.info(f"  {f.name}")
        if f.suffix == ".json":
            content = f.read_text(encoding='utf-8')
            import json as _json
            parsed = _json.loads(content)
            logger.info(f"    -> Patient: {parsed['subject']['reference']}, "
                        f"Modality: {parsed['series'][0]['modality']['code']}")


def run_server(port: int) -> None:
    server = FhirServer(port=port)
    server.start()
    logger.info(f"FHIR stub server ready on {server.base_url}")
    logger.info("Press Ctrl+C to stop.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()


def run_watch(watch_dir: str, port: int) -> None:
    server = FhirServer(port=port)
    server.start()
    watcher = None

    try:
        client = FhirClient(base_url=server.base_url)
        pipeline = HealthcareDICOMPipeline(
            TEMP_DIR / "dlq",
            fhir_output_dir=TEMP_DIR / "fhir_output",
            fhir_client=client,
            ai_failure_rate=0.0,
        )

        watch_path = Path(watch_dir).resolve()
        processed_path = watch_path.parent / "processed"
        watcher = DirectoryWatcher(watch_path, processed_path, pipeline.process)
        watcher.start()

        logger.info(f"Watching {watch_path} for .dcm files...")
        logger.info(f"FHIR server on {server.base_url}")
        logger.info("Drop a .dcm file into the watch folder to process it.")
        logger.info("Press Ctrl+C to stop.")

        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        if watcher is not None:
            watcher.stop()
        server.stop()


def run_demo(watch_dir: str, port: int) -> None:
    server = FhirServer(port=port)
    server.start()
    watcher = None

    try:
        client = FhirClient(base_url=server.base_url)
        pipeline = HealthcareDICOMPipeline(
            TEMP_DIR / "dlq",
            fhir_output_dir=TEMP_DIR / "fhir_output",
            fhir_client=client,
            ai_failure_rate=0.0,
        )

        watch_path = Path(watch_dir).resolve()
        processed_path = watch_path.parent / "processed"
        watcher = DirectoryWatcher(watch_path, processed_path, pipeline.process)
        watcher.start()

        logger.info("=" * 60)
        logger.info("SABES Full Showroom - Watcher + FHIR Server live")
        logger.info("=" * 60)
        logger.info(f"  Watch folder: {watch_path}")
        logger.info(f"  FHIR server:  {server.base_url}")
        logger.info(f"  Processed:    {processed_path}")
        logger.info("-" * 60)

        demo_file = watch_path / "showroom_demo.dcm"
        logger.info(f"Generating demo DICOM: {demo_file.name}")
        _make_mock_dicom(demo_file)

        poll_start = time.time()
        while time.time() - poll_start < 5:
            if server.stored_resources():
                break
            time.sleep(0.3)

        logger.info(f"\nStored ImagingStudies on FHIR server: {len(server.stored_resources())}")
        for r in server.stored_resources():
            logger.info(f"  {r['id']} - Patient: {r['subject']['reference']}, "
                        f"Modality: {r['series'][0]['modality']['code']}")

        logger.info("\nReady for more files. Press Ctrl+C to stop.")
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        if watcher is not None:
            watcher.stop()
        server.stop()
        logger.info("\nShowroom shutdown complete.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="SABES Healthcare DICOM Pipeline — FHIR R4 Showroom")
    parser.add_argument("mode", nargs="?", default="oneshot",
                        choices=["oneshot", "server", "watch", "demo"],
                        help="Betriebsmodus (default: oneshot)")
    parser.add_argument("--watch-dir", default=str(TEMP_DIR / "watch"),
                        help="Zu überwachendes Verzeichnis (für watch/demo)")
    parser.add_argument("--port", type=int, default=8899,
                        help="FHIR Server Port (default: 8899)")

    args = parser.parse_args()

    modes = {
        "oneshot": lambda: run_oneshot(),
        "server": lambda: run_server(args.port),
        "watch": lambda: run_watch(args.watch_dir, args.port),
        "demo": lambda: run_demo(args.watch_dir, args.port),
    }
    modes[args.mode]()
