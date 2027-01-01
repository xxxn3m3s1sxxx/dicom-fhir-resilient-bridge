import time
import logging
import uuid
import json
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple
import pydicom
from pydicom.errors import InvalidDicomError

from src.fhir import build_imaging_study, serialize as fhir_serialize
from src.fhir_client import FhirClient

logger = logging.getLogger("SABES_System_Architect")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter('%(asctime)s - [%(levelname)s] - %(message)s'))
    logger.addHandler(handler)


class CircuitBreaker:
    def __init__(self, failure_threshold: int = 3, recovery_timeout: int = 30):
        self.failure_threshold = max(failure_threshold, 1)
        self.recovery_timeout = recovery_timeout
        self.failures = 0
        self.state = "CLOSED"
        self.last_failure_time = 0.0

    def record_failure(self) -> None:
        self.failures += 1
        if self.state == "HALF_OPEN":
            self.state = "OPEN"
            self.last_failure_time = time.monotonic()
            self.failures = 0
            logger.critical("Circuit Breaker OPEN - Single failure in HALF_OPEN state.")
            return
        if self.failures >= self.failure_threshold:
            self.state = "OPEN"
            self.last_failure_time = time.monotonic()
            logger.critical("Circuit Breaker OPEN - External AI Module isolated.")

    def record_success(self) -> None:
        self.failures = 0
        self.state = "CLOSED"

    def can_execute(self) -> bool:
        if self.state == "CLOSED":
            return True
        if self.state == "OPEN":
            if time.monotonic() - self.last_failure_time >= self.recovery_timeout:
                self.state = "HALF_OPEN"
                logger.info("Circuit Breaker HALF_OPEN - Probing subsystem connection.")
                return True
            return False
        if self.state == "HALF_OPEN":
            return True
        return True


class DeadLetterQueue:
    def __init__(self, storage_path: Path):
        self.storage_path = storage_path
        self.storage_path.mkdir(parents=True, exist_ok=True)

    def push(self, file_path: Path, error_reason: str) -> None:
        self.storage_path.mkdir(parents=True, exist_ok=True)
        unique = uuid.uuid4().hex[:12]
        dlq_entry = self.storage_path / f"{file_path.name}.{unique}.json"
        error_data = {
            "original_file": str(file_path.resolve()),
            "path_hash": uuid.uuid5(uuid.NAMESPACE_URL, str(file_path.resolve())).hex[:12],
            "timestamp": time.time(),
            "reason": error_reason
        }
        with open(dlq_entry, 'w', encoding='utf-8') as f:
            json.dump(error_data, f)
        logger.warning(f"Self-Healing: File isolated in DLQ: {file_path.name}")


class HealthcareDICOMPipeline:
    def __init__(self, dlq_dir: Path, fhir_output_dir: Optional[Path] = None,
                 ai_failure_rate: float = 0.25, fhir_failure_rate: float = 0.20,
                 fhir_client: Optional[FhirClient] = None,
                 max_file_size_bytes: int = 256 * 1024 * 1024):
        self.circuit_breaker = CircuitBreaker()
        self.dlq = DeadLetterQueue(dlq_dir)
        self.fhir_output_dir = fhir_output_dir
        self.ai_failure_rate = ai_failure_rate
        self.fhir_failure_rate = fhir_failure_rate
        self.fhir_client = fhir_client
        self.max_file_size_bytes = max(0, int(max_file_size_bytes))
        if self.fhir_output_dir is not None:
            try:
                self.fhir_output_dir.mkdir(parents=True, exist_ok=True)
            except FileExistsError:
                logger.warning(f"fhir_output_dir exists as a file, disabling: {self.fhir_output_dir}")
                self.fhir_output_dir = None

    def _anonymize(self, ds: pydicom.FileDataset) -> pydicom.FileDataset:
        anon_id = f"ANON-{uuid.uuid4().hex[:8]}"
        if 'PatientName' in ds:
            ds.data_element('PatientName').value = anon_id
        if 'PatientID' in ds:
            ds.data_element('PatientID').value = anon_id
        if 'PatientBirthDate' in ds:
            ds.data_element('PatientBirthDate').value = "19000101"
        if 'InstitutionName' in ds:
            ds.data_element('InstitutionName').value = "ANONYMIZED"
        return ds

    def _transmit_to_ai_core(self, ds: pydicom.FileDataset) -> bool:
        import random
        if random.random() < self.ai_failure_rate:
            raise ConnectionError("Timeout: AI Endpoint unreachable")
        return True

    def _transmit_fhir(self, resource: Dict[str, Any]) -> bool:
        if self.fhir_client is not None:
            return self.fhir_client.send(resource)
        import random
        if random.random() < self.fhir_failure_rate:
            raise ConnectionError("Timeout: FHIR Server unreachable")
        logger.info(f"FHIR ImagingStudy stored: {resource['id']} ({resource['subject']['reference']})")
        return True

    def process(self, filepath: Path, max_retries: int = 4) -> None:
        try:
            try:
                size = filepath.stat().st_size
            except FileNotFoundError:
                raise
            if self.max_file_size_bytes and size > self.max_file_size_bytes:
                raise ValueError(
                    f"DICOM file too large: {size} bytes exceeds limit {self.max_file_size_bytes}")
            ds = pydicom.dcmread(filepath, force=True)
            if 'PixelData' not in ds:
                raise ValueError("Corrupt DICOM: Missing PixelData attribute.")
        except (InvalidDicomError, ValueError, FileNotFoundError, OSError) as e:
            self.dlq.push(filepath, str(e))
            return

        safe_ds = self._anonymize(ds)

        ai_succeeded = False
        for attempt in range(max_retries):
            if not self.circuit_breaker.can_execute():
                logger.warning("Pipeline paused: Circuit Breaker active.")
                self.dlq.push(filepath, "AI circuit breaker open")
                return

            try:
                self._transmit_to_ai_core(safe_ds)
                self.circuit_breaker.record_success()
                logger.info(
                    f"Inference success: {filepath.name} (Anonymized ID: {getattr(safe_ds, 'PatientID', 'UNKNOWN')})")
                ai_succeeded = True
                break

            except ConnectionError as e:
                self.circuit_breaker.record_failure()
                if attempt < max_retries - 1:
                    backoff = 2 ** attempt
                    logger.warning(f"AI inference failed. Exponential backoff: Retrying in {backoff}s...")
                    time.sleep(backoff)
            except Exception as e:
                logger.error(f"Critical AI runtime exception: {e}")
                self.dlq.push(filepath, f"AI Runtime error: {e}")
                return
        else:
            logger.error(f"Max retries exhausted for AI inference: {filepath.name}.")
            self.dlq.push(filepath, "Max retries exceeded (AI inference)." )
            return

        if not ai_succeeded:
            return

        try:
            fhir_resource = build_imaging_study(safe_ds)
            fhir_path = None
            if self.fhir_output_dir is not None:
                safe_stem = filepath.stem.replace("..", "").replace("/", "").replace("\\", "")
                safe_stem = "".join(ch for ch in safe_stem if ch.isalnum() or ch in ("-", "_", "."))
                if not safe_stem or safe_stem in {".", ".."}:
                    safe_stem = f"dicom-{uuid.uuid4().hex[:12]}"
                fhir_path = (self.fhir_output_dir / f"{safe_stem}.fhir.json").resolve()
                out_root = self.fhir_output_dir.resolve()
                if not fhir_path.is_relative_to(out_root):
                    raise ValueError("Unsafe FHIR output path")
            self._transmit_fhir(fhir_resource)
            if fhir_path is not None:
                try:
                    fhir_path.write_text(fhir_serialize(fhir_resource), encoding='utf-8')
                except Exception as e:
                    logger.error(f"FHIR output write failed after successful transmission: {e}")
            logger.info(f"FHIR ImagingStudy generated & transmitted: {filepath.name}")
        except ConnectionError as e:
            logger.warning(f"FHIR transmission failed (DLQ): {e}")
            self.dlq.push(filepath, f"FHIR transmission error: {e}")
        except Exception as e:
            logger.error(f"FHIR generation failed: {e}")
            self.dlq.push(filepath, f"FHIR generation error: {e}")
