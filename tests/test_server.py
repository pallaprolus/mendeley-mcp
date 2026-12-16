"""Tests for MCP tool wrappers in the server module."""

from __future__ import annotations

import asyncio
import base64
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from mcp.server.mcpserver import MCPServer

import mendeley_mcp.server as server
from mendeley_mcp.client import Document, Folder

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    """Run async tool tests only on asyncio to match the project runtime."""
    return "asyncio"


def test_server_uses_mcp_sdk_v2_server() -> None:
    """The application server should use the MCP SDK v2 server class."""
    assert isinstance(server.mcp, MCPServer)


@pytest.fixture
def patched_server_client(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[SimpleNamespace, AsyncMock]:
    """Patch get_client() so tool tests stay focused on server behavior."""
    client = SimpleNamespace(
        search_library=AsyncMock(name="search_library"),
        create_folder=AsyncMock(name="create_folder"),
        rename_folder=AsyncMock(name="rename_folder"),
        delete_folder=AsyncMock(name="delete_folder"),
        add_document_to_folder=AsyncMock(name="add_document_to_folder"),
        remove_document_from_folder=AsyncMock(name="remove_document_from_folder"),
        update_document=AsyncMock(name="update_document"),
        delete_document=AsyncMock(name="delete_document"),
        get_annotations=AsyncMock(name="get_annotations"),
        add_note=AsyncMock(name="add_note"),
        export_bibtex=AsyncMock(name="export_bibtex"),
    )
    get_client = AsyncMock(return_value=client, name="get_client")
    monkeypatch.setattr(server, "get_client", get_client)
    return client, get_client


def _decode_tool_result(result: str) -> dict[str, object]:
    """Decode the JSON string returned by a tool coroutine."""
    payload = json.loads(result)
    assert isinstance(payload, dict)
    return payload


@pytest.mark.parametrize(
    ("parent_id", "group_id", "folder"),
    [
        (
            None,
            None,
            Folder(
                id="folder-root",
                name="Systematic Review 2026",
                parent_id=None,
                created="2024-07-02T13:27:52.000Z",
            ),
        ),
        (
            "parent-123",
            None,
            Folder(
                id="folder-child",
                name="Nested Notes",
                parent_id="parent-123",
                created="2024-07-02T13:27:52.000Z",
            ),
        ),
        (
            None,
            "group-456",
            Folder(
                id="folder-group",
                name="Group Reading List",
                parent_id=None,
                created="2024-07-02T13:27:52.000Z",
            ),
        ),
    ],
    ids=["root", "nested", "group"],
)
async def test_mendeley_create_folder_returns_stable_payload(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
    parent_id: str | None,
    group_id: str | None,
    folder: Folder,
) -> None:
    """The folder tool should return only the stable public contract fields."""
    client, get_client = patched_server_client
    client.create_folder.return_value = folder

    result = await server.mendeley_create_folder(
        name=f"  {folder.name}  ",
        parent_id=parent_id,
        group_id=group_id,
    )

    assert _decode_tool_result(result) == {
        "id": folder.id,
        "name": folder.name,
        "parent_id": folder.parent_id,
        "created": folder.created,
    }
    get_client.assert_awaited_once()
    client.create_folder.assert_awaited_once_with(
        name=folder.name,
        parent_id=parent_id,
        group_id=group_id,
    )


async def test_mendeley_add_document_to_folder_returns_confirmation_payload(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
) -> None:
    """The assignment tool should return the deterministic confirmation payload."""
    client, get_client = patched_server_client
    client.add_document_to_folder.return_value = {
        "folder_id": "folder-123",
        "document_id": "document-456",
        "status": "added",
    }

    result = await server.mendeley_add_document_to_folder(
        folder_id="  folder-123  ",
        document_id="  document-456  ",
    )

    assert _decode_tool_result(result) == {
        "folder_id": "folder-123",
        "document_id": "document-456",
        "status": "added",
    }
    get_client.assert_awaited_once()
    client.add_document_to_folder.assert_awaited_once_with(
        folder_id="folder-123",
        document_id="document-456",
    )


async def test_mendeley_rename_folder_returns_stable_payload(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
) -> None:
    """The rename tool should expose only the stable folder contract fields."""
    client, get_client = patched_server_client
    client.rename_folder.return_value = Folder(
        id="folder-123",
        name="Renamed Folder",
        parent_id="parent-456",
        created="2024-07-02T13:27:52.000Z",
    )

    result = await server.mendeley_rename_folder(
        folder_id="  folder-123  ",
        name="  Renamed Folder  ",
    )

    assert _decode_tool_result(result) == {
        "id": "folder-123",
        "name": "Renamed Folder",
        "parent_id": "parent-456",
        "created": "2024-07-02T13:27:52.000Z",
    }
    get_client.assert_awaited_once()
    client.rename_folder.assert_awaited_once_with(
        folder_id="folder-123",
        name="Renamed Folder",
    )


async def test_mendeley_delete_folder_returns_confirmation_payload(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
) -> None:
    """The delete tool should return the deterministic deletion contract."""
    client, get_client = patched_server_client
    client.delete_folder.return_value = {
        "id": "folder-123",
        "status": "deleted",
    }

    result = await server.mendeley_delete_folder(folder_id="  folder-123  ")

    assert _decode_tool_result(result) == {
        "id": "folder-123",
        "status": "deleted",
    }
    get_client.assert_awaited_once()
    client.delete_folder.assert_awaited_once_with(folder_id="folder-123")


@pytest.mark.parametrize("name", ["", "   ", "\n\t"])
async def test_mendeley_create_folder_rejects_blank_names(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
    name: str,
) -> None:
    """Blank folder names should be rejected before the client is requested."""
    client, get_client = patched_server_client

    result = await server.mendeley_create_folder(name=name)

    payload = _decode_tool_result(result)
    assert "error" in payload
    assert "name" in str(payload["error"]).lower()
    get_client.assert_not_awaited()
    client.create_folder.assert_not_awaited()


@pytest.mark.parametrize(
    ("folder_id", "name", "expected_field"),
    [
        ("", "Renamed Folder", "folder_id"),
        ("   ", "Renamed Folder", "folder_id"),
        ("folder-123", "", "name"),
        ("folder-123", "   ", "name"),
        ("folder-123", "\n\t", "name"),
    ],
    ids=[
        "blank-folder-id",
        "whitespace-folder-id",
        "blank-name",
        "whitespace-name",
        "control-char-name",
    ],
)
async def test_mendeley_rename_folder_rejects_blank_inputs(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
    folder_id: str,
    name: str,
    expected_field: str,
) -> None:
    """Blank rename inputs should fail local validation before client use."""
    client, get_client = patched_server_client

    result = await server.mendeley_rename_folder(folder_id=folder_id, name=name)

    payload = _decode_tool_result(result)
    assert "error" in payload
    assert expected_field in str(payload["error"]).lower()
    get_client.assert_not_awaited()
    client.rename_folder.assert_not_awaited()


@pytest.mark.parametrize("folder_id", ["", "   ", "\n\t"])
async def test_mendeley_delete_folder_rejects_blank_folder_ids(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
    folder_id: str,
) -> None:
    """Blank delete IDs should fail local validation before client use."""
    client, get_client = patched_server_client

    result = await server.mendeley_delete_folder(folder_id=folder_id)

    payload = _decode_tool_result(result)
    assert "error" in payload
    assert "folder_id" in str(payload["error"]).lower()
    get_client.assert_not_awaited()
    client.delete_folder.assert_not_awaited()


@pytest.mark.parametrize(
    ("folder_id", "document_id", "expected_field"),
    [
        ("", "document-456", "folder_id"),
        ("   ", "document-456", "folder_id"),
        ("folder-123", "", "document_id"),
        ("folder-123", "   ", "document_id"),
    ],
    ids=[
        "blank-folder-id",
        "whitespace-folder-id",
        "blank-document-id",
        "whitespace-document-id",
    ],
)
async def test_mendeley_add_document_to_folder_rejects_blank_ids(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
    folder_id: str,
    document_id: str,
    expected_field: str,
) -> None:
    """Blank folder/document IDs should fail local validation before client use."""
    client, get_client = patched_server_client

    result = await server.mendeley_add_document_to_folder(
        folder_id=folder_id,
        document_id=document_id,
    )

    payload = _decode_tool_result(result)
    assert "error" in payload
    assert expected_field in str(payload["error"]).lower()
    get_client.assert_not_awaited()
    client.add_document_to_folder.assert_not_awaited()


async def test_mendeley_add_document_to_folder_surfaces_duplicate_error(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
) -> None:
    """Duplicate assignment should be exposed as a clear tool-level error."""
    client, get_client = patched_server_client
    client.add_document_to_folder.side_effect = ValueError("Document already in folder")

    result = await server.mendeley_add_document_to_folder(
        folder_id="folder-123",
        document_id="document-456",
    )

    payload = _decode_tool_result(result)
    assert "error" in payload
    assert "already" in str(payload["error"]).lower()
    assert "folder" in str(payload["error"]).lower()
    get_client.assert_awaited_once()
    client.add_document_to_folder.assert_awaited_once_with(
        folder_id="folder-123",
        document_id="document-456",
    )


@pytest.mark.parametrize(
    ("tool_name", "client_method", "kwargs", "message", "expected_call"),
    [
        (
            "mendeley_rename_folder",
            "rename_folder",
            {"folder_id": "folder-123", "name": "Renamed Folder"},
            "upstream rename failure",
            {"folder_id": "folder-123", "name": "Renamed Folder"},
        ),
        (
            "mendeley_delete_folder",
            "delete_folder",
            {"folder_id": "folder-123"},
            "upstream delete failure",
            {"folder_id": "folder-123"},
        ),
    ],
    ids=["rename-folder", "delete-folder"],
)
async def test_folder_rename_delete_tools_propagate_upstream_errors(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
    tool_name: str,
    client_method: str,
    kwargs: dict[str, str],
    message: str,
    expected_call: dict[str, str],
) -> None:
    """Rename/delete tool errors should be serialized without false success payloads."""
    client, get_client = patched_server_client
    getattr(client, client_method).side_effect = RuntimeError(message)
    tool = getattr(server, tool_name)

    result = await tool(**kwargs)

    assert _decode_tool_result(result) == {"error": message}
    get_client.assert_awaited_once()
    getattr(client, client_method).assert_awaited_once_with(**expected_call)


@pytest.mark.parametrize(
    ("tool_name", "client_method", "kwargs", "message", "expected_call"),
    [
        (
            "mendeley_create_folder",
            "create_folder",
            {"name": "Systematic Review 2026"},
            "upstream create failure",
            {
                "name": "Systematic Review 2026",
                "parent_id": None,
                "group_id": None,
            },
        ),
        (
            "mendeley_add_document_to_folder",
            "add_document_to_folder",
            {"folder_id": "folder-123", "document_id": "document-456"},
            "upstream assignment failure",
            {"folder_id": "folder-123", "document_id": "document-456"},
        ),
    ],
    ids=["create-folder", "add-document-to-folder"],
)
async def test_folder_management_tools_propagate_upstream_errors(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
    tool_name: str,
    client_method: str,
    kwargs: dict[str, str],
    message: str,
    expected_call: dict[str, str | None],
) -> None:
    """Unexpected client errors should be serialized without false success payloads."""
    client, get_client = patched_server_client
    getattr(client, client_method).side_effect = RuntimeError(message)
    tool = getattr(server, tool_name)

    result = await tool(**kwargs)

    assert _decode_tool_result(result) == {"error": message}
    get_client.assert_awaited_once()
    getattr(client, client_method).assert_awaited_once_with(**expected_call)


async def test_mendeley_remove_document_from_folder_returns_confirmation(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
) -> None:
    """The removal tool should return the deterministic confirmation payload."""
    client, get_client = patched_server_client
    client.remove_document_from_folder.return_value = {
        "folder_id": "folder-123",
        "document_id": "document-456",
        "status": "removed",
    }

    result = await server.mendeley_remove_document_from_folder(
        folder_id="  folder-123  ",
        document_id="  document-456  ",
    )

    assert _decode_tool_result(result) == {
        "folder_id": "folder-123",
        "document_id": "document-456",
        "status": "removed",
    }
    get_client.assert_awaited_once()
    client.remove_document_from_folder.assert_awaited_once_with(
        folder_id="folder-123",
        document_id="document-456",
    )


@pytest.mark.parametrize(
    ("folder_id", "document_id", "expected_field"),
    [
        ("", "document-456", "folder_id"),
        ("folder-123", "   ", "document_id"),
    ],
    ids=["blank-folder-id", "whitespace-document-id"],
)
async def test_mendeley_remove_document_from_folder_rejects_blank_ids(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
    folder_id: str,
    document_id: str,
    expected_field: str,
) -> None:
    """Blank removal inputs should fail local validation before client use."""
    client, get_client = patched_server_client

    result = await server.mendeley_remove_document_from_folder(
        folder_id=folder_id,
        document_id=document_id,
    )

    payload = _decode_tool_result(result)
    assert "error" in payload
    assert expected_field in str(payload["error"]).lower()
    get_client.assert_not_awaited()
    client.remove_document_from_folder.assert_not_awaited()


async def test_mendeley_update_document_returns_formatted_document(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
) -> None:
    """The update tool should send only supplied fields and return the document."""
    client, get_client = patched_server_client
    client.update_document.return_value = Document(
        id="doc-123",
        title="Corrected Title",
        type="journal",
        authors=[{"first_name": "Ada", "last_name": "Lovelace"}],
        year=2025,
        source="Journal of Fixes",
        identifiers={"doi": "10.1234/fixed"},
    )

    result = await server.mendeley_update_document(
        document_id="  doc-123  ",
        title="Corrected Title",
        year=2025,
    )

    payload = _decode_tool_result(result)
    assert payload["id"] == "doc-123"
    assert payload["title"] == "Corrected Title"
    assert payload["year"] == 2025
    get_client.assert_awaited_once()
    client.update_document.assert_awaited_once_with(
        document_id="doc-123",
        updates={"title": "Corrected Title", "year": 2025},
    )


async def test_mendeley_search_library_passes_trimmed_filters(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
) -> None:
    """The search tool should trim filters and drop blank ones before calling the client."""
    client, _ = patched_server_client
    client.search_library.return_value = []

    result = await server.mendeley_search_library(
        query="  rag ", author=" Jeong ", year=2024, tag="   ", folder_id=" f1 "
    )

    assert json.loads(result) == []
    client.search_library.assert_awaited_once_with(
        "rag", limit=20, author="Jeong", year=2024, tag=None, folder_id="f1"
    )


def test_format_document_exposes_reading_and_publication_fields() -> None:
    """Documents should carry starred, read, notes, and publication details."""
    doc = Document(
        id="doc-123",
        title="A Paper",
        type="journal",
        authors=[],
        starred=True,
        read=True,
        notes="n" * 600,
        volume="12",
        pages="101-115",
        publisher="Springer",
    )

    payload = server.format_document(doc)

    assert payload["starred"] is True
    assert payload["read"] is True
    assert payload["notes"] == "n" * 500 + "..."
    assert (payload["volume"], payload["pages"], payload["publisher"]) == (
        "12",
        "101-115",
        "Springer",
    )


async def test_mendeley_update_document_requires_at_least_one_field(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
) -> None:
    """An update with no fields should fail before the client is requested."""
    client, get_client = patched_server_client

    result = await server.mendeley_update_document(document_id="doc-123")

    payload = _decode_tool_result(result)
    assert "error" in payload
    assert "at least one field" in str(payload["error"]).lower()
    get_client.assert_not_awaited()
    client.update_document.assert_not_awaited()


async def test_mendeley_delete_document_returns_confirmation(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
) -> None:
    """The delete tool should return the deterministic deletion confirmation."""
    client, get_client = patched_server_client
    client.delete_document.return_value = {
        "id": "doc-123",
        "status": "deleted",
    }

    result = await server.mendeley_delete_document(document_id="  doc-123  ")

    assert _decode_tool_result(result) == {
        "id": "doc-123",
        "status": "deleted",
    }
    get_client.assert_awaited_once()
    client.delete_document.assert_awaited_once_with(document_id="doc-123")


async def test_mendeley_get_annotations_formats_entries(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
) -> None:
    """The annotations tool should keep reader-useful fields and derive pages."""
    client, get_client = patched_server_client
    client.get_annotations.return_value = [
        {
            "id": "ann-1",
            "type": "highlight",
            "text": None,
            "color": {"r": 255, "g": 245, "b": 173},
            "positions": [
                {"page": 3, "top_left": {"x": 1, "y": 2}},
                {"page": 3, "top_left": {"x": 4, "y": 5}},
                {"page": 4, "top_left": {"x": 6, "y": 7}},
            ],
            "created": "2026-01-01T00:00:00Z",
            "last_modified": "2026-01-02T00:00:00Z",
            "privacy_level": "private",
            "filehash": "abc123",
        },
        {
            "id": "ann-2",
            "type": "sticky_note",
            "text": "Key methodology section",
            "positions": [{"page": 7}],
            "created": "2026-01-03T00:00:00Z",
            "last_modified": "2026-01-03T00:00:00Z",
        },
    ]

    result = await server.mendeley_get_annotations(document_id="doc-123")

    payload = json.loads(result)
    assert payload == [
        {
            "id": "ann-1",
            "type": "highlight",
            "text": None,
            "color": {"r": 255, "g": 245, "b": 173},
            "pages": [3, 4],
            "created": "2026-01-01T00:00:00Z",
            "last_modified": "2026-01-02T00:00:00Z",
        },
        {
            "id": "ann-2",
            "type": "sticky_note",
            "text": "Key methodology section",
            "color": None,
            "pages": [7],
            "created": "2026-01-03T00:00:00Z",
            "last_modified": "2026-01-03T00:00:00Z",
        },
    ]
    get_client.assert_awaited_once()
    client.get_annotations.assert_awaited_once_with(document_id="doc-123", limit=50)


async def test_mendeley_add_document_note_returns_formatted_note(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
) -> None:
    """The note tool should create the note and return it in annotation format."""
    client, get_client = patched_server_client
    client.add_note.return_value = {
        "id": "ann-9",
        "type": "note",
        "text": "Read section 3",
        "created": "2026-12-13T00:00:00Z",
        "last_modified": "2026-12-13T00:00:00Z",
    }

    result = await server.mendeley_add_document_note(
        document_id="  doc-123 ", text="Read section 3"
    )

    assert json.loads(result) == {
        "id": "ann-9",
        "type": "note",
        "text": "Read section 3",
        "color": None,
        "pages": [],
        "created": "2026-12-13T00:00:00Z",
        "last_modified": "2026-12-13T00:00:00Z",
    }
    get_client.assert_awaited_once()
    client.add_note.assert_awaited_once_with(document_id="doc-123", text="Read section 3")


async def test_mendeley_add_document_note_rejects_blank_text(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
) -> None:
    """A blank note should be rejected before any API call."""
    client, get_client = patched_server_client

    result = await server.mendeley_add_document_note(document_id="doc-123", text="   ")

    assert _decode_tool_result(result) == {"error": "text must not be blank."}
    get_client.assert_not_awaited()
    client.add_note.assert_not_awaited()


async def test_mendeley_export_bibtex_returns_raw_text_for_document(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
) -> None:
    """The BibTeX tool should return Mendeley's raw BibTeX text unmodified."""
    client, get_client = patched_server_client
    bibtex = "@article{lovelace2025,\n  title = {Corrected Title}\n}\n"
    client.export_bibtex.return_value = bibtex

    result = await server.mendeley_export_bibtex(document_id="doc-123")

    assert result == bibtex
    get_client.assert_awaited_once()
    client.export_bibtex.assert_awaited_once_with(
        document_id="doc-123",
        folder_id=None,
        limit=50,
    )


@pytest.mark.parametrize(
    ("document_id", "folder_id", "expected_fragment"),
    [
        (None, None, "either document_id or folder_id"),
        ("doc-123", "folder-456", "not both"),
    ],
    ids=["neither", "both"],
)
async def test_mendeley_export_bibtex_validates_target_selection(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
    document_id: str | None,
    folder_id: str | None,
    expected_fragment: str,
) -> None:
    """The BibTeX tool should require exactly one of document_id or folder_id."""
    client, get_client = patched_server_client

    result = await server.mendeley_export_bibtex(
        document_id=document_id,
        folder_id=folder_id,
    )

    payload = _decode_tool_result(result)
    assert "error" in payload
    assert expected_fragment in str(payload["error"]).lower()
    get_client.assert_not_awaited()
    client.export_bibtex.assert_not_awaited()


class CatalogDownloadClient:
    """Fake client for catalog file download tests."""

    async def get_document(self, document_id: str) -> Document:
        raise RuntimeError("not found in library")

    async def get_catalog_document(
        self,
        catalog_id: str | None = None,
        doi: str | None = None,
    ) -> dict[str, object]:
        assert catalog_id == "catalog-123"
        assert doi is None
        return {
            "id": "catalog-123",
            "title": "Catalog Paper",
            "year": 2024,
            "source": "Journal of Testing",
            "identifiers": {"doi": "10.1234/catalog"},
        }

    async def get_file_content(self, document_id: str) -> bytes:
        assert document_id == "catalog-123"
        return b"%PDF-1.7\ncatalog pdf"


class MissingFileClient:
    """Fake client for missing file tests."""

    async def get_document(self, document_id: str) -> Document:
        return Document(
            id=document_id,
            title="Library Paper",
            type="journal",
            authors=[],
            year=2023,
            source="Testing Quarterly",
            identifiers={"doi": "10.1234/library"},
            file_attached=False,
        )

    async def get_catalog_document(
        self,
        catalog_id: str | None = None,
        doi: str | None = None,
    ) -> dict[str, object]:
        raise AssertionError("catalog lookup should not be used when library metadata exists")

    async def get_file_content(self, document_id: str) -> None:
        assert document_id == "doc-456"
        return None


def test_mendeley_get_file_content_returns_embedded_pdf(monkeypatch):
    """The tool should return an embedded PDF resource when content is available."""

    async def fake_get_client():
        return CatalogDownloadClient()

    monkeypatch.setattr(server, "get_client", fake_get_client)

    result = asyncio.run(server.mendeley_get_file_content("catalog-123"))

    assert result.is_error is False
    assert result.structured_content == {
        "document_id": "catalog-123",
        "title": "Catalog Paper",
        "year": 2024,
        "source": "Journal of Testing",
        "identifiers": {"doi": "10.1234/catalog"},
        "lookup_source": "catalog",
        "file_available": True,
        "mime_type": "application/pdf",
        "size_bytes": len(b"%PDF-1.7\ncatalog pdf"),
        "filename": "Catalog_Paper.pdf",
    }
    assert result.content[0].type == "text"
    assert result.content[1].type == "resource"
    assert result.content[1].resource.mime_type == "application/pdf"
    assert (
        str(result.content[1].resource.uri)
        == "mendeley://documents/catalog-123/file/Catalog_Paper.pdf"
    )
    assert base64.b64decode(result.content[1].resource.blob) == b"%PDF-1.7\ncatalog pdf"


class OversizedFileClient:
    """Fake client for embed-limit tests."""

    async def get_document(self, document_id: str) -> Document:
        return Document(
            id=document_id,
            title="Huge Paper",
            type="journal",
            authors=[],
            year=2023,
            source="Testing Quarterly",
            identifiers={"doi": "10.1234/huge"},
            file_attached=True,
        )

    async def get_catalog_document(
        self,
        catalog_id: str | None = None,
        doi: str | None = None,
    ) -> dict[str, object]:
        raise AssertionError("catalog lookup should not be used when library metadata exists")

    async def get_file_content(self, document_id: str) -> bytes:
        assert document_id == "doc-huge"
        return b"%PDF-1.7\n" + b"x" * 64


def test_mendeley_get_file_content_skips_embedding_oversized_files(monkeypatch):
    """Files over the embed limit should be reported but not embedded."""

    async def fake_get_client():
        return OversizedFileClient()

    monkeypatch.setattr(server, "get_client", fake_get_client)
    monkeypatch.setattr(server, "MAX_EMBEDDED_FILE_BYTES", 16)

    result = asyncio.run(server.mendeley_get_file_content("doc-huge"))

    assert result.is_error is False
    assert result.structured_content == {
        "document_id": "doc-huge",
        "title": "Huge Paper",
        "year": 2023,
        "source": "Testing Quarterly",
        "identifiers": {"doi": "10.1234/huge"},
        "lookup_source": "library",
        "file_available": True,
        "mime_type": "application/pdf",
        "size_bytes": len(b"%PDF-1.7\n" + b"x" * 64),
    }
    assert len(result.content) == 1
    assert "exceeds the embed limit" in result.content[0].text


def test_mendeley_get_file_content_reports_missing_file(monkeypatch):
    """The tool should report when no attached file is available."""

    async def fake_get_client():
        return MissingFileClient()

    monkeypatch.setattr(server, "get_client", fake_get_client)

    result = asyncio.run(server.mendeley_get_file_content("doc-456"))

    assert result.is_error is False
    assert result.structured_content == {
        "document_id": "doc-456",
        "title": "Library Paper",
        "year": 2023,
        "source": "Testing Quarterly",
        "identifiers": {"doi": "10.1234/library"},
        "lookup_source": "library",
        "file_available": False,
        "mime_type": None,
        "size_bytes": 0,
    }
    assert len(result.content) == 1
    assert "No attached file is available" in result.content[0].text


def _make_pdf(text: str) -> bytes:
    """Build a minimal, valid single-page PDF whose only content is ``text``.

    Used to exercise server-side text extraction without a runtime PDF-writer
    dependency. Pass an empty string to produce a page with no extractable text.
    """
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>"
        ),
    ]
    stream = b"BT /F1 24 Tf 72 720 Td (" + text.encode("latin-1") + b") Tj ET"
    objs.append(
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n"
        + stream
        + b"\nendstream"
    )
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += str(i).encode() + b" 0 obj\n" + body + b"\nendobj\n"
    xref_pos = len(out)
    size = len(objs) + 1
    out += b"xref\n0 " + str(size).encode() + b"\n"
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        b"trailer\n<< /Size " + str(size).encode() + b" /Root 1 0 R >>\n"
        b"startxref\n" + str(xref_pos).encode() + b"\n%%EOF"
    )
    return bytes(out)


class TextDownloadClient:
    """Fake client returning a text-bearing PDF for extraction tests."""

    def __init__(self, pdf_bytes: bytes) -> None:
        self._pdf_bytes = pdf_bytes

    async def get_document(self, document_id: str) -> Document:
        return Document(
            id=document_id,
            title="Readable Paper",
            type="journal",
            authors=[],
            year=2025,
            source="Testing Quarterly",
            identifiers={"doi": "10.1234/readable"},
            file_attached=True,
        )

    async def get_catalog_document(
        self,
        catalog_id: str | None = None,
        doi: str | None = None,
    ) -> dict[str, object]:
        raise AssertionError("catalog lookup should not be used when library metadata exists")

    async def get_file_content(self, document_id: str) -> bytes:
        assert document_id == "doc-text"
        return self._pdf_bytes


def test_mendeley_get_document_text_returns_extracted_text(monkeypatch):
    """The tool should return the extracted PDF text as a second text block."""

    async def fake_get_client():
        return TextDownloadClient(_make_pdf("MENDELEY_EXTRACT_OK"))

    monkeypatch.setattr(server, "get_client", fake_get_client)

    result = asyncio.run(server.mendeley_get_document_text("doc-text"))

    assert result.is_error is False
    assert result.structured_content is not None
    assert result.structured_content["text_available"] is True
    assert result.structured_content["file_available"] is True
    assert result.structured_content["page_count"] == 1
    assert result.structured_content["truncated"] is False
    assert result.structured_content["char_count"] > 0
    assert len(result.content) == 2
    assert result.content[0].type == "text"
    assert result.content[1].type == "text"
    assert "MENDELEY_EXTRACT_OK" in result.content[1].text
    assert result.structured_content["text"] == result.content[1].text


def test_mendeley_get_document_text_reports_scanned_pdf(monkeypatch):
    """A PDF with no text layer should be reported, not returned as empty text."""

    async def fake_get_client():
        return TextDownloadClient(_make_pdf(""))

    monkeypatch.setattr(server, "get_client", fake_get_client)

    result = asyncio.run(server.mendeley_get_document_text("doc-text"))

    assert result.is_error is False
    assert result.structured_content is not None
    assert result.structured_content["text_available"] is False
    assert result.structured_content["file_available"] is True
    assert len(result.content) == 1
    assert "no extractable text layer" in result.content[0].text


def test_mendeley_get_document_text_truncates_long_text(monkeypatch):
    """Text longer than the cap should be truncated and flagged."""

    async def fake_get_client():
        return TextDownloadClient(_make_pdf("A" * 50))

    monkeypatch.setattr(server, "get_client", fake_get_client)
    monkeypatch.setattr(server, "MAX_EXTRACTED_TEXT_CHARS", 10)

    result = asyncio.run(server.mendeley_get_document_text("doc-text"))

    assert result.is_error is False
    assert result.structured_content is not None
    assert result.structured_content["truncated"] is True
    assert len(result.content) == 2
    assert len(result.content[1].text) == 10
    assert result.structured_content["text"] == result.content[1].text
    assert "truncated" in result.content[0].text


def test_mendeley_get_document_text_reports_missing_file(monkeypatch):
    """When no file is attached, the tool should say so and not return text."""

    async def fake_get_client():
        return MissingFileClient()

    monkeypatch.setattr(server, "get_client", fake_get_client)

    result = asyncio.run(server.mendeley_get_document_text("doc-456"))

    assert result.is_error is False
    assert result.structured_content is not None
    assert result.structured_content["text_available"] is False
    assert result.structured_content["file_available"] is False
    assert len(result.content) == 1
    assert "No attached file is available" in result.content[0].text


def test_server_reports_the_package_version():
    """serverInfo must carry this package's version, not the SDK's.

    Under the v1 SDK this field defaulted to the SDK version, so a bug report
    quoting it named the wrong thing. It is also read from installed metadata
    rather than hard-coded, so it cannot drift from pyproject.
    """
    from importlib.metadata import version as package_version

    assert server.__version__ == package_version("mendeley-mcp")
    assert server.mcp.version == server.__version__


async def test_mendeley_update_document_sends_tags_and_keywords(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
) -> None:
    """Tags and keywords are trimmed, sent as lists, and echoed in the result."""
    client, _ = patched_server_client
    client.update_document.return_value = Document(
        id="doc-123",
        title="Tagged",
        type="journal",
        authors=[],
        tags=["systematic-review", "screening"],
        keywords=["residual learning"],
    )

    result = await server.mendeley_update_document(
        document_id="doc-123",
        tags=[" systematic-review ", "screening"],
        keywords=["residual learning"],
    )

    payload = _decode_tool_result(result)
    assert payload["tags"] == ["systematic-review", "screening"]
    assert payload["keywords"] == ["residual learning"]
    client.update_document.assert_awaited_once_with(
        document_id="doc-123",
        updates={
            "tags": ["systematic-review", "screening"],
            "keywords": ["residual learning"],
        },
    )


async def test_mendeley_update_document_empty_tags_clears_them(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
) -> None:
    """An empty list is a valid update that clears the field."""
    client, _ = patched_server_client
    client.update_document.return_value = Document(
        id="doc-123", title="Untagged", type="journal", authors=[], tags=[]
    )

    result = await server.mendeley_update_document(document_id="doc-123", tags=[])

    assert _decode_tool_result(result)["tags"] == []
    client.update_document.assert_awaited_once_with(
        document_id="doc-123", updates={"tags": []}
    )


@pytest.mark.parametrize("bad", [["ok", ""], ["ok", "   "], ["ok", 3], "not-a-list"])
async def test_mendeley_update_document_rejects_invalid_tags(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
    bad: object,
) -> None:
    """Invalid tag lists fail before any request is made."""
    client, _ = patched_server_client

    result = await server.mendeley_update_document(document_id="doc-123", tags=bad)  # type: ignore[arg-type]

    payload = _decode_tool_result(result)
    assert "error" in payload
    assert "tags" in str(payload["error"])
    client.update_document.assert_not_awaited()


def _multipage_pdf(*texts):
    import io

    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter()
    for text in texts:
        writer.add_page(PdfReader(io.BytesIO(_make_pdf(text))).pages[0])
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def test_document_page_ranges_and_source(monkeypatch):
    async def fake_get_client():
        return TextDownloadClient(_multipage_pdf("FIRST", "SECOND", "THIRD"))

    monkeypatch.setattr(server, "get_client", fake_get_client)
    result = asyncio.run(server.mendeley_get_document_text("doc-text", 2, 2))
    content = result.structured_content
    assert not result.is_error
    assert content["page_count"] == 3
    assert content["pages"][0]["page_number"] == 2
    assert "SECOND" in content["text"]
    assert "FIRST" not in content["text"]
    assert "THIRD" not in content["text"]
    assert "10.1234/readable" in str(content)
    for start, end in [(0, 1), (3, 2), (1, 4)]:
        assert asyncio.run(server.mendeley_get_document_text("doc-text", start, end)).is_error


def test_search_all_pages_even_beyond_output_cap(monkeypatch):
    async def fake_get_client():
        return TextDownloadClient(_multipage_pdf("A" * 50, "Target target", "TARGET"))

    monkeypatch.setattr(server, "get_client", fake_get_client)
    monkeypatch.setattr(server, "MAX_EXTRACTED_TEXT_CHARS", 10)
    result = asyncio.run(server.mendeley_search_document_text("doc-text", "target", 1, 0))
    content = result.structured_content
    assert content["total_matches"] == 3
    assert content["matches"][0]["page_number"] == 2
    assert content["matches"][0]["text"] == "Target"
    assert content["truncated"] is True
    assert asyncio.run(server.mendeley_search_document_text("doc-text", " ")).is_error


def test_search_no_match_and_scanned_pdf(monkeypatch):
    async def fake_get_client():
        return TextDownloadClient(_make_pdf("No match"))

    monkeypatch.setattr(server, "get_client", fake_get_client)
    content = asyncio.run(server.mendeley_search_document_text("doc-text", ".*")).structured_content
    assert content["total_matches"] == 0
    assert content["text_available"] is True

    async def scanned_client():
        return TextDownloadClient(_make_pdf(""))

    monkeypatch.setattr(server, "get_client", scanned_client)
    result = asyncio.run(server.mendeley_search_document_text("doc-text", "target"))
    assert not result.is_error
    assert result.structured_content["text_available"] is False


@pytest.mark.parametrize(
    "texts, cap, expected, offsets, flags",
    [
        (("ABCDE", "FGHIJ"), 10, "ABCDE\n\nFGH", [(0, 5), (7, 10)], [False, True]),
        (("ABCDE", "FGHIJ"), 6, "ABCDE\n", [(0, 5), (6, 6)], [False, True]),
        (("  ABC", "DEF  "), 8, "ABC\n\nDEF", [(0, 3), (5, 8)], [False, False]),
        (("  ABC", "DEF  "), 6, "ABC\n\nD", [(0, 3), (5, 6)], [False, True]),
        (("ABC", "", "DEF"), 6, "ABC\n\n\n", [(0, 3), (5, 5), (6, 6)], [False, False, True]),
    ],
)
def test_reading_offsets_share_canonical_truncation(
    monkeypatch, texts, cap, expected, offsets, flags,
):
    async def fake_get_client():
        return TextDownloadClient(_multipage_pdf(*texts))

    monkeypatch.setattr(server, "get_client", fake_get_client)
    monkeypatch.setattr(server, "MAX_EXTRACTED_TEXT_CHARS", cap)
    result = asyncio.run(server.mendeley_get_document_text("doc-text"))
    content = result.structured_content
    assert content["text"] == result.content[1].text == expected
    assert [(p["start_offset"], p["end_offset"]) for p in content["pages"]] == offsets
    assert [p["truncated"] for p in content["pages"]] == flags
    assert content["truncated"] == any(flags)
    assert all("text" not in p for p in content["pages"])


def test_page_range_offsets_index_only_returned_text(monkeypatch):
    async def fake_get_client():
        return TextDownloadClient(_multipage_pdf("FIRST", "  SECOND  ", "THIRD"))

    monkeypatch.setattr(server, "get_client", fake_get_client)
    content = asyncio.run(server.mendeley_get_document_text("doc-text", 2, 2)).structured_content
    assert content["text"] == "SECOND"
    assert content["pages"] == [
        {"page_number": 2, "start_offset": 0, "end_offset": 6, "truncated": False}
    ]


def test_reading_serialization_keeps_only_two_text_copies(monkeypatch):
    marker = "UNIQUE_PDF_PAYLOAD_" + "A" * 5000

    async def fake_get_client():
        return TextDownloadClient(_multipage_pdf(marker, marker))

    monkeypatch.setattr(server, "get_client", fake_get_client)
    result = asyncio.run(server.mendeley_get_document_text("doc-text"))
    wire = json.loads(result.model_dump_json(by_alias=True, exclude_none=True))
    structured = wire["structuredContent"]
    assert json.dumps(structured).count(marker) == 2  # one occurrence per page, in text only
    assert result.model_dump_json().count(marker) == 4  # two compatibility representations
    assert len(json.dumps(structured)) < len(json.dumps(structured["text"])) + 1500
    assert all("text" not in page for page in structured["pages"])


def test_blank_selected_page_does_not_diagnose_whole_pdf(monkeypatch):
    async def fake_get_client():
        return TextDownloadClient(_multipage_pdf("Readable first page", "", "Readable third page"))

    monkeypatch.setattr(server, "get_client", fake_get_client)
    result = asyncio.run(server.mendeley_get_document_text("doc-text", 2, 2))
    assert not result.is_error
    assert result.structured_content["text_available"] is False
    assert result.structured_content["page_start"] == result.structured_content["page_end"] == 2
    assert "may be blank" in result.structured_content["message"]
    assert "likely a scanned" not in result.structured_content["message"]


@pytest.mark.parametrize("cap", [1, 5, 6, 7, 12, 20, 200])
def test_search_budget_preserves_complete_match(monkeypatch, cap):
    text = "0123456789 TARGET abcdefghijklmnopqrstuvwxyz TARGET suffix"

    async def fake_get_client():
        return TextDownloadClient(_make_pdf(text))

    monkeypatch.setattr(server, "get_client", fake_get_client)
    monkeypatch.setattr(server, "MAX_EXTRACTED_TEXT_CHARS", cap)
    content = asyncio.run(
        server.mendeley_search_document_text("doc-text", "target", context_chars=20)
    ).structured_content
    assert content["total_matches"] == 2
    assert sum(len(m["text"]) for m in content["matches"]) <= cap
    for match in content["matches"]:
        relative_start = match["match_start"] - match["passage_start"]
        relative_end = match["match_end"] - match["passage_start"]
        assert 0 <= relative_start < relative_end <= len(match["text"])
        assert match["text"][relative_start:relative_end] == "TARGET"
        start = match["passage_start"]
        assert match["text"] == text[start:start + len(match["text"])]
    if cap < 6:
        assert content["matches"] == []
        assert content["truncated"]
    if cap == 6:
        assert content["matches"][0]["text"] == "TARGET"


@pytest.mark.parametrize("mode", ["download", "invalid", "extract", "missing", "blank"])
def test_reading_and_search_report_equivalent_source_errors(monkeypatch, mode):
    class Client(TextDownloadClient):
        async def get_file_content(self, document_id):
            if mode == "download":
                raise RuntimeError("Download unavailable")
            if mode == "missing":
                return None
            if mode == "invalid":
                return b"not a PDF"
            return await super().get_file_content(document_id)

    async def fake_get_client():
        return Client(_make_pdf("" if mode == "blank" else "Some text"))

    monkeypatch.setattr(server, "get_client", fake_get_client)
    if mode == "extract":
        from pypdf._page import PageObject

        def fail_extract(self):
            raise ValueError("Broken page stream")

        monkeypatch.setattr(PageObject, "extract_text", fail_extract)
    reading = asyncio.run(server.mendeley_get_document_text("doc-text"))
    search = asyncio.run(server.mendeley_search_document_text("doc-text", "target"))
    for result in (reading, search):
        content = result.structured_content
        assert content["document_id"] == "doc-text"
        assert content["title"] == "Readable Paper"
        assert content["identifiers"]["doi"] == "10.1234/readable"
        assert content["text_available"] is False
        assert content["file_available"] is (mode not in {"download", "missing"})
        assert result.is_error is (mode in {"download", "invalid", "extract"})
        if mode in {"download", "invalid", "extract"}:
            assert content["error_stage"] == ("download" if mode == "download" else "extraction")


def test_non_bmp_offsets_are_unicode_code_points(monkeypatch):
    from pypdf._page import PageObject

    texts = ["𝑥A", "😀TARGET", "TAIL"]

    async def fake_get_client():
        return TextDownloadClient(_multipage_pdf("page1", "page2", "page3"))

    # Supply exact extracted text so a PDF extractor cannot normalize away the
    # whitespace/Unicode boundary this test is intended to exercise.
    extracted = iter(texts)
    monkeypatch.setattr(PageObject, "extract_text", lambda self: next(extracted))
    monkeypatch.setattr(server, "get_client", fake_get_client)
    result = asyncio.run(server.mendeley_get_document_text("doc-text")).structured_content
    assert result["text"] == "𝑥A\n\n😀TARGET\n\nTAIL"
    assert [(p["start_offset"], p["end_offset"]) for p in result["pages"]] == [
        (0, 2), (4, 11), (13, 17),
    ]
    assert [result["text"][p["start_offset"]:p["end_offset"]] for p in result["pages"]] == texts
    extracted = iter(texts)
    match = asyncio.run(
        server.mendeley_search_document_text("doc-text", "TARGET", context_chars=1)
    ).structured_content["matches"][0]
    assert match["page_number"] == 2
    assert (match["match_start"], match["match_end"], match["passage_start"]) == (1, 7, 0)
    assert match["text"] == "😀TARGET"


@pytest.mark.parametrize(
    "texts, cap, expected, offsets, flags",
    [
        (["", "  ", "ABC"], 2, "AB", [(0, 0), (0, 0), (0, 2)], [False, False, True]),
        (["ABC", "   ", "DEF"], 3, "ABC", [(0, 3), (3, 3), (3, 3)], [False, True, True]),
        (["𝑥A", "😀TARGET", "TAIL"], 10, "𝑥A\n\n😀TARGE",
         [(0, 2), (4, 10), (10, 10)], [False, True, True]),
    ],
)
def test_exact_extracted_text_boundaries(monkeypatch, texts, cap, expected, offsets, flags):
    from pypdf._page import PageObject

    extracted = iter(texts)
    monkeypatch.setattr(PageObject, "extract_text", lambda self: next(extracted))

    async def fake_get_client():
        return TextDownloadClient(_multipage_pdf("one", "two", "three"))

    monkeypatch.setattr(server, "get_client", fake_get_client)
    monkeypatch.setattr(server, "MAX_EXTRACTED_TEXT_CHARS", cap)
    result = asyncio.run(server.mendeley_get_document_text("doc-text")).structured_content
    assert result["text"] == expected
    assert [(p["start_offset"], p["end_offset"]) for p in result["pages"]] == offsets
    assert [p["truncated"] for p in result["pages"]] == flags
    assert result["truncated"] == any(flags)


def test_search_budget_spans_pages_and_counts_omitted_matches(monkeypatch):
    async def fake_get_client():
        return TextDownloadClient(_multipage_pdf("TARGET", "target", "TARGET"))

    monkeypatch.setattr(server, "get_client", fake_get_client)
    monkeypatch.setattr(server, "MAX_EXTRACTED_TEXT_CHARS", 12)
    result = asyncio.run(
        server.mendeley_search_document_text("doc-text", "target", context_chars=0)
    ).structured_content
    assert result["total_matches"] == 3
    assert [(m["page_number"], m["text"]) for m in result["matches"]] == [
        (1, "TARGET"), (2, "target"),
    ]
    assert result["truncated"] is True


@pytest.mark.parametrize("mode", ["validation", "authentication", "range"])
def test_error_payloads_identify_document_and_stage(monkeypatch, mode):
    async def fake_get_client():
        if mode == "authentication":
            raise ValueError("Credentials unavailable")
        return TextDownloadClient(_make_pdf("page"))

    monkeypatch.setattr(server, "get_client", fake_get_client)
    reading = asyncio.run(server.mendeley_get_document_text(
        "doc-text", page_start=0 if mode == "validation" else 2 if mode == "range" else None,
    ))
    results = [reading]
    if mode != "range":
        results.append(asyncio.run(server.mendeley_search_document_text(
            "doc-text", "" if mode == "validation" else "page",
        )))
    for result in results:
        content = result.structured_content
        assert result.is_error
        assert content["document_id"] == "doc-text"
        assert content["error_stage"] == ("validation" if mode == "range" else mode)
        assert content["text_available"] is False
        assert content["file_available"] is (True if mode == "range" else None)


@pytest.mark.parametrize("stage", ["download", "extraction"])
def test_empty_exception_messages_preserve_exception_name(monkeypatch, stage):
    class Client(TextDownloadClient):
        async def get_file_content(self, document_id):
            if stage == "download":
                raise RuntimeError()
            return await super().get_file_content(document_id)

    async def fake_get_client():
        return Client(_make_pdf("page"))

    monkeypatch.setattr(server, "get_client", fake_get_client)
    if stage == "extraction":
        from pypdf._page import PageObject

        def fail_extract(self):
            raise RuntimeError()

        monkeypatch.setattr(PageObject, "extract_text", fail_extract)
    for result in [
        asyncio.run(server.mendeley_get_document_text("doc-text")),
        asyncio.run(server.mendeley_search_document_text("doc-text", "page")),
    ]:
        assert result.is_error
        assert "RuntimeError" in result.structured_content["message"]


@pytest.mark.parametrize("value, expected", [(None, 123), ("5", 5), (" 9 ", 9)])
def test_positive_output_limit_configuration(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("MENDELEY_MCP_MAX_TEXT_CHARS", raising=False)
    else:
        monkeypatch.setenv("MENDELEY_MCP_MAX_TEXT_CHARS", value)
    assert server._env_output_limit("MENDELEY_MCP_MAX_TEXT_CHARS", 123) == expected


@pytest.mark.parametrize("name, value, requirement", [
    ("MENDELEY_MCP_MAX_TEXT_CHARS", "0", "a positive integer"),
    ("MENDELEY_MCP_MAX_TEXT_CHARS", "-5", "a positive integer"),
    ("MENDELEY_MCP_MAX_TEXT_CHARS", "not-an-integer", "a positive integer"),
    ("MENDELEY_MCP_MAX_FILE_BYTES", "-5", "an integer greater than or equal to zero"),
    ("MENDELEY_MCP_MAX_FILE_BYTES", "not-an-integer", "an integer greater than or equal to zero"),
])
def test_invalid_output_limit_rejected_at_startup(monkeypatch, name, value, requirement):
    import os
    import subprocess
    import sys

    env = os.environ.copy()
    env["MENDELEY_MCP_MAX_TEXT_CHARS"] = "10"
    env["MENDELEY_MCP_MAX_FILE_BYTES"] = "10"
    env[name] = value
    result = subprocess.run(
        [sys.executable, "-c", "from mendeley_mcp import server"],
        env=env, capture_output=True, text=True, timeout=15,
    )
    assert result.returncode != 0
    assert f"{name} must be {requirement}" in result.stderr


@pytest.mark.parametrize("empty", [False, True])
def test_zero_file_limit_keeps_metadata_only_mode(monkeypatch, empty):
    monkeypatch.setenv("MENDELEY_MCP_MAX_FILE_BYTES", "0")
    limit = server._env_output_limit("MENDELEY_MCP_MAX_FILE_BYTES", 123, allow_zero=True)
    assert limit == 0
    monkeypatch.setattr(server, "MAX_EMBEDDED_FILE_BYTES", limit)
    pdf = b"" if empty else _make_pdf("readable")

    async def fake_get_client():
        return TextDownloadClient(pdf)

    monkeypatch.setattr(server, "get_client", fake_get_client)
    result = asyncio.run(server.mendeley_get_file_content("doc-text"))
    assert not result.is_error
    assert result.structured_content["file_available"] is True
    assert result.structured_content["size_bytes"] == len(pdf)
    assert all(block.type == "text" for block in result.content)
    assert "embedding is disabled" in result.content[0].text


def test_zero_file_limit_is_valid_at_startup(monkeypatch):
    import os
    import subprocess
    import sys

    env = os.environ.copy()
    env["MENDELEY_MCP_MAX_FILE_BYTES"] = "0"
    env["MENDELEY_MCP_MAX_TEXT_CHARS"] = "10"
    result = subprocess.run(
        [sys.executable, "-c",
         "from mendeley_mcp import server; print(server.MAX_EMBEDDED_FILE_BYTES)"],
        env=env, capture_output=True, text=True, timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "0"


async def test_mendeley_get_document_returns_full_untruncated_fields(
    patched_server_client: tuple[SimpleNamespace, AsyncMock],
) -> None:
    """The single-document view must carry everything listings do, in full."""
    client, _ = patched_server_client
    client.get_document = AsyncMock(
        return_value=Document(
            id="doc-123",
            title="A Paper",
            type="journal",
            authors=[{"first_name": "Ada", "last_name": "Lovelace"}],
            abstract="a" * 900,
            starred=True,
            read=True,
            notes="n" * 900,
            volume="12",
            pages="101-115",
            publisher="Springer",
            created="2024-01-01",
            last_modified="2024-02-01",
        )
    )

    payload = _decode_tool_result(await server.mendeley_get_document("doc-123"))

    assert payload["starred"] is True and payload["read"] is True
    assert (payload["volume"], payload["pages"], payload["publisher"]) == (
        "12", "101-115", "Springer",
    )
    assert payload["abstract"] == "a" * 900
    assert payload["notes"] == "n" * 900
    assert payload["authors"] == [{"first_name": "Ada", "last_name": "Lovelace"}]
    assert (payload["created"], payload["last_modified"]) == ("2024-01-01", "2024-02-01")
