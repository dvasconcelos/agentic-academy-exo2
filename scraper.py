"""Azure Blob Storage source loader — replaces the Notion Selenium scraper.

Reads all blobs under the 'day1-foundations-recap/' prefix in the
'dragenticaiacademy' container and returns their combined text.

Requires:
    AZURE_STORAGE_CONNECTION_STRING  environment variable
"""

import logging
import os

from azure.storage.blob import BlobServiceClient

logger = logging.getLogger(__name__)

CONTAINER_NAME = "day1-foundations-recap"


def fetch_source_text() -> str:
    """Download all blobs under BLOB_PREFIX and return their concatenated content."""
    logger.info("Connecting")

    conn_str = os.environ["AZURE_STORAGE_CONNECTION_STRING"]
    service_client = BlobServiceClient.from_connection_string(conn_str)
    container_client = service_client.get_container_client(CONTAINER_NAME)

    texts: list[str] = []

    for blob in container_client.list_blobs():
        logger.info("Load blob: %s", blob.name)
        content = (
            container_client.get_blob_client(blob.name)
            .download_blob()
            .readall()
            .decode("utf-8")
        )
        texts.append(content)
        logger.info("Loaded blob: %s (%d chars)", blob.name, len(content))

    if not texts:
        logger.warning("No blobs found under %s/%s", CONTAINER_NAME, BLOB_PREFIX)

    return "\n\n".join(texts)
