"""Tests for the Mendeley API client."""

from unittest.mock import AsyncMock, Mock, call

import httpx
import pytest

from mendeley_mcp.client import Document, Folder, MendeleyCredentials

FOLDER_MEDIA_TYPE = "application/vnd.mendeley-folder.1+json"
DOCUMENT_MEDIA_TYPE = "application/vnd.mendeley-document.1+json"
ANNOTATION_MEDIA_TYPE = "application/vnd.mendeley-annotation.1+json"
BIBTEX_MEDIA_TYPE = "application/x-bibtex"


def make_json_response(payload):
    """Build a mock response object with a JSON payload."""
    response = Mock()
    response.json.return_value = payload
    return response


@pytest.fixture
def anyio_backend():
    """Run async client tests only on the asyncio backend."""
    return "asyncio"


class TestMendeleyCredentials:
    """Tests for MendeleyCredentials."""

    def test_create_credentials(self):
        """Test creating credentials."""
        creds = MendeleyCredentials(
            client_id="test-id",
            client_secret="test-secret",
            access_token="test-access",
            refresh_token="test-refresh",
        )
        assert creds.client_id == "test-id"
        assert creds.client_secret == "test-secret"
        assert creds.access_token == "test-access"
        assert creds.refresh_token == "test-refresh"

    def test_credentials_without_tokens(self):
        """Test credentials without optional tokens."""
        creds = MendeleyCredentials(
            client_id="test-id",
            client_secret="test-secret",
        )
        assert creds.access_token is None
        assert creds.refresh_token is None


class TestDocument:
    """Tests for Document model."""

    def test_from_api(self):
        """Test creating document from API response."""
        api_data = {
            "id": "doc-123",
            "title": "Test Paper",
            "type": "journal",
            "authors": [
                {"first_name": "John", "last_name": "Doe"},
                {"first_name": "Jane", "last_name": "Smith"},
            ],
            "year": 2024,
            "abstract": "This is a test abstract.",
            "source": "Nature",
            "identifiers": {"doi": "10.1234/test"},
            "starred": True,
            "read": True,
            "notes": "Key paper for chapter 2.",
            "volume": "12",
            "pages": "101-115",
            "publisher": "Springer",
        }
        doc = Document.from_api(api_data)

        assert (doc.starred, doc.read, doc.notes) == (True, True, "Key paper for chapter 2.")
        assert (doc.volume, doc.pages, doc.publisher) == ("12", "101-115", "Springer")
        assert doc.id == "doc-123"
        assert doc.title == "Test Paper"
        assert doc.type == "journal"
        assert len(doc.authors) == 2
        assert doc.year == 2024
        assert doc.abstract == "This is a test abstract."
        assert doc.source == "Nature"
        assert doc.identifiers == {"doi": "10.1234/test"}

    def test_from_api_minimal(self):
        """Test creating document with minimal data."""
        api_data = {
            "id": "doc-456",
        }
        doc = Document.from_api(api_data)

        assert doc.id == "doc-456"
        assert doc.title == "Untitled"
        assert doc.type == "unknown"
        assert doc.authors == []
        assert (doc.starred, doc.read) == (False, False)
        assert (doc.notes, doc.volume, doc.pages, doc.publisher) == (None, None, None, None)

    def test_format_citation(self):
        """Test citation formatting."""
        doc = Document(
            id="doc-123",
            title="A Great Paper",
            type="journal",
            authors=[
                {"first_name": "Albert", "last_name": "Einstein"},
            ],
            year=1905,
            source="Annalen der Physik",
        )
        citation = doc.format_citation()

        assert "Einstein, A." in citation
        assert "(1905)" in citation
        assert "A Great Paper" in citation
        assert "Annalen der Physik" in citation

    def test_format_citation_many_authors(self):
        """Test citation formatting with many authors."""
        doc = Document(
            id="doc-123",
            title="Collaborative Work",
            type="journal",
            authors=[
                {"first_name": "A", "last_name": "Author1"},
                {"first_name": "B", "last_name": "Author2"},
                {"first_name": "C", "last_name": "Author3"},
                {"first_name": "D", "last_name": "Author4"},
            ],
            year=2024,
        )
        citation = doc.format_citation()

        assert "et al." in citation
        assert "Author4" not in citation


class TestFolder:
    """Tests for Folder model."""

    def test_from_api(self):
        """Test creating folder from API response."""
        api_data = {
            "id": "folder-123",
            "name": "My Collection",
            "parent_id": "folder-parent",
            "created": "2024-01-01T00:00:00Z",
        }
        folder = Folder.from_api(api_data)

        assert folder.id == "folder-123"
        assert folder.name == "My Collection"
        assert folder.parent_id == "folder-parent"
        assert folder.created == "2024-01-01T00:00:00Z"

    def test_from_api_root_folder(self):
        """Test creating root folder without parent."""
        api_data = {
            "id": "folder-root",
            "name": "Root",
        }
        folder = Folder.from_api(api_data)

        assert folder.id == "folder-root"
        assert folder.parent_id is None


class TestMendeleyClientFolderManagement:
    """Tests for folder-management methods on the client."""

    @pytest.mark.anyio
    async def test_create_folder_root_success(
        self,
        mendeley_client,
        root_folder_create_request,
        sample_folder_data,
    ):
        """Test creating a root folder."""
        request_mock = AsyncMock(return_value=make_json_response(sample_folder_data))
        mendeley_client._request = request_mock

        folder = await mendeley_client.create_folder(**root_folder_create_request)

        assert folder == Folder.from_api(sample_folder_data)
        request_mock.assert_awaited_once_with(
            "POST",
            "/folders",
            accept=FOLDER_MEDIA_TYPE,
            json=root_folder_create_request,
            headers={"Content-Type": FOLDER_MEDIA_TYPE},
        )

    @pytest.mark.anyio
    async def test_create_folder_nested_success(
        self,
        mendeley_client,
        nested_folder_create_request,
        sample_nested_folder_data,
    ):
        """Test creating a nested folder under a parent."""
        request_mock = AsyncMock(return_value=make_json_response(sample_nested_folder_data))
        mendeley_client._request = request_mock

        folder = await mendeley_client.create_folder(**nested_folder_create_request)

        assert folder == Folder.from_api(sample_nested_folder_data)
        request_mock.assert_awaited_once_with(
            "POST",
            "/folders",
            accept=FOLDER_MEDIA_TYPE,
            json=nested_folder_create_request,
            headers={"Content-Type": FOLDER_MEDIA_TYPE},
        )

    @pytest.mark.anyio
    async def test_create_folder_group_success(
        self,
        mendeley_client,
        group_folder_create_request,
        sample_group_folder_data,
    ):
        """Test creating a folder in a shared group context."""
        request_mock = AsyncMock(return_value=make_json_response(sample_group_folder_data))
        mendeley_client._request = request_mock

        folder = await mendeley_client.create_folder(**group_folder_create_request)

        assert folder == Folder.from_api(sample_group_folder_data)
        request_mock.assert_awaited_once_with(
            "POST",
            "/folders",
            accept=FOLDER_MEDIA_TYPE,
            json=group_folder_create_request,
            headers={"Content-Type": FOLDER_MEDIA_TYPE},
        )

    @pytest.mark.anyio
    async def test_rename_folder_success(
        self,
        mendeley_client,
        folder_rename_request,
        renamed_folder_data,
    ):
        """Test renaming a folder returns the folder's post-rename state."""
        request_mock = AsyncMock(
            side_effect=[
                Mock(),
                make_json_response(renamed_folder_data),
            ]
        )
        mendeley_client._request = request_mock

        folder = await mendeley_client.rename_folder(**folder_rename_request)

        assert folder == Folder.from_api(renamed_folder_data)
        assert request_mock.await_args_list == [
            call(
                "PATCH",
                f"/folders/{folder_rename_request['folder_id']}",
                accept=FOLDER_MEDIA_TYPE,
                json={"name": folder_rename_request["name"]},
                headers={"Content-Type": FOLDER_MEDIA_TYPE},
            ),
            call(
                "GET",
                f"/folders/{folder_rename_request['folder_id']}",
                accept=FOLDER_MEDIA_TYPE,
            ),
        ]

    @pytest.mark.anyio
    async def test_delete_folder_success(
        self,
        mendeley_client,
        folder_delete_request,
        folder_delete_result,
    ):
        """Test deleting a folder with a no-payload upstream success response."""
        request_mock = AsyncMock(return_value=Mock())
        mendeley_client._request = request_mock

        result = await mendeley_client.delete_folder(**folder_delete_request)

        assert result == folder_delete_result
        request_mock.assert_awaited_once_with(
            "DELETE",
            f"/folders/{folder_delete_request['folder_id']}",
            accept=FOLDER_MEDIA_TYPE,
        )

    @pytest.mark.anyio
    async def test_add_document_to_folder_success(
        self,
        mendeley_client,
        folder_assignment_request,
        folder_assignment_result,
    ):
        """Test adding a document to a folder."""
        request_mock = AsyncMock(return_value=make_json_response({}))
        mendeley_client._request = request_mock

        result = await mendeley_client.add_document_to_folder(**folder_assignment_request)

        assert result == folder_assignment_result
        request_mock.assert_awaited_once_with(
            "POST",
            f"/folders/{folder_assignment_request['folder_id']}/documents",
            accept=DOCUMENT_MEDIA_TYPE,
            json={"id": folder_assignment_request["document_id"]},
            headers={"Content-Type": DOCUMENT_MEDIA_TYPE},
        )

    @pytest.mark.anyio
    async def test_create_folder_propagates_upstream_failure(
        self,
        mendeley_client,
        root_folder_create_request,
    ):
        """Test that upstream create-folder failures are not swallowed."""
        request = httpx.Request("POST", "https://api.mendeley.com/folders")
        response = httpx.Response(403, request=request)
        error = httpx.HTTPStatusError(
            "upstream rejected folder creation",
            request=request,
            response=response,
        )
        request_mock = AsyncMock(side_effect=error)
        mendeley_client._request = request_mock

        with pytest.raises(httpx.HTTPStatusError, match="upstream rejected folder creation"):
            await mendeley_client.create_folder(**root_folder_create_request)

        request_mock.assert_awaited_once_with(
            "POST",
            "/folders",
            accept=FOLDER_MEDIA_TYPE,
            json=root_folder_create_request,
            headers={"Content-Type": FOLDER_MEDIA_TYPE},
        )

    @pytest.mark.anyio
    async def test_rename_folder_propagates_upstream_failure(
        self,
        mendeley_client,
        folder_rename_request,
    ):
        """Test that upstream rename-folder failures are not swallowed."""
        request = httpx.Request(
            "PATCH",
            f"https://api.mendeley.com/folders/{folder_rename_request['folder_id']}",
        )
        response = httpx.Response(409, request=request)
        error = httpx.HTTPStatusError(
            "upstream rejected folder rename",
            request=request,
            response=response,
        )
        request_mock = AsyncMock(side_effect=error)
        mendeley_client._request = request_mock

        with pytest.raises(httpx.HTTPStatusError, match="upstream rejected folder rename"):
            await mendeley_client.rename_folder(**folder_rename_request)

        request_mock.assert_awaited_once_with(
            "PATCH",
            f"/folders/{folder_rename_request['folder_id']}",
            accept=FOLDER_MEDIA_TYPE,
            json={"name": folder_rename_request["name"]},
            headers={"Content-Type": FOLDER_MEDIA_TYPE},
        )

    @pytest.mark.anyio
    async def test_delete_folder_propagates_upstream_failure(
        self,
        mendeley_client,
        folder_delete_request,
    ):
        """Test that upstream delete-folder failures are not swallowed."""
        request = httpx.Request(
            "DELETE",
            f"https://api.mendeley.com/folders/{folder_delete_request['folder_id']}",
        )
        response = httpx.Response(500, request=request)
        error = httpx.HTTPStatusError(
            "upstream rejected folder deletion",
            request=request,
            response=response,
        )
        request_mock = AsyncMock(side_effect=error)
        mendeley_client._request = request_mock

        with pytest.raises(httpx.HTTPStatusError, match="upstream rejected folder deletion"):
            await mendeley_client.delete_folder(**folder_delete_request)

        request_mock.assert_awaited_once_with(
            "DELETE",
            f"/folders/{folder_delete_request['folder_id']}",
            accept=FOLDER_MEDIA_TYPE,
        )

    @pytest.mark.anyio
    async def test_add_document_to_folder_propagates_upstream_failure(
        self,
        mendeley_client,
        folder_assignment_request,
    ):
        """Test that upstream folder-assignment failures are not swallowed."""
        request = httpx.Request(
            "POST",
            f"https://api.mendeley.com/folders/{folder_assignment_request['folder_id']}/documents",
        )
        response = httpx.Response(409, request=request)
        error = httpx.HTTPStatusError(
            "upstream rejected folder assignment",
            request=request,
            response=response,
        )
        request_mock = AsyncMock(side_effect=error)
        mendeley_client._request = request_mock

        with pytest.raises(httpx.HTTPStatusError, match="upstream rejected folder assignment"):
            await mendeley_client.add_document_to_folder(**folder_assignment_request)

        request_mock.assert_awaited_once_with(
            "POST",
            f"/folders/{folder_assignment_request['folder_id']}/documents",
            accept=DOCUMENT_MEDIA_TYPE,
            json={"id": folder_assignment_request["document_id"]},
            headers={"Content-Type": DOCUMENT_MEDIA_TYPE},
        )


class TestMendeleyClientDocumentManagement:
    """Tests for document update/delete, annotations, and BibTeX export."""

    @pytest.mark.anyio
    async def test_update_document_patches_then_returns_server_state(
        self,
        mendeley_client,
        sample_document_data,
    ):
        """Test that update PATCHes the fields and returns the refetched document."""
        from mendeley_mcp.client import Document

        updated_data = {**sample_document_data, "title": "Corrected Title"}
        request_mock = AsyncMock(
            side_effect=[
                Mock(),
                make_json_response(updated_data),
            ]
        )
        mendeley_client._request = request_mock

        doc = await mendeley_client.update_document(
            document_id=sample_document_data["id"],
            updates={"title": "Corrected Title"},
        )

        assert doc == Document.from_api(updated_data)
        assert request_mock.await_args_list == [
            call(
                "PATCH",
                f"/documents/{sample_document_data['id']}",
                accept=DOCUMENT_MEDIA_TYPE,
                json={"title": "Corrected Title"},
                headers={"Content-Type": DOCUMENT_MEDIA_TYPE},
            ),
            call(
                "GET",
                f"/documents/{sample_document_data['id']}",
                accept=DOCUMENT_MEDIA_TYPE,
                params={"view": "all"},
            ),
        ]

    @pytest.mark.anyio
    async def test_delete_document_returns_confirmation(self, mendeley_client):
        """Test deleting a document returns a deterministic confirmation."""
        request_mock = AsyncMock(return_value=Mock())
        mendeley_client._request = request_mock

        result = await mendeley_client.delete_document("doc-123")

        assert result == {"id": "doc-123", "status": "deleted"}
        request_mock.assert_awaited_once_with(
            "DELETE",
            "/documents/doc-123",
            accept=DOCUMENT_MEDIA_TYPE,
        )

    @pytest.mark.anyio
    async def test_remove_document_from_folder_returns_confirmation(
        self,
        mendeley_client,
    ):
        """Test removing a document from a folder returns a confirmation."""
        request_mock = AsyncMock(return_value=Mock())
        mendeley_client._request = request_mock

        result = await mendeley_client.remove_document_from_folder(
            folder_id="folder-123",
            document_id="doc-456",
        )

        assert result == {
            "folder_id": "folder-123",
            "document_id": "doc-456",
            "status": "removed",
        }
        request_mock.assert_awaited_once_with(
            "DELETE",
            "/folders/folder-123/documents/doc-456",
            accept=DOCUMENT_MEDIA_TYPE,
        )

    @pytest.mark.anyio
    async def test_get_annotations_requests_annotation_media_type(
        self,
        mendeley_client,
    ):
        """Test annotations are fetched with the annotation media type."""
        annotations = [
            {"id": "ann-1", "type": "highlight", "positions": [{"page": 2}]},
        ]
        request_mock = AsyncMock(return_value=make_json_response(annotations))
        mendeley_client._request = request_mock

        result = await mendeley_client.get_annotations("doc-123", limit=10)

        assert result == annotations
        request_mock.assert_awaited_once_with(
            "GET",
            "/annotations",
            accept=ANNOTATION_MEDIA_TYPE,
            params={"document_id": "doc-123", "limit": 10},
        )

    @pytest.mark.anyio
    async def test_add_note_posts_note_annotation(self, mendeley_client):
        """Test a note is created as a 'note' annotation with the annotation media type."""
        created = {"id": "ann-9", "type": "note", "text": "Read section 3"}
        request_mock = AsyncMock(return_value=make_json_response(created))
        mendeley_client._request = request_mock

        result = await mendeley_client.add_note("doc-123", "Read section 3")

        assert result == created
        request_mock.assert_awaited_once_with(
            "POST",
            "/annotations",
            accept=ANNOTATION_MEDIA_TYPE,
            json={"document_id": "doc-123", "type": "note", "text": "Read section 3"},
            headers={"Content-Type": ANNOTATION_MEDIA_TYPE},
        )

    @staticmethod
    def _note_post_error(status_code):
        request = httpx.Request("POST", "https://api.mendeley.com/annotations")
        return httpx.HTTPStatusError(
            "note post rejected",
            request=request,
            response=httpx.Response(status_code, request=request),
        )

    @pytest.mark.anyio
    async def test_add_note_appends_when_note_exists(self, mendeley_client):
        """Test a 409 on create falls back to appending to the existing note."""
        merged = {"id": "doc-123", "type": "note", "text": "First\n\nSecond"}
        request_mock = AsyncMock(
            side_effect=[
                self._note_post_error(409),
                make_json_response({"id": "doc-123", "type": "note", "text": "First"}),
                make_json_response(merged),
            ]
        )
        mendeley_client._request = request_mock

        result = await mendeley_client.add_note("doc-123", "Second")

        assert result == merged
        assert request_mock.await_args_list == [
            call(
                "POST",
                "/annotations",
                accept=ANNOTATION_MEDIA_TYPE,
                json={"document_id": "doc-123", "type": "note", "text": "Second"},
                headers={"Content-Type": ANNOTATION_MEDIA_TYPE},
            ),
            call("GET", "/annotations/doc-123", accept=ANNOTATION_MEDIA_TYPE),
            call(
                "PATCH",
                "/annotations/doc-123",
                accept=ANNOTATION_MEDIA_TYPE,
                json={"text": "First\n\nSecond"},
                headers={"Content-Type": ANNOTATION_MEDIA_TYPE},
            ),
        ]

    @pytest.mark.anyio
    async def test_add_note_append_to_empty_note_has_no_leading_gap(self, mendeley_client):
        """Test appending to an empty existing note does not prepend blank lines."""
        request_mock = AsyncMock(
            side_effect=[
                self._note_post_error(409),
                make_json_response({"id": "doc-123", "type": "note", "text": None}),
                make_json_response({"id": "doc-123", "type": "note", "text": "Only"}),
            ]
        )
        mendeley_client._request = request_mock

        await mendeley_client.add_note("doc-123", "Only")

        assert request_mock.await_args_list[2].kwargs["json"] == {"text": "Only"}

    @pytest.mark.anyio
    async def test_add_note_propagates_non_conflict_errors(self, mendeley_client):
        """Test only 409 triggers the append path; other failures are raised."""
        request_mock = AsyncMock(side_effect=self._note_post_error(404))
        mendeley_client._request = request_mock

        with pytest.raises(httpx.HTTPStatusError):
            await mendeley_client.add_note("doc-123", "Text")

        request_mock.assert_awaited_once()

    @pytest.mark.anyio
    async def test_export_bibtex_for_single_document(self, mendeley_client):
        """Test single-document BibTeX export uses the bibtex accept header."""
        bibtex = "@article{key,\n  title = {A Paper}\n}\n"
        response = Mock()
        response.text = bibtex
        request_mock = AsyncMock(return_value=response)
        mendeley_client._request = request_mock

        result = await mendeley_client.export_bibtex(document_id="doc-123")

        assert result == bibtex
        request_mock.assert_awaited_once_with(
            "GET",
            "/documents/doc-123",
            accept=BIBTEX_MEDIA_TYPE,
        )

    @pytest.mark.anyio
    async def test_export_bibtex_for_folder(self, mendeley_client):
        """Test folder BibTeX export scopes the document listing to the folder."""
        bibtex = "@article{a,}\n@article{b,}\n"
        response = Mock()
        response.text = bibtex
        request_mock = AsyncMock(return_value=response)
        mendeley_client._request = request_mock

        result = await mendeley_client.export_bibtex(folder_id="folder-123", limit=25)

        assert result == bibtex
        request_mock.assert_awaited_once_with(
            "GET",
            "/documents",
            accept=BIBTEX_MEDIA_TYPE,
            params={"folder_id": "folder-123", "limit": 25},
        )

    @pytest.mark.anyio
    async def test_export_bibtex_requires_a_target(self, mendeley_client):
        """Test BibTeX export rejects calls with neither document nor folder."""
        request_mock = AsyncMock()
        mendeley_client._request = request_mock

        with pytest.raises(ValueError, match="document_id or folder_id"):
            await mendeley_client.export_bibtex()

        request_mock.assert_not_awaited()


class TestGetFileContent:
    """Tests for file download redirect handling."""

    @pytest.mark.anyio
    async def test_get_file_content_follows_303_redirect(
        self,
        mendeley_client,
        monkeypatch,
    ):
        """Mendeley answers the file lookup with a 303 to S3; follow its Location."""
        import mendeley_mcp.client as client_module

        redirect_request = httpx.Request(
            "GET", "https://api.mendeley.com/files/file-1"
        )
        redirect_response = httpx.Response(
            303,
            request=redirect_request,
            headers={"Location": "https://files.example.com/signed-url"},
        )
        redirect_error = httpx.HTTPStatusError(
            "Redirect response '303 See Other'",
            request=redirect_request,
            response=redirect_response,
        )
        request_mock = AsyncMock(
            side_effect=[
                make_json_response([{"id": "file-1"}]),
                redirect_error,
            ]
        )
        mendeley_client._request = request_mock

        downloaded = {}

        class FakeDownloadClient:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

            async def get(self, url):
                downloaded["url"] = url
                response = Mock()
                response.content = b"%PDF-1.7 fake"
                response.raise_for_status = Mock()
                return response

        monkeypatch.setattr(
            client_module.httpx, "AsyncClient", FakeDownloadClient
        )

        content = await mendeley_client.get_file_content("doc-123")

        assert content == b"%PDF-1.7 fake"
        assert downloaded["url"] == "https://files.example.com/signed-url"

    @pytest.mark.anyio
    async def test_get_file_content_propagates_non_redirect_errors(
        self,
        mendeley_client,
    ):
        """Genuine HTTP errors on the file lookup should not be swallowed."""
        request = httpx.Request("GET", "https://api.mendeley.com/files/file-1")
        response = httpx.Response(500, request=request)
        error = httpx.HTTPStatusError(
            "server error", request=request, response=response
        )
        request_mock = AsyncMock(
            side_effect=[
                make_json_response([{"id": "file-1"}]),
                error,
            ]
        )
        mendeley_client._request = request_mock

        with pytest.raises(httpx.HTTPStatusError, match="server error"):
            await mendeley_client.get_file_content("doc-123")


class TestFolderPagination:
    """Tests for listing folders across Mendeley's Link-header pagination."""

    @staticmethod
    def _use_transport(mendeley_client, handler):
        mendeley_client._client = httpx.AsyncClient(
            base_url="https://api.mendeley.com",
            transport=httpx.MockTransport(handler),
        )

    @staticmethod
    def _folders(start, stop):
        return [{"id": f"f{i}", "name": f"Folder {i}"} for i in range(start, stop)]

    @pytest.mark.anyio
    async def test_get_folders_follows_next_links(self, mendeley_client):
        """Test that every page is fetched, not just the first."""
        next_url = "https://api.mendeley.com/folders?marker=f19&limit=500"
        seen = []

        def handler(request):
            seen.append(request)
            if request.url.params.get("marker") is None:
                return httpx.Response(
                    200,
                    json=self._folders(0, 20),
                    headers={"Link": f'<{next_url}>; rel="next"'},
                )
            return httpx.Response(200, json=self._folders(20, 28))

        self._use_transport(mendeley_client, handler)

        folders = await mendeley_client.get_folders()

        assert [f.id for f in folders] == [f"f{i}" for i in range(28)]
        assert seen[0].url.params["limit"] == "500"
        assert str(seen[1].url) == next_url
        assert all(r.headers["Accept"] == FOLDER_MEDIA_TYPE for r in seen)

    @pytest.mark.anyio
    async def test_get_folders_single_page(self, mendeley_client):
        """Test that a response without a next link makes one request."""
        calls = []

        def handler(request):
            calls.append(request)
            return httpx.Response(200, json=self._folders(0, 6))

        self._use_transport(mendeley_client, handler)

        folders = await mendeley_client.get_folders()

        assert len(folders) == 6
        assert len(calls) == 1
        assert calls[0].headers["Accept"] == FOLDER_MEDIA_TYPE

    @pytest.mark.anyio
    async def test_get_folders_refuses_off_host_next_link(self, mendeley_client):
        """Test that the bearer token is never sent to a non-Mendeley host."""
        calls = []

        def handler(request):
            calls.append(request)
            return httpx.Response(
                200,
                json=self._folders(0, 2),
                headers={"Link": '<https://evil.example/folders?marker=x>; rel="next"'},
            )

        self._use_transport(mendeley_client, handler)

        with pytest.raises(ValueError, match="pagination link"):
            await mendeley_client.get_folders()
        assert len(calls) == 1

    @pytest.mark.anyio
    async def test_get_folders_stops_runaway_pagination(self, mendeley_client):
        """Test that a next link that never ends does not loop forever."""
        from mendeley_mcp.client import MAX_PAGES

        calls = []

        def handler(request):
            calls.append(request)
            return httpx.Response(
                200,
                json=self._folders(0, 1),
                headers={
                    "Link": '<https://api.mendeley.com/folders?marker=f0>; rel="next"'
                },
            )

        self._use_transport(mendeley_client, handler)

        with pytest.raises(ValueError, match="exceeded"):
            await mendeley_client.get_folders()
        assert len(calls) == MAX_PAGES


class TestDocumentPagination:
    """Tests for listing and searching documents past a single page."""

    @staticmethod
    def _use_transport(mendeley_client, handler):
        mendeley_client._client = httpx.AsyncClient(
            base_url="https://api.mendeley.com",
            transport=httpx.MockTransport(handler),
        )

    @staticmethod
    def _docs(start, stop):
        return [{"id": f"d{i}", "title": f"Doc {i}"} for i in range(start, stop)]

    @staticmethod
    def _paged_handler(seen, total):
        """Serve `total` documents in pages sized by the request's limit."""

        def handler(request):
            seen.append(request)
            size = int(request.url.params["limit"])
            start = int(request.url.params.get("marker", "0"))
            stop = min(start + size, total)
            headers = {}
            if stop < total:
                next_url = request.url.copy_merge_params({"marker": str(stop)})
                headers["Link"] = f'<{next_url}>; rel="next"'
            docs = TestDocumentPagination._docs(start, stop)
            return httpx.Response(200, json=docs, headers=headers)

        return handler

    @pytest.mark.anyio
    async def test_get_documents_pages_past_500(self, mendeley_client):
        """Test that a limit above the API's page size is filled across pages."""
        seen = []
        self._use_transport(mendeley_client, self._paged_handler(seen, 1200))

        documents = await mendeley_client.get_documents(limit=600, sort="title", order="asc")

        assert [d.id for d in documents] == [f"d{i}" for i in range(600)]
        assert len(seen) == 2
        assert seen[0].url.params["limit"] == "500"
        # The next link carries the sort forward, so ordering holds across pages.
        assert seen[1].url.params["sort"] == "title"
        assert seen[1].url.params["marker"] == "500"
        assert all(r.headers["Accept"] == DOCUMENT_MEDIA_TYPE for r in seen)

    @pytest.mark.anyio
    async def test_get_documents_returns_whole_library_below_limit(self, mendeley_client):
        """Test that paging ends when the library runs out before the limit."""
        seen = []
        self._use_transport(mendeley_client, self._paged_handler(seen, 730))

        documents = await mendeley_client.get_documents(limit=5000)

        assert len(documents) == 730
        assert len(seen) == 2

    @pytest.mark.anyio
    async def test_get_documents_small_limit_makes_one_request(self, mendeley_client):
        """Test that a limit within one page requests exactly that many."""
        seen = []
        self._use_transport(mendeley_client, self._paged_handler(seen, 1200))

        documents = await mendeley_client.get_documents(limit=50)

        assert len(documents) == 50
        assert len(seen) == 1
        assert seen[0].url.params["limit"] == "50"

    @pytest.mark.anyio
    async def test_search_library_pages_in_hundreds(self, mendeley_client):
        """Test that library search stays within the search page size of 100."""
        seen = []
        self._use_transport(mendeley_client, self._paged_handler(seen, 400))

        documents = await mendeley_client.search_library("graph", limit=250)

        assert [d.id for d in documents] == [f"d{i}" for i in range(250)]
        assert [r.url.params["limit"] for r in seen] == ["100", "100", "100"]
        assert all(r.url.params["query"] == "graph" for r in seen)
        assert all(r.url.params["view"] == "all" for r in seen)
        assert not any("min_year" in r.url.params for r in seen)

    @pytest.mark.anyio
    async def test_search_library_year_uses_native_year_bounds(self, mendeley_client):
        """Test year maps to min_year/max_year; Mendeley ignores a year= parameter."""
        seen = []
        self._use_transport(mendeley_client, self._paged_handler(seen, 5))

        await mendeley_client.search_library("rag", limit=5, year=2024)

        params = seen[0].url.params
        assert (params["min_year"], params["max_year"]) == ("2024", "2024")
        assert "year" not in params

    @pytest.mark.anyio
    async def test_search_library_filters_author_tag_folder_locally(self, mendeley_client):
        """Test author, tag, and folder filter matches across pages, not in the request."""
        # Page 1 has one full match; page 2 has another, so limit=2 needs both pages.
        pages = [
            [
                {"id": "hit-1", "title": "A",
                 "authors": [{"first_name": "Soyeong", "last_name": "Jeong"}],
                 "tags": ["RAG"], "folder_uuids": ["f1"]},
                {"id": "wrong-author", "title": "B", "authors": [{"last_name": "Smith"}],
                 "tags": ["rag"], "folder_uuids": ["f1"]},
                {"id": "wrong-tag", "title": "C", "authors": [{"last_name": "Jeong"}],
                 "tags": ["ragged"], "folder_uuids": ["f1"]},
            ],
            [
                {"id": "wrong-folder", "title": "D", "authors": [{"last_name": "Jeong"}],
                 "tags": ["rag"], "folder_uuids": ["f2"]},
                {"id": "hit-2", "title": "E", "authors": [{"last_name": "JEONG"}],
                 "tags": ["rag"], "folder_uuids": ["f2", "f1"]},
            ],
        ]
        seen = []

        def handler(request):
            seen.append(request)
            index = len(seen) - 1
            headers = {}
            if index + 1 < len(pages):
                next_url = request.url.copy_merge_params({"marker": str(index + 1)})
                headers["Link"] = f'<{next_url}>; rel="next"'
            return httpx.Response(200, json=pages[index], headers=headers)

        self._use_transport(mendeley_client, handler)

        documents = await mendeley_client.search_library(
            "rag", limit=2, author="jeong", tag="rag", folder_id="f1"
        )

        assert [d.id for d in documents] == ["hit-1", "hit-2"]
        assert len(seen) == 2
        for request in seen:
            assert not {"author", "tag", "folder_id"} & set(request.url.params)
        assert seen[0].url.params["limit"] == "100"

    @pytest.mark.anyio
    async def test_empty_page_ends_pagination(self, mendeley_client):
        """Test that an empty page with a next link does not loop."""
        calls = []

        def handler(request):
            calls.append(request)
            return httpx.Response(
                200,
                json=[],
                headers={"Link": '<https://api.mendeley.com/documents?marker=x>; rel="next"'},
            )

        self._use_transport(mendeley_client, handler)

        assert await mendeley_client.get_documents(limit=1000) == []
        assert len(calls) == 1


def test_signed_download_query_is_redacted_from_httpx_logs(caplog):
    import logging

    url = httpx.URL("https://example.com/paper.pdf?X-Amz-Signature=secret&token=secret")
    with caplog.at_level(logging.INFO, logger="httpx"):
        logging.getLogger("httpx").info(
            'HTTP Request: %s %s "%s %d %s"', "GET", url, "HTTP/1.1", 200, "OK"
        )
    assert "secret" not in caplog.text
    assert "X-Amz-Signature" not in caplog.text
    assert "paper.pdf?REDACTED" in caplog.text


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["status", "network"])
async def test_signed_download_errors_do_not_expose_url(mendeley_client, monkeypatch, failure):
    from unittest.mock import AsyncMock

    client = mendeley_client
    secret_url = "https://example.com/paper.pdf?X-Amz-Signature=secret"
    files = httpx.Response(200, json=[{"id": "file-1"}])
    redirect = httpx.Response(303, headers={"Location": secret_url})
    monkeypatch.setattr(client, "_request_file_resource", AsyncMock(side_effect=[files, redirect]))
    request = httpx.Request("GET", secret_url)
    error = (
        httpx.HTTPStatusError("download failed", request=request, response=httpx.Response(403))
        if failure == "status"
        else httpx.ConnectError("network failed " + secret_url, request=request)
    )
    monkeypatch.setattr(httpx.AsyncClient, "get", AsyncMock(side_effect=error))
    with pytest.raises(RuntimeError) as caught:
        await client.get_file_content("doc-1")
    assert "secret" not in str(caught.value)
    assert "PDF download failed" in str(caught.value)


@pytest.mark.anyio
async def test_real_httpx_request_redacts_signed_query(caplog):
    import logging

    with caplog.at_level(logging.INFO, logger="httpx"):
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: httpx.Response(200))
        ) as client:
            await client.get("https://example.com/paper.pdf?X-Amz-Signature=actual-secret")
    assert "paper.pdf" in caplog.text  # ensure the actual request produced a log
    assert "actual-secret" not in caplog.text
    assert "X-Amz-Signature" not in caplog.text
    assert "REDACTED" in caplog.text


@pytest.mark.parametrize("style", ["changed_format", "preformatted", "mapping"])
def test_query_redaction_does_not_depend_on_log_wording(caplog, style):
    import logging

    url = "https://example.com/paper.pdf?token=private-secret"
    with caplog.at_level(logging.INFO, logger="httpx"):
        logger = logging.getLogger("httpx")
        if style == "changed_format":
            logger.info("Downloaded %s with status %s", httpx.URL(url), 200)
        elif style == "mapping":
            logger.info("Fetched %(url)s", {"url": url})
        else:
            logger.info("Fetched " + url)
    assert "private-secret" not in caplog.text
    assert "token=" not in caplog.text
    assert "paper.pdf?REDACTED" in caplog.text


def test_malformed_httpx_log_cannot_throw_or_leak(caplog):
    import logging

    with caplog.at_level(logging.INFO, logger="httpx"):
        logging.getLogger("httpx").info(
            "Fetched %s %s", "https://example.com/paper.pdf?token=malformed-secret"
        )
    assert "could not be sanitized" in caplog.text
    assert "malformed-secret" not in caplog.text


def test_httpx_exception_and_stack_text_are_redacted(caplog):
    import logging

    logger = logging.getLogger("httpx")
    with caplog.at_level(logging.INFO, logger="httpx"):
        try:
            raise RuntimeError("https://example.com/paper.pdf?token=exception-secret")
        except RuntimeError:
            logger.exception("Download failed")
        record = logging.LogRecord("httpx", logging.INFO, __file__, 1, "Stack", (), None)
        record.stack_info = "https://example.com/paper.pdf?token=stack-secret"
        logger.handle(record)
        cached = logging.LogRecord("httpx", logging.INFO, __file__, 1, "Cached", (), None)
        cached.exc_text = "https://example.com/paper.pdf?token=cached-secret"
        logger.handle(cached)
    for secret in ["exception-secret", "stack-secret", "cached-secret"]:
        assert secret not in caplog.text
    assert "RuntimeError" in caplog.text
    assert "REDACTED" in caplog.text


@pytest.mark.anyio
async def test_actual_signed_redirect_download_logs_and_auth(mendeley_client, monkeypatch, caplog):
    import logging

    assert mendeley_client.credentials.access_token == "test-access-token"
    signed_url = "https://files.example.com/paper.pdf?X-Amz-Signature=redirect-secret"
    actual_client = httpx.AsyncClient
    calls = []

    def handler(request):
        calls.append((request.url.host, request.url.path))
        if request.url.host == "api.mendeley.com":
            assert request.headers.get("Authorization") == (
                f"Bearer {mendeley_client.credentials.access_token}"
            )
            if request.url.path == "/files":
                return httpx.Response(200, json=[{"id": "file-1"}])
            assert request.url.path == "/files/file-1"
            return httpx.Response(303, headers={"Location": signed_url})
        assert request.url.host == "files.example.com"
        assert "Authorization" not in request.headers
        return httpx.Response(200, content=b"%PDF-test-fixture")

    def client_factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return actual_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", client_factory)
    with caplog.at_level(logging.INFO, logger="httpx"):
        async with mendeley_client:
            assert await mendeley_client.get_file_content("doc-1") == b"%PDF-test-fixture"
    assert calls == [
        ("api.mendeley.com", "/files"),
        ("api.mendeley.com", "/files/file-1"),
        ("files.example.com", "/paper.pdf"),
    ]
    assert "303 See Other" in caplog.text
    assert "paper.pdf?REDACTED" in caplog.text
    assert "redirect-secret" not in caplog.text


@pytest.mark.anyio
@pytest.mark.parametrize(
    "document_id",
    ["../../../documents/victim", "%2e%2e/%2E%2E/%2e%2e/documents/victim", "..%2F..%2Fx", "."],
)
async def test_dot_segment_ids_never_reach_the_api(mendeley_client, document_id):
    """A traversal ID must not turn 'remove from folder' into DELETE /documents/X."""
    sent = []
    mendeley_client._client = httpx.AsyncClient(
        base_url="https://api.mendeley.com",
        transport=httpx.MockTransport(lambda request: sent.append(request) or httpx.Response(204)),
    )

    with pytest.raises(ValueError, match="Invalid Mendeley ID"):
        await mendeley_client.remove_document_from_folder("folder-1", document_id)

    assert sent == []


@pytest.mark.anyio
async def test_ordinary_ids_still_reach_the_api(mendeley_client):
    """The guard only rejects dot segments; dots inside an ID are fine."""
    sent = []
    mendeley_client._client = httpx.AsyncClient(
        base_url="https://api.mendeley.com",
        transport=httpx.MockTransport(lambda request: sent.append(request) or httpx.Response(204)),
    )

    await mendeley_client.remove_document_from_folder("folder-1", "doc.v2..final")

    assert [r.url.path for r in sent] == ["/folders/folder-1/documents/doc.v2..final"]
