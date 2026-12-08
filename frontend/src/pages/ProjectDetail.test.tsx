import { describe, it, expect, vi, beforeEach, Mock } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { ProjectDetail } from './ProjectDetail';
import { LanguageProvider } from '@/contexts/LanguageContext';
import * as api from '@/api';
import { CourseTerm, ProjectPublic, ProjectType, UserPublic, UserRole } from '@/types';

vi.mock('@/api', async (importOriginal) => {
  const actual = await importOriginal<typeof api>();
  return { ...actual, getProject: vi.fn() };
});

let mockCurrentUser: UserPublic | null = null;
vi.mock('@/contexts/AuthContext', () => ({
  useAuth: () => ({ user: mockCurrentUser, loading: false }),
}));

const makeUser = (id: number, role: UserRole): UserPublic =>
  ({ id, email: `user${id}@tul.cz`, name: `User ${id}`, github_alias: null, role, is_active: true }) as UserPublic;

const STUDENT_MEMBER = makeUser(10, UserRole.STUDENT);
const ADMIN_MEMBER = makeUser(1, UserRole.ADMIN);
const LECTURER_MEMBER = makeUser(2, UserRole.LECTURER);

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

const renderDetail = async (project: ProjectPublic) => {
  (api.getProject as Mock).mockResolvedValue(project);
  render(
    <LanguageProvider>
      <MemoryRouter initialEntries={['/projects/7']}>
        <Routes>
          <Route path="/projects/:id" element={<ProjectDetail />} />
        </Routes>
      </MemoryRouter>
    </LanguageProvider>
  );
  await screen.findByRole('heading', { name: 'Testovací Projekt' });
  return screen.queryAllByRole('link').map(link => link.getAttribute('href'));
};

describe('ProjectDetail role-based results links', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockCurrentUser = null;
  });

  it('shows the student results link to a student member', async () => {
    mockCurrentUser = STUDENT_MEMBER;
    const hrefs = await renderDetail(makeProject(true));

    expect(hrefs).toContain('/student/project/7/results');
    expect(hrefs).not.toContain('/lecturer/project/7/results');
  });

  it.each([
    ['admin', ADMIN_MEMBER],
    ['assigned lecturer', LECTURER_MEMBER],
  ])('shows the lecturer results link and no student links to a %s member', async (_label, user) => {
    mockCurrentUser = user;
    const hrefs = await renderDetail(makeProject(true));

    expect(hrefs).toContain('/lecturer/project/7/results');
    expect(hrefs.some(h => h?.startsWith('/student/'))).toBe(false);
  });

  it('does not show the lecturer results link before results are unlocked', async () => {
    mockCurrentUser = ADMIN_MEMBER;
    const hrefs = await renderDetail(makeProject(false));

    expect(hrefs).not.toContain('/lecturer/project/7/results');
    expect(hrefs).toContain('/lecturer/project/7/evaluate');
    expect(hrefs.some(h => h?.startsWith('/student/'))).toBe(false);
  });
});
