import logging
from typing import Optional, Dict, Any

logger = logging.getLogger("SABES_System_Architect")

try:
    import requests
    HAS_REQUESTS = True
except ImportError:
    HAS_REQUESTS = False


class FhirClient:
    def __init__(self, base_url: str = "http://localhost:8899/fhir",
                 timeout: int = 30):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def send(self, resource: Dict[str, Any]) -> bool:
        if not HAS_REQUESTS:
            raise ConnectionError("requests library not available")

        url = f"{self.base_url}/ImagingStudy"
        headers = {
            "Content-Type": "application/fhir+json",
            "Accept": "application/fhir+json"
        }

        try:
            resp = requests.post(url, json=resource, headers=headers,
                                 timeout=self.timeout)
            if resp.status_code in (200, 201):
                logger.info(f"FHIR server accepted ImagingStudy: "
                            f"{resp.headers.get('Location', resource.get('id', '?'))}")
                return True
            else:
                logger.error(f"FHIR server rejected: HTTP {resp.status_code} "
                             f"{resp.text[:200]}")
                raise ConnectionError(
                    f"FHIR server returned HTTP {resp.status_code}")
        except requests.exceptions.Timeout:
            raise ConnectionError("FHIR server timeout")
        except requests.exceptions.ConnectionError as e:
            raise ConnectionError(f"FHIR server unreachable: {e}")
        except requests.exceptions.RequestException as e:
            raise ConnectionError(f"FHIR request failed: {e}")
