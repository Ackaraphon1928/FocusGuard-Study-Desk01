import type {
  AssignmentListItem, DeviceStatus, Household, Me, Report, SettingsView, Student, TimelineItem, WindowSummary,
} from '../client';

export const HOUSEHOLD: Household = {
  household_id: 'h1', name: 'Wongsakul family', timezone: 'Asia/Bangkok', role: 'guardian',
  devices: [{ thing_id: 'desk001', student_id: 's1' }],
};
export const STUDENT: Student = {
  student_id: 's1', household_id: 'h1', display_name: 'Ploy', grade: 'M2', age_profile: 'lower_secondary',
};
export const ME: Me = { user_id: 'u1', households: [HOUSEHOLD] };
export const ME_UNPAIRED: Me = { user_id: 'u1', households: [{ ...HOUSEHOLD, devices: [] }] };
export const ME_EMPTY: Me = { user_id: 'u1', households: [] };

export const SETTINGS: SettingsView = {
  rules: {
    enforcement_buzzer: true, age_profile: 'lower_secondary', ai_images: true, cousin_name: 'your cousin',
    evidence_photos: { off_task: false, posture: false }, report_persona: 'supportive', spot_checks: 'normal',
  },
  custom: false, sync: 'applied',
};

export const ONLINE_STATUS: DeviceStatus = {
  online: true, last_seen: '2026-12-01T10:30:00Z', health: null, live: {}, current: null,
};

export function assignment(overrides: Partial<AssignmentListItem> = {}): AssignmentListItem {
  return {
    assignment_id: 'a1', household_id: 'h1', thing_id: 'desk001', student_id: 's1', created_by: 'u1',
    kind: 'homework', title: 'Math worksheet 4.2', subject: 'Math', work_type: 'paper',
    start_after: '2026-12-01T10:00:00Z', due_by: '2026-12-01T13:00:00Z', expected_minutes: 45,
    handin_methods: ['photo', 'mark_done'], handin_default: 'photo', allow_late: true, repeat: null,
    state: 'SCHEDULED', redo_count: 0, seen_at: null, sync: 'synced',
    ...overrides,
  };
}

export const STUDENTS = [STUDENT];


export function windowSummary(overrides: Partial<WindowSummary> = {}): WindowSummary {
  return {
    assignment_id: 'a1', attempt: 1, started_at: '2026-12-01T10:32:00Z', ended_at: '2026-12-01T11:24:00Z', end_state: 'SUBMITTED',
    totals: {
      seconds: { on_task: 2040, screen: 180, off_task: 240, break: 360, unverified: 300, paused: 0, offline: 0 },
      unverified_by_reason: { no_check: 180, camera_moving: 120 },
    },
    phone_parked_seconds: 2460, handin_id: 'h-1', clock_unsynced: false, lock_violations: 0,
    conditions: { temperature_c_avg: 29.6, humidity_percent_avg: null, noise_dbfs_avg: -36, posture_good_ratio: 0.61, motion_episodes: null, posture_warnings: 2 },
    ...overrides,
  };
}

export function timelineItem(overrides: Partial<TimelineItem> = {}): TimelineItem {
  return { ts: '2026-12-01T11:14:00Z', kind: 'verdict', text: 'Phone in use, checked on desk', ...overrides };
}

export function report(overrides: Partial<Report> = {}): Report {
  return {
    assignment: assignment({ state: 'SUBMITTED' }), windows: [windowSummary()],
    timeline: [timelineItem()], handin: null, narrative: null, evidence: [],
    ...overrides,
  };
}
