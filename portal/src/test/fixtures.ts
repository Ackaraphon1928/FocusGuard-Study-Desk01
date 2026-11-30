import type {
  AssignmentListItem, DeviceStatus, Household, Me, SettingsView, Student,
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
