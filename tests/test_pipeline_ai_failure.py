import tempfile
from pathlib import Path

import pydicom

from src.pipeline import CircuitBreaker, HealthcareDICOMPipeline


def _make_mock_dicom(path: Path) -> Path:
    ds = pydicom.Dataset()
    ds.PatientID = "AI-FAIL-001"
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


class DummyFhirClient:
    def __init__(self):
        self.sent = []

    def send(self, resource):
        self.sent.append(resource)
        return True


def test_pipeline_does_not_transmit_fhir_when_ai_retries_exhausted():
    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        client = DummyFhirClient()
        pipeline = HealthcareDICOMPipeline(
            tmpdir / "dlq",
            fhir_output_dir=tmpdir / "fhir_out",
            ai_failure_rate=1.0,
            fhir_client=client,
        )
        pipeline.circuit_breaker = CircuitBreaker(failure_threshold=999)
        dicom = _make_mock_dicom(tmpdir / "ok.dcm")

        pipeline.process(dicom, max_retries=2)

        dlq_entries = list((tmpdir / "dlq").glob("*.json"))
        fhir_files = list((tmpdir / "fhir_out").glob("*.json"))
        assert len(dlq_entries) == 1
        assert len(fhir_files) == 0
        assert client.sent == []


def test_pipeline_does_not_transmit_fhir_when_circuit_breaker_open():
    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        client = DummyFhirClient()
        pipeline = HealthcareDICOMPipeline(
            tmpdir / "dlq",
            fhir_output_dir=tmpdir / "fhir_out",
            ai_failure_rate=1.0,
            fhir_client=client,
        )
        dicom = _make_mock_dicom(tmpdir / "ok.dcm")

        pipeline.process(dicom, max_retries=4)

        dlq_entries = list((tmpdir / "dlq").glob("*.json"))
        fhir_files = list((tmpdir / "fhir_out").glob("*.json"))
        assert len(dlq_entries) == 1
        assert len(fhir_files) == 0
        assert client.sent == []
