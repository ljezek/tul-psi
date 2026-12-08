from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import AsyncClient

from api.deps import get_current_user, get_optional_current_user
from api.projects import get_projects_service
from main import app
from models.course import CourseTerm, ProjectType
from models.user import UserRole
from schemas.projects import (
    CourseEvaluationDetail,
    CourseEvaluationFormResponse,
    CoursePublic,
    LecturerPublic,
    MemberPublic,
    ProjectPublic,
)
from services.projects import (
    AlreadyMemberError,
    MemberNotFoundError,
    PermissionDeniedError,
    ProjectNotFoundError,
    ProjectsService,
    ResultsUnlockedError,
)

# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

_LECTURER = LecturerPublic(id=1, name="Jan Novák", github_alias="jnovak")

_COURSE = CoursePublic(
    id=1,
    code="PSI",
    name="Projektový seminář informatiky",
    syllabus=None,
    term=CourseTerm.WINTER,
    project_type=ProjectType.TEAM,
    min_score=50,
    peer_bonus_budget=None,
    evaluation_criteria=[],
    links=[],
    lecturers=[_LECTURER],
)

_MEMBER = MemberPublic(id=5, github_alias="jnovak", name="Jan Novák")

_PROJECT = ProjectPublic(
    id=1,
    title="Student Projects Catalogue",
    description="A catalogue of student projects.",
    github_url="https://github.com/example/spc",
    live_url="https://spc.example.com",
    technologies=["Python", "FastAPI", "React"],
    academic_year=2025,
    course=_COURSE,
    members=[_MEMBER],
)

# Authenticated project detail fixture — includes e-mails and results_unlocked.
_PROJECT_DETAIL = ProjectPublic(
    id=1,
    title="Test Project",
    description=None,
    github_url=None,
    live_url=None,
    technologies=[],
    academic_year=2025,
    results_unlocked=True,
    course=CoursePublic(
        id=1,
        code="PSI",
        name="PSI Course",
        syllabus=None,
        term=CourseTerm.WINTER,
        project_type=ProjectType.TEAM,
        min_score=50,
        peer_bonus_budget=None,
        evaluation_criteria=[],
        links=[],
        lecturers=[LecturerPublic(id=1, name="Lect", github_alias=None, email="lect@tul.cz")],
    ),
    members=[MemberPublic(id=5, github_alias=None, name="Alice", email="alice@tul.cz")],
)


def _make_service(projects: list[ProjectPublic] | None = None) -> ProjectsService:
    """Return a mock ``ProjectsService`` configured to return ``projects``."""
    service = MagicMock(spec=ProjectsService)
    service.get_projects = AsyncMock(return_value=projects or [])
    service.get_project = AsyncMock(return_value=None)
    service.get_project_detail = AsyncMock(return_value=None)
    service.patch_project = AsyncMock(return_value=None)
    service.add_member = AsyncMock(return_value=None)
    return service


def _make_authenticated_user(role: UserRole = UserRole.STUDENT) -> MagicMock:
    """Return a mock ``User`` object for the given *role*."""
    from models.user import User

    user = MagicMock(spec=User)
    user.id = 99
    user.email = "test@tul.cz"
    user.name = "Test User"
    user.role = role
    return user


@pytest.fixture(autouse=True)
def _clear_dependency_overrides() -> Generator[None, None, None]:
    """Reset FastAPI dependency overrides after every test to ensure isolation.

    Sets ``get_current_user`` and ``get_optional_current_user`` to return ``None``
    by default for backward compatibility with existing unauthenticated tests.
    Tests that need an authenticated user override the dependency explicitly.
    """
    app.dependency_overrides[get_current_user] = lambda: None
    app.dependency_overrides[get_optional_current_user] = lambda: None
    yield
    app.dependency_overrides.pop(get_projects_service, None)
    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides.pop(get_optional_current_user, None)


# ---------------------------------------------------------------------------
# Basic response shape
# ---------------------------------------------------------------------------


async def test_list_projects_returns_200(client: AsyncClient) -> None:
    """GET /api/v1/projects must return HTTP 200."""
    app.dependency_overrides[get_projects_service] = lambda: _make_service([_PROJECT])
    response = await client.get("/api/v1/projects")
    assert response.status_code == 200


async def test_list_projects_returns_list(client: AsyncClient) -> None:
    """GET /api/v1/projects must return a JSON array."""
    app.dependency_overrides[get_projects_service] = lambda: _make_service([_PROJECT])
    response = await client.get("/api/v1/projects")
    assert isinstance(response.json(), list)


async def test_list_projects_empty_when_no_results(client: AsyncClient) -> None:
    """GET /api/v1/projects must return an empty array when no projects match."""
    app.dependency_overrides[get_projects_service] = lambda: _make_service([])
    response = await client.get("/api/v1/projects")
    assert response.json() == []


async def test_list_projects_response_schema(client: AsyncClient) -> None:
    """GET /api/v1/projects response items must match the full ``ProjectPublic`` shape."""
    app.dependency_overrides[get_projects_service] = lambda: _make_service([_PROJECT])
    response = await client.get("/api/v1/projects")
    assert response.json()[0] == _PROJECT.model_dump(mode="json")


# ---------------------------------------------------------------------------
# Query parameter forwarding
# ---------------------------------------------------------------------------


async def test_list_projects_no_params_passes_defaults_to_service(client: AsyncClient) -> None:
    """Calling with no query parameters must pass all-None defaults to the service."""
    mock_service = _make_service([])
    app.dependency_overrides[get_projects_service] = lambda: mock_service
    await client.get("/api/v1/projects")
    mock_service.get_projects.assert_called_once_with(
        q=None, course=None, year=None, term=None, lecturer=None, technology=None, user=None
    )


async def test_list_projects_all_params_forwarded_to_service(client: AsyncClient) -> None:
    """All query parameters must be correctly forwarded to ``service.get_projects``."""
    mock_service = _make_service([])
    app.dependency_overrides[get_projects_service] = lambda: mock_service
    await client.get(
        "/api/v1/projects?q=test&course=PSI&year=2025&term=WINTER&lecturer=Novak&technology=FastAPI"
    )
    mock_service.get_projects.assert_called_once_with(
        q="test",
        course="PSI",
        year=2025,
        term=CourseTerm.WINTER,
        lecturer="Novak",
        technology="FastAPI",
        user=None,
    )


async def test_list_projects_invalid_term_returns_422(client: AsyncClient) -> None:
    """An unrecognised ``term`` value must yield HTTP 422 (Unprocessable Entity)."""
    app.dependency_overrides[get_projects_service] = lambda: _make_service([])
    response = await client.get("/api/v1/projects?term=SPRING")
    assert response.status_code == 422


async def test_list_projects_invalid_year_returns_422(client: AsyncClient) -> None:
    """A non-integer ``year`` value must yield HTTP 422 (Unprocessable Entity)."""
    app.dependency_overrides[get_projects_service] = lambda: _make_service([])
    response = await client.get("/api/v1/projects?year=notanumber")
    assert response.status_code == 422


# ---------------------------------------------------------------------------
# Error handling
# ---------------------------------------------------------------------------


async def test_list_projects_returns_500_on_service_error(client: AsyncClient) -> None:
    """A service-layer exception must result in HTTP 500."""
    mock_service = _make_service([])
    mock_service.get_projects.side_effect = RuntimeError("db failure")
    app.dependency_overrides[get_projects_service] = lambda: mock_service
    response = await client.get("/api/v1/projects")
    assert response.status_code == 500


# ---------------------------------------------------------------------------
# GET /projects/{project_id} — endpoint tests
# ---------------------------------------------------------------------------


async def test_get_project_returns_200(client: AsyncClient) -> None:
    """GET /api/v1/projects/{id} must return HTTP 200 when the project exists."""
    mock_service = _make_service()
    mock_service.get_project = AsyncMock(return_value=_PROJECT)
    app.dependency_overrides[get_projects_service] = lambda: mock_service
    response = await client.get("/api/v1/projects/1")
    assert response.status_code == 200


async def test_get_project_returns_project_schema(client: AsyncClient) -> None:
    """GET /api/v1/projects/{id} response must match the full ``ProjectPublic`` shape."""
    mock_service = _make_service()
    mock_service.get_project = AsyncMock(return_value=_PROJECT)
    app.dependency_overrides[get_projects_service] = lambda: mock_service
    response = await client.get("/api/v1/projects/1")
    assert response.json() == _PROJECT.model_dump(mode="json")


async def test_get_project_returns_404_when_not_found(client: AsyncClient) -> None:
    """GET /api/v1/projects/{id} must return HTTP 404 when the project does not exist."""
    mock_service = _make_service()
    mock_service.get_project = AsyncMock(return_value=None)
    app.dependency_overrides[get_projects_service] = lambda: mock_service
    response = await client.get("/api/v1/projects/999")
    assert response.status_code == 404


async def test_get_project_returns_500_on_service_error(client: AsyncClient) -> None:
    """A service-layer exception on GET /api/v1/projects/{id} must result in HTTP 500."""
    mock_service = _make_service()
    mock_service.get_project = AsyncMock(side_effect=RuntimeError("db failure"))
    app.dependency_overrides[get_projects_service] = lambda: mock_service
    response = await client.get("/api/v1/projects/1")
    assert response.status_code == 500


async def test_get_project_forwards_id_to_service(client: AsyncClient) -> None:
    """GET /api/v1/projects/{id} must pass the path parameter id to the service."""
    mock_service = _make_service()
    mock_service.get_project = AsyncMock(return_value=_PROJECT)
    app.dependency_overrides[get_projects_service] = lambda: mock_service
    await client.get("/api/v1/projects/42")
    mock_service.get_project.assert_called_once_with(42)


# ---------------------------------------------------------------------------
# GET /projects/{project_id} — authenticated endpoint tests
# ---------------------------------------------------------------------------


async def test_get_project_authenticated_calls_get_project_detail(client: AsyncClient) -> None:
    """Authenticated requests to GET /api/v1/projects/{id} must call ``get_project_detail``."""
    user = _make_authenticated_user()
    mock_service = _make_service()
    mock_service.get_project_detail = AsyncMock(return_value=_PROJECT_DETAIL)
    app.dependency_overrides[get_optional_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.get("/api/v1/projects/1")

    assert response.status_code == 200
    mock_service.get_project_detail.assert_called_once_with(1, user)
    mock_service.get_project.assert_not_called()


async def test_get_project_authenticated_response_includes_emails(client: AsyncClient) -> None:
    """Authenticated response must include ``results_unlocked``, lecturer e-mail, member e-mail."""
    user = _make_authenticated_user(UserRole.STUDENT)
    mock_service = _make_service()
    mock_service.get_project_detail = AsyncMock(return_value=_PROJECT_DETAIL)
    app.dependency_overrides[get_optional_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.get("/api/v1/projects/1")

    body = response.json()
    assert body["results_unlocked"] is True
    assert body["course"]["lecturers"][0]["email"] == "lect@tul.cz"
    assert body["members"][0]["email"] == "alice@tul.cz"


async def test_get_project_authenticated_404_when_not_found(client: AsyncClient) -> None:
    """Authenticated GET /api/v1/projects/{id} must return 404 when no project exists."""
    user = _make_authenticated_user()
    mock_service = _make_service()
    mock_service.get_project_detail = AsyncMock(return_value=None)
    app.dependency_overrides[get_optional_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.get("/api/v1/projects/999")

    assert response.status_code == 404


async def test_get_project_authenticated_500_on_service_error(client: AsyncClient) -> None:
    """Authenticated GET /api/v1/projects/{id} must return 500 on service exception."""
    user = _make_authenticated_user()
    mock_service = _make_service()
    mock_service.get_project_detail = AsyncMock(side_effect=RuntimeError("db failure"))
    app.dependency_overrides[get_optional_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.get("/api/v1/projects/1")

    assert response.status_code == 500


# ---------------------------------------------------------------------------
# POST /api/v1/projects/{project_id}/unlock — endpoint tests
# ---------------------------------------------------------------------------


async def test_unlock_project_returns_200(client: AsyncClient) -> None:
    """POST /api/v1/projects/{id}/unlock must return HTTP 200 for a lecturer."""
    user = _make_authenticated_user(UserRole.LECTURER)
    mock_service = _make_service()
    mock_service.unlock_project = AsyncMock(return_value=_PROJECT_DETAIL)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.post("/api/v1/projects/1/unlock")

    assert response.status_code == 200


async def test_unlock_project_returns_project_schema(client: AsyncClient) -> None:
    """POST /api/v1/projects/{id}/unlock must return the updated ``ProjectPublic``."""
    user = _make_authenticated_user(UserRole.LECTURER)
    mock_service = _make_service()
    mock_service.unlock_project = AsyncMock(return_value=_PROJECT_DETAIL)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.post("/api/v1/projects/1/unlock")

    assert response.json() == _PROJECT_DETAIL.model_dump(mode="json")


async def test_unlock_project_returns_401_when_unauthenticated(client: AsyncClient) -> None:
    """POST /api/v1/projects/{id}/unlock must return HTTP 401 when not authenticated."""
    app.dependency_overrides[get_current_user] = lambda: None
    app.dependency_overrides[get_projects_service] = lambda: _make_service()

    response = await client.post("/api/v1/projects/1/unlock")

    assert response.status_code == 401


async def test_unlock_project_returns_403_on_permission_error(client: AsyncClient) -> None:
    """POST /api/v1/projects/{id}/unlock must return HTTP 403 when not authorised."""
    user = _make_authenticated_user(UserRole.STUDENT)
    mock_service = _make_service()
    mock_service.unlock_project = AsyncMock(side_effect=PermissionError("Not authorised."))
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.post("/api/v1/projects/1/unlock")

    assert response.status_code == 403


async def test_unlock_project_returns_404_when_not_found(client: AsyncClient) -> None:
    """POST /api/v1/projects/{id}/unlock must return HTTP 404 when the project does not exist."""
    user = _make_authenticated_user(UserRole.ADMIN)
    mock_service = _make_service()
    mock_service.unlock_project = AsyncMock(side_effect=LookupError("Project 99 not found."))
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.post("/api/v1/projects/99/unlock")

    assert response.status_code == 404


async def test_unlock_project_forwards_id_and_user_to_service(client: AsyncClient) -> None:
    """POST /api/v1/projects/{id}/unlock must forward the project id and user to the service."""
    user = _make_authenticated_user(UserRole.ADMIN)
    mock_service = _make_service()
    mock_service.unlock_project = AsyncMock(return_value=_PROJECT_DETAIL)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    await client.post("/api/v1/projects/42/unlock")

    mock_service.unlock_project.assert_called_once_with(42, user)


# ---------------------------------------------------------------------------
# POST /api/v1/projects/{project_id}/lock — endpoint tests
# ---------------------------------------------------------------------------


async def test_lock_project_returns_200(client: AsyncClient) -> None:
    """POST /api/v1/projects/{id}/lock must return HTTP 200 for an admin."""
    mock_service = AsyncMock()
    mock_service.lock_project = AsyncMock(return_value=_PROJECT_DETAIL)
    user = _make_admin_user()

    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.post("/api/v1/projects/1/lock")

    assert response.status_code == 200


async def test_lock_project_returns_401_when_unauthenticated(client: AsyncClient) -> None:
    """POST /api/v1/projects/{id}/lock must return HTTP 401 when not authenticated."""
    app.dependency_overrides[get_current_user] = _mock_unauthenticated

    response = await client.post("/api/v1/projects/1/lock")

    assert response.status_code == 401


async def test_lock_project_returns_403_on_permission_error(client: AsyncClient) -> None:
    """POST /api/v1/projects/{id}/lock must return HTTP 403 when not authorised."""
    mock_service = AsyncMock()
    mock_service.lock_project = AsyncMock(side_effect=PermissionError("Not authorised."))
    user = _make_lecturer_user()

    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.post("/api/v1/projects/1/lock")

    assert response.status_code == 403


async def test_lock_project_returns_404_when_not_found(client: AsyncClient) -> None:
    """POST /api/v1/projects/{id}/lock must return HTTP 404 when the project does not exist."""
    mock_service = AsyncMock()
    mock_service.lock_project = AsyncMock(side_effect=LookupError("Project 99 not found."))
    user = _make_admin_user()

    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.post("/api/v1/projects/99/lock")

    assert response.status_code == 404


async def test_lock_project_forwards_id_and_user_to_service(client: AsyncClient) -> None:
    """POST /api/v1/projects/{id}/lock must forward the project id and user to the service."""
    mock_service = AsyncMock()
    mock_service.lock_project = AsyncMock(return_value=_PROJECT_DETAIL)
    user = _make_admin_user()

    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    await client.post("/api/v1/projects/42/lock")

    mock_service.lock_project.assert_called_once_with(42, user)


# ---------------------------------------------------------------------------
# DELETE /api/v1/projects/{project_id} — endpoint tests
# ---------------------------------------------------------------------------


async def test_delete_project_returns_204(client: AsyncClient) -> None:
    """DELETE /api/v1/projects/{id} must return HTTP 204 on success."""
    user = _make_authenticated_user(UserRole.LECTURER)
    mock_service = _make_service()
    mock_service.delete_project = AsyncMock(return_value=None)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.delete("/api/v1/projects/1")

    assert response.status_code == 204


async def test_delete_project_returns_401_when_unauthenticated(client: AsyncClient) -> None:
    """DELETE /api/v1/projects/{id} must return HTTP 401 when not authenticated."""
    app.dependency_overrides[get_current_user] = lambda: None
    app.dependency_overrides[get_projects_service] = lambda: _make_service()

    response = await client.delete("/api/v1/projects/1")

    assert response.status_code == 401


async def test_delete_project_returns_403_on_permission_error(client: AsyncClient) -> None:
    """DELETE /api/v1/projects/{id} must return HTTP 403 when not authorised."""
    user = _make_authenticated_user(UserRole.STUDENT)
    mock_service = _make_service()
    mock_service.delete_project = AsyncMock(side_effect=PermissionError("Not authorised."))
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.delete("/api/v1/projects/1")

    assert response.status_code == 403


async def test_delete_project_returns_404_when_not_found(client: AsyncClient) -> None:
    """DELETE /api/v1/projects/{id} must return HTTP 404 when the project does not exist."""
    user = _make_authenticated_user(UserRole.ADMIN)
    mock_service = _make_service()
    mock_service.delete_project = AsyncMock(side_effect=LookupError("Project 99 not found."))
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.delete("/api/v1/projects/99")

    assert response.status_code == 404


async def test_delete_project_returns_500_on_service_error(client: AsyncClient) -> None:
    """DELETE /api/v1/projects/{id} must return HTTP 500 on an unexpected error."""
    user = _make_authenticated_user(UserRole.ADMIN)
    mock_service = _make_service()
    mock_service.delete_project = AsyncMock(side_effect=RuntimeError("db failure"))
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.delete("/api/v1/projects/1")

    assert response.status_code == 500


async def test_delete_project_forwards_id_and_user_to_service(client: AsyncClient) -> None:
    """DELETE /api/v1/projects/{id} must forward the project id and user to the service."""
    user = _make_authenticated_user(UserRole.ADMIN)
    mock_service = _make_service()
    mock_service.delete_project = AsyncMock(return_value=None)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    await client.delete("/api/v1/projects/42")

    mock_service.delete_project.assert_called_once_with(42, user)


# ---------------------------------------------------------------------------
# DELETE /projects/{project_id}/members/{user_id} — endpoint tests
# ---------------------------------------------------------------------------


def _override_remove_member(side_effect: object = None, role: UserRole = UserRole.ADMIN) -> tuple:
    """Install user/service overrides with a mocked ``remove_member``; return both mocks."""
    user = _make_authenticated_user(role)
    mock_service = _make_service()
    mock_service.remove_member = AsyncMock(return_value=None, side_effect=side_effect)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service
    return user, mock_service


async def test_remove_member_returns_204(client: AsyncClient) -> None:
    """DELETE /api/v1/projects/{id}/members/{user_id} must return HTTP 204 on success."""
    _override_remove_member(role=UserRole.LECTURER)

    response = await client.delete("/api/v1/projects/1/members/42")

    assert response.status_code == 204
    assert response.content == b""


async def test_remove_member_forwards_ids_and_user_to_service(client: AsyncClient) -> None:
    """The endpoint must forward project id, member id and caller to the service."""
    user, mock_service = _override_remove_member()

    await client.delete("/api/v1/projects/6/members/42")

    mock_service.remove_member.assert_called_once_with(6, 42, user)


async def test_remove_member_returns_401_when_unauthenticated(client: AsyncClient) -> None:
    """The endpoint must return HTTP 401 for unauthenticated requests."""
    app.dependency_overrides[get_current_user] = lambda: None
    app.dependency_overrides[get_projects_service] = lambda: _make_service()

    response = await client.delete("/api/v1/projects/1/members/42")

    assert response.status_code == 401


@pytest.mark.parametrize(
    ("side_effect", "expected_status"),
    [
        (PermissionError("nope"), 403),
        (ProjectNotFoundError(1), 404),
        (MemberNotFoundError("not a member"), 404),
        (ResultsUnlockedError("unlocked"), 409),
        (RuntimeError("db failure"), 500),
    ],
)
async def test_remove_member_maps_service_errors(
    client: AsyncClient, side_effect: Exception, expected_status: int
) -> None:
    """Service exceptions must map to the documented HTTP status codes."""
    _override_remove_member(side_effect=side_effect)

    response = await client.delete("/api/v1/projects/1/members/42")

    assert response.status_code == expected_status


# ---------------------------------------------------------------------------
# PATCH /projects/{project_id} — endpoint tests
# ---------------------------------------------------------------------------


async def test_patch_project_returns_401_when_unauthenticated(client: AsyncClient) -> None:
    """PATCH /api/v1/projects/{id} must return HTTP 401 for unauthenticated requests."""
    mock_service = _make_service()
    app.dependency_overrides[get_projects_service] = lambda: mock_service
    response = await client.patch("/api/v1/projects/1", json={"title": "New Title"})
    assert response.status_code == 401


async def test_patch_project_returns_200_on_success(client: AsyncClient) -> None:
    """PATCH /api/v1/projects/{id} must return HTTP 200 with the updated project."""
    user = _make_authenticated_user()
    mock_service = _make_service()
    mock_service.patch_project = AsyncMock(return_value=_PROJECT_DETAIL)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.patch("/api/v1/projects/1", json={"title": "Updated Title"})

    assert response.status_code == 200
    assert response.json() == _PROJECT_DETAIL.model_dump(mode="json")


async def test_patch_project_forwards_body_to_service(client: AsyncClient) -> None:
    """PATCH /api/v1/projects/{id} must forward the parsed body and user to the service."""
    from schemas.projects import ProjectUpdate

    user = _make_authenticated_user()
    mock_service = _make_service()
    mock_service.patch_project = AsyncMock(return_value=_PROJECT_DETAIL)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    await client.patch(
        "/api/v1/projects/1",
        json={"title": "New", "technologies": ["Python"]},
    )

    call_args = mock_service.patch_project.call_args
    assert call_args.args[0] == 1
    assert call_args.args[1] == ProjectUpdate(title="New", technologies=["Python"])
    assert call_args.args[2] is user


async def test_patch_project_returns_404_when_not_found(client: AsyncClient) -> None:
    """PATCH /api/v1/projects/{id} must return HTTP 404 when the project does not exist."""
    user = _make_authenticated_user()
    mock_service = _make_service()
    mock_service.patch_project = AsyncMock(side_effect=ProjectNotFoundError(999))
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.patch("/api/v1/projects/999", json={"title": "X"})

    assert response.status_code == 404


async def test_patch_project_returns_403_when_not_member(client: AsyncClient) -> None:
    """PATCH /api/v1/projects/{id} must return HTTP 403 when the user lacks write access."""
    user = _make_authenticated_user()
    mock_service = _make_service()
    mock_service.patch_project = AsyncMock(side_effect=PermissionDeniedError("no access"))
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.patch("/api/v1/projects/1", json={"title": "X"})

    assert response.status_code == 403


async def test_patch_project_returns_500_on_service_error(client: AsyncClient) -> None:
    """PATCH /api/v1/projects/{id} must return HTTP 500 on unexpected service error."""
    user = _make_authenticated_user()
    mock_service = _make_service()
    mock_service.patch_project = AsyncMock(side_effect=RuntimeError("db failure"))
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.patch("/api/v1/projects/1", json={"title": "X"})

    assert response.status_code == 500


@pytest.mark.parametrize(
    "field,value",
    [
        ("github_url", "javascript:alert(1)"),
        ("github_url", "ftp://example.com"),
        ("live_url", "javascript:void(0)"),
        ("live_url", "data:text/html,<script>alert(1)</script>"),
    ],
)
async def test_patch_project_rejects_non_http_url(
    client: AsyncClient, field: str, value: str
) -> None:
    """PATCH /api/v1/projects/{id} must return HTTP 422 when a URL field is not http(s)."""
    user = _make_authenticated_user()
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: _make_service()

    response = await client.patch("/api/v1/projects/1", json={field: value})

    assert response.status_code == 422


# ---------------------------------------------------------------------------
# POST /projects/{project_id}/members — endpoint tests
# ---------------------------------------------------------------------------

_NEW_MEMBER = MemberPublic(id=10, github_alias=None, name="bob@tul.cz", email="bob@tul.cz")


async def test_add_member_returns_401_when_unauthenticated(client: AsyncClient) -> None:
    """POST /api/v1/projects/{id}/members must return HTTP 401 for unauthenticated requests."""
    mock_service = _make_service()
    app.dependency_overrides[get_projects_service] = lambda: mock_service
    response = await client.post("/api/v1/projects/1/members", json={"email": "bob@tul.cz"})
    assert response.status_code == 401


async def test_add_member_returns_201_on_success(client: AsyncClient) -> None:
    """POST /api/v1/projects/{id}/members must return HTTP 201 with the new member."""
    user = _make_authenticated_user()
    mock_service = _make_service()
    mock_service.add_member = AsyncMock(return_value=_NEW_MEMBER)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.post("/api/v1/projects/1/members", json={"email": "bob@tul.cz"})

    assert response.status_code == 201
    assert response.json() == _NEW_MEMBER.model_dump(mode="json")


async def test_add_member_forwards_body_to_service(client: AsyncClient) -> None:
    """POST /api/v1/projects/{id}/members must forward the parsed body and user to the service."""
    from schemas.projects import AddMemberBody

    user = _make_authenticated_user()
    mock_service = _make_service()
    mock_service.add_member = AsyncMock(return_value=_NEW_MEMBER)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    await client.post("/api/v1/projects/1/members", json={"email": "bob@tul.cz"})

    call_args = mock_service.add_member.call_args
    assert call_args.args[0] == 1
    assert call_args.args[1] == AddMemberBody(email="bob@tul.cz")
    assert call_args.args[2] is user


async def test_add_member_returns_404_when_project_not_found(client: AsyncClient) -> None:
    """POST /api/v1/projects/{id}/members must return HTTP 404 when the project does not exist."""
    user = _make_authenticated_user()
    mock_service = _make_service()
    mock_service.add_member = AsyncMock(side_effect=ProjectNotFoundError(999))
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.post("/api/v1/projects/999/members", json={"email": "bob@tul.cz"})

    assert response.status_code == 404


async def test_add_member_returns_403_when_not_authorised(client: AsyncClient) -> None:
    """POST /api/v1/projects/{id}/members must return HTTP 403 when caller lacks write access."""
    user = _make_authenticated_user()
    mock_service = _make_service()
    mock_service.add_member = AsyncMock(side_effect=PermissionDeniedError("no access"))
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.post("/api/v1/projects/1/members", json={"email": "bob@tul.cz"})

    assert response.status_code == 403


async def test_add_member_returns_409_when_already_member(client: AsyncClient) -> None:
    """POST /api/v1/projects/{id}/members must return HTTP 409 when the user is already a member."""
    user = _make_authenticated_user()
    mock_service = _make_service()
    mock_service.add_member = AsyncMock(side_effect=AlreadyMemberError("already member"))
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.post("/api/v1/projects/1/members", json={"email": "bob@tul.cz"})

    assert response.status_code == 409


async def test_add_member_returns_500_on_service_error(client: AsyncClient) -> None:
    """POST /api/v1/projects/{id}/members must return HTTP 500 on unexpected service error."""
    user = _make_authenticated_user()
    mock_service = _make_service()
    mock_service.add_member = AsyncMock(side_effect=RuntimeError("db failure"))
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.post("/api/v1/projects/1/members", json={"email": "bob@tul.cz"})

    assert response.status_code == 500


async def test_add_member_rejects_non_tul_email(client: AsyncClient) -> None:
    """POST /api/v1/projects/{id}/members must return HTTP 422 for non-@tul.cz addresses."""
    user = _make_authenticated_user()
    mock_service = _make_service()
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.post("/api/v1/projects/1/members", json={"email": "bob@gmail.com"})

    assert response.status_code == 422


async def test_add_member_forwards_name_and_alias_to_service(client: AsyncClient) -> None:
    """POST /api/v1/projects/{id}/members must forward optional name and github_alias fields."""
    from schemas.projects import AddMemberBody

    user = _make_authenticated_user()
    mock_service = _make_service()
    mock_service.add_member = AsyncMock(return_value=_NEW_MEMBER)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    await client.post(
        "/api/v1/projects/1/members",
        json={"email": "bob@tul.cz", "name": "Bob Smith", "github_alias": "bobsmith"},
    )

    call_args = mock_service.add_member.call_args
    body = call_args.args[1]
    assert body == AddMemberBody(email="bob@tul.cz", name="Bob Smith", github_alias="bobsmith")


# ---------------------------------------------------------------------------
# GET /projects/{id}/project-evaluation
# ---------------------------------------------------------------------------


async def test_get_project_evaluation_returns_200(client: AsyncClient) -> None:
    """GET /api/v1/projects/{id}/project-evaluation must return HTTP 200."""
    from datetime import UTC, datetime

    from schemas.projects import EvaluationScoreDetail, ProjectEvaluationDetail

    evaluation = ProjectEvaluationDetail(
        lecturer_id=99,
        scores=[
            EvaluationScoreDetail(
                criterion_code="code_quality",
                score=20,
                strengths="Good",
                improvements="Add more",
            )
        ],
        updated_at=datetime(2025, 1, 1, tzinfo=UTC),
        submitted=True,
    )

    user = _make_authenticated_user(role=UserRole.LECTURER)
    mock_service = _make_service()
    mock_service.get_project_evaluation = AsyncMock(return_value=evaluation)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.get("/api/v1/projects/1/project-evaluation")

    assert response.status_code == 200
    data = response.json()
    assert data["lecturer_id"] == 99
    assert data["submitted"] is True


async def test_get_project_evaluation_returns_401_when_unauthenticated(
    client: AsyncClient,
) -> None:
    """GET /api/v1/projects/{id}/project-evaluation must return HTTP 401 for unauthenticated."""
    response = await client.get("/api/v1/projects/1/project-evaluation")

    assert response.status_code == 401


async def test_get_project_evaluation_returns_403_on_permission_error(
    client: AsyncClient,
) -> None:
    """GET /api/v1/projects/{id}/project-evaluation must return HTTP 403 on PermissionError."""
    user = _make_authenticated_user(role=UserRole.STUDENT)
    mock_service = _make_service()
    mock_service.get_project_evaluation = AsyncMock(side_effect=PermissionError("not allowed"))
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.get("/api/v1/projects/1/project-evaluation")

    assert response.status_code == 403


async def test_get_project_evaluation_returns_404_when_not_found(
    client: AsyncClient,
) -> None:
    """GET /api/v1/projects/{id}/project-evaluation must return HTTP 404 when no row exists."""
    user = _make_authenticated_user(role=UserRole.LECTURER)
    mock_service = _make_service()
    mock_service.get_project_evaluation = AsyncMock(side_effect=LookupError("not found"))
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.get("/api/v1/projects/1/project-evaluation")

    assert response.status_code == 404


async def test_get_project_evaluation_returns_500_on_unexpected_error(
    client: AsyncClient,
) -> None:
    """GET /api/v1/projects/{id}/project-evaluation must return HTTP 500 on unexpected error."""
    user = _make_authenticated_user(role=UserRole.LECTURER)
    mock_service = _make_service()
    mock_service.get_project_evaluation = AsyncMock(side_effect=RuntimeError("db failure"))
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.get("/api/v1/projects/1/project-evaluation")

    assert response.status_code == 500


# ---------------------------------------------------------------------------
# POST /projects/{id}/project-evaluation
# ---------------------------------------------------------------------------


async def test_save_project_evaluation_returns_201(client: AsyncClient) -> None:
    """POST /api/v1/projects/{id}/project-evaluation must return HTTP 201."""
    from datetime import UTC, datetime

    from schemas.projects import ProjectEvaluationDetail

    evaluation = ProjectEvaluationDetail(
        lecturer_id=99,
        scores=[],
        updated_at=datetime(2025, 1, 1, tzinfo=UTC),
        submitted=False,
    )

    user = _make_authenticated_user(role=UserRole.LECTURER)
    mock_service = _make_service()
    mock_service.save_project_evaluation = AsyncMock(return_value=evaluation)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.post(
        "/api/v1/projects/1/project-evaluation",
        json={"scores": [], "submitted": False},
    )

    assert response.status_code == 201
    assert response.json()["submitted"] is False


async def test_save_project_evaluation_returns_401_when_unauthenticated(
    client: AsyncClient,
) -> None:
    """POST /api/v1/projects/{id}/project-evaluation must return HTTP 401 for unauthenticated."""
    response = await client.post(
        "/api/v1/projects/1/project-evaluation",
        json={"scores": []},
    )

    assert response.status_code == 401


async def test_save_project_evaluation_returns_403_on_permission_error(
    client: AsyncClient,
) -> None:
    """POST /api/v1/projects/{id}/project-evaluation must return HTTP 403 on PermissionError."""
    user = _make_authenticated_user(role=UserRole.STUDENT)
    mock_service = _make_service()
    mock_service.save_project_evaluation = AsyncMock(side_effect=PermissionError("not allowed"))
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.post(
        "/api/v1/projects/1/project-evaluation",
        json={"scores": []},
    )

    assert response.status_code == 403


async def test_save_project_evaluation_returns_404_when_project_not_found(
    client: AsyncClient,
) -> None:
    """POST /api/v1/projects/{id}/project-evaluation must return HTTP 404 when project missing."""
    user = _make_authenticated_user(role=UserRole.LECTURER)
    mock_service = _make_service()
    mock_service.save_project_evaluation = AsyncMock(side_effect=LookupError("not found"))
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.post(
        "/api/v1/projects/1/project-evaluation",
        json={"scores": []},
    )

    assert response.status_code == 404


async def test_save_project_evaluation_returns_409_when_results_unlocked(
    client: AsyncClient,
) -> None:
    """POST /api/v1/projects/{id}/project-evaluation must return HTTP 409 when unlocked."""
    from services.projects import EvaluationConflictError

    user = _make_authenticated_user(role=UserRole.LECTURER)
    mock_service = _make_service()
    mock_service.save_project_evaluation = AsyncMock(
        side_effect=EvaluationConflictError("results unlocked")
    )
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.post(
        "/api/v1/projects/1/project-evaluation",
        json={"scores": []},
    )

    assert response.status_code == 409


async def test_save_project_evaluation_returns_422_on_invalid_criterion(
    client: AsyncClient,
) -> None:
    """POST /api/v1/projects/{id}/project-evaluation must return HTTP 422 for invalid criteria."""
    from services.projects import InvalidEvaluationDataError

    user = _make_authenticated_user(role=UserRole.LECTURER)
    mock_service = _make_service()
    mock_service.save_project_evaluation = AsyncMock(
        side_effect=InvalidEvaluationDataError("Invalid criterion code(s): ['bad'].")
    )
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.post(
        "/api/v1/projects/1/project-evaluation",
        json={
            "scores": [
                {"criterion_code": "bad", "score": 10, "strengths": "S", "improvements": "I"}
            ]
        },
    )

    assert response.status_code == 422


async def test_save_project_evaluation_returns_500_on_unexpected_error(
    client: AsyncClient,
) -> None:
    """POST /api/v1/projects/{id}/project-evaluation must return HTTP 500 on unexpected error."""
    user = _make_authenticated_user(role=UserRole.LECTURER)
    mock_service = _make_service()
    mock_service.save_project_evaluation = AsyncMock(side_effect=RuntimeError("db failure"))
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.post(
        "/api/v1/projects/1/project-evaluation",
        json={"scores": []},
    )

    assert response.status_code == 500


# ---------------------------------------------------------------------------
# GET /api/v1/projects/{project_id}/course-evaluation
# ---------------------------------------------------------------------------

_NOW_CE = datetime(2025, 1, 15, 12, 0, tzinfo=UTC)

_EVAL_DETAIL = CourseEvaluationDetail(
    id=1,
    student_id=99,
    rating=4,
    strengths="Great course.",
    improvements="More exercises.",
    submitted=False,
    updated_at=_NOW_CE,
)

_FORM_RESPONSE = CourseEvaluationFormResponse(
    teammates=[MemberPublic(id=5, github_alias="alice", name="Alice", email="alice@tul.cz")],
    peer_bonus_budget=10,
    current_evaluation=_EVAL_DETAIL,
    authored_peer_feedback=[],
    results_unlocked=False,
)


async def test_get_course_evaluation_returns_200(client: AsyncClient) -> None:
    """GET /api/v1/projects/{id}/course-evaluation must return HTTP 200 for a project member."""
    user = _make_authenticated_user(role=UserRole.STUDENT)
    mock_service = _make_service()
    mock_service.get_course_evaluation_form = AsyncMock(return_value=_FORM_RESPONSE)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.get("/api/v1/projects/1/course-evaluation")

    assert response.status_code == 200


async def test_get_course_evaluation_returns_form_schema(client: AsyncClient) -> None:
    """GET /api/v1/projects/{id}/course-evaluation must return the full form response schema."""
    user = _make_authenticated_user(role=UserRole.STUDENT)
    mock_service = _make_service()
    mock_service.get_course_evaluation_form = AsyncMock(return_value=_FORM_RESPONSE)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.get("/api/v1/projects/1/course-evaluation")

    assert response.json() == _FORM_RESPONSE.model_dump(mode="json")


async def test_get_course_evaluation_returns_401_when_unauthenticated(
    client: AsyncClient,
) -> None:
    """GET /api/v1/projects/{id}/course-evaluation must return HTTP 401 when not authenticated."""
    app.dependency_overrides[get_current_user] = lambda: None
    app.dependency_overrides[get_projects_service] = lambda: _make_service()

    response = await client.get("/api/v1/projects/1/course-evaluation")

    assert response.status_code == 401


async def test_get_course_evaluation_returns_403_when_not_a_member(client: AsyncClient) -> None:
    """GET /api/v1/projects/{id}/course-evaluation must return HTTP 403 for a non-member."""
    user = _make_authenticated_user(role=UserRole.STUDENT)
    mock_service = _make_service()
    mock_service.get_course_evaluation_form = AsyncMock(
        side_effect=PermissionDeniedError("Not a member.")
    )
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.get("/api/v1/projects/1/course-evaluation")

    assert response.status_code == 403


async def test_get_course_evaluation_returns_404_when_project_not_found(
    client: AsyncClient,
) -> None:
    """GET /api/v1/projects/{id}/course-evaluation must return HTTP 404 when project is missing."""
    user = _make_authenticated_user(role=UserRole.STUDENT)
    mock_service = _make_service()
    mock_service.get_course_evaluation_form = AsyncMock(
        side_effect=ProjectNotFoundError("Project 99 not found.")
    )
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.get("/api/v1/projects/99/course-evaluation")

    assert response.status_code == 404


async def test_get_course_evaluation_forwards_project_id_and_user(client: AsyncClient) -> None:
    """GET /api/v1/projects/{id}/course-evaluation must pass project_id and user to the service."""
    user = _make_authenticated_user(role=UserRole.STUDENT)
    mock_service = _make_service()
    mock_service.get_course_evaluation_form = AsyncMock(return_value=_FORM_RESPONSE)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    await client.get("/api/v1/projects/42/course-evaluation")

    mock_service.get_course_evaluation_form.assert_called_once_with(42, user)


async def test_get_course_evaluation_returns_500_on_unexpected_error(
    client: AsyncClient,
) -> None:
    """GET /api/v1/projects/{id}/course-evaluation must return HTTP 500 on unexpected error."""
    user = _make_authenticated_user(role=UserRole.STUDENT)
    mock_service = _make_service()
    mock_service.get_course_evaluation_form = AsyncMock(side_effect=RuntimeError("db failure"))
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.get("/api/v1/projects/1/course-evaluation")

    assert response.status_code == 500


# ---------------------------------------------------------------------------
# PUT /api/v1/projects/{project_id}/course-evaluation
# ---------------------------------------------------------------------------

_PUT_PAYLOAD = {
    "rating": 4,
    "strengths": "Great course.",
    "improvements": "More exercises.",
    "submitted": False,
    "peer_feedback": [],
}


async def test_put_course_evaluation_returns_200(client: AsyncClient) -> None:
    """PUT /api/v1/projects/{id}/course-evaluation must return HTTP 200 on success."""
    user = _make_authenticated_user(role=UserRole.STUDENT)
    mock_service = _make_service()
    mock_service.save_course_evaluation = AsyncMock(return_value=_FORM_RESPONSE)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.put("/api/v1/projects/1/course-evaluation", json=_PUT_PAYLOAD)

    assert response.status_code == 200


async def test_put_course_evaluation_returns_form_schema(client: AsyncClient) -> None:
    """PUT /api/v1/projects/{id}/course-evaluation must return a form response schema."""
    user = _make_authenticated_user(role=UserRole.STUDENT)
    mock_service = _make_service()
    mock_service.save_course_evaluation = AsyncMock(return_value=_FORM_RESPONSE)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.put("/api/v1/projects/1/course-evaluation", json=_PUT_PAYLOAD)

    assert response.json() == _FORM_RESPONSE.model_dump(mode="json")


async def test_put_course_evaluation_returns_401_when_unauthenticated(
    client: AsyncClient,
) -> None:
    """PUT /api/v1/projects/{id}/course-evaluation must return HTTP 401 when not authenticated."""
    app.dependency_overrides[get_current_user] = lambda: None

    response = await client.put("/api/v1/projects/1/course-evaluation", json=_PUT_PAYLOAD)

    assert response.status_code == 401


async def test_put_course_evaluation_returns_403_when_not_a_member(client: AsyncClient) -> None:
    """PUT /api/v1/projects/{id}/course-evaluation must return HTTP 403 for a non-member."""
    user = _make_authenticated_user(role=UserRole.STUDENT)
    mock_service = _make_service()
    mock_service.save_course_evaluation = AsyncMock(
        side_effect=PermissionDeniedError("Not a member.")
    )
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.put("/api/v1/projects/1/course-evaluation", json=_PUT_PAYLOAD)

    assert response.status_code == 403


async def test_put_course_evaluation_returns_409_when_results_unlocked(
    client: AsyncClient,
) -> None:
    """PUT /api/v1/projects/{id}/course-evaluation must return HTTP 409 when results unlocked."""
    from services.projects import EvaluationConflictError

    user = _make_authenticated_user(role=UserRole.STUDENT)
    mock_service = _make_service()
    mock_service.save_course_evaluation = AsyncMock(
        side_effect=EvaluationConflictError("Results unlocked.")
    )
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.put("/api/v1/projects/1/course-evaluation", json=_PUT_PAYLOAD)

    assert response.status_code == 409


async def test_put_course_evaluation_returns_422_for_invalid_recipient(
    client: AsyncClient,
) -> None:
    """PUT /api/v1/projects/{id}/course-evaluation must return HTTP 422 for invalid recipient."""
    from services.projects import InvalidEvaluationDataError

    user = _make_authenticated_user(role=UserRole.STUDENT)
    mock_service = _make_service()
    mock_service.save_course_evaluation = AsyncMock(
        side_effect=InvalidEvaluationDataError("Invalid peer feedback recipient IDs: [99].")
    )
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.put("/api/v1/projects/1/course-evaluation", json=_PUT_PAYLOAD)

    assert response.status_code == 422


async def test_put_course_evaluation_returns_422_for_invalid_rating(
    client: AsyncClient,
) -> None:
    """PUT /api/v1/projects/{id}/course-evaluation must return HTTP 422 for out-of-range rating."""
    user = _make_authenticated_user(role=UserRole.STUDENT)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: _make_service()

    response = await client.put(
        "/api/v1/projects/1/course-evaluation",
        json={**_PUT_PAYLOAD, "rating": 6},
    )

    assert response.status_code == 422


async def test_put_course_evaluation_forwards_data_to_service(client: AsyncClient) -> None:
    """PUT /api/v1/projects/{id}/course-evaluation must forward the body and user to the service."""
    user = _make_authenticated_user(role=UserRole.STUDENT)
    mock_service = _make_service()
    mock_service.save_course_evaluation = AsyncMock(return_value=_FORM_RESPONSE)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    payload = {"rating": 3, "submitted": True, "peer_feedback": []}
    await client.put("/api/v1/projects/42/course-evaluation", json=payload)

    mock_service.save_course_evaluation.assert_called_once()
    call_args = mock_service.save_course_evaluation.call_args
    assert call_args.args[0] == 42
    assert call_args.args[1].rating == 3
    assert call_args.args[1].submitted is True
    assert call_args.args[2] is user


async def test_put_course_evaluation_returns_500_on_unexpected_error(
    client: AsyncClient,
) -> None:
    """PUT /api/v1/projects/{id}/course-evaluation must return HTTP 500 on unexpected error."""
    user = _make_authenticated_user(role=UserRole.STUDENT)
    mock_service = _make_service()
    mock_service.save_course_evaluation = AsyncMock(side_effect=RuntimeError("db failure"))
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_projects_service] = lambda: mock_service

    response = await client.put("/api/v1/projects/1/course-evaluation", json=_PUT_PAYLOAD)

    assert response.status_code == 500


def _make_admin_user() -> MagicMock:
    """Return a mock ADMIN user with id=1."""
    from models.user import User

    user = MagicMock(spec=User)
    user.id = 1
    user.role = UserRole.ADMIN
    user.email = "admin@tul.cz"
    return user


def _make_lecturer_user(user_id: int = 7) -> MagicMock:
    """Return a mock LECTURER user with the specified id."""
    from models.user import User

    user = MagicMock(spec=User)
    user.id = user_id
    user.role = UserRole.LECTURER
    user.email = f"lecturer{user_id}@tul.cz"
    return user


async def _mock_unauthenticated() -> None:
    """Mock for unauthenticated user dependency."""
    return None


# ---------------------------------------------------------------------------
# URL validation — schema level
# ---------------------------------------------------------------------------


def test_project_create_rejects_javascript_github_url() -> None:
    """ProjectCreate must reject a javascript: scheme github_url with a validation error."""
    from pydantic import ValidationError

    from schemas.projects import ProjectCreate

    with pytest.raises(ValidationError):
        ProjectCreate(title="Test", academic_year=2025, github_url="javascript:alert(1)")


def test_project_create_rejects_javascript_live_url() -> None:
    """ProjectCreate must reject a javascript: scheme live_url with a validation error."""
    from pydantic import ValidationError

    from schemas.projects import ProjectCreate

    with pytest.raises(ValidationError):
        ProjectCreate(title="Test", academic_year=2025, live_url="javascript:void(0)")


def test_project_create_strips_whitespace_from_urls() -> None:
    """_validate_http_url must strip leading/trailing whitespace from URL values."""
    from schemas.projects import ProjectCreate

    project = ProjectCreate(
        title="Test",
        academic_year=2025,
        github_url="  https://github.com/example/repo  ",
    )
    assert project.github_url == "https://github.com/example/repo"


def test_project_update_rejects_javascript_url() -> None:
    """ProjectUpdate must also reject javascript: scheme URLs."""
    from pydantic import ValidationError

    from schemas.projects import ProjectUpdate

    with pytest.raises(ValidationError):
        ProjectUpdate(github_url="javascript:alert(document.cookie)")
