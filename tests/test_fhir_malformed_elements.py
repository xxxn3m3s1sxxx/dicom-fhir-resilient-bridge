import pydicom

from src.fhir import build_imaging_study


class BadElement:
    @property
    def value(self):
        raise ValueError("malformed DICOM element")


class MalformedDataset:
    def __init__(self, bad_tag):
        self.bad_tag = bad_tag

    def __contains__(self, key):
        return key in {
            "PatientID",
            "StudyInstanceUID",
            "SeriesInstanceUID",
            "SOPInstanceUID",
            "SOPClassUID",
            "Modality",
            "StudyDate",
            "StudyTime",
        }

    def data_element(self, key):
        if key == self.bad_tag:
            return BadElement()

        class E:
            pass

        e = E()
        if key == "PatientID":
            e.value = "P1"
        elif key == "Modality":
            e.value = "CT"
        elif key == "StudyDate":
            e.value = "20240101"
        elif key == "StudyTime":
            e.value = "120000"
        elif key in {"StudyInstanceUID", "SeriesInstanceUID", "SOPInstanceUID", "SOPClassUID"}:
            e.value = "1.2.840.10008.5.1.4.1.1.2"
        else:
            e.value = "x"
        return e


def _build_with_bad(tag):
    return build_imaging_study(MalformedDataset(tag))


def test_malformed_patientid_falls_back_to_unknown():
    resource = _build_with_bad("PatientID")
    assert resource["subject"]["reference"] == "Patient/UNKNOWN"


def test_malformed_modality_falls_back_to_gen_when_series_present():
    resource = _build_with_bad("Modality")
    assert resource["series"][0]["modality"]["code"] == "GEN"


def test_malformed_uids_fall_back_to_generated_values():
    resource = _build_with_bad("StudyInstanceUID")
    assert resource["series"][0]["uid"] == "1.2.840.10008.5.1.4.1.1.2"
    assert resource["series"][0]["instance"][0]["uid"] == "1.2.840.10008.5.1.4.1.1.2"

    resource = _build_with_bad("SeriesInstanceUID")
    assert resource["series"][0]["uid"].startswith("urn:uuid:")

    resource = _build_with_bad("SOPInstanceUID")
    assert resource["series"][0]["instance"][0]["uid"].startswith("urn:uuid:")

    resource = _build_with_bad("SOPClassUID")
    assert resource["series"][0]["instance"][0]["sopClass"]["code"] == "urn:oid:1.2.840.10008.5.1.4.1.1.4"


def test_valid_dataset_values_unchanged():
    ds = pydicom.Dataset()
    ds.PatientID = "P42"
    ds.StudyInstanceUID = "1.2.3"
    ds.SeriesInstanceUID = "1.2.3.4"
    ds.SOPInstanceUID = "1.2.3.4.5"
    ds.SOPClassUID = "1.2.840.10008.5.1.4.1.1.2"
    ds.Modality = "MR"
    ds.StudyDate = "20240101"
    ds.StudyTime = "120000"

    resource = build_imaging_study(ds)
    assert resource["subject"]["reference"] == "Patient/P42"
    series = resource["series"][0]
    assert series["uid"] == "1.2.3.4"
    assert series["modality"]["code"] == "MR"
    instance = series["instance"][0]
    assert instance["uid"] == "1.2.3.4.5"
    assert instance["sopClass"]["code"] == "urn:oid:1.2.840.10008.5.1.4.1.1.2"
