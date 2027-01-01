import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.pipeline import CircuitBreaker, DeadLetterQueue, HealthcareDICOMPipeline
import pydicom


def _make_mock_dicom(path: Path, patient_id: str = "TEST-001") -> Path:
    ds = pydicom.Dataset()
    ds.PatientID = patient_id
    ds.PatientName = "Test Patient"
    ds.PatientBirthDate = "19900101"
    ds.StudyInstanceUID = "1.2.3.4.5.6.7.8"
    ds.SeriesInstanceUID = "1.2.3.4.5.6.7.8.1"
    ds.SOPInstanceUID = "1.2.3.4.5.6.7.8.2"
    ds.Modality = "CT"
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
    ds.save_as(path, implicit_vr=True, little_endian=True)
    return path


def test_circuit_breaker_opens_after_threshold():
    cb = CircuitBreaker(failure_threshold=3, recovery_timeout=9999)
    assert cb.state == "CLOSED"
    for _ in range(3):
        cb.record_failure()
    assert cb.state == "OPEN"
    assert cb.can_execute() is False


def test_circuit_breaker_recovers():
    cb = CircuitBreaker(failure_threshold=2, recovery_timeout=0)
    cb.record_failure()
    cb.record_failure()
    assert cb.state == "OPEN"
    assert cb.can_execute() is True
    assert cb.state == "HALF_OPEN"
    cb.record_success()
    assert cb.state == "CLOSED"


def test_dlq_isolates_file():
    with tempfile.TemporaryDirectory() as tmp:
        dlq = DeadLetterQueue(Path(tmp) / "dlq")
        dummy = Path(tmp) / "test.dcm"
        dummy.write_text("garbage")
        dlq.push(dummy, "Corrupt data")
        entries = list(Path(tmp).glob("dlq/*"))
        assert len(entries) == 1
        assert entries[0].name.startswith("test.dcm")

def test_dlq_push_recreates_missing_directory():
    with tempfile.TemporaryDirectory() as tmp:
        dlq = DeadLetterQueue(Path(tmp) / "dlq")
        import shutil
        shutil.rmtree(Path(tmp) / "dlq")
        dummy = Path(tmp) / "test.dcm"
        dummy.write_text("garbage")
        dlq.push(dummy, "Corrupt data")
        entries = list(Path(tmp).glob("dlq/*"))
        assert len(entries) == 1
        assert entries[0].name.startswith("test.dcm")


def test_pipeline_rejects_corrupt_dicom():
    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        pipeline = HealthcareDICOMPipeline(tmpdir / "dlq")
        bad = tmpdir / "bad.dcm"
        bad.write_bytes(b"\x00" * 16)
        pipeline.process(bad)
        assert len(list((tmpdir / "dlq").iterdir())) == 1


def test_pipeline_accepts_valid_dicom():
    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        pipeline = HealthcareDICOMPipeline(tmpdir / "dlq", fhir_failure_rate=0.0)
        valid = _make_mock_dicom(tmpdir / "valid.dcm")
        pipeline.process(valid)
        assert len(list((tmpdir / "dlq").iterdir())) == 0


def test_pipeline_rejects_missing_pixeldata():
    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        pipeline = HealthcareDICOMPipeline(tmpdir / "dlq")
        no_pixel = tmpdir / "no_pixel.dcm"
        ds = pydicom.Dataset()
        ds.PatientID = "NO-PIXEL"
        ds.save_as(no_pixel, implicit_vr=True, little_endian=True)
        pipeline.process(no_pixel)
        assert len(list((tmpdir / "dlq").iterdir())) == 1

def test_pipeline_handles_missing_patient_id():
    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        pipeline = HealthcareDICOMPipeline(
            tmpdir / "dlq", fhir_output_dir=tmpdir / "fhir_out",
            ai_failure_rate=0.0, fhir_failure_rate=0.0)
        no_pid = tmpdir / "no_pid.dcm"
        ds = pydicom.Dataset()
        ds.StudyInstanceUID = "1.2.3.4.5.6.7.8"
        ds.SeriesInstanceUID = "1.2.3.4.5.6.7.8.1"
        ds.SOPInstanceUID = "1.2.3.4.5.6.7.8.2"
        ds.Modality = "CT"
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
        ds.save_as(no_pid, implicit_vr=True, little_endian=True)
        pipeline.process(no_pid)
        assert len(list((tmpdir / "dlq").iterdir())) == 0
        fhir_files = list((tmpdir / "fhir_out").glob("*.json"))
        assert len(fhir_files) == 1
