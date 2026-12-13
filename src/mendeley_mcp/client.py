"""
Mendeley API client for interacting with the Mendeley REST API.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

MENDELEY_API_BASE = "https://api.mendeley.com"
MENDELEY_AUTH_URL = "https://api.mendeley.com/oauth/authorize"
MENDELEY_TOKEN_URL = "https://api.mendeley.com/oauth/token"
DOCUMENT_MEDIA_TYPE = "application/vnd.mendeley-document.1+json"
FILE_MEDIA_TYPE = "application/vnd.mendeley-file.1+json"
FOLDER_MEDIA_TYPE = "application/vnd.mendeley-folder.1+json"
ANNOTATION_MEDIA_TYPE = "application/vnd.mendeley-annotation.1+json"
BIBTEX_MEDIA_TYPE = "application/x-bibtex"
# Largest page Mendeley accepts on list endpoints; limit=501 is rejected with 400.
MAX_PAGE_LIMIT = 500
# Search endpoints reject pages larger than 100.
MAX_SEARCH_PAGE_LIMIT = 100
# Stop following an open-ended pagination chain after this many pages.
MAX_PAGES = 100


class _RedactRequestQuery(logging.Filter):
    """Keep signed download credentials out of HTTPX request logs."""

    @staticmethod
    def _redact(text: str) -> str:
        return re.sub(
            r"https?://[^\s\"'<>]+",
            lambda match: match.group().split("?", 1)[0] + "?REDACTED"
            if "?" in match.group() else match.group(),
            text,
        )

    def filter(self, record: logging.LogRecord) -> bool:
        # Render independently of HTTPX's wording, including exception/stack
        # text which handlers append separately from the message.
        try:
            record.msg = self._redact(record.getMessage())
            record.args = ()
            exception_text = record.exc_text
            if exception_text is None and record.exc_info:
                exception_text = "".join(traceback.format_exception(*record.exc_info)).rstrip("\n")
            record.exc_text = self._redact(exception_text) if exception_text else None
            # Keep sanitized rendered traces; handlers do not receive raw exception objects.
            record.exc_info = None
            if record.stack_info:
                record.stack_info = self._redact(record.stack_info)
        except Exception:
            # Fail closed: neither leak the original record nor let a malformed
            # log message raise into the request that generated it.
            record.msg = "HTTPX log omitted because it could not be sanitized."
            record.args = ()
            record.exc_info = None
            record.exc_text = None
            record.stack_info = None
        return True


logging.getLogger("httpx").addFilter(_RedactRequestQuery())


@dataclass
class MendeleyCredentials:
    """Mendeley OAuth credentials."""

    client_id: str
    client_secret: str
    access_token: str | None = None
    refresh_token: str | None = None
    persist_tokens: bool = False

    @classmethod
    def from_env(cls) -> MendeleyCredentials:
        """Load credentials from environment variables."""
        client_id = os.environ.get("MENDELEY_CLIENT_ID")
        client_secret = os.environ.get("MENDELEY_CLIENT_SECRET")
        access_token = os.environ.get("MENDELEY_ACCESS_TOKEN")
        refresh_token = os.environ.get("MENDELEY_REFRESH_TOKEN")

        if not client_id or not client_secret:
            raise ValueError(
                "MENDELEY_CLIENT_ID and MENDELEY_CLIENT_SECRET must be set. "
                "Register your app at https://dev.mendeley.com/myapps.html"
            )

        return cls(
            client_id=client_id,
            client_secret=client_secret,
            access_token=access_token,
            refresh_token=refresh_token,
        )


@dataclass
class Document:
    """Represents a Mendeley document."""

    id: str
    title: str
    type: str
    authors: list[dict[str, str]]
    year: int | None = None
    abstract: str | None = None
    source: str | None = None
    identifiers: dict[str, str] | None = None
    keywords: list[str] | None = None
    tags: list[str] | None = None
    folder_uuids: list[str] | None = None
    file_attached: bool = False
    created: str | None = None
    last_modified: str | None = None
    starred: bool = False
    read: bool = False
    notes: str | None = None
    volume: str | None = None
    pages: str | None = None
    publisher: str | None = None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Document:
        """Create a Document from API response data."""
        return cls(
            id=data["id"],
            title=data.get("title", "Untitled"),
            type=data.get("type", "unknown"),
            authors=data.get("authors", []),
            year=data.get("year"),
            abstract=data.get("abstract"),
            source=data.get("source"),
            identifiers=data.get("identifiers"),
            keywords=data.get("keywords"),
            tags=data.get("tags"),
            folder_uuids=data.get("folder_uuids"),
            file_attached=data.get("file_attached", False),
            created=data.get("created"),
            last_modified=data.get("last_modified"),
            starred=data.get("starred", False),
            read=data.get("read", False),
            notes=data.get("notes"),
            volume=data.get("volume"),
            pages=data.get("pages"),
            publisher=data.get("publisher"),
        )

    def format_citation(self) -> str:
        """Format document as a citation string."""
        author_str = ""
        if self.authors:
            names = []
            for author in self.authors[:3]:
                last = author.get("last_name", "")
                first = author.get("first_name", "")
                if last:
                    names.append(f"{last}, {first[0]}." if first else last)
            author_str = "; ".join(names)
            if len(self.authors) > 3:
                author_str += " et al."

        year_str = f"({self.year})" if self.year else ""
        source_str = f". {self.source}" if self.source else ""

        return f"{author_str} {year_str}. {self.title}{source_str}"


@dataclass
class Folder:
    """Represents a Mendeley folder/collection."""

    id: str
    name: str
    parent_id: str | None = None
    created: str | None = None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Folder:
        """Create a Folder from API response data."""
        return cls(
            id=data["id"],
            name=data["name"],
            parent_id=data.get("parent_id"),
            created=data.get("created"),
        )


class MendeleyClient:
    """Async client for the Mendeley API."""

    def __init__(self, credentials: MendeleyCredentials) -> None:
        self.credentials = credentials
        self._refresh_lock = asyncio.Lock()
        self._token_generation = 0
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> MendeleyClient:
        self._client = httpx.AsyncClient(
            base_url=MENDELEY_API_BASE,
            timeout=30.0,
        )
        return self

    async def __aexit__(self, *args: Any) -> None:
        if self._client:
            await self._client.aclose()

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError("Client not initialized. Use async context manager.")
        return self._client

    def _auth_headers(self, accept: str | None = None) -> dict[str, str]:
        """Get authorization headers."""
        if not self.credentials.access_token:
            raise ValueError(
                "No access token available. Run 'mendeley-auth login' first."
            )
        headers = {
            "Authorization": f"Bearer {self.credentials.access_token}",
        }
        if accept:
            headers["Accept"] = accept
        return headers

    @staticmethod
    def _content_type_headers(media_type: str) -> dict[str, str]:
        """Build a content-type header for typed JSON API requests."""
        return {"Content-Type": media_type}

    @staticmethod
    def _json_object(payload: Any, resource_name: str) -> dict[str, Any]:
        """Validate and return an object-shaped JSON response."""
        if not isinstance(payload, dict):
            raise ValueError(
                f"Unexpected {resource_name} response from Mendeley API."
            )
        return payload

    @staticmethod
    def _json_array(payload: Any, resource_name: str) -> list[Any]:
        """Validate and return an array-shaped JSON response."""
        if not isinstance(payload, list):
            raise ValueError(
                f"Unexpected {resource_name} response from Mendeley API."
            )
        return payload

    async def _request_document_resource(
        self,
        method: str,
        path: str,
        **kwargs: Any,
    ) -> httpx.Response:
        """Request a document resource using the shared document media type."""
        return await self._request(
            method,
            path,
            accept=DOCUMENT_MEDIA_TYPE,
            **kwargs,
        )

    async def _request_file_resource(
        self,
        method: str,
        path: str,
        **kwargs: Any,
    ) -> httpx.Response:
        """Request a file resource using the shared file media type."""
        return await self._request(
            method,
            path,
            accept=FILE_MEDIA_TYPE,
            **kwargs,
        )

    async def _request_folder_resource(
        self,
        method: str,
        path: str,
        **kwargs: Any,
    ) -> httpx.Response:
        """Request a folder resource using the shared folder media type."""
        return await self._request(
            method,
            path,
            accept=FOLDER_MEDIA_TYPE,
            **kwargs,
        )

    async def _request_folder_write(
        self,
        method: str,
        path: str,
        payload: dict[str, Any],
    ) -> httpx.Response:
        """Send a folder-management write request with the correct media type."""
        return await self._request_folder_resource(
            method,
            path,
            json=payload,
            headers=self._content_type_headers(FOLDER_MEDIA_TYPE),
        )

    async def _request_folder_document_write(
        self,
        method: str,
        path: str,
        payload: dict[str, str],
    ) -> httpx.Response:
        """Send a folder-document write request with the correct media type."""
        return await self._request_document_resource(
            method,
            path,
            json=payload,
            headers=self._content_type_headers(DOCUMENT_MEDIA_TYPE),
        )

    async def refresh_access_token(self, *, expected_generation: int | None = None) -> str:
        """Share a refresh among requests that used the same token generation."""
        generation = self._token_generation if expected_generation is None else expected_generation
        async with self._refresh_lock:
            if generation != self._token_generation and self.credentials.access_token:
                return self.credentials.access_token
            return await self._refresh_access_token()

    async def _refresh_access_token(self) -> str:
        """Validate and persist a token pair while holding the refresh lock."""
        if not self.credentials.refresh_token:
            raise ValueError("No refresh token available.")

        # Mendeley prefers HTTP Basic Auth
        import base64
        auth_str = f"{self.credentials.client_id}:{self.credentials.client_secret}"
        auth_bytes = base64.b64encode(auth_str.encode()).decode()

        response = await self.client.post(
            MENDELEY_TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "refresh_token": self.credentials.refresh_token,
            },
            headers={
                "Authorization": f"Basic {auth_bytes}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        response.raise_for_status()
        data = self._json_object(response.json(), "token refresh")

        access_token = data.get("access_token")
        if not isinstance(access_token, str) or not access_token.strip():
            raise ValueError("Token refresh did not return an access token.")

        refresh_token = data.get("refresh_token", self.credentials.refresh_token)
        if not isinstance(refresh_token, str) or not refresh_token.strip():
            raise ValueError("Token refresh returned an invalid refresh token.")

        previous_refresh_token = self.credentials.refresh_token
        self.credentials.access_token = access_token
        self.credentials.refresh_token = refresh_token
        self._token_generation += 1
        if self.credentials.persist_tokens:
            from .auth import save_refreshed_tokens

            try:
                await asyncio.to_thread(
                    save_refreshed_tokens,
                    self.credentials.client_id,
                    previous_refresh_token,
                    access_token,
                    refresh_token,
                )
            except Exception:
                # The live pair is usable even when durable storage fails. Never log secrets.
                logging.getLogger(__name__).warning(
                    "Refreshed Mendeley credentials could not be saved. "
                    "This session can continue, but a restart may require mendeley-auth login."
                )

        return access_token

    async def _request(
        self,
        method: str,
        path: str,
        accept: str = "application/json",
        **kwargs: Any,
    ) -> httpx.Response:
        """Make an authenticated request, refreshing token if needed."""
        generation = self._token_generation
        headers = kwargs.pop("headers", {})
        headers["Authorization"] = f"Bearer {self.credentials.access_token}"
        headers["Accept"] = accept

        response = await self.client.request(method, path, headers=headers, **kwargs)

        # If unauthorized, try refreshing the token
        if response.status_code == 401 and self.credentials.refresh_token:
            await self.refresh_access_token(expected_generation=generation)
            headers["Authorization"] = f"Bearer {self.credentials.access_token}"
            response = await self.client.request(method, path, headers=headers, **kwargs)

        response.raise_for_status()
        return response

    async def _get_all_pages(
        self,
        path: str,
        resource_name: str,
        accept: str,
        params: dict[str, Any],
        max_items: int | None = None,
        parse: Callable[[httpx.Response], list[Any]] | None = None,
    ) -> list[Any]:
        """GET a list endpoint and follow Mendeley's Link rel="next" pagination.

        Stops after max_items results when given, otherwise when the list ends.
        parse turns a page into items; the default reads a JSON array.
        """
        items: list[Any] = []
        url = path
        page_params: dict[str, Any] | None = params
        pages = 0
        while True:
            response = await self._request("GET", url, accept=accept, params=page_params)
            page = (
                parse(response)
                if parse
                else self._json_array(response.json(), resource_name)
            )
            items.extend(page)
            pages += 1
            if max_items is not None and len(items) >= max_items:
                return items[:max_items]
            next_url = response.links.get("next", {}).get("url")
            # An empty page means no progress; treat it as the end of the list.
            if not next_url or not page:
                return items
            # max_items bounds a capped fetch; guard only open-ended ones.
            if max_items is None and pages >= MAX_PAGES:
                raise ValueError(
                    f"Mendeley {resource_name} exceeded {MAX_PAGES} pages; stopping pagination."
                )
            # The bearer token rides along, so never follow a link off the API host.
            if httpx.URL(next_url).host != httpx.URL(MENDELEY_API_BASE).host:
                raise ValueError(
                    f"Unexpected {resource_name} pagination link from Mendeley API."
                )
            # The next link already carries the marker, limit, and any filters.
            url, page_params = next_url, None

    async def search_library(
        self,
        query: str,
        limit: int = 20,
        *,
        author: str | None = None,
        year: int | None = None,
        tag: str | None = None,
        folder_id: str | None = None,
    ) -> list[Document]:
        """Search documents in the user's library, paging up to limit results.

        Mendeley filters year itself. It rejects author and tag alongside a query
        and ignores folder_id on search, so those three filter the matches here.
        """
        narrowed = bool(author or tag or folder_id)
        # view=all adds starred, read, notes, and folder_uuids, which search omits by default.
        params: dict[str, Any] = {
            "query": query,
            "limit": MAX_SEARCH_PAGE_LIMIT if narrowed else min(limit, MAX_SEARCH_PAGE_LIMIT),
            "view": "all",
        }
        if year is not None:
            params["min_year"] = params["max_year"] = year
        # ponytail: a local filter reads every match (up to MAX_PAGES pages) before
        # cutting to limit; fine for a personal library, costly for a huge one.
        data = await self._get_all_pages(
            "/search/documents",
            "document search",
            accept=DOCUMENT_MEDIA_TYPE,
            params=params,
            max_items=None if narrowed else limit,
        )
        docs = [Document.from_api(doc) for doc in data]
        if author:
            needle = author.casefold()
            docs = [
                d for d in docs
                if any(
                    needle in f"{a.get('first_name', '')} {a.get('last_name', '')}".casefold()
                    for a in d.authors
                )
            ]
        if tag:
            wanted = tag.casefold()
            docs = [d for d in docs if any(t.casefold() == wanted for t in d.tags or [])]
        if folder_id:
            docs = [d for d in docs if folder_id in (d.folder_uuids or [])]
        return docs[:limit]

    async def get_documents(
        self,
        folder_id: str | None = None,
        limit: int = 50,
        sort: str = "last_modified",
        order: str = "desc",
    ) -> list[Document]:
        """Get documents from the library or a folder, paging up to limit results."""
        params: dict[str, Any] = {
            "limit": min(limit, MAX_PAGE_LIMIT),
            "sort": sort,
            "order": order,
            "view": "all",
        }
        if folder_id:
            params["folder_id"] = folder_id

        data = await self._get_all_pages(
            "/documents",
            "document list",
            accept=DOCUMENT_MEDIA_TYPE,
            params=params,
            max_items=limit,
        )
        return [Document.from_api(doc) for doc in data]

    async def get_document(self, document_id: str) -> Document:
        """Get a specific document by ID."""
        response = await self._request_document_resource(
            "GET",
            f"/documents/{document_id}",
            params={"view": "all"},
        )
        return Document.from_api(self._json_object(response.json(), "document"))

    async def get_folders(self) -> list[Folder]:
        """Get all folders in the library, following pagination."""
        data = await self._get_all_pages(
            "/folders",
            "folder list",
            accept=FOLDER_MEDIA_TYPE,
            params={"limit": MAX_PAGE_LIMIT},
        )
        return [Folder.from_api(folder) for folder in data]

    async def get_folder(self, folder_id: str) -> Folder:
        """Get a specific folder by ID."""
        response = await self._request_folder_resource(
            "GET",
            f"/folders/{folder_id}",
        )
        return Folder.from_api(self._json_object(response.json(), "folder"))

    async def create_folder(
        self,
        name: str,
        parent_id: str | None = None,
        group_id: str | None = None,
    ) -> Folder:
        """Create a folder in the personal library or a group."""
        payload: dict[str, Any] = {"name": name}
        if parent_id is not None:
            payload["parent_id"] = parent_id
        if group_id is not None:
            payload["group_id"] = group_id

        response = await self._request_folder_write(
            "POST",
            "/folders",
            payload,
        )
        return Folder.from_api(self._json_object(response.json(), "folder"))

    async def rename_folder(
        self,
        folder_id: str,
        name: str,
    ) -> Folder:
        """Rename an existing folder and return its post-rename state."""
        await self._request_folder_write(
            "PATCH",
            f"/folders/{folder_id}",
            {"name": name},
        )
        return await self.get_folder(folder_id)

    async def delete_folder(
        self,
        folder_id: str,
    ) -> dict[str, str]:
        """Delete an existing folder and return a deterministic confirmation."""
        await self._request(
            "DELETE",
            f"/folders/{folder_id}",
            accept=FOLDER_MEDIA_TYPE,
        )
        return {
            "id": folder_id,
            "status": "deleted",
        }

    async def add_document_to_folder(
        self,
        folder_id: str,
        document_id: str,
    ) -> dict[str, str]:
        """Add an existing document to a folder."""
        await self._request_folder_document_write(
            "POST",
            f"/folders/{folder_id}/documents",
            {"id": document_id},
        )
        return {
            "folder_id": folder_id,
            "document_id": document_id,
            "status": "added",
        }

    async def get_file_content(self, document_id: str) -> bytes | None:
        """Get the PDF content of a document if available."""
        # First, get the file info
        response = await self._request_file_resource(
            "GET",
            "/files",
            params={"document_id": document_id},
        )
        files = self._json_array(response.json(), "file list")

        if not files:
            return None

        file_id = files[0]["id"]

        # Mendeley answers this with a 303 redirect to a pre-signed S3 URL,
        # which _request surfaces as an HTTPStatusError.
        try:
            response = await self._request_file_resource(
                "GET",
                f"/files/{file_id}",
            )
        except httpx.HTTPStatusError as e:
            if not e.response.is_redirect:
                raise
            response = e.response

        download_url = response.headers.get("Location")
        if not download_url:
            return None

        # Download the actual file
        async with httpx.AsyncClient() as download_client:
            try:
                file_response = await download_client.get(download_url)
                file_response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                raise RuntimeError(
                    f"PDF download failed (HTTP {exc.response.status_code})."
                ) from None
            except httpx.RequestError:
                raise RuntimeError("PDF download failed due to a network error.") from None
            return file_response.content

    async def search_catalog(
        self,
        query: str,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Search the Mendeley catalog (global database)."""
        response = await self._request_document_resource(
            "GET",
            "/search/catalog",
            params={"query": query, "limit": limit},
        )
        return self._json_array(response.json(), "catalog search")

    async def get_catalog_document(
        self,
        catalog_id: str | None = None,
        doi: str | None = None,
    ) -> dict[str, Any]:
        """Get a document from the catalog by ID or DOI."""
        if doi:
            response = await self._request(
                "GET",
                "/catalog",
                accept=DOCUMENT_MEDIA_TYPE,
                params={"doi": doi, "view": "all"},
            )
            data = self._json_array(response.json(), "catalog lookup")
            return data[0] if data else {}
        elif catalog_id:
            response = await self._request_document_resource(
                "GET",
                f"/catalog/{catalog_id}",
                params={"view": "all"},
            )
            return self._json_object(response.json(), "catalog document")
        else:
            raise ValueError("Either catalog_id or doi must be provided")

    async def add_document(
        self,
        title: str,
        doc_type: str = "journal",
        **kwargs: Any,
    ) -> Document:
        """Add a new document to the library."""
        data = {
            "title": title,
            "type": doc_type,
            **kwargs,
        }
        response = await self._request_document_resource(
            "POST",
            "/documents",
            json=data,
            headers=self._content_type_headers(DOCUMENT_MEDIA_TYPE),
        )
        return Document.from_api(self._json_object(response.json(), "document"))

    async def update_document(
        self,
        document_id: str,
        updates: dict[str, Any],
    ) -> Document:
        """Update fields on an existing document and return its post-update state."""
        await self._request_document_resource(
            "PATCH",
            f"/documents/{document_id}",
            json=updates,
            headers=self._content_type_headers(DOCUMENT_MEDIA_TYPE),
        )
        return await self.get_document(document_id)

    async def delete_document(
        self,
        document_id: str,
    ) -> dict[str, str]:
        """Delete a document from the library and return a confirmation."""
        await self._request_document_resource(
            "DELETE",
            f"/documents/{document_id}",
        )
        return {
            "id": document_id,
            "status": "deleted",
        }

    async def remove_document_from_folder(
        self,
        folder_id: str,
        document_id: str,
    ) -> dict[str, str]:
        """Remove a document from a folder without deleting the document."""
        await self._request_document_resource(
            "DELETE",
            f"/folders/{folder_id}/documents/{document_id}",
        )
        return {
            "folder_id": folder_id,
            "document_id": document_id,
            "status": "removed",
        }

    async def get_annotations(
        self,
        document_id: str,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Get the user's annotations (highlights and notes) on a document."""
        response = await self._request(
            "GET",
            "/annotations",
            accept=ANNOTATION_MEDIA_TYPE,
            params={"document_id": document_id, "limit": limit},
        )
        return self._json_array(response.json(), "annotation list")

    @staticmethod
    def _bibtex_entries(response: httpx.Response) -> list[str]:
        """Split a BibTeX page into entries, each starting with '@' at line start."""
        # ponytail: assumes no field line begins with '@'; Mendeley indents fields.
        entries = re.split(r"(?m)^(?=@)", response.text)
        return [e if e.endswith("\n") else e + "\n" for e in entries if e.strip()]

    async def add_note(self, document_id: str, text: str) -> dict[str, Any]:
        """Add text to a document's note, creating the note or appending to it.

        Mendeley keeps one general note per document, addressed by the document
        ID; a second POST is rejected with 409, so append to the existing one.
        """
        try:
            response = await self._request(
                "POST",
                "/annotations",
                accept=ANNOTATION_MEDIA_TYPE,
                json={"document_id": document_id, "type": "note", "text": text},
                headers=self._content_type_headers(ANNOTATION_MEDIA_TYPE),
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 409:
                raise
            # ponytail: read-then-write, so an edit made between GET and PATCH is
            # overwritten; fine for a single user, needs a version check otherwise.
            existing = self._json_object(
                (await self._request(
                    "GET",
                    f"/annotations/{document_id}",
                    accept=ANNOTATION_MEDIA_TYPE,
                )).json(),
                "annotation",
            )
            current = existing.get("text") or ""
            response = await self._request(
                "PATCH",
                f"/annotations/{document_id}",
                accept=ANNOTATION_MEDIA_TYPE,
                json={"text": f"{current}\n\n{text}" if current else text},
                headers=self._content_type_headers(ANNOTATION_MEDIA_TYPE),
            )
        return self._json_object(response.json(), "annotation")

    async def export_bibtex(
        self,
        document_id: str | None = None,
        folder_id: str | None = None,
        limit: int | None = None,
    ) -> str:
        """Export one document or a folder's documents as BibTeX.

        Folder exports follow pagination; limit caps the entry count (None = all).
        """
        if document_id:
            response = await self._request(
                "GET",
                f"/documents/{document_id}",
                accept=BIBTEX_MEDIA_TYPE,
            )
        elif folder_id:
            entries = await self._get_all_pages(
                "/documents",
                "BibTeX export",
                accept=BIBTEX_MEDIA_TYPE,
                params={
                    "folder_id": folder_id,
                    "limit": min(limit or MAX_PAGE_LIMIT, MAX_PAGE_LIMIT),
                },
                max_items=limit,
                parse=self._bibtex_entries,
            )
            return "".join(entries)
        else:
            raise ValueError("Either document_id or folder_id must be provided")
        return response.text
