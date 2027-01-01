import json
import tempfile
from pathlib import Path

import pydicom

from src.pipeline import HealthcareDICOMPipeline


def _make_mock_dicom(path: Path) -> Path:
    ds = pydicom.Dataset()
    ds.PatientID = "OUT-001"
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


class FailingFhirClient:
    def send(self, resource):
        raise ConnectionError("FHIR server unreachable: boom")


def test_pipeline_does_not_leave_fhir_output_when_transmit_fails():
    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        pipeline = HealthcareDICOMPipeline(
            tmpdir / "dlq",
            fhir_output_dir=tmpdir / "fhir_out",
            fhir_client=FailingFhirClient(),
            ai_failure_rate=0.0,
        )
        dicom = _make_mock_dicom(tmpdir / "ok.dcm")

        pipeline.process(dicom)

        dlq_entries = list((tmpdir / "dlq").glob("*.json"))
        fhir_files = list((tmpdir / "fhir_out").glob("*.json"))
        assert len(dlq_entries) == 1
        assert len(fhir_files) == 0
        payload = json.loads(dlq_entries[0].read_text(encoding="utf-8"))
        assert "FHIR transmission error" in payload["reason"]
