from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

# ---------------------------------------------------------------------------
# DB layer unit tests
# ---------------------------------------------------------------------------


async def test_get_project_members_returns_empty_dict_for_empty_ids() -> None:
    """``get_project_members`` must short-circuit and return ``{}`` for an empty id list."""
    from db.projects import get_project_members

    session = AsyncMock()
    result = await get_project_members(session, [])
    assert result == {}
    session.execute.assert_not_called()


async def test_get_course_lecturers_returns_empty_dict_for_empty_ids() -> None:
    """``get_course_lecturers`` must short-circuit and return ``{}`` for an empty id list."""
    from db.courses import get_course_lecturers

    session = AsyncMock()
    result = await get_course_lecturers(session, [])
    assert result == {}
    session.execute.assert_not_called()


def test_escape_like_escapes_wildcards() -> None:
    """``_escape_like`` must escape ``%``, ``_``, and backslash characters."""
    from db.projects import _escape_like

    assert _escape_like("100%") == "100\\%"
    assert _escape_like("user_name") == "user\\_name"
    assert _escape_like("back\\slash") == "back\\\\slash"


async def test_db_get_project_returns_none_when_not_found() -> None:
    """``get_project`` must return ``None`` when the session yields no matching row."""
    from db.projects import get_project as db_get_project

    mock_result = MagicMock()
    mock_result.first.return_value = None
    session = AsyncMock()
    session.execute.return_value = mock_result

    result = await db_get_project(session, 999)

    assert result is None


async def test_db_get_project_returns_project_course_tuple_when_found() -> None:
    """``get_project`` must return a ``(Project, Course)`` tuple when a matching row exists."""
    from db.projects import get_project as db_get_project
    from models.course import Course
    from models.project import Project

    project = MagicMock(spec=Project)
    course = MagicMock(spec=Course)

    mock_row = MagicMock()
    mock_row.__getitem__ = lambda self, i: (project, course)[i]
    mock_result = MagicMock()
    mock_result.first.return_value = mock_row
    session = AsyncMock()
    session.execute.return_value = mock_result

    result = await db_get_project(session, 1)

    assert result is not None
    assert result == (project, course)


# ---------------------------------------------------------------------------
# remove_project_member
# ---------------------------------------------------------------------------


def _membership_lookup_result(membership: object | None) -> MagicMock:
    """Return a mock ``session.execute`` result whose ``scalars().first()`` is *membership*."""
    result = MagicMock()
    result.scalars.return_value.first.return_value = membership
    return result


async def test_db_remove_project_member_returns_false_when_not_member() -> None:
    """``remove_project_member`` must return ``False`` and delete nothing for a non-member."""
    from db.projects import remove_project_member

    session = AsyncMock()
    session.execute.return_value = _membership_lookup_result(None)

    removed = await remove_project_member(session, 5, 42)

    assert removed is False
    # Only the membership lookup ran — no DELETE statements were issued.
    assert session.execute.await_count == 1
    session.flush.assert_not_awaited()


async def test_db_remove_project_member_deletes_dependent_rows_then_membership() -> None:
    """``remove_project_member`` must delete feedback, evaluation and membership in FK order."""
    from db.projects import remove_project_member
    from models.project_member import ProjectMember

    session = AsyncMock()
    session.execute.return_value = _membership_lookup_result(MagicMock(spec=ProjectMember))

    removed = await remove_project_member(session, 5, 42)

    assert removed is True
    # 1 lookup + 4 deletes: authored feedback, received feedback, course evaluation, membership.
    assert session.execute.await_count == 5
    tables = [call.args[0].table.name for call in session.execute.await_args_list[1:]]
    assert tables == ["peer_feedback", "peer_feedback", "course_evaluation", "project_member"]
    session.flush.assert_awaited_once()
