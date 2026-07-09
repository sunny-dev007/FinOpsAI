"""Tests for SharePoint Graph helpers."""

from __future__ import annotations

import pytest

from integrations.sharepoint import (
    SharePointError,
    folder_from_sharepoint_url,
    normalize_sharepoint_site_url,
    parse_sharepoint_site_url,
    strip_shared_documents_prefix,
)

ASCENDION_LIBRARY_URL = (
    "https://ascendionhub.sharepoint.com/sites/NitorPeoplesForum/"
    "Shared%20Documents/Forms/AllItems.aspx"
    "?id=%2Fsites%2FNitorPeoplesForum%2FShared%20Documents%2FHive%2DWhiteLabel%2DMaterial"
    "&viewid=3cd53e91-9898-433d-a3a1-66258e9efa32"
)


def test_normalize_ascendion_site_from_library_url():
    site = normalize_sharepoint_site_url(ASCENDION_LIBRARY_URL)
    assert site == "https://ascendionhub.sharepoint.com/sites/NitorPeoplesForum"


def test_folder_from_ascendion_library_url():
    folder = folder_from_sharepoint_url(ASCENDION_LIBRARY_URL)
    assert folder == "Hive-WhiteLabel-Material"


def test_parse_sharepoint_site_url():
    host, path = parse_sharepoint_site_url("https://contoso.sharepoint.com/sites/FinOps/")
    assert host == "contoso.sharepoint.com"
    assert path == "/sites/FinOps"


def test_parse_ascendion_site_url():
    host, path = parse_sharepoint_site_url(ASCENDION_LIBRARY_URL)
    assert host == "ascendionhub.sharepoint.com"
    assert path == "/sites/NitorPeoplesForum"


def test_strip_shared_documents_prefix():
    assert strip_shared_documents_prefix("Shared Documents/Hive-WhiteLabel-Material") == (
        "Hive-WhiteLabel-Material"
    )
    assert strip_shared_documents_prefix("Hive-WhiteLabel-Material") == "Hive-WhiteLabel-Material"


def test_parse_sharepoint_site_url_invalid():
    with pytest.raises(SharePointError):
        parse_sharepoint_site_url("")
