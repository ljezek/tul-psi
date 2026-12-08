import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { ProjectCard } from './ProjectCard';
import { CourseEvaluationStatusCard } from './student/CourseEvaluationStatusCard';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { CourseTerm, ProjectPublic, ProjectType, UserPublic, UserRole } from '@/types';

let mockCurrentUser: UserPublic | null = null;
vi.mock('@/contexts/AuthContext', () => ({
  useAuth: () => ({ user: mockCurrentUser, loading: false }),
}));

const makeUser = (id: number, role: UserRole): UserPublic =>
  ({ id, email: `user${id}@tul.cz`, name: `User ${id}`, github_alias: null, role, is_active: true }) as UserPublic;

const STUDENT_MEMBER = makeUser(10, UserRole.STUDENT);
const ADMIN_MEMBER = makeUser(1, UserRole.ADMIN);
const LECTURER_MEMBER = makeUser(2, UserRole.LECTURER);
const OTHER_LECTURER = makeUser(3, UserRole.LECTURER);

const makeProject = (resultsUnlocked: boolean): ProjectPublic =>
  ({
    id: 7,
    title: 'Testovací Projekt',
    description: null,
    github_url: null,
    live_url: null,
    technologies: [],
    academic_year: 2026,
    course: {
      id: 3,
      code: 'TEST',
      name: 'Test course',
      syllabus: null,
      term: CourseTerm.WINTER,
      project_type: ProjectType.TEAM,
      min_score: 40,
      peer_bonus_budget: null,
      evaluation_criteria: [{ code: 'C1', description: 'Crit', max_score: 60 }],
      links: [],
      // LECTURER_MEMBER is assigned to the course; OTHER_LECTURER is not.
      lecturers: [{ id: 2, name: 'User 2', github_alias: null, email: 'user2@tul.cz' }],
    },
    members: [
      { id: 10, name: 'User 10', github_alias: null, email: 'user10@tul.cz' },
      { id: 1, name: 'User 1', github_alias: null, email: 'user1@tul.cz' },
      { id: 2, name: 'User 2', github_alias: null, email: 'user2@tul.cz' },
    ],
    submitted_lecturer_count: 1,
    submitted_student_count: 3,
    results_unlocked: resultsUnlocked,
    project_evaluations: [],
    course_evaluations: [],
    received_peer_feedback: [],
    total_points: resultsUnlocked ? 41 : null,
  }) as unknown as ProjectPublic;

const linkHrefs = () =>
  screen.queryAllByRole('link').map(link => link.getAttribute('href'));

const renderCard = (project: ProjectPublic) =>
  render(
    <LanguageProvider>
      <MemoryRouter>
        <ProjectCard project={project} />
      </MemoryRouter>
    </LanguageProvider>
  );

describe('CourseEvaluationStatusCard', () => {
  const renderStatusCard = (user: UserPublic) =>
    render(
      <LanguageProvider>
        <MemoryRouter>
          <CourseEvaluationStatusCard project={makeProject(true)} user={user} />
        </MemoryRouter>
      </LanguageProvider>
    );

  it('renders student links for a student member', () => {
    renderStatusCard(STUDENT_MEMBER);
    expect(linkHrefs()).toContain('/student/project/7/results');
  });

  it.each([
    ['admin', ADMIN_MEMBER],
    ['lecturer', LECTURER_MEMBER],
  ])('renders nothing for a %s who is a project member', (_label, user) => {
    const { container } = renderStatusCard(user);
    expect(container).toBeEmptyDOMElement();
  });
});

describe('ProjectCard', () => {
  beforeEach(() => {
    mockCurrentUser = null;
  });

  it('shows the student results link to a student member', () => {
    mockCurrentUser = STUDENT_MEMBER;
    renderCard(makeProject(true));

    const hrefs = linkHrefs();
    expect(hrefs).toContain('/student/project/7/results');
    expect(hrefs).not.toContain('/lecturer/project/7/results');
  });

  it.each([
    ['admin', ADMIN_MEMBER],
    ['assigned lecturer', LECTURER_MEMBER],
  ])('shows only the lecturer results link to a %s member', (_label, user) => {
    mockCurrentUser = user;
    renderCard(makeProject(true));

    const hrefs = linkHrefs();
    expect(hrefs).toContain('/lecturer/project/7/results');
    expect(hrefs.some(h => h?.startsWith('/student/'))).toBe(false);
  });

  it('does not show the lecturer results link before results are unlocked', () => {
    mockCurrentUser = ADMIN_MEMBER;
    renderCard(makeProject(false));

    const hrefs = linkHrefs();
    expect(hrefs).not.toContain('/lecturer/project/7/results');
    expect(hrefs.some(h => h?.startsWith('/student/'))).toBe(false);
  });

  it('does not show the lecturer results link to a lecturer not assigned to the course', () => {
    mockCurrentUser = OTHER_LECTURER;
    renderCard(makeProject(true));

    expect(linkHrefs()).not.toContain('/lecturer/project/7/results');
  });
});
